"""CSDN adapter: browser-session account check, editor publish and read-back.

CSDN's write API needs a rotating Alibaba Cloud gateway signature, so publishing
goes through the real Markdown editor UI with the saved browser session. The
flow mirrors the battle-tested legacy adapter: import Markdown, type the title
with real key events, fill every publish-dialog field, leave "backup to GitCode"
off, submit only when critical settings were read back as applied, then open
the public page and verify title/body/state.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from app.publishing.adapters.base import PlatformAdapter, PlatformError
from app.publishing.adapters.browser_support import (
    DEFAULT_USER_AGENT,
    has_repo_image_links,
    http_client,
    load_storage_state,
    open_page,
    safe_error,
    session_configured,
)

_PLATFORM_ID = "csdn"
_API_LIST = "https://blog.csdn.net/community/home-api/v1/get-business-list"
_EDITOR_URL = "https://editor.csdn.net/md/"
_EDITOR_URL_WITH_ID = "https://editor.csdn.net/md/?articleId={post_id}"
_CORE_COLUMNS = [
    "AI Agent 工程化",
    "AI行业观察",
    "科技前沿洞察",
    "牛马程序员小故事",
    "DevOps与工程实践",
    "开源与自动化",
    "Python 与全栈",
    "数据库与存储",
]
_ACCESS_LABELS = {"public": "全部可见", "private": "仅我可见", "login": "粉丝可见"}
_ARTICLE_TYPE_LABELS = {"original": "原创", "repost": "转载", "translated": "翻译"}
_CAPTCHA_HINTS = ("验证码", "滑动验证", "安全验证", "人机验证", "请完成验证")
_FORBIDDEN_REPO_HOSTS = ("raw.githubusercontent.com", "gist.githubusercontent.com")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _cookie_value(cookies: list[dict[str, Any]], name: str) -> str:
    for cookie in cookies:
        if cookie.get("name") == name and cookie.get("value"):
            return str(cookie["value"])
    return ""


def _text_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [item.strip() for item in re.split(r"[,，\n]", value) if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _norm(text: str) -> str:
    return re.sub(r"[\s*_`#>~|\[\]()!\-]+", "", text or "")


def _key_fragments(markdown: str, limit: int = 3) -> list[str]:
    lines: list[tuple[str, int]] = []
    for index, raw in enumerate((markdown or "").splitlines()):
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw)
        line = re.sub(r"(?<!!)\[([^\]]*)\]\([^)]*\)", r"\1", line)
        flat = _norm(line)
        if len(flat) >= 6:
            lines.append((flat, index))
    ordered = sorted(lines, key=lambda item: (-len(item[0]), item[1]))
    out: list[str] = []
    for flat, _ in ordered:
        if flat not in out:
            out.append(flat)
        if len(out) >= limit:
            break
    return out


def _failure(draft: dict[str, Any], message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "status": "failed",
        "post_id": None,
        "post_type": str(draft.get("type") or "article"),
        "url": "",
        "edit_url": "",
        "draft": False,
        "published": False,
        "fields": {},
        "uploaded_images": [],
        "warnings": [],
        "verification": None,
        "error": message or "发布失败",
    }


def _public_host(url: str) -> bool:
    try:
        host = httpx.URL(url).host
        if not host:
            return False
        for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global:
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


def _download_cover(url: str, directory: Path) -> Path | None:
    if not _public_host(url):
        return None
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            with client.stream("GET", url, headers={"User-Agent": DEFAULT_USER_AGENT}) as response:
                if response.status_code != 200:
                    return None
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > 10 * 1024 * 1024:
                        return None
                    chunks.append(chunk)
        suffix = Path(httpx.URL(url).path).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}:
            suffix = ".png"
        path = directory / f"cover{suffix}"
        path.write_bytes(b"".join(chunks))
        return path
    except Exception:  # noqa: BLE001
        return None


class CSDNAdapter(PlatformAdapter):
    id = _PLATFORM_ID
    name = "CSDN"
    description = "通过 CSDN Markdown 编辑器发布文章，支持专栏、6–8 个标签、封面与发布后回读。"
    capabilities = ["publish", "verify", "cover_upload", "columns"]
    default_post_type = "article"
    account_mode = "browser_session"
    supports_credentials = False

    # ---------------- account & options ----------------

    def _api_account(self) -> dict[str, Any]:
        state = load_storage_state(self.id) or {}
        cookies = state.get("cookies") or []
        username = _cookie_value(cookies, "UserName")
        nickname = _cookie_value(cookies, "UserNick") or username
        if not username:
            return {"authenticated": False, "error": "CSDN 登录会话缺少用户名", "username": "", "nickname": ""}
        try:
            with http_client(self.id, referer=f"https://blog.csdn.net/{username}") as client:
                response = client.get(
                    _API_LIST,
                    params={
                        "page": 1,
                        "size": 1,
                        "businessType": "blog",
                        "username": username,
                        "noMore": "false",
                    },
                )
            data = response.json() if response.status_code == 200 else {}
            if response.status_code == 200 and data.get("code") == 200:
                return {"authenticated": True, "error": None, "username": username, "nickname": nickname}
            return {
                "authenticated": False,
                "error": f"CSDN 账号校验失败（HTTP {response.status_code}）",
                "username": username,
                "nickname": nickname,
            }
        except Exception as exc:  # noqa: BLE001
            return {"authenticated": False, "error": safe_error(exc, "CSDN 账号校验失败"), "username": username, "nickname": nickname}

    def check_account(self, user_id: str) -> dict[str, Any]:
        base = {
            "platform": self.id,
            "name": self.name,
            "authenticated": False,
            "configured": session_configured(self.id),
            "display_name": "",
            "alias": "",
            "blog_title": "CSDN 博客",
            "blog_url": "",
            "checked_at": _now(),
            "error": None,
        }
        if not base["configured"]:
            base["error"] = "尚未保存 CSDN 登录会话"
            return base
        result = self._api_account()
        username = result.get("username") or ""
        base.update(
            {
                "authenticated": bool(result.get("authenticated")),
                "display_name": str(result.get("nickname") or username),
                "alias": username,
                "username": username,
                "blog_url": f"https://blog.csdn.net/{username}" if username else "",
                "error": result.get("error"),
            }
        )
        return base

    def get_options(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        if not session_configured(self.id):
            raise PlatformError("尚未保存 CSDN 登录会话")
        columns: list[str] = []
        try:
            with open_page(self.id) as page:
                page.goto(_EDITOR_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_selector('pre.editor__inner[contenteditable="true"]', timeout=30000)
                page.wait_for_timeout(2500)
                # A non-empty title lets the editor open the publish dialog where
                # the account's real column checkboxes live. Nothing is submitted.
                self._set_title(page, "Harbor 读取专栏列表")
                page.wait_for_timeout(600)
                page.evaluate(
                    """() => { const b = document.querySelector('button.btn-publish');
                        if (b) { b.scrollIntoView({block:'center'}); b.click(); } }"""
                )
                page.wait_for_timeout(5000)
                columns = page.evaluate(
                    """() => [...document.querySelectorAll('input.tag__option-chk')]
                        .map(i => (i.value || '').trim()).filter(Boolean)"""
                )
        except Exception:  # noqa: BLE001
            columns = []
        if not columns:
            columns = list(_CORE_COLUMNS)
        items = [{"id": name, "title": name, "path": "", "parent_id": None, "is_leaf": True} for name in dict.fromkeys(str(item) for item in columns) if name]
        return {"collections": [], "article_categories": items, "post_categories": [], "site_categories": []}

    # ---------------- validation ----------------

    def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        title = str(draft.get("title") or "").strip()
        content = str(draft.get("content_md") or "").strip()
        summary = str(draft.get("summary") or "").strip()
        tags = _text_list(draft.get("tags"))
        columns = _text_list(draft.get("categories"))
        cover = str(draft.get("featured_image") or "").strip()
        article_type = str(draft.get("article_type") or "original").strip().lower()
        source_url = str(draft.get("source_url") or "").strip()
        if not session_configured(self.id):
            errors.append("尚未保存 CSDN 登录会话")
        if not title or title == "未命名稿件":
            errors.append("标题 title")
        elif len(title) > 100:
            errors.append("标题不能超过 100 字")
        if not content:
            errors.append("正文 content_md")
        elif len(content) < 800:
            warnings.append("正文少于 800 字，CSDN 长文建议 2000–4000 字")
        if not summary:
            errors.append("摘要 summary")
        elif len(summary) > 256:
            errors.append("摘要不能超过 256 字")
        elif len(summary) < 10:
            errors.append("摘要至少需要 10 字")
        if not tags:
            errors.append("标签 tags（至少 1 个）")
        elif len(tags) > 8:
            errors.append("标签最多 8 个")
        elif strict and len(tags) < 6:
            errors.append("标签数量：严格模式要求 6–8 个")
        if not columns:
            errors.append("分类专栏 categories（填写一个 CSDN 专栏名）")
        if not cover:
            errors.append("封面 featured_image")
        elif not cover.startswith(("http://", "https://")) and not Path(cover).is_file():
            errors.append("封面图片文件不存在")
        if cover.startswith(("http://", "https://")) and not _public_host(cover):
            errors.append("封面地址不可访问或指向内网")
        if article_type not in _ARTICLE_TYPE_LABELS:
            errors.append("文章类型 article_type 只能是原创、转载或翻译")
        if article_type == "repost" and not source_url:
            errors.append("原文链接 source_url（转载文章必填）")
        if article_type == "translated" and not source_url:
            warnings.append("翻译文章建议填写原文链接 source_url")
        if source_url and not source_url.startswith(("http://", "https://")):
            errors.append("原文链接 source_url 需以 http:// 或 https:// 开头")
        blocked = has_repo_image_links(content)
        if blocked:
            errors.append("正文含代码仓库图床链接：" + "、".join(sorted(set(blocked))))
        if len(content) >= 800 and "```" not in content and "`" not in content:
            warnings.append("正文没有可复制代码块，CSDN 教程建议至少 1 段代码")
        message = "；".join(errors) if errors else None
        return {"ok": not errors, "errors": errors, "warnings": warnings, "error": message}

    # ---------------- editor helpers ----------------

    def _import_markdown(self, page: Any, content: str) -> bool:
        with tempfile.TemporaryDirectory(prefix="harbor-csdn-") as temp_dir:
            md_path = Path(temp_dir) / "article.md"
            md_path.write_text(content, encoding="utf-8")
            try:
                file_input = page.locator('input[type="file"][accept*=".md"]').first
                if file_input.count() == 0:
                    return False
                file_input.set_input_files(str(md_path))
                page.wait_for_timeout(3500)
                return True
            except Exception:  # noqa: BLE001
                return False

    def _set_editor_keyboard(self, page: Any, content: str) -> str:
        editor = page.locator('pre.editor__inner[contenteditable="true"]').first
        if editor.count() == 0:
            return "no_editor"
        try:
            editor.click()
            page.wait_for_timeout(400)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.wait_for_timeout(700)
            page.keyboard.insert_text(content)
            page.wait_for_timeout(1200)
            return "keyboard"
        except Exception:  # noqa: BLE001
            return "failed"

    def _editor_text(self, page: Any) -> str:
        try:
            return str(
                page.evaluate(
                    """() => { const el = document.querySelector('pre.editor__inner[contenteditable="true"]');
                        return el ? (el.innerText || el.textContent || '') : ''; }"""
                )
                or ""
            )
        except Exception:  # noqa: BLE001
            return ""

    def _set_title(self, page: Any, title: str) -> bool:
        original = page.evaluate(
            """() => { const input = document.querySelector('.article-bar__title--input');
                if (!input) return '';
                const o = input.getAttribute('style') || '';
                input.style.cssText += '; display:block !important; position:fixed; top:8px; left:8px;'
                    + ' z-index:99999; width:420px; height:32px; opacity:1; background:#fff; color:#000;';
                return o; }"""
        )
        if page.locator(".article-bar__title--input").count() == 0:
            return False
        page.wait_for_timeout(250)
        try:
            title_input = page.locator(".article-bar__title--input").first
            title_input.click(timeout=5000)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.keyboard.type(title, delay=22)
            page.wait_for_timeout(500)
        except Exception:  # noqa: BLE001
            pass
        page.evaluate(
            """(o) => { const input = document.querySelector('.article-bar__title--input');
                if (input) input.setAttribute('style', o); }""",
            original or "",
        )
        try:
            shown = str(page.evaluate("() => (document.querySelector('.article-bar__title-display') || {}).innerText || ''") or "")
        except Exception:  # noqa: BLE001
            shown = ""
        return _norm(shown) == _norm(title)

    def _select_tags(self, page: Any, wanted: list[str]) -> list[str]:
        try:
            buttons = page.locator(".modal__inner-2 button.tag__btn-tag")
            opened = False
            for index in range(buttons.count()):
                if "添加文章标签" in buttons.nth(index).inner_text():
                    buttons.nth(index).click(timeout=5000)
                    opened = True
                    break
            if not opened:
                return []
            page.wait_for_timeout(2500)
        except Exception:  # noqa: BLE001
            return []

        # Remove any preselected tags (CSDN restores an autosaved draft state).
        for _ in range(12):
            try:
                remaining = page.locator(".mark_selection_title_el_tag .el-tag .el-tag__close")
                if remaining.count() == 0:
                    break
                remaining.first.click(timeout=2500)
                page.wait_for_timeout(350)
            except Exception:  # noqa: BLE001
                break
        page.wait_for_timeout(700)

        for name in wanted[:8]:
            try:
                selected = {
                    str(item).strip()
                    for item in page.evaluate(
                        """() => [...document.querySelectorAll('.mark_selection_title_el_tag .el-tag')]
                            .map(e => (e.innerText || '').trim()).filter(Boolean)"""
                    )
                }
                if name in selected:
                    continue
                search = page.locator(".mark_selection_box input").first
                if search.count() == 0:
                    break
                search.click()
                page.wait_for_timeout(450)
                page.keyboard.type(name, delay=60)
                page.wait_for_timeout(1500)
                page.keyboard.press("Enter")
                page.wait_for_timeout(1000)
            except Exception:  # noqa: BLE001
                continue
        try:
            close_button = page.locator(".mark_selection_box .modal__close-button").first
            if close_button.count() and close_button.is_visible():
                close_button.click(timeout=3000)
                page.wait_for_timeout(900)
        except Exception:  # noqa: BLE001
            pass
        got = page.evaluate(
            """() => [...document.querySelectorAll('.mark_selection_title_el_tag .el-tag')]
                .map(e => (e.innerText || '').trim()).filter(Boolean)"""
        )
        return [str(item).strip() for item in (got or [])]

    def _upload_cover(self, page: Any, cover_path: Path | None) -> tuple[bool, str]:
        if cover_path is None:
            return False, "没有可用封面文件"
        try:
            upload = page.locator(".el-upload__input").first
            if upload.count() == 0:
                return False, "找不到封面上传控件"
            upload.set_input_files(str(cover_path))
            page.wait_for_timeout(2800)
            confirmed = page.evaluate(
                """() => { const el = document.querySelector('.vicp-operate-btn');
                    if (el && (el.innerText || '').includes('确认上传')) { el.click(); return true; }
                    for (const d of document.querySelectorAll('div,span')) {
                        if ((d.innerText || '').trim() === '确认上传') { d.click(); return true; }
                    }
                    return false; }"""
            )
            if confirmed:
                page.wait_for_timeout(3500)
            for _ in range(10):
                if not page.evaluate("() => !!document.querySelector('.vicp-operate-btn')"):
                    break
                page.wait_for_timeout(1000)
            return True, ""
        except Exception as exc:  # noqa: BLE001
            return False, safe_error(exc, "封面上传失败")

    def _fill_form(self, page: Any, draft: dict[str, Any], cover_path: Path | None) -> dict[str, list[str]]:
        filled: list[str] = []
        skipped: list[str] = []
        failed: list[str] = []
        tags = _text_list(draft.get("tags"))
        columns = _text_list(draft.get("categories"))
        summary = str(draft.get("summary") or "").strip()

        got_tags = self._select_tags(page, tags)
        got_set = {item.strip().lower() for item in got_tags}
        missing_tags = [item for item in tags[:8] if item.strip().lower() not in got_set]
        if got_tags and not missing_tags:
            filled.append("文章标签=" + ",".join(got_tags))
        else:
            failed.append("文章标签（实得：" + (",".join(got_tags) or "无") + "）")

        if cover_path is not None:
            cover_ok, cover_err = self._upload_cover(page, cover_path)
            (filled.append("添加封面") if cover_ok else failed.append("添加封面（" + cover_err + "）"))
        else:
            skipped.append("添加封面")

        try:
            set_summary = page.evaluate(
                """(text) => {
                    const scope = document.querySelector('.modal__inner-2')
                        || document.querySelector('.modal__publish-article') || document;
                    const ta = scope.querySelector('textarea.el-textarea__inner');
                    if (!ta) return false;
                    const setter = Object.getOwnPropertyDescriptor(
                        window.HTMLTextAreaElement.prototype, 'value').set;
                    setter.call(ta, text);
                    ta.dispatchEvent(new Event('input', {bubbles: true}));
                    ta.dispatchEvent(new Event('change', {bubbles: true}));
                    return true;
                }""",
                summary,
            )
            page.wait_for_timeout(900)
            read_summary = str(
                page.evaluate(
                    """() => { const scope = document.querySelector('.modal__inner-2')
                        || document.querySelector('.modal__publish-article') || document;
                        const ta = scope.querySelector('textarea.el-textarea__inner');
                        return ta ? (ta.value || '') : ''; }"""
                )
                or ""
            )
            if set_summary and read_summary.strip() == summary.strip():
                filled.append("文章摘要")
            else:
                failed.append("文章摘要（回读不一致）")
        except Exception as exc:  # noqa: BLE001
            failed.append("文章摘要（" + safe_error(exc) + "）")

        column = columns[0] if columns else ""
        if column:
            try:
                hit = page.evaluate(
                    """(val) => {
                        const checks = document.querySelectorAll('input.tag__option-chk');
                        for (const c of checks) {
                            if ((c.value || '') === val) {
                                const label = c.closest('label') || c.parentElement;
                                if (label) label.click(); else c.click();
                                return true;
                            }
                        }
                        return false;
                    }""",
                    column,
                )
                page.wait_for_timeout(700)
                picked = page.evaluate(
                    """(val) => {
                        const checks = [...document.querySelectorAll('input.tag__option-chk')];
                        const hit = checks.find(c => (c.value || '') === val);
                        return !!(hit && hit.checked);
                    }""",
                    column,
                )
                (filled.append("分类专栏=" + column) if (hit and picked) else failed.append("分类专栏（未选中 " + column + "）"))
            except Exception as exc:  # noqa: BLE001
                failed.append("分类专栏（" + safe_error(exc) + "）")
        else:
            failed.append("分类专栏（未填写）")

        article_type = str(draft.get("article_type") or "original").strip().lower()
        if article_type not in _ARTICLE_TYPE_LABELS:
            article_type = "original"
        type_label = _ARTICLE_TYPE_LABELS[article_type]
        source_url = str(draft.get("source_url") or "").strip()
        try:
            picked_type = page.evaluate(
                """([radioId, labelText]) => {
                    let input = document.getElementById(radioId);
                    let label = document.querySelector(`label[for="${radioId}"]`);
                    if (!input) {
                        for (const l of document.querySelectorAll('label[for]')) {
                            if ((l.innerText || '').trim().startsWith(labelText)) {
                                label = l;
                                input = document.getElementById(l.getAttribute('for'));
                                break;
                            }
                        }
                    }
                    if (!input) return {ok: false, id: ''};
                    if (label) label.click(); else input.click();
                    if (!input.checked) input.click();
                    return {ok: !!input.checked, id: input.id || ''};
                }""",
                [article_type, type_label],
            )
            type_ok = bool(picked_type and picked_type.get("ok"))
            if not type_ok:
                failed.append(f"文章类型（未选中{type_label}）")
            elif article_type == "original":
                filled.append("文章类型=原创")
            else:
                try:
                    page.wait_for_selector(".text-originallink", state="visible", timeout=6000)
                    if source_url:
                        origin_input = page.locator(".text-originallink").first
                        origin_input.fill(source_url)
                        page.wait_for_timeout(500)
                        read_origin = str(origin_input.input_value() or "").strip()
                        if read_origin == source_url:
                            filled.append(f"文章类型={type_label}")
                            filled.append("原文链接=" + source_url)
                        else:
                            failed.append("原文链接（回读不一致）")
                    elif article_type == "repost":
                        failed.append("原文链接（转载文章未填写）")
                    else:
                        filled.append("文章类型=翻译")
                        skipped.append("原文链接（翻译文章未填写）")
                except Exception as exc:  # noqa: BLE001
                    failed.append("原文链接（" + safe_error(exc) + "）")
        except Exception as exc:  # noqa: BLE001
            failed.append("文章类型（" + safe_error(exc) + "）")

        try:
            backup_state = page.evaluate(
                """() => {
                    for (const l of document.querySelectorAll('label, span')) {
                        if (!(l.innerText || '').includes('同时备份到GitCode')) continue;
                        const cb = l.querySelector('input[type=checkbox]')
                            || (l.previousElementSibling
                                && l.previousElementSibling.querySelector
                                && l.previousElementSibling.querySelector('input[type=checkbox]'));
                        if (!cb) continue;
                        if (cb.checked) l.click();
                        return cb.checked;
                    }
                    return null;
                }"""
            )
            if backup_state is None:
                skipped.append("文章备份（账号未开通 GitCode 备份）")
            elif backup_state is False:
                filled.append("文章备份=关闭")
            else:
                failed.append("文章备份（GitCode 备份未关闭）")
        except Exception as exc:  # noqa: BLE001
            failed.append("文章备份（" + safe_error(exc) + "）")

        access = str(draft.get("access") or "public")
        label = _ACCESS_LABELS.get(access, "全部可见")
        try:
            visibility_ok = page.evaluate(
                """(text) => {
                    for (const l of document.querySelectorAll('label[for]')) {
                        if ((l.innerText || '').trim().startsWith(text)) {
                            l.click();
                            const input = document.getElementById(l.getAttribute('for'));
                            return !!(input && input.checked);
                        }
                    }
                    return false;
                }""",
                label,
            )
            (filled.append("可见范围=" + label) if visibility_ok else failed.append("可见范围（未选中 " + label + "）"))
        except Exception as exc:  # noqa: BLE001
            failed.append("可见范围（" + safe_error(exc) + "）")

        try:
            multi_ok = page.evaluate(
                """() => {
                    const inp = document.getElementById('multiPlatformPublishNo');
                    if (!inp) return false;
                    const label = document.querySelector('label[for="multiPlatformPublishNo"]');
                    if (label) label.click(); else inp.click();
                    return inp.checked;
                }"""
            )
            if multi_ok:
                filled.append("多平台发布=否")
        except Exception:  # noqa: BLE001
            pass
        return {"filled": filled, "skipped": skipped, "failed": failed}

    # ---------------- publish ----------------

    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        preflight = self.preflight(draft, user_id, strict=strict)
        if not preflight["ok"]:
            return _failure(draft, preflight["error"] or "发布前检查未通过")
        title = str(draft.get("title") or "").strip()
        content = str(draft.get("content_md") or "")
        cover = str(draft.get("featured_image") or "").strip()
        warnings: list[str] = []
        try:
            with tempfile.TemporaryDirectory(prefix="harbor-csdn-cover-") as cover_dir:
                cover_path: Path | None = None
                if cover.startswith(("http://", "https://")):
                    cover_path = _download_cover(cover, Path(cover_dir))
                    if cover_path is None:
                        return _failure(draft, "封面远程地址下载失败，请改用本地图片")
                else:
                    cover_path = Path(cover)
                with open_page(self.id) as page:
                    page.goto(_EDITOR_URL, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_selector('pre.editor__inner[contenteditable="true"]', timeout=30000)
                    page.wait_for_timeout(2500)

                    imported = self._import_markdown(page, content)
                    if not imported or not _key_fragments(content):
                        self._set_editor_keyboard(page, content)
                    page.wait_for_timeout(800)
                    editor_text = _norm(self._editor_text(page))
                    fragments = _key_fragments(content)
                    if fragments and not any(fragment in editor_text for fragment in fragments):
                        self._set_editor_keyboard(page, content)
                        page.wait_for_timeout(1000)
                        editor_text = _norm(self._editor_text(page))
                    if fragments and not any(fragment in editor_text for fragment in fragments):
                        return _failure(draft, "正文导入未生效，已中止发布以避免发出空文或旧稿")

                    if not self._set_title(page, title):
                        return _failure(draft, "标题未同步到编辑器，已中止发布以避免标题为空或错乱")

                    page.evaluate(
                        """() => { const b = document.querySelector('button.btn-publish');
                            if (b) { b.scrollIntoView({block:'center'}); b.click(); } }"""
                    )
                    try:
                        page.wait_for_selector(".modal__inner-2, .modal__publish-article", timeout=20000)
                    except Exception:  # noqa: BLE001
                        page.evaluate("() => document.querySelector('button.btn-publish')?.click()")
                        page.wait_for_selector(".modal__inner-2, .modal__publish-article", timeout=15000)
                    page.wait_for_timeout(3500)

                    quota = str(page.evaluate("() => (document.querySelector('.publish-quota-tip__count') || {}).innerText || ''") or "").strip()
                    if quota == "0":
                        return _failure(draft, "CSDN 今日发文额度已用完（0 篇），请明天再发")

                    form = self._fill_form(page, draft, cover_path)
                    if form["failed"]:
                        return _failure(draft, "发布设置未填好，已中止：" + "；".join(form["failed"]))
                    warnings.extend("跳过设置：" + item for item in form["skipped"])

                    clicked = page.evaluate("() => { const b = document.querySelector('button.btn-b-red.ml16'); if (b) { b.click(); return true; } return false; }")
                    if not clicked:
                        return _failure(draft, "找不到发布弹窗的确认发布按钮")

                    article_id = ""
                    captcha = False
                    deadline = time.time() + 45
                    while time.time() < deadline:
                        page.wait_for_timeout(1200)
                        url = page.url
                        if "creation/success/" in url:
                            article_id = url.rstrip("/").split("/")[-1].split("?")[0]
                            break
                        body_text = ""
                        try:
                            body_text = page.locator("body").inner_text(timeout=1500)
                        except Exception:  # noqa: BLE001
                            pass
                        if any(hint in body_text for hint in _CAPTCHA_HINTS):
                            captcha = True
                            break
                    if not article_id:
                        if captcha:
                            return _failure(draft, "发布被 CSDN 验证码拦截，请人工完成验证后重试")
                        return _failure(draft, "发布未完成：未跳转到成功页，请到 CSDN 创作中心核对是否生成草稿")

                    cookies = page.context.cookies()
                    username = next((c.get("value") for c in cookies if c.get("name") == "UserName" and c.get("value")), "")
                    url = f"https://blog.csdn.net/{username}/article/details/{article_id}" if username else f"https://blog.csdn.net/article/details/{article_id}"
                    edit_url = _EDITOR_URL_WITH_ID.format(post_id=article_id)
                    verification = self._verify_in_page(page, article_id, url, draft, tags_expected=True)
                    status = "verified" if verification.get("ok") else "verification_failed"
                    if not verification.get("ok"):
                        warnings.append("发布已提交但回读未通过：" + str(verification.get("detail") or ""))
                    if verification.get("extra_tags"):
                        warnings.append("CSDN 自动追加了标签：" + "、".join(verification["extra_tags"]))
                    return {
                        "ok": status in {"verified", "published"},
                        "status": status,
                        "post_id": article_id,
                        "post_type": "article",
                        "url": url,
                        "edit_url": edit_url,
                        "draft": False,
                        "published": True,
                        "fields": {
                            "title": title,
                            "tags": _text_list(draft.get("tags")),
                            "categories": _text_list(draft.get("categories")),
                            "summary": str(draft.get("summary") or ""),
                            "featured_image": cover,
                            "article_type": str(draft.get("article_type") or "original").strip().lower(),
                            "source_url": str(draft.get("source_url") or "").strip(),
                            "settings_filled": form["filled"],
                        },
                        "uploaded_images": [],
                        "warnings": warnings,
                        "verification": verification,
                        "error": None if verification.get("ok") else "发布成功但回读校验未通过",
                    }
        except PlatformError as exc:
            return _failure(draft, str(exc))
        except Exception as exc:  # noqa: BLE001
            return _failure(draft, safe_error(exc, "CSDN 发布失败"))

    # ---------------- verify ----------------

    def _verify_in_page(
        self,
        page: Any,
        post_id: str,
        url: str,
        draft: dict[str, Any],
        *,
        tags_expected: bool = False,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {
            "ok": False,
            "url": url,
            "post_id": post_id,
            "title": "",
            "state": "",
            "tags": [],
            "failures": [],
            "detail": "",
        }
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2500)
            current = page.url or url
            result["url"] = current
            if any(marker in current.lower() for marker in ("passport.csdn.net", "/login", "404")):
                result["detail"] = "回读被重定向到登录页或 404"
                result["failures"].append(result["detail"])
                return result
            body = str(page.locator("body").inner_text(timeout=10000) or "")
            if len(body.strip()) < 30:
                result["detail"] = "文章页正文为空或尚未渲染"
                result["failures"].append(result["detail"])
                return result
            title = str(page.locator("h1").first.inner_text(timeout=5000) or "").strip() if page.locator("h1").count() else ""
            if not title:
                title = page.title()
            result["title"] = title
            expected_title = str(draft.get("title") or "").strip()
            if expected_title and _norm(expected_title) not in _norm(title) and _norm(title) not in _norm(expected_title):
                result["failures"].append(f"标题不符：期望 {expected_title!r}，实际 {title!r}")

            actual = _norm(body)
            fragments = _key_fragments(str(draft.get("content_md") or ""))
            missing = [fragment for fragment in fragments if fragment not in actual]
            if missing:
                result["failures"].append("正文关键片段缺失")

            state = page.evaluate(
                """() => {
                    const words = ['公开', '私密', '草稿', '审核中', '仅我可见', '粉丝可见', 'VIP可见', '待审核'];
                    for (const el of document.querySelectorAll('span,em,div,a')) {
                        const t = (el.innerText || '').trim();
                        if (words.includes(t) && el.getBoundingClientRect().width > 0) return t;
                    }
                    return '';
                }"""
            )
            result["state"] = str(state or "")
            if result["state"] in {"草稿", "审核中", "待审核"}:
                result["failures"].append(f"文章状态是「{result['state']}」，尚未公开")

            if tags_expected:
                got_tags = page.evaluate(
                    """() => {
                        const seg = document.querySelector('.article-footer-category-segment');
                        if (!seg) return [];
                        for (const group of seg.querySelectorAll('.article-footer-category-group')) {
                            const label = (group.querySelector('.article-footer-label') || {}).innerText || '';
                            if (!label.trim().startsWith('标签')) continue;
                            return [...group.querySelectorAll('.article-footer-pill-list a, .article-footer-pill-list span')]
                                .map(e => (e.innerText || '').trim().replace(/^#/, '')).filter(Boolean);
                        }
                        return [];
                    }"""
                )
                result["tags"] = [str(item) for item in (got_tags or [])]
                wanted = _text_list(draft.get("tags"))
                if result["tags"] and wanted:
                    got_low = {item.strip().lower() for item in result["tags"]}
                    wanted_low = {item.strip().lower() for item in wanted}
                    missing_tags = [item for item in wanted if item.strip().lower() not in got_low]
                    extra_tags = [item for item in result["tags"] if item.strip().lower() not in wanted_low]
                    if missing_tags:
                        result["failures"].append("标签缺失：" + ",".join(missing_tags))
                    if extra_tags:
                        result["extra_tags"] = extra_tags

            result["ok"] = not result["failures"]
            if result["ok"]:
                extra = []
                if result["state"]:
                    extra.append("状态=" + result["state"])
                if result["tags"]:
                    extra.append("标签=" + ",".join(result["tags"]))
                result["detail"] = "回读通过：标题、正文" + ("、" + "、".join(extra) if extra else "") + "都对得上"
            else:
                result["detail"] = "；".join(result["failures"])
        except Exception as exc:  # noqa: BLE001
            result["detail"] = safe_error(exc, "CSDN 回读失败")
            result["failures"].append(result["detail"])
        return result

    def verify(self, publication: dict[str, Any], user_id: str) -> dict[str, Any]:
        post_id = str(publication.get("post_id") or "").strip()
        if not post_id:
            raise ValueError("这条发布记录没有 CSDN 文章 ID，无法复检")
        url = str(publication.get("url") or "").strip()
        if not url:
            account = self._api_account()
            username = account.get("username") or ""
            url = f"https://blog.csdn.net/{username}/article/details/{post_id}"
        draft = {
            "title": publication.get("title") or publication.get("draft_title") or "",
            "content_md": str((publication.get("fields") or {}).get("content_md") or ""),
            "tags": list((publication.get("fields") or {}).get("tags") or []),
        }
        # Stored publication records keep settings, not the full body. Reload the
        # draft when available so verification can check body fragments.
        if not draft["content_md"]:
            try:
                from app.publishing.store import get_draft

                stored = get_draft(user_id, str(publication.get("draft_id") or ""))
                if stored:
                    draft = {
                        "title": stored.get("title") or draft["title"],
                        "content_md": stored.get("content_md") or "",
                        "tags": stored.get("tags") or draft["tags"],
                    }
            except Exception:  # noqa: BLE001
                pass
        tags_expected = bool(draft.get("tags"))
        with open_page(self.id) as page:
            verification = self._verify_in_page(page, post_id, url, draft, tags_expected=tags_expected)
        return {
            "ok": bool(verification.get("ok")),
            "status": "verified" if verification.get("ok") else "verification_failed",
            "verification": verification,
            "error": None if verification.get("ok") else str(verification.get("detail") or "回读校验未通过"),
            "verified_at": _now(),
        }
