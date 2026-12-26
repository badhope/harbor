"""Daily platform interaction automation migrated from the old playbooks.

Article publishing already lives in ``daily.py``. This module covers the
non-publishing daily operations that used to run in the assistant scheduler:
Juejin sign-in / follow-back / feed likes / 沸点, CSDN traffic coupons and
comment replies, plus CNBlogs message/comment digest. Every action is bounded
per day, records a private execution report and uses the same saved Harbor
browser sessions as the publishing adapters.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import assist
from .adapters.browser_support import http_client, open_page, safe_error
from .store import list_publications, publishing_user_root

logger = logging.getLogger(__name__)
_CST = ZoneInfo("Asia/Shanghai")
_LOCK = threading.RLock()
_SUPPORTED = ("cnblogs", "csdn", "juejin")

_PIN_SNIPPETS = [
    "今天把发布链路又拧紧了一点：提交成功只算第一步，公开页回读通过才算完成。特别怕的是平台审核/CDN 延迟导致“假 404”，所以现在把结果拆成已核验、已发布、待回读、校验失败四种状态，失败不自动重发。",
    "排查了一个很反直觉的 SQLite 问题：WAL 模式下 busy_timeout 设了 5 秒，事务升级写锁时还是可能立刻 SQLITE_BUSY。把 BEGIN DEFERRED 改成 BEGIN IMMEDIATE，提前拿写锁，再配合有限重试，才稳定下来。",
    "流式接口断线重连最怕丢事件。今天给任务加了 256 条事件的环形缓冲，重连时按 Last-Event-ID 先补历史再接实时流；超过缓冲范围就明确让客户端重新拉全量，别假装续上了。",
    "给 Agent 工具调用加闸门时发现，真正难的不是列黑名单，而是把拒绝原因结构化地返回：哪个规则命中的、参数哪里不对、下一步怎么改。静默失败或只回一句 denied，排查成本反而更高。",
    "配免费模型池不能只多塞几把 Key。超时、返回空、JSON 不合法、429 限流都要算单次失败并记录失败模型，换下一个候选；全部失败也要给调用方明确错误，别把半截正文当成功落库。",
    "看内容数据有个体会：读者会点的是“我遇到的报错怎么解”，不是“我今天给内部工具补了几条测试”。标题前 15 个字里有没有具体工具名、模型名或报错词，基本决定了这篇有没有冷启动。",
]


def _now() -> datetime:
    return datetime.now(_CST)


def _today() -> str:
    return _now().strftime("%Y-%m-%d")


def _state_path(user_id: str, date: str, platform: str) -> Path:
    path = publishing_user_root(user_id) / "engagement" / date
    path.mkdir(parents=True, exist_ok=True)
    return path / f"{platform}.json"


def _write_state(user_id: str, date: str, platform: str, state: dict[str, Any]) -> None:
    path = _state_path(user_id, date, platform)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(path)


def _read_state(user_id: str, date: str, platform: str) -> dict[str, Any] | None:
    path = _state_path(user_id, date, platform)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _visible_buttons(page: Any) -> list[dict[str, Any]]:
    return page.evaluate(
        """() => Array.from(document.querySelectorAll('button, a, [role=button]')).map(el => {
            const r = el.getBoundingClientRect();
            return {text: (el.innerText || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' '),
                    visible: r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'};
        }).filter(x => x.visible && x.text)"""
    )


def _click_exact_button(page: Any, labels: tuple[str, ...], *, limit: int = 3) -> list[str]:
    clicked: list[str] = []
    loc = page.locator("button")
    count = loc.count()
    for index in range(count):
        if len(clicked) >= limit:
            break
        try:
            button = loc.nth(index)
            if not button.is_visible():
                continue
            text = (button.inner_text() or "").strip()
            if text in labels:
                button.click(timeout=3000)
                clicked.append(text)
                page.wait_for_timeout(900)
        except Exception:  # noqa: BLE001 - one stale element must not stop the loop
            continue
    return clicked


def _juejin_feed_articles(limit: int = 3) -> list[dict[str, Any]]:
    with http_client("juejin", referer="https://juejin.cn/", timeout=25.0) as client:
        response = client.post(
            "https://api.juejin.cn/recommend_api/v1/article/recommend_cate_feed",
            params={"aid": "2608", "spider": "0"},
            json={
                "id_type": 2,
                "client_type": 2608,
                "sort_type": 200,
                "cate_id": "6809637773935378440",
                "cursor": "0",
                "limit": max(limit + 2, 5),
            },
        )
        if response.status_code != 200:
            raise RuntimeError(f"掘金推荐流 HTTP {response.status_code}")
        rows = (response.json() or {}).get("data") or []
    articles: list[dict[str, Any]] = []
    for row in rows:
        info = row.get("article_info") or {}
        aid = str(info.get("article_id") or row.get("article_id") or "")
        if not aid:
            continue
        articles.append({"id": aid, "title": str(info.get("title") or ""), "url": f"https://juejin.cn/post/{aid}"})
        if len(articles) >= limit:
            break
    return articles


def _pin_text(user_id: str) -> str:
    """Pick a varied 150-300 char engineering note and attach today's article if any."""
    index = _now().timetuple().tm_yday % len(_PIN_SNIPPETS)
    text = _PIN_SNIPPETS[index]
    try:
        pubs = list_publications(user_id, limit=5)
    except Exception:  # noqa: BLE001
        pubs = []
    for pub in pubs:
        if str(pub.get("platform") or "") == "juejin" and pub.get("url") and pub.get("status") in {"verified", "published", "published_unverified"}:
            text += f"\n文章：{pub.get('title')} {pub.get('url')}"
            break
    return text[:290]


_PROMPT_ECHO_MARKERS = (
    "你在", "只输出", "中文回复", "第一人称", "不客服腔", "不要带链接", "不要列三点",
    "CSDN 私信", "私信里回复", "kimi-k4", "kimi", "glm-", "deepseek", "系统提示", "指令",
)


def _sanitize_generated_reply(text: str, *, max_chars: int = 110) -> str:
    """Reject prompt echoes / runaway generations so we never DM prompt text."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip().strip('"“”')
    if not clean or len(clean) > max_chars:
        return ""
    low = clean.lower()
    if any(marker.lower() in low for marker in _PROMPT_ECHO_MARKERS):
        return ""
    return clean


def _generate_dm_reply(user_id: str, context: str) -> str:
    instructions = (
        "你在掘金私信里回复一位同方向开发者，只输出 25–70 字的中文回复，第一人称，自然、具体、不客服腔；"
        "先回应对方最新一句，能落到自己的实际计划或提问；不要带链接、不要给三条建议、不要写「感谢关注」套话；"
        "如果对方只是广告或索要手机号，返回空字符串。"
    )
    payload = {
        "action": "polish",
        "platform": "juejin",
        "instructions": instructions,
        "title": "",
        "summary": "",
        "content_md": context[-1800:],
        "tags": [],
    }
    try:
        result = _sync_assist(user_id, payload)
        text = _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=100)
        return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("Juejin DM reply generation failed: %s", str(exc)[:120])
        return ""


def _juejin_dm_reply(user_id: str, page: Any, *, dry_run: bool = False) -> dict[str, Any]:
    page.goto("https://juejin.cn/notification/im", wait_until="networkidle", timeout=30000)
    page.wait_for_timeout(2200)
    names = page.locator(".username")
    if not names.count():
        return {"status": "no_conversations"}
    chosen_name = ""
    chat_text = ""
    for idx in range(min(names.count(), 6)):
        name = (names.nth(idx).inner_text() or "").strip()
        if not name:
            continue
        try:
            names.nth(idx).click(timeout=2500)
            page.wait_for_timeout(1200)
            body = page.inner_text("body")
        except Exception:  # noqa: BLE001
            continue
        if "按 Enter 发送消息" not in body:
            continue
        # Ignore obvious ads/spam threads.
        tail = body[-1400:]
        if any(word in tail for word in ("购买地址", "使用手册", "加微信", "免费领取", "手机号")):
            continue
        if len(tail) < 80:
            continue
        chosen_name, chat_text = name, tail
        break
    if not chosen_name:
        return {"status": "no_suitable_conversation"}
    if dry_run:
        return {"status": "would_reply", "peer": chosen_name, "context_chars": len(chat_text)}
    reply = _generate_dm_reply(user_id, chat_text)
    if not reply:
        return {"status": "skipped_no_generated_reply", "peer": chosen_name}
    box = page.locator("textarea.msg-textarea").first
    if not box.count():
        return {"status": "no_textarea", "peer": chosen_name}
    box.click(timeout=3000)
    box.fill(reply)
    page.wait_for_timeout(300)
    page.keyboard.press("Enter")
    page.wait_for_timeout(1800)
    after = page.inner_text("body")
    ok = reply[:16] in after
    return {"status": "replied" if ok else "sent_unverified", "peer": chosen_name, "reply_chars": len(reply)}


def _juejin_actions(user_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    results: dict[str, Any] = {}
    with open_page("juejin", viewport={"width": 1440, "height": 1000}, timeout_ms=25000) as page:
        # 1. Sign in
        try:
            page.goto("https://juejin.cn/user/center/signin", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2200)
            body = page.inner_text("body")
            if "今日已签到" in body:
                results["signin"] = {"status": "already_signed"}
            else:
                clicked = _click_exact_button(page, ("立即签到", "签到"), limit=1)
                page.wait_for_timeout(1400)
                body_after = page.inner_text("body")
                results["signin"] = {
                    "status": "signed" if ("今日已签到" in body_after or "明日再来" in body_after) else "clicked_unverified",
                    "clicked": clicked,
                }
        except Exception as exc:  # noqa: BLE001
            results["signin"] = {"status": "error", "error": safe_error(exc)}

        # 2. Follow back up to 3 recent new followers (skip 已关注)
        try:
            page.goto("https://juejin.cn/notification/follow", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2200)
            before = page.inner_text("body")
            if dry_run:
                candidates = [b["text"] for b in _visible_buttons(page) if b["text"] in {"关注", "回关"}]
                results["follow_back"] = {"status": "would_click", "candidates": len(candidates)}
            else:
                clicked = _click_exact_button(page, ("关注", "回关"), limit=3)
                page.wait_for_timeout(1200)
                after = page.inner_text("body")
                results["follow_back"] = {"status": "done", "clicked": len(clicked), "changed": before != after}
        except Exception as exc:  # noqa: BLE001
            results["follow_back"] = {"status": "error", "error": safe_error(exc)}

        # 3. Like 2-3 AI recommended articles by opening their pages and clicking action-digg
        liked: list[dict[str, Any]] = []
        try:
            articles = _juejin_feed_articles(3)
            for item in articles[:2]:
                try:
                    page.goto(item["url"], wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(2000)
                    digg = page.locator(".action-digg, [class*='digg']").first
                    if not digg.count():
                        digg = page.get_by_text("点赞", exact=True).first
                    if not digg.count():
                        liked.append({**item, "status": "no_digg_button"})
                        continue
                    before = (digg.inner_text() or "").strip()
                    if "已赞" in before:
                        liked.append({**item, "status": "already_liked"})
                        continue
                    if dry_run:
                        liked.append({**item, "status": "would_click"})
                        continue
                    digg.click(timeout=3000)
                    page.wait_for_timeout(1500)
                    after = (digg.inner_text() or "").strip()
                    liked.append({**item, "status": "liked" if ("已赞" in after or after != before) else "clicked_unverified", "before": before, "after": after})
                except Exception as exc:  # noqa: BLE001
                    liked.append({**item, "status": "error", "error": safe_error(exc)})
            results["feed_likes"] = {"status": "done", "items": liked}
        except Exception as exc:  # noqa: BLE001
            results["feed_likes"] = {"status": "error", "error": safe_error(exc)}

        # 4. Publish one varied 沸点 with today's article link when available
        try:
            text = _pin_text(user_id)
            page.goto("https://juejin.cn/pins/new", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2200)
            body = page.inner_text("body")
            already = "今日已发布" in body
            if dry_run:
                results["publish_pin"] = {"status": "would_publish", "chars": len(text), "preview": text[:80]}
            elif already:
                results["publish_pin"] = {"status": "already_done"}
            else:
                filled = False
                for sel in ("textarea", "[contenteditable=true]"):
                    editor = page.locator(sel).first
                    if editor.count():
                        editor.click(timeout=3000)
                        editor.fill(text) if sel == "textarea" else page.keyboard.insert_text(text)
                        filled = True
                        break
                if not filled:
                    results["publish_pin"] = {"status": "error", "error": "未找到沸点输入框"}
                else:
                    page.wait_for_timeout(400)
                    # Try to choose the AI programming circle; not fatal if UI differs.
                    try:
                        circle = page.locator("text=请选择圈子").first
                        if circle.count():
                            circle.click(timeout=2000)
                            page.wait_for_timeout(600)
                            option = page.locator("text=Vibe 编程交流圈").first
                            if option.count():
                                option.click(timeout=2000)
                    except Exception:  # noqa: BLE001
                        pass
                    buttons = page.locator("button:has-text(\"发布\")")
                    clicked = False
                    for idx in range(buttons.count()):
                        b = buttons.nth(idx)
                        if b.is_visible() and (b.inner_text() or "").strip() in {"发布", "立即发布"}:
                            b.click(timeout=3000)
                            clicked = True
                            break
                    page.wait_for_timeout(2200)
                    after_url = page.url
                    after_body = page.inner_text("body")
                    ok = clicked and ("/pins/new" not in after_url or "发布成功" in after_body or "已发布" in after_body)
                    results["publish_pin"] = {"status": "published" if ok else "clicked_unverified", "url": after_url, "chars": len(text)}
        except Exception as exc:  # noqa: BLE001
            results["publish_pin"] = {"status": "error", "error": safe_error(exc)}

        # 5. Reply once to a recent non-spam DM thread, then record a digest.
        try:
            results["dm_reply"] = _juejin_dm_reply(user_id, page, dry_run=dry_run)
        except Exception as exc:  # noqa: BLE001
            results["dm_reply"] = {"status": "error", "error": safe_error(exc)}
        try:
            im_text = page.inner_text("body")[:1500]
            results["notifications"] = {
                "status": "read",
                "has_unread_dm": "私信" in im_text,
                "preview": " ".join(im_text.split())[:260],
                "needs_human_review": True,
            }
        except Exception as exc:  # noqa: BLE001
            results["notifications"] = {"status": "error", "error": safe_error(exc)}
    return results


def _csdn_coupon(page: Any, user_id: str) -> dict[str, Any]:
    page.goto("https://mp.csdn.net/mp_blog/manage/traffic", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2800)
    use = page.locator("text=去使用").first
    if not use.count():
        return {"status": "no_available_coupon"}
    use.click(timeout=4000)
    page.wait_for_timeout(1800)
    # Find the visible coupon modal that actually contains the article picker and confirm button.
    try:
        pubs = list_publications(user_id, limit=20)
    except Exception:  # noqa: BLE001
        pubs = []
    titles = [str(p.get("title") or "") for p in pubs if p.get("title")]
    dialogs = page.locator("[role=dialog]")
    chosen = None
    for index in range(dialogs.count()):
        dialog = dialogs.nth(index)
        try:
            if dialog.is_visible() and "确定" in (dialog.inner_text() or "") and ("作品" in (dialog.inner_text() or "") or len(titles) > 0):
                chosen = dialog
                break
        except Exception:  # noqa: BLE001
            continue
    if chosen is None:
        return {"status": "dialog_not_found"}
    selected = False
    for title in titles[:8]:
        loc = chosen.get_by_text(title, exact=False).first
        if loc.count():
            try:
                loc.click(timeout=2500)
                selected = True
                break
            except Exception:  # noqa: BLE001
                continue
    if not selected:
        candidates = chosen.locator("li, [class*=item]")
        for idx in range(min(candidates.count(), 12)):
            item = candidates.nth(idx)
            try:
                if item.is_visible() and len((item.inner_text() or "").strip()) > 8:
                    item.click(timeout=2000)
                    selected = True
                    break
            except Exception:  # noqa: BLE001
                continue
    if not selected:
        return {"status": "dialog_open_no_article_selected"}
    page.wait_for_timeout(700)
    confirm = chosen.get_by_text("确定", exact=True).last
    if not confirm.count():
        return {"status": "selected_but_no_confirm_button"}
    try:
        confirm.click(timeout=3000)
        page.wait_for_timeout(2200)
        body = page.inner_text("body")
        ok = any(word in body for word in ("推广成功", "使用成功", "已使用", "推广完成", "提交成功"))
        return {"status": "coupon_used" if ok else "confirmed_unverified", "selected_article": True}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": safe_error(exc)}


def _sync_assist(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Run an async assist call from sync Playwright code, even if a loop is active."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(assist.generate_assist(user_id, payload))
    box: dict[str, Any] = {}

    def runner() -> None:
        try:
            box["result"] = asyncio.run(assist.generate_assist(user_id, payload))
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box.get("result") or {}


def _csdn_reply_text(user_id: str, context: str) -> str:
    """Generate a short, non-spammy technical reply to a real comment/question."""
    instructions = (
        "你正在回复自己技术文章下的一条评论。只输出 30–80 字的中文回复，第一人称，具体、克制，"
        "先回应对方提出的问题或补充点；不要客服腔、不要反问、不要写「感谢分享/学习了」、不要带链接。"
        "如果评论只是夸奖没有提问，返回空字符串。"
    )
    payload = {"action": "polish", "platform": "csdn", "instructions": instructions, "content_md": context, "title": "", "summary": "", "tags": []}
    try:
        result = _sync_assist(user_id, payload)
        text = _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=110)
        return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("Reply generation failed: %s", str(exc)[:120])
        return ""


def _csdn_dm_reply_text(user_id: str, context: str) -> str:
    """Generate a short natural reply to a CSDN private message."""
    instructions = (
        "你在 CSDN 私信里回复一位开发者，只输出 20–70 字的中文回复，第一人称，语气像平时回私信，简短自然，不客服腔。"
        "先回应对方最新一句；如果对方是来互相点赞、互三或分享新文，就实在地回应，例如已经回访、哪篇看了，不要每次都写「感谢支持」套话；"
        "不要带链接、不要列三点、不要自我介绍。如果对方只是广告或索要手机号，返回空字符串。"
    )
    payload = {
        "action": "polish",
        "platform": "csdn",
        "instructions": instructions,
        "title": "",
        "summary": "",
        "content_md": context[-1600:],
        "tags": [],
    }
    try:
        result = _sync_assist(user_id, payload)
        text = _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=100)
        if text:
            return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("CSDN DM reply generation failed: %s", str(exc)[:120])
    low = context.lower()
    if any(word in low for word in ("互三", "三连", "新文", "互赞", "回访", "串门")):
        return "收到～ 已经回访啦，后面有新文再互相串门。"
    if any(word in context for word in ("？", "?", "怎么", "如何", "报错", "失败")):
        return "看到你的留言了，这个点我回头整理一下具体做法再回复你。"
    return ""


def _csdn_dm_reply(user_id: str, page: Any, *, dry_run: bool = False) -> dict[str, Any]:
    """Reply once to the newest unread human private message on CSDN.

    The working web entry is https://im.csdn.net/chat (im.csdn.net/im/main.html
    is a legacy page that redirects to an empty message center). Unread
    conversations carry ``.unread-num`` on the conversation item; inside a
    thread, messages from the peer are ``.chatMsg .msg-item`` while our own
    messages also carry ``.msg-item-right``. When no unread badge remains
    (for example after an interrupted click), fall back to today's human
    conversations whose last message is still unanswered.
    """
    page.goto("https://im.csdn.net/chat", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(3200)
    items = page.locator(".msg-item")
    total = min(items.count(), 12)
    unread_idx = [
        i for i in range(total)
        if items.nth(i).locator(".unread-num").count()
        and not any(skip in " ".join((items.nth(i).inner_text() or "").split()) for skip in ("系统通知", "官方", "CSDN官方"))
    ]
    if not unread_idx:
        unread_idx = [
            i for i in range(total)
            if not any(skip in " ".join((items.nth(i).inner_text() or "").split()) for skip in ("系统通知", "官方", "CSDN官方"))
        ][:5]
    if not unread_idx:
        return {"status": "no_conversations"}
    today = _now().strftime("%m-%d")
    attempts = 0
    for idx in unread_idx[:5]:
        item = items.nth(idx)
        try:
            peer = ""
            who = item.locator(".who-msg").first
            peer = (who.inner_text() or "").strip() if who.count() else ""
            item.click(timeout=3000)
            page.wait_for_timeout(2400)
            attempts += 1
            info = page.evaluate(
                """() => {
                    const recs = Array.from(document.querySelectorAll(".chatMsg .msg-item"));
                    const last = recs[recs.length - 1];
                    if (!last) return null;
                    const lines = (last.innerText || "").trim().split(String.fromCharCode(10)).map(s => s.trim()).filter(Boolean);
                    const text = lines.length > 1 ? lines.slice(1).join(String.fromCharCode(10)) : lines.join(String.fromCharCode(10));
                    return {ours: last.classList.contains("msg-item-right"), date: lines[0] || "", text: text.slice(0, 700)};
                }"""
            )
            if not info or info.get("ours") or not info.get("text"):
                continue
            date_line = str(info.get("date") or "")
            if not any(mark in date_line for mark in (today, "刚刚")):
                continue
            text = info["text"]
            if any(word in text for word in ("购买地址", "加微信", "手机号", "免费领取", "使用手册")):
                continue
            if dry_run:
                return {"status": "would_reply", "peer": peer, "incoming_chars": len(text)}
            reply = _csdn_dm_reply_text(user_id, text)
            if not reply:
                return {"status": "skipped_no_generated_reply", "peer": peer}
            box = page.locator("#messageText").first
            if not box.count():
                return {"status": "no_textarea", "peer": peer}
            box.click(timeout=3000)
            box.fill(reply)
            page.wait_for_timeout(300)
            send = page.locator(".send-msg-box button").filter(has_text="发送").first
            if send.count():
                send.click(timeout=3000)
            else:
                page.keyboard.press("Enter")
            page.wait_for_timeout(1800)
            verified = page.evaluate(
                """(reply) => {
                    const recs = Array.from(document.querySelectorAll(".chatMsg .msg-item-right"));
                    const last = recs[recs.length - 1];
                    return !!last && (last.innerText || "").includes(reply.slice(0, 16));
                }""",
                reply,
            )
            return {
                "status": "replied" if verified else "sent_unverified",
                "peer": peer,
                "reply_chars": len(reply),
                "incoming_preview": text[:100],
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("CSDN DM reply attempt failed: %s", str(exc)[:120])
            continue
    return {"status": "unread_unanswered" if attempts else "no_unread_human"}

def _csdn_actions(user_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    results: dict[str, Any] = {}
    with open_page("csdn", viewport={"width": 1440, "height": 1000}, timeout_ms=30000) as page:
        try:
            results["traffic_coupon"] = {"status": "dry_run_skipped"} if dry_run else _csdn_coupon(page, user_id)
        except Exception as exc:  # noqa: BLE001
            results["traffic_coupon"] = {"status": "error", "error": safe_error(exc)}

        try:
            page.goto("https://mp.csdn.net/mp_blog/manage/comment", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2600)
            body = page.inner_text("body")
            results["comment_inbox"] = {"status": "read", "total_quick_reply_buttons": page.locator("text=快速回复").count(), "preview": " ".join(body.split())[-260:]}
            replied = False
            blocks = page.locator(".comment-item-content")
            for idx in range(min(blocks.count(), 12)):
                block = blocks.nth(idx)
                try:
                    text = " ".join((block.inner_text() or "").replace("快速回复", " ").split()).strip()
                except Exception:  # noqa: BLE001
                    continue
                if not text or not any(mark in text for mark in ("？", "?", "报错", "怎么", "如何", "失败", "求助")):
                    continue
                if dry_run:
                    results["comment_reply"] = {"status": "would_reply", "comment": text[:120]}
                    replied = True
                    break
                quick = block.get_by_text("快速回复", exact=True).first
                if not quick.count():
                    continue
                quick.click(timeout=3000)
                page.wait_for_timeout(1100)
                inputs = page.locator("textarea:visible, [contenteditable=true]:visible")
                if not inputs.count():
                    continue
                reply = _csdn_reply_text(user_id, text)
                if not reply:
                    results["comment_reply"] = {"status": "skipped_no_generated_reply"}
                    break
                box = inputs.first
                if box.evaluate("el => el.tagName") == "TEXTAREA":
                    box.fill(reply)
                else:
                    box.click()
                    page.keyboard.insert_text(reply)
                page.wait_for_timeout(300)
                for label in ("回复", "提交", "发送"):
                    send = page.get_by_text(label, exact=True).last
                    if send.count():
                        try:
                            send.click(timeout=3000)
                            page.wait_for_timeout(1200)
                            results["comment_reply"] = {"status": "replied_unverified", "comment": text[:100], "reply_chars": len(reply)}
                            replied = True
                            break
                        except Exception:  # noqa: BLE001
                            continue
                if replied:
                    break
            if not replied and "comment_reply" not in results:
                results["comment_reply"] = {"status": "skipped_no_question"}
        except Exception as exc:  # noqa: BLE001
            results["comment_inbox"] = {"status": "error", "error": safe_error(exc)}

        try:
            page.goto("https://blog.csdn.net/weixin_56622231?type=sub&subType=fans", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2600)
            body = page.inner_text("body")
            if dry_run:
                candidates = [b["text"] for b in _visible_buttons(page) if b["text"] in {"回关", "关注"}]
                results["follow_back"] = {"status": "would_click", "candidates": len(candidates), "preview": " ".join(body.split())[:160]}
            else:
                clicked = _click_exact_button(page, ("回关", "关注"), limit=5)
                results["follow_back"] = {"status": "done", "clicked": len(clicked), "preview": " ".join(body.split())[:220]}
        except Exception as exc:  # noqa: BLE001
            results["follow_back"] = {"status": "error", "error": safe_error(exc)}

        try:
            results["dm_reply"] = _csdn_dm_reply(user_id, page, dry_run=dry_run)
        except Exception as exc:  # noqa: BLE001
            results["dm_reply"] = {"status": "error", "error": safe_error(exc)}
        try:
            page.goto("https://i.csdn.net/#/msg/index", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)
            body = page.inner_text("body")
            results["messages"] = {"status": "read", "preview": " ".join(body.split())[:240], "needs_human_review": True}
        except Exception as exc:  # noqa: BLE001
            results["messages"] = {"status": "error", "error": safe_error(exc)}
    return results


def _seen_articles_path(user_id: str) -> Path:
    path = publishing_user_root(user_id) / "engagement" / "seen_articles.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_seen_articles(user_id: str) -> dict[str, str]:
    try:
        data = json.loads(_seen_articles_path(user_id).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, OSError, ValueError):
        return {}


def _save_seen_articles(user_id: str, seen: dict[str, str]) -> None:
    path = _seen_articles_path(user_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(seen, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _generate_cnblogs_comment(user_id: str, title: str, body: str) -> str:
    instructions = (
        "你刚读完一篇博客园技术文章，要留一条 30–80 字的评论。只评一个具体技术点：补一个自己的工程经验、指出一个可验证的细节，或提一个具体问题；"
        "不写「学习了/感谢分享/写得好」这类水评，不带链接，不自我介绍，不写三段式套话，直接输出评论正文。"
    )
    payload = {
        "action": "polish",
        "platform": "cnblogs",
        "instructions": instructions,
        "title": title,
        "summary": "",
        "content_md": f"文章标题：{title}\n\n文章节选：\n{body[:1800]}",
        "tags": [],
    }
    try:
        result = _sync_assist(user_id, payload)
        text = re.sub(r"\s+", " ", str(result.get("content_md") or "")).strip()
        return text[:140]
    except Exception as exc:  # noqa: BLE001
        logger.warning("CNBlogs comment generation failed: %s", str(exc)[:120])
        return ""


def _cnblogs_actions(user_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    results: dict[str, Any] = {}
    with open_page("cnblogs", viewport={"width": 1440, "height": 1000}, timeout_ms=25000) as page:
        try:
            page.goto("https://i.cnblogs.com/comments", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2200)
            body = page.inner_text("body")
            results["comments"] = {"status": "read", "preview": " ".join(body.split())[:420]}
        except Exception as exc:  # noqa: BLE001
            results["comments"] = {"status": "error", "error": safe_error(exc)}
        try:
            page.goto("https://msg.cnblogs.com/inbox", wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2200)
            body = page.inner_text("body")
            results["messages"] = {"status": "read", "preview": " ".join(body.split())[:420], "needs_human_review": True}
            # Reply once to a recent human message that contains a clear question.
            links = page.evaluate(
                """() => Array.from(document.querySelectorAll('a')).map(a => ({
                    t: (a.innerText || '').trim(), h: a.href
                })).filter(x => x.t && x.h.includes('/item/') && !x.t.includes('通知'))"""
            )
            human = [item for item in links if item.get("h", "").startswith("https://msg.cnblogs.com/item/")]
            if human:
                page.goto(human[0]["h"], wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(1800)
                detail = page.inner_text("body")
                if any(mark in detail for mark in ("？", "?", "怎么", "如何", "报错", "求助")):
                    if dry_run:
                        results["message_reply"] = {"status": "would_reply", "subject": human[0]["t"][:80]}
                    else:
                        # Open the inline editor and generate a concise reply.
                        write = page.get_by_text("Write", exact=True).first
                        if write.count():
                            write.click(timeout=2500)
                            page.wait_for_timeout(700)
                        reply_box = page.locator("textarea:visible").first
                        if reply_box.count():
                            reply = _csdn_reply_text(user_id, detail[-800:])
                            if reply:
                                reply_box.fill(reply)
                                send = page.locator("input[value=发送], input[type=submit]").first
                                if send.count():
                                    send.click(timeout=3000)
                                    page.wait_for_timeout(1400)
                                    results["message_reply"] = {"status": "replied_unverified", "subject": human[0]["t"][:80], "reply_chars": len(reply)}
                                else:
                                    results["message_reply"] = {"status": "no_send_button"}
                            else:
                                results["message_reply"] = {"status": "skipped_no_generated_reply"}
                        else:
                            results["message_reply"] = {"status": "no_visible_editor"}
                else:
                    results["message_reply"] = {"status": "skipped_no_question"}
        except Exception as exc:  # noqa: BLE001
            results["messages"] = {"status": "error", "error": safe_error(exc)}

        try:
            seen = _load_seen_articles(user_id)
            candidates: list[dict[str, str]] = []
            for query in ("AI Agent", "MCP", "大模型"):
                page.goto(f"https://zzk.cnblogs.com/s/blogpost?Keywords={query}", wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(1800)
                rows = page.evaluate(
                    """() => Array.from(document.querySelectorAll('a')).map(a => ({
                        t: (a.innerText || '').trim(), h: a.href
                    })).filter(x => x.t && x.h.includes('cnblogs.com/') && x.h.includes('/p/'))"""
                )
                for row in rows:
                    url = str(row.get("h") or "").split("#")[0]
                    if "badhope" in url or url in seen or any(c["url"] == url for c in candidates):
                        continue
                    candidates.append({"title": str(row.get("t") or "")[:100], "url": url})
                    if len(candidates) >= 6:
                        break
                if len(candidates) >= 6:
                    break
            if dry_run:
                results["proactive_comments"] = {"status": "would_comment", "candidates": candidates[:3], "limit": 2}
            else:
                posted: list[dict[str, Any]] = []
                for item in candidates[:4]:
                    if len(posted) >= 2:
                        break
                    try:
                        page.goto(item["url"], wait_until="domcontentloaded", timeout=25000)
                        page.wait_for_timeout(1600)
                        title = page.locator("h1").first.inner_text().strip() if page.locator("h1").count() else item["title"]
                        body_el = page.locator("#cnblogs_post_body").first
                        body_text = body_el.inner_text() if body_el.count() else page.inner_text("body")[:2000]
                        comment = _generate_cnblogs_comment(user_id, title, body_text)
                        if not comment:
                            posted.append({**item, "status": "skipped_no_comment_text"})
                            continue
                        box = page.locator("#tbCommentBody").first
                        if not box.count():
                            posted.append({**item, "status": "no_comment_box"})
                            continue
                        box.fill(comment)
                        page.wait_for_timeout(300)
                        submit = page.locator("#btn_comment_submit").first
                        if not submit.count():
                            posted.append({**item, "status": "no_submit_button"})
                            continue
                        submit.click(timeout=3000)
                        page.wait_for_timeout(2000)
                        after = page.inner_text("body")
                        ok = comment[:16] in after or "评论发表成功" in after or "提交成功" in after
                        posted.append({**item, "status": "commented" if ok else "clicked_unverified", "comment_chars": len(comment)})
                        if ok:
                            seen[item["url"]] = _now().isoformat()
                            _save_seen_articles(user_id, seen)
                    except Exception as exc:  # noqa: BLE001
                        posted.append({**item, "status": "error", "error": safe_error(exc)})
                results["proactive_comments"] = {"status": "done", "posted": posted}
        except Exception as exc:  # noqa: BLE001
            results["proactive_comments"] = {"status": "error", "error": safe_error(exc)}
    return results

def run_engagement(user_id: str, platform: str, *, dry_run: bool = False, force: bool = False) -> dict[str, Any]:
    platform = (platform or "").strip().lower()
    if platform not in _SUPPORTED:
        raise ValueError(f"不支持的平台：{platform}")
    date = _today()
    with _LOCK:
        existing = _read_state(user_id, date, platform)
        if not dry_run and not force and existing and existing.get("status") == "completed":
            return {"ok": True, "platform": platform, "date": date, "status": "skipped", "reason": "今日互动任务已完成", "actions": existing.get("actions") or {}}
    state: dict[str, Any] = {"date": date, "platform": platform, "status": "running", "actions": {}, "errors": [], "started_at": _now().isoformat()}
    if not dry_run:
        _write_state(user_id, date, platform, state)
    try:
        if platform == "juejin":
            actions = _juejin_actions(user_id, dry_run=dry_run)
        elif platform == "csdn":
            actions = _csdn_actions(user_id, dry_run=dry_run)
        else:
            actions = _cnblogs_actions(user_id, dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001
        actions = {"error": {"status": "error", "error": safe_error(exc)}}
    errors = [f"{name}: {item.get('error') or item.get('status')}" for name, item in actions.items() if isinstance(item, dict) and item.get("status") == "error"]
    state.update({"status": "completed" if not errors else "partial", "actions": actions, "errors": errors, "finished_at": _now().isoformat()})
    if not dry_run:
        _write_state(user_id, date, platform, state)
    return {"ok": not errors, "platform": platform, "date": date, "status": state["status"], "actions": actions, "errors": errors}
