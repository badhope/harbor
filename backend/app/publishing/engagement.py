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
from datetime import datetime, timedelta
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
# CSDN like/collect/comment now triggers a slider captcha; user chose to skip it.
_CSDN_TRIPLE_ENABLED = False

_PIN_SNIPPETS = [
    "今天又把发布流程拧了一遍：接口返回成功不算数，公开页能打开才算。",
    "SQLite WAL 下 busy_timeout 设 5 秒照样立刻报 BUSY，改成 BEGIN IMMEDIATE 才稳。",
    "流式接口断线重连，靠 Last-Event-ID 补事件比重新拉一遍省事多了。",
    "给 Agent 工具调用加拦截，拒绝原因一定要结构化返回，不然后面查起来很痛苦。",
    "免费模型池不能只看数量，遇到 429 要尽快换下一个，别让整个任务跟着卡住。",
    "最近看数据，读者点的都是具体报错怎么解决，不是内部开发流水账。",
    "回读这事真不能省：平台说发布成功，文章可能还在草稿箱。",
    "调 Agent 的审批弹窗，最烦的不是弹窗，是不知道那条命令到底执行没执行。",
    "把定时任务的重试间隔改短之后，终于不会因为一个 429 卡住整个晚上了。",
    "今天翻了一遍旧文章，标题里没写清工具名和报错的，阅读量是真的低。",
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


_HUMAN_REPLY_BANNED = (
    "你好", "看到你的", "刚读了", "欢迎回关", "互相交流", "期待", "感谢分享", "学习了",
    "干货", "扎实", "收获良多", "祝你", "希望", "作为", "首先", "其次", "最后",
    "综上", "总之", "不仅", "而且", "无论", "让我们", "这篇文章", "加油", "～",
    "你在", "只输出", "中文回复", "第一人称", "不客服腔", "不要带链接", "不要列三点",
    "kimi-k4", "kimi", "glm-", "deepseek", "系统提示", "指令", "prompt",
)


_INCOMPLETE_ENDINGS = (
    "比如", "例如", "像", "因为", "所以", "但是", "而且", "然后", "如果", "或者", "还可以",
    "可以", "需要", "应该", "就是", "一个", "这个", "那个", "一直忙", "比如：", "例如：",
)


def _pick_variant(options: tuple[str, ...], context: str) -> str:
    return options[sum(ord(ch) for ch in context) % len(options)]


def _sanitize_generated_reply(text: str, *, max_chars: int = 48) -> str:
    """Keep replies short and human; reject prompt echoes, essays and cut sentences."""
    clean = re.sub(r"https?://\S+", "", str(text or ""))
    clean = clean.replace("**", "").replace("`", "")
    clean = re.sub(r"\s+", " ", clean).strip().strip('"“”')
    clean = re.sub(r"^(?:回复|评论)[：:]\s*", "", clean)
    if not clean or len(clean) > max_chars or len(clean) < 2:
        return ""
    if "\n" in clean or any(marker.lower() in clean.lower() for marker in _HUMAN_REPLY_BANNED):
        return ""
    if clean.endswith(("，", ",", "、", "：", ":", "；", ";", "—", "-", "（", "(", "比如", "例如")):
        return ""
    if any(clean.endswith(ending) for ending in _INCOMPLETE_ENDINGS):
        return ""
    if clean[-1] in "如是是在把和跟与或但而因所让要会能可需应就还也都太更最不没别个这那一":
        return ""
    if clean.count("「") != clean.count("」") or clean.count("“") != clean.count("”"):
        return ""
    return clean


def _short_fallback_reply(context: str, *, allow_empty: bool = False) -> str:
    low = context.lower()
    if any(word in low for word in ("互三", "三连", "新文", "互赞", "回访", "串门", "已关注", "谢谢支持")):
        return _pick_variant(("收到，回访了。", "看了，已经三连。", "好，稍后回访。", "收到，晚点去看看。", "看了，写得挺细。"), context)
    if any(mark in context for mark in ("？", "?", "怎么", "如何", "报错", "失败")):
        return _pick_variant(("这个我回头确认下，晚点回你。", "看着像配置问题，我查一下再回。", "收到，我先看下具体报错。"), context)
    if any(word in context for word in ("谢谢", "感谢", "支持", "赞", "收藏", "写得好", "不错", "有用")):
        return _pick_variant(("谢谢支持。", "谢谢，后面继续写。", "多谢，后面有新的再发。"), context)
    return "" if allow_empty else "收到。"


def _generate_dm_reply(user_id: str, context: str) -> str:
    low = context.lower()
    if any(word in low for word in ("互三", "三连", "新文", "互赞", "回访", "串门", "已关注", "互关")):
        return _short_fallback_reply(context)
    instructions = (
        "回一条私信，只输出一句 12–35 个汉字，像微信里随手聊天：先接对方最新一句，口语，短句。"
        "禁止问候、自我介绍、文章链接、夸一大段、总结、排比、「～」和感叹号连用；"
        "不要写「看到你的留言/刚读了/欢迎回关/互相交流/期待」。对方是广告或要手机号就返回空字符串。"
    )
    payload = {
        "action": "polish",
        "platform": "juejin",
        "instructions": instructions,
        "title": "",
        "summary": "",
        "content_md": context[-900:],
        "tags": [],
    }
    try:
        result = _sync_assist(user_id, payload)
        text = _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=42)
        if text:
            return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("Juejin DM reply generation failed: %s", str(exc)[:120])
    return _short_fallback_reply(context)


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


def _short_article_comment(user_id: str, title: str, excerpt: str = "", *, platform: str = "juejin") -> str:
    instructions = (
        "你刚看完这篇文章，留一条 12–35 个汉字的短评论，只说一个具体点：补一句自己的经验，或提一个具体问题。"
        "像普通读者随手评论，不夸作者，不写「学习了/感谢分享/写得好/干货/收获良多/太扎实」，不总结全文，不带链接，不自我介绍；只输出评论正文。"
    )
    payload = {
        "action": "polish",
        "platform": platform,
        "instructions": instructions,
        "title": title,
        "summary": "",
        "content_md": f"文章标题：{title}\n\n文章节选：\n{excerpt[:1200]}",
        "tags": [],
    }
    try:
        result = _sync_assist(user_id, payload)
        text = _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=42)
        if text:
            return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("Short article comment generation failed: %s", str(exc)[:120])
    low = (title + excerpt).lower()
    if any(word in low for word in ("sqlite", "数据库")):
        return "这个排查顺序挺实用，回头照着复现一下。"
    if any(word in low for word in ("进程", "fork", "pcb", "僵尸", "孤儿")):
        return "fork 两个返回值那段讲明白了，僵尸和孤儿进程也区分得清楚。"
    if any(word in low for word in ("系统调用", "冯诺依曼", "操作系统")):
        return "从冯诺依曼到系统调用这部分串得挺清楚，配图也直观。"
    if any(word in low for word in ("agent", "mcp", "模型")):
        return "这个思路可以，回头拿我的场景试一下。"
    if any(word in low for word in ("arp", "linux", "网络", "mtu")):
        return "ARP 缓存那节补上了，MTU 分片和 1460 的换算讲得也清楚。"
    return "看完了，第二步那个细节挺关键。"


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

        # 3b. Leave one short, specific comment on a recommended article
        try:
            feed_articles = articles if "articles" in locals() and articles else _juejin_feed_articles(3)
            if not feed_articles:
                results["article_comment"] = {"status": "no_articles"}
            else:
                target = feed_articles[0]
                page.goto(target["url"], wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(2200)
                excerpt = ""
                try:
                    art = page.locator("article").first
                    excerpt = " ".join((art.inner_text() if art.count() else page.inner_text("body")).split())[:900]
                except Exception:  # noqa: BLE001
                    excerpt = ""
                comment = _short_article_comment(user_id, target["title"], excerpt, platform="juejin")
                if not comment:
                    results["article_comment"] = {"status": "skipped_no_comment_text", "url": target["url"]}
                elif dry_run:
                    results["article_comment"] = {"status": "would_comment", "url": target["url"], "comment": comment[:60]}
                else:
                    ri = page.locator(".rich-input").first
                    if not ri.count():
                        results["article_comment"] = {"status": "no_comment_box", "url": target["url"]}
                    else:
                        ri.scroll_into_view_if_needed()
                        ri.click(timeout=3000)
                        page.wait_for_timeout(350)
                        page.keyboard.insert_text(comment)
                        page.wait_for_timeout(350)
                        submit_btn = page.locator(".submit-btn").first
                        if not submit_btn.count():
                            results["article_comment"] = {"status": "no_submit_button", "url": target["url"]}
                        else:
                            submit_btn.evaluate("e => e.click()")
                            page.wait_for_timeout(2600)
                            body_after = page.inner_text("body")
                            ok = comment in body_after
                            results["article_comment"] = {
                                "status": "commented" if ok else "clicked_unverified",
                                "url": target["url"],
                                "comment_chars": len(comment),
                                "preview": comment[:60],
                            }
        except Exception as exc:  # noqa: BLE001
            results["article_comment"] = {"status": "error", "error": safe_error(exc)}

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
    """One short human reply to a reader question or blog message."""
    instructions = (
        "回一条读者评论或私信，只输出一句 10–40 个汉字，像随手打字：直接给判断、做法或反问，口语短句。"
        "不问候、不客服腔、不总结、不列点、不带链接、不用「～」；"
        "不要写「感谢分享/学习了/希望对你有帮助/看到你的留言/刚读了」；对方只是夸奖就返回空字符串。"
    )
    payload = {"action": "polish", "platform": "csdn", "instructions": instructions, "content_md": context[-900:], "title": "", "summary": "", "tags": []}
    try:
        result = _sync_assist(user_id, payload)
        return _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=46)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Reply generation failed: %s", str(exc)[:120])
        return ""


def _csdn_dm_reply_text(user_id: str, context: str) -> str:
    """One short human reply to a CSDN private message."""
    low = context.lower()
    if any(word in low for word in ("互三", "三连", "新文", "互赞", "回访", "串门", "已关注", "互关")):
        return _short_fallback_reply(context)
    instructions = (
        "回一条 CSDN 私信，只输出一句 12–35 个汉字，像平时回微信：接对方最新一句，口语，短句。"
        "不要问候、不要自我介绍、不要带链接、不要夸一大段、不要总结、不要用「～」；"
        "不要写「看到你的留言/刚读了/欢迎回关/互相交流/期待/感谢支持」。对方是广告或要手机号就返回空字符串。"
    )
    payload = {
        "action": "polish",
        "platform": "csdn",
        "instructions": instructions,
        "title": "",
        "summary": "",
        "content_md": context[-900:],
        "tags": [],
    }
    try:
        result = _sync_assist(user_id, payload)
        text = _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=42)
        if text:
            return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("CSDN DM reply generation failed: %s", str(exc)[:120])
    return _short_fallback_reply(context)


_CSDN_ARTICLE_URL_RE = re.compile(r"https?://[^\s\"'<>]*csdn\.net/[^\s\"'<>]*?article/details/\d+")


def _extract_csdn_article_links(text: str, *, limit: int = 2) -> list[str]:
    links: list[str] = []
    for raw in _CSDN_ARTICLE_URL_RE.findall(text or ""):
        clean = raw.split("?")[0].split("#")[0].rstrip(".,) ")
        if clean not in links:
            links.append(clean)
        if len(links) >= limit:
            break
    return links


def _triple_csdn_article(user_id: str, page: Any, url: str, *, dry_run: bool = False, comment_text: str | None = None) -> dict[str, Any]:
    """Like + collect + short comment on one CSDN article with readback checks."""
    result: dict[str, Any] = {"url": url}
    if dry_run:
        result["status"] = "would_triple"
        return result
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(3000)
    title_el = page.locator("h1").first
    title = " ".join((title_el.inner_text() if title_el.count() else "").split())[:80]
    result["title"] = title
    def has_captcha() -> bool:
        try:
            return "请完成安全验证" in page.inner_text("body")
        except Exception:  # noqa: BLE001
            return False

    try:
        like = page.locator("#is-like").first
        if like.count():
            before_cls = like.get_attribute("class") or ""
            before_text = " ".join((like.inner_text() or "").split())
            if "is-active" in before_cls:
                result["like"] = "already"
            else:
                like.click(timeout=3000)
                page.wait_for_timeout(1200)
                if has_captcha():
                    result["like"] = "captcha_required"
                    result["status"] = "captcha_required"
                    return result
                after_cls = like.get_attribute("class") or ""
                after_text = " ".join((like.inner_text() or "").split())
                result["like"] = "liked" if ("is-active" in after_cls or after_text != before_text) else "clicked_unverified"
        else:
            result["like"] = "no_button"
    except Exception as exc:  # noqa: BLE001
        result["like"] = f"error:{safe_error(exc)[:80]}"
        if has_captcha():
            result["status"] = "captcha_required"
            return result
    try:
        col = page.locator("#blog_detail_zk_collection").first
        if col.count():
            before_cls = col.get_attribute("class") or ""
            count_el = page.locator("#get-collection").first
            before_count = " ".join((count_el.inner_text() or "").split()) if count_el.count() else ""
            if "un-collection" not in before_cls:
                result["collect"] = "already"
            else:
                col.click(timeout=3000)
                page.wait_for_timeout(1000)
                if has_captcha():
                    result["collect"] = "captcha_required"
                    result["status"] = "captcha_required"
                    return result
                after_cls = col.get_attribute("class") or ""
                after_count = " ".join((count_el.inner_text() or "").split()) if count_el.count() else ""
                result["collect"] = "collected" if (after_cls != before_cls or after_count != before_count) else "clicked_unverified"
    except Exception as exc:  # noqa: BLE001
        result["collect"] = f"error:{safe_error(exc)[:80]}"
    try:
        excerpt = ""
        content_el = page.locator("#content_views").first
        if content_el.count():
            excerpt = " ".join(content_el.inner_text().split())[:500]
        comment = comment_text or _short_article_comment(user_id, title, excerpt, platform="csdn")
        if not comment:
            result["comment"] = {"status": "skipped_no_comment_text"}
        else:
            trigger = page.locator(".tool-item-comment .go-side-comment").first
            box = page.locator("#comment_content").first
            for _ in range(2):
                if box.count() and box.is_visible():
                    break
                if trigger.count():
                    trigger.evaluate("e => e.click()")
                    page.wait_for_timeout(1500)
                box = page.locator("#comment_content").first
            if not box.count() or not box.is_visible():
                result["comment"] = {"status": "no_box", "text": comment}
            else:
                box.click(timeout=3000)
                box.fill(comment)
                page.wait_for_timeout(300)
                submit = page.locator("input.btn-comment-input, input.btn-comment[type=submit]").first
                if not submit.count():
                    result["comment"] = {"status": "no_submit", "text": comment}
                else:
                    submit.evaluate("e => e.click()")
                    page.wait_for_timeout(2400)
                    body = page.inner_text("body")
                    result["comment"] = {
                        "status": "commented" if comment in body else "clicked_unverified",
                        "text": comment,
                    }
    except Exception as exc:  # noqa: BLE001
        result["comment"] = {"status": "error", "error": safe_error(exc)[:100]}
    return result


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
    yesterday = (_now() - timedelta(days=1)).strftime("%m-%d")
    attempts = 0
    for idx in unread_idx[:5]:
        item = items.nth(idx)
        try:
            was_unread = bool(item.locator(".unread-num").count())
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
            if not was_unread and not any(mark in date_line for mark in (today, yesterday, "刚刚", "昨天")):
                continue
            text = info["text"]
            if any(word in text for word in ("购买地址", "加微信", "手机号", "免费领取", "使用手册")):
                continue
            links = _extract_csdn_article_links(text)
            mutual = bool(links) and any(word in text for word in ("互三", "三连", "新文", "回访", "互赞", "已关注", "支持", "赞", "收藏", "评论"))
            if not was_unread and not mutual and not any(mark in text for mark in ("？", "?", "怎么", "如何", "报错", "失败", "谢谢", "感谢")):
                continue
            if dry_run:
                return {"status": "would_reply", "peer": peer, "incoming_chars": len(text), "would_triple": links[:2] if mutual else []}
            tripled: list[dict[str, Any]] = []
            if mutual and _CSDN_TRIPLE_ENABLED:
                chat_url = page.url
                for link in links[:2]:
                    try:
                        tripled.append(_triple_csdn_article(user_id, page, link))
                    except Exception as exc:  # noqa: BLE001
                        tripled.append({"url": link, "status": "error", "error": safe_error(exc)[:100]})
                try:
                    page.goto(chat_url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2600)
                except Exception:  # noqa: BLE001
                    pass
            if tripled:
                like_ok = all(t.get("like") in {"liked", "already"} for t in tripled)
                collect_ok = all(t.get("collect") in {"collected", "already"} for t in tripled)
                comment_ok = all(isinstance(t.get("comment"), dict) and t["comment"].get("status") == "commented" for t in tripled)
                count = len(tripled)
                if like_ok and collect_ok and comment_ok:
                    reply = "看了，赞+藏+评了。" if count == 1 else f"看了，{count}篇都赞+藏+评了。"
                elif like_ok and collect_ok:
                    reply = "看了，赞+藏了。" if count == 1 else f"看了，{count}篇都赞+藏了。"
                else:
                    reply = _pick_variant(("收到，晚点回访。", "好，稍后回访。", "收到，晚点去看看。"), text)
            else:
                reply = _csdn_dm_reply_text(user_id, text)
            if not reply:
                return {"status": "skipped_no_generated_reply", "peer": peer, "tripled": tripled}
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
                "reply_preview": reply[:60],
                "tripled": tripled,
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
        "你刚看完一篇博客园技术文章，留一条 12–35 个汉字的短评论，只说一个具体点：补一句自己的经验，或提一个具体问题。"
        "像随手评论，不夸作者，不写「学习了/感谢分享/写得好/干货/收获良多」，不总结全文，不带链接，不自我介绍；只输出评论正文。"
    )
    payload = {
        "action": "polish",
        "platform": "cnblogs",
        "instructions": instructions,
        "title": title,
        "summary": "",
        "content_md": f"文章标题：{title}\n\n文章节选：\n{body[:1500]}",
        "tags": [],
    }
    try:
        result = _sync_assist(user_id, payload)
        return _sanitize_generated_reply(str(result.get("content_md") or ""), max_chars=42)
    except Exception as exc:  # noqa: BLE001
        logger.warning("CNBlogs comment generation failed: %s", str(exc)[:120])
        return ""


def _cnblogs_comment_seen_path(user_id: str) -> Path:
    path = publishing_user_root(user_id) / "engagement" / "cnblogs_comment_replies.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_json_dict(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, OSError, ValueError):
        return {}


def _save_json_dict(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _cnblogs_reply_recent_comments(user_id: str, page: Any, *, dry_run: bool = False) -> dict[str, Any]:
    """Reply briefly to recent reader comments on our own CNBlogs posts."""
    seen_path = _cnblogs_comment_seen_path(user_id)
    seen = _load_json_dict(seen_path)
    page.goto("https://msg.cnblogs.com/inbox", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(2200)
    rows = page.evaluate(
        """() => Array.from(document.querySelectorAll("tr")).map(tr => {
            const a = tr.querySelector("a");
            return {text: (tr.innerText || "").trim().split(String.fromCharCode(10)).join(" ").replace(/[ \t]+/g, " "), href: a ? a.href : null};
        }).filter(x => x.href && x.href.includes("/item/") && x.text.includes("[博客评论通知]"))"""
    )
    if not rows:
        return {"status": "no_comment_notifications"}
    checked: list[dict[str, Any]] = []
    for row in rows[:5]:
        href = str(row.get("href") or "")
        cid = href.rsplit("/", 1)[-1]
        if cid in seen:
            continue
        page.goto(href, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(1700)
        raw_detail = page.inner_text("body")
        detail = " ".join(raw_detail.split())
        name_match = re.search(r"评论者[：:]\s*([^\s]+)", detail)
        url_match = re.search(r"URL[：:]\s*(https?://www\.cnblogs\.com/badhope/p/\d+[^\s]*)", detail)
        if not name_match or not url_match:
            continue
        name = name_match.group(1)
        url = url_match.group(1)
        anchor = url.split("#", 1)[1] if "#" in url else ""
        detail_pos = raw_detail.find("评论者")
        comment_text = " ".join(raw_detail[: max(0, detail_pos)].split())[-520:]
        if dry_run:
            return {"status": "would_reply", "commenter": name, "url": url, "comment_chars": len(comment_text)}
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2300)
        placeholder = page.locator("#blog-comments-placeholder").first
        page_comments = " ".join((placeholder.inner_text() if placeholder.count() else page.inner_text("body")).split())
        if f"@{name}" in page_comments:
            seen[cid] = {"date": _now().isoformat(), "status": "already_replied", "commenter": name}
            _save_json_dict(seen_path, seen)
            checked.append({"commenter": name, "status": "already_replied"})
            continue
        reply = _csdn_reply_text(user_id, comment_text) or _short_fallback_reply(comment_text)
        if not reply:
            checked.append({"commenter": name, "status": "skipped_no_reply_text"})
            continue
        if anchor:
            body_el = page.locator(f"#comment_body_{anchor}").first
            if body_el.count():
                holder = body_el.locator("xpath=ancestor::*[.//a[contains(normalize-space(.), '回复')]][1]")
                reply_link = holder.locator("a").filter(has_text="回复").first
                if reply_link.count():
                    reply_link.click(timeout=3000)
                    page.wait_for_timeout(700)
        box = page.locator("#tbCommentBody").first
        if not box.count():
            checked.append({"commenter": name, "status": "no_comment_box"})
            continue
        box.fill(reply)
        page.wait_for_timeout(300)
        submit = page.locator("#btn_comment_submit").first
        if not submit.count():
            checked.append({"commenter": name, "status": "no_submit_button"})
            continue
        submit.click(timeout=3000)
        page.wait_for_timeout(2200)
        after = page.inner_text("body")
        ok = reply[:12] in after or "评论发表成功" in after
        seen[cid] = {"date": _now().isoformat(), "status": "replied" if ok else "clicked_unverified", "commenter": name, "reply_chars": len(reply)}
        _save_json_dict(seen_path, seen)
        checked.append({"commenter": name, "status": "replied" if ok else "clicked_unverified", "reply_chars": len(reply)})
        if ok:
            return {"status": "replied", "commenter": name, "reply_chars": len(reply), "checked": checked}
    return {"status": "done" if checked else "nothing_pending", "checked": checked}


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
            results["comment_reply"] = _cnblogs_reply_recent_comments(user_id, page, dry_run=dry_run)
        except Exception as exc:  # noqa: BLE001
            results["comment_reply"] = {"status": "error", "error": safe_error(exc)}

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
