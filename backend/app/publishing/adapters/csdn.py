"""CSDN adapter: browser-session account check, editor publish and read-back.

CSDN's write API needs a rotating Alibaba Cloud gateway signature, so publishing
goes through the real Markdown editor UI with the saved browser session: import
Markdown, type the title with real key events, fill every publish-dialog field,
leave "backup to GitCode" off, submit only when critical settings were read back
as applied, then open the public page and verify title/body/state.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import tempfile
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx
from markdown_it import MarkdownIt

from app.publishing.adapters.base import PlatformAdapter, PlatformError
from app.publishing.adapters.browser_support import (
    DEFAULT_USER_AGENT,
    bind_session_identity,
    has_repo_image_links,
    http_client,
    load_storage_state,
    open_page,
    safe_error,
    session_configured,
)
from app.publishing.adapters.utils import (
    CAPTCHA_HINTS as _CAPTCHA_HINTS,
)
from app.publishing.adapters.utils import (
    cookie_value as _cookie_value,
)
from app.publishing.adapters.utils import (
    failure_result as _failure,
)
from app.publishing.adapters.utils import (
    key_fragments as _key_fragments,
)
from app.publishing.adapters.utils import (
    norm as _norm,
)
from app.publishing.adapters.utils import (
    now_utc as _now,
)
from app.publishing.adapters.utils import (
    public_host as _public_host,
)
from app.publishing.adapters.utils import (
    text_list as _text_list,
)
from app.publishing.content_images import process_content_images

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
_ACCESS_LABELS = {
    "public": "全部可见",
    "private": "仅我可见",
    "login": "粉丝可见",
    "vip": "VIP可见",
}
_ARTICLE_TYPE_LABELS = {"original": "原创", "repost": "转载", "translated": "翻译"}
_DECLARATION_LABELS = {
    "none": "无声明",
    "ai_assisted": "部分内容由AI辅助生成",
    "network_curated": "内容来源网络，进行整合/再创作",
    "personal_opinion": "个人观点，仅供参考",
}
_TEMPLATE_LABELS = {
    "default": "默认模板",
    "simple": "简洁模板",
    "mogrow": "墨衍模板",
}
_PUBLISH_MODES = {"publish": "立即发布", "draft": "保存为草稿", "scheduled": "定时发布"}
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


def _parse_publish_at(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


_CSDN_API_KEY = "203803574"
_CSDN_API_SECRET = "9znpamsyl2c7cdrr9sas0le9vbc3r6ba"
_CSDN_BIZAPI = "https://bizapi.csdn.net"
_CSDN_IMAGE_SUFFIXES = {"jpg", "jpeg", "png", "gif", "webp"}


def _csdn_signed_headers(api_path: str, method: str = "POST") -> dict[str, str]:
    nonce = str(uuid.uuid4())
    if method == "GET":
        sign_str = f"GET\n*/*\n\n\n\nx-ca-key:{_CSDN_API_KEY}\nx-ca-nonce:{nonce}\n{api_path}"
    else:
        sign_str = (
            f"POST\n*/*\n\napplication/json\n\n"
            f"x-ca-key:{_CSDN_API_KEY}\nx-ca-nonce:{nonce}\n{api_path}"
        )
    signature = base64.b64encode(
        hmac.new(_CSDN_API_SECRET.encode("utf-8"), sign_str.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii")
    headers = {
        "Accept": "*/*",
        "x-ca-key": _CSDN_API_KEY,
        "x-ca-nonce": nonce,
        "x-ca-signature": signature,
        "x-ca-signature-headers": "x-ca-key,x-ca-nonce",
        "Origin": "https://editor.csdn.net",
        "Referer": "https://editor.csdn.net/",
    }
    if method == "POST":
        headers["Content-Type"] = "application/json"
    return headers


def _csdn_upload_image_bytes(client: httpx.Client, data: bytes, suffix: str = "png") -> str:
    ext = suffix.lower().lstrip(".")
    if ext not in _CSDN_IMAGE_SUFFIXES:
        ext = "png"
    api_path = "/resource-api/v1/image/direct/upload/signature"
    try:
        signature_res = client.post(
            f"{_CSDN_BIZAPI}{api_path}",
            headers=_csdn_signed_headers(api_path, "POST"),
            json={"imageTemplate": "", "appName": "direct_blog_markdown", "imageSuffix": ext},
        )
        signature_res.raise_for_status()
        signature_json = signature_res.json()
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"CSDN 图片上传签名获取失败：{safe_error(exc)}") from None
    if signature_json.get("code") != 200 or not isinstance(signature_json.get("data"), dict):
        raise PlatformError(f"CSDN 图片上传签名失败：{str(signature_json.get('msg') or signature_json.get('message') or '未知错误')[:160]}")
    upload_data = signature_json["data"]
    custom_param = upload_data.get("customParam") if isinstance(upload_data.get("customParam"), dict) else {}
    form = {
        "key": str(upload_data.get("filePath") or ""),
        "policy": str(upload_data.get("policy") or ""),
        "signature": str(upload_data.get("signature") or ""),
        "callbackBody": str(upload_data.get("callbackBody") or ""),
        "callbackBodyType": str(upload_data.get("callbackBodyType") or ""),
        "callbackUrl": str(upload_data.get("callbackUrl") or ""),
        "AccessKeyId": str(upload_data.get("accessId") or ""),
        "x:rtype": str(custom_param.get("rtype") or ""),
        "x:filePath": str(custom_param.get("filePath") or ""),
        "x:isAudit": str(custom_param.get("isAudit", 0)),
        "x:x-image-app": str(custom_param.get("x-image-app") or ""),
        "x:type": str(custom_param.get("type") or ""),
        "x:x-image-suffix": str(custom_param.get("x-image-suffix") or ext),
        "x:username": str(custom_param.get("username") or ""),
    }
    host = str(upload_data.get("host") or "").strip()
    if not host:
        raise PlatformError("CSDN 图片上传签名缺少上传地址")
    try:
        obs_res = client.post(
            host,
            data=form,
            files={"file": (f"image.{ext}", data, "application/octet-stream")},
            headers={"Origin": "https://editor.csdn.net", "Referer": "https://editor.csdn.net/"},
        )
        obs_res.raise_for_status()
        obs_json = obs_res.json()
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"CSDN 图片上传失败：{safe_error(exc)}") from None
    image_url = str(((obs_json.get("data") or {}).get("imageUrl") if isinstance(obs_json.get("data"), dict) else "") or "").strip()
    if obs_json.get("code") != 200 or not image_url:
        raise PlatformError(f"CSDN 图片上传失败：{str(obs_json.get('msg') or obs_json.get('message') or '未返回图片地址')[:160]}")
    return image_url


class CSDNAdapter(PlatformAdapter):
    id = _PLATFORM_ID
    name = "CSDN"
    description = "通过 CSDN Markdown 编辑器发布文章，支持专栏、6–8 个标签、封面与发布后回读。"
    capabilities = ["publish", "verify", "cover_upload", "columns", "upload_content_image"]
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
        authenticated = bool(result.get("authenticated"))
        identity_mismatch = False
        error = result.get("error")
        if authenticated and username:
            binding = bind_session_identity(self.id, {"username": username})
            if binding.get("mismatch"):
                authenticated = False
                identity_mismatch = True
                error = "当前登录的 CSDN 账号与已绑定会话不一致，请确认账号后重新导出会话"
        base.update(
            {
                "authenticated": authenticated,
                "identity_mismatch": identity_mismatch,
                "display_name": str(result.get("nickname") or username),
                "alias": username,
                "username": username,
                "blog_url": f"https://blog.csdn.net/{username}" if username else "",
                "error": error,
            }
        )
        return base

    def _publish_fast_draft(
        self,
        user_id: str,
        draft: dict[str, Any],
        *,
        title: str,
        content: str,
        uploaded_images: list[dict[str, Any]],
        warnings: list[str],
    ) -> dict[str, Any] | None:
        tags = _text_list(draft.get("tags"))
        categories = _text_list(draft.get("categories"))
        html_content = MarkdownIt("commonmark", {"html": False}).enable("table").render(content or "")
        payload = {
            "title": title,
            "markdowncontent": content,
            "content": html_content,
            "readType": str(draft.get("access") or "public").strip().lower() or "public",
            "level": 0,
            "tags": ",".join(tags),
            "status": 2,
            "categories": ",".join(categories),
            "type": str(draft.get("article_type") or "original").strip().lower() or "original",
            "original_link": str(draft.get("source_url") or "").strip(),
            "authorized_status": bool((draft.get("platform_settings") or {}).get("csdn_source_authorized")),
            "not_auto_saved": "1",
            "source": "pc_mdeditor",
            "cover_images": [],
            "cover_type": 1,
            "is_new": 1,
            "vote_id": 0,
            "resource_id": "",
            "pubStatus": "draft",
            "creator_activity_id": "",
        }
        api_path = "/blog-console-api/v3/mdeditor/saveArticle"
        try:
            with http_client(self.id, referer="https://editor.csdn.net/") as client:
                response = client.post(
                    f"{_CSDN_BIZAPI}{api_path}",
                    headers=_csdn_signed_headers(api_path, "POST"),
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:  # noqa: BLE001
            warnings.append("CSDN 快速草稿保存失败，已回退编辑器保存：" + safe_error(exc))
            return None
        if data.get("code") != 200 or not isinstance(data.get("data"), dict) or not data["data"].get("id"):
            message = str(data.get("msg") or data.get("message") or "未返回草稿 ID")
            warnings.append(f"CSDN 快速草稿未成功，已回退编辑器保存：{message[:160]}")
            return None
        post_id = str(data["data"]["id"])
        edit_url = f"https://editor.csdn.net/md?articleId={post_id}"
        return {
            "ok": True,
            "status": "published",
            "post_id": post_id,
            "post_type": "article",
            "url": edit_url,
            "edit_url": edit_url,
            "draft": True,
            "published": False,
            "fields": {
                "title": title,
                "tags": tags,
                "categories": categories,
                "summary": str(draft.get("summary") or ""),
                "publish_mode": "draft",
                "fast_draft": True,
            },
            "uploaded_images": uploaded_images,
            "warnings": warnings,
            "verification": None,
            "error": None,
        }

    def upload_content_image(self, user_id: str, image_path: str) -> dict[str, Any]:
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise PlatformError("正文图片文件不存在")
        data = path.read_bytes()
        if not data:
            raise PlatformError("正文图片内容为空")
        if len(data) > 10 * 1024 * 1024:
            raise PlatformError("正文图片超过 10MB，未上传")
        suffix = path.suffix.lower().lstrip(".") or "png"
        with http_client(self.id, referer="https://editor.csdn.net/") as client:
            url = _csdn_upload_image_bytes(client, data, suffix)
        return {"ok": True, "url": url, "name": path.name}

    def _upload_local_content_source(self, user_id: str, source: str) -> dict[str, Any]:
        parsed = urlparse(source)
        if parsed.scheme in {"http", "https"}:
            return {"url": source, "skipped": True}
        raw_path = unquote(parsed.path) if parsed.scheme == "file" else source
        path = Path(raw_path).expanduser()
        if not path.is_file():
            raise PlatformError("正文图片文件不存在")
        return self.upload_content_image(user_id, str(path))

    @staticmethod
    def _option_items(values: list[str]) -> list[dict[str, Any]]:
        return [
            {"id": value, "title": value, "path": "", "parent_id": None, "is_leaf": True}
            for value in dict.fromkeys(str(item).strip() for item in values)
            if value
        ]

    def _read_dialog_text_options(self, page: Any, *, tab: str, placeholder: str, wait_ms: int) -> list[str]:
        try:
            page.evaluate(
                """(tabName) => {
                    const tabs = [...document.querySelectorAll('.form-tag-box .el-select-container')];
                    const target = tabs.find(e => ((e.querySelector('span') || e).innerText || '').trim() === tabName);
                    if (target) {
                        const span = target.querySelector('span') || target;
                        span.scrollIntoView({block: 'center'});
                        span.click();
                        target.click();
                    }
                }""",
                tab,
            )
            page.wait_for_timeout(700)
            page.evaluate(
                """(ph) => {
                    const inp = [...document.querySelectorAll('input')].find(e => e.placeholder === ph);
                    if (inp) { inp.scrollIntoView({block: 'center'}); inp.click(); inp.focus(); }
                }""",
                placeholder,
            )
            page.wait_for_timeout(wait_ms)
            values = page.evaluate(
                """() => {
                    const popups = [...document.querySelectorAll('.el-select-dropdown')]
                        .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                    if (!popups.length) return [];
                    popups.sort((a, b) => (b.getBoundingClientRect().bottom) - (a.getBoundingClientRect().bottom));
                    const popup = popups[0];
                    return [...popup.querySelectorAll('.el-select-dropdown__item')]
                        .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4)
                        .map(e => (e.innerText || '').trim()).filter(Boolean);
                }"""
            )
            try:
                page.keyboard.press("Escape")
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(400)
            return [str(item).strip() for item in (values or []) if str(item).strip()]
        except Exception:  # noqa: BLE001
            return []

    def get_options(self, user_id: str) -> dict[str, Any]:
        if not session_configured(self.id):
            raise PlatformError("尚未保存 CSDN 登录会话")
        columns: list[str] = []
        activities: list[str] = []
        topics: list[str] = []
        templates: list[str] = []
        try:
            with open_page(self.id) as page:
                page.goto(_EDITOR_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_selector('pre.editor__inner[contenteditable="true"]', timeout=30000)
                page.wait_for_timeout(2500)
                # A non-empty title lets the editor open the publish dialog where
                # the account's real publishing options live. Nothing is submitted.
                self._set_title(page, "Harbor 读取发布选项")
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
                templates = page.evaluate(
                    """() => [...document.querySelectorAll('input[type=radio][id^="article-template-"]')]
                        .filter(i => !i.disabled)
                        .map(i => {
                            const id = i.id || '';
                            if (id.startsWith('article-template-default')) return 'default';
                            if (id.startsWith('article-template-simple')) return 'simple';
                            if (id.startsWith('article-template-mogrow')) return 'mogrow';
                            return '';
                        }).filter(Boolean)"""
                )
                activities = self._read_dialog_text_options(
                    page, tab="活动", placeholder="请选择创作活动", wait_ms=1200
                )
                topics = self._read_dialog_text_options(
                    page, tab="话题", placeholder="请选择创作话题", wait_ms=1500
                )
        except Exception:  # noqa: BLE001
            columns = []
        if not columns:
            columns = list(_CORE_COLUMNS)
        if not templates:
            templates = ["default", "simple"]
        extras = {
            "csdn_declarations": self._option_items(list(_DECLARATION_LABELS.values())),
            "csdn_templates": [
                {"id": key, "title": _TEMPLATE_LABELS[key], "path": "", "parent_id": None, "is_leaf": True}
                for key in dict.fromkeys(str(item) for item in templates)
                if key in _TEMPLATE_LABELS
            ],
            "csdn_activities": self._option_items(activities),
            "csdn_topics": self._option_items(topics),
        }
        return {
            "collections": [],
            "article_categories": self._option_items(columns),
            "post_categories": [],
            "site_categories": [],
            "extras": extras,
        }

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
        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        access = str(draft.get("access") or "public").strip().lower()
        declaration = str(settings.get("csdn_declaration") or "none").strip()
        template = str(settings.get("csdn_template") or "simple").strip()
        activity = str(settings.get("csdn_activity") or "").strip()
        topic = str(settings.get("csdn_topic") or "").strip()
        authorized = bool(settings.get("csdn_source_authorized", False))
        mode = str(settings.get("csdn_publish_mode") or "publish").strip().lower()
        publish_at = str(draft.get("publish_at") or "").strip()
        is_draft_mode = mode == "draft"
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
        if not summary and not is_draft_mode:
            errors.append("摘要 summary")
        elif summary and len(summary) > 256:
            errors.append("摘要不能超过 256 字")
        elif summary and len(summary) < 10:
            errors.append("摘要至少需要 10 字")
        if not tags and not is_draft_mode:
            errors.append("标签 tags（至少 1 个）")
        elif len(tags) > 8:
            errors.append("标签最多 8 个")
        elif strict and not is_draft_mode and len(tags) < 6:
            errors.append("标签数量：严格模式要求 6–8 个")
        if not columns and not is_draft_mode:
            errors.append("分类专栏 categories（填写一个 CSDN 专栏名）")
        if not cover and not is_draft_mode:
            errors.append("封面 featured_image")
        elif cover and not cover.startswith(("http://", "https://")) and not Path(cover).is_file():
            errors.append("封面图片文件不存在")
        elif cover.startswith(("http://", "https://")) and not _public_host(cover):
            errors.append("封面地址不可访问或指向内网")
        if mode not in _PUBLISH_MODES:
            errors.append("发布方式 csdn_publish_mode 只能是立即发布、保存为草稿或定时发布")
        if mode == "scheduled":
            parsed_at = _parse_publish_at(publish_at)
            now = datetime.now(UTC)
            if not publish_at:
                errors.append("定时发布时间 publish_at（CSDN 定时发布必填）")
            elif parsed_at is None:
                errors.append("定时发布时间 publish_at 需为带时区的 ISO 8601 时间")
            elif parsed_at < now + timedelta(hours=4):
                errors.append("定时发布时间需晚于当前时间 4 小时（CSDN 仅支持当前时间后 4 小时至 7 天）")
            elif parsed_at > now + timedelta(days=7):
                errors.append("定时发布时间不能晚于当前时间 7 天（CSDN 仅支持当前时间后 4 小时至 7 天）")
            elif parsed_at.minute % 15 != 0 or parsed_at.second != 0:
                errors.append("定时发布时间需为 15 分钟整数倍（CSDN 定时弹窗以 15 分钟为步长）")
        elif mode == "publish" and publish_at:
            warnings.append("CSDN 当前为立即发布模式，publish_at 会被忽略；如需定时请切换发布方式为「定时发布」")
        elif mode == "draft" and publish_at:
            warnings.append("保存为草稿模式会忽略 publish_at；草稿不会按该时间自动发布")
        if article_type not in _ARTICLE_TYPE_LABELS:
            errors.append("文章类型 article_type 只能是原创、转载或翻译")
        if article_type == "repost" and not source_url:
            errors.append("原文链接 source_url（转载文章必填）")
        if article_type == "translated" and not source_url:
            warnings.append("翻译文章建议填写原文链接 source_url")
        if source_url and not source_url.startswith(("http://", "https://")):
            errors.append("原文链接 source_url 需以 http:// 或 https:// 开头")
        if article_type in {"repost", "translated"} and not authorized:
            errors.append("原文授权确认 csdn_source_authorized（转载/翻译需确认原文允许转载或已获授权）")
        if access not in _ACCESS_LABELS:
            errors.append("可见范围 access 不在 CSDN 可选范围内")
        if access == "vip" and article_type != "original":
            errors.append("转载/翻译文章不能设置为 VIP 可见")
        if declaration not in _DECLARATION_LABELS:
            errors.append("创作声明 csdn_declaration 取值不受支持")
        if template not in _TEMPLATE_LABELS:
            errors.append("文章模板 csdn_template 取值不受支持")
        if activity and len(activity) > 100:
            errors.append("创作活动 csdn_activity 不能超过 100 字")
        if topic and len(topic) > 100:
            errors.append("创作话题 csdn_topic 不能超过 100 字")
        if activity and topic:
            errors.append("创作活动与创作话题只能二选一（CSDN 发布弹窗互斥）")
        if (activity or topic) and (article_type != "original" or access != "public"):
            warnings.append("只有原创且全部可见的文章才能参与创作活动或话题；当前设置下这两项会被忽略")
        if bool(settings.get("csdn_multi_platform", False)):
            warnings.append("已开启多平台发布：只会同步到 CSDN 中已安装并登录同步插件的平台，发布后请核对同步结果")
        if bool(settings.get("csdn_gitcode_backup", False)):
            warnings.append("已开启同时备份到 GitCode；运营规范默认关闭，请确认确实需要备份")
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
                try:
                    search.fill("")
                except Exception:  # noqa: BLE001
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                page.wait_for_timeout(250)
                search.fill(name)
                page.wait_for_timeout(1400)
                # Prefer an actual dropdown suggestion; fall back to Enter for
                # platforms that create a tag directly from the query text.
                picked = False
                for selector in (
                    ".el-autocomplete-suggestion li",
                    ".el-select-dropdown__item",
                    ".mark_selection_box li",
                ):
                    options = page.locator(selector)
                    for index in range(min(options.count(), 12)):
                        option = options.nth(index)
                        try:
                            if option.is_visible() and name.strip().lower() in (option.inner_text() or "").strip().lower():
                                option.click(timeout=2500)
                                picked = True
                                break
                        except Exception:  # noqa: BLE001
                            continue
                    if picked:
                        break
                if not picked:
                    page.keyboard.press("Enter")
                page.wait_for_timeout(900)
                if not picked:
                    try:
                        search.fill("")
                    except Exception:  # noqa: BLE001
                        pass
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

    def _set_csdn_select_label(self, page: Any, root_selector: str, label: str) -> tuple[bool, str]:
        try:
            current = str(
                page.evaluate(
                    """(sel) => { const root = document.querySelector(sel);
                        if (!root) return null;
                        const input = root.querySelector('input');
                        return input ? (input.value || '') : null; }""",
                    root_selector,
                )
                or ""
            )
            if current == label:
                return True, ""
            clicked = page.evaluate(
                """(sel) => { const root = document.querySelector(sel);
                    if (!root) return false;
                    const input = root.querySelector('input');
                    if (!input) return false;
                    input.scrollIntoView({block: 'center'});
                    input.click();
                    return true; }""",
                root_selector,
            )
            if not clicked:
                return False, "找不到创作声明下拉框"
            page.wait_for_timeout(700)
            picked = page.evaluate(
                """(text) => {
                    const popups = [...document.querySelectorAll('.el-select-dropdown')]
                        .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                    for (const popup of popups) {
                        const items = [...popup.querySelectorAll('.el-select-dropdown__item')]
                            .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                        const hit = items.find(e => (e.innerText || '').trim() === text);
                        if (hit) { hit.click(); return true; }
                    }
                    return false;
                }""",
                label,
            )
            if not picked:
                return False, "下拉项未找到：" + label
            page.wait_for_timeout(600)
            read_back = str(
                page.evaluate(
                    """(sel) => { const root = document.querySelector(sel);
                        const input = root ? root.querySelector('input') : null;
                        return input ? (input.value || '') : ''; }""",
                    root_selector,
                )
                or ""
            )
            return (read_back == label), ("" if read_back == label else "回读不一致：" + read_back)
        except Exception as exc:  # noqa: BLE001
            return False, safe_error(exc, "下拉选择失败")

    def _select_csdn_activity_or_topic(self, page: Any, tab: str, placeholder: str, value: str) -> tuple[bool, str]:
        try:
            page.evaluate(
                """(tabName) => {
                    const tabs = [...document.querySelectorAll('.form-tag-box .el-select-container')];
                    const target = tabs.find(e => ((e.querySelector('span') || e).innerText || '').trim() === tabName);
                    if (target) {
                        const span = target.querySelector('span') || target;
                        span.scrollIntoView({block: 'center'});
                        span.click();
                        target.click();
                    }
                }""",
                tab,
            )
            page.wait_for_timeout(600)
            opened = page.evaluate(
                """(ph) => {
                    const inp = [...document.querySelectorAll('input')].find(e => e.placeholder === ph);
                    if (!inp) return false;
                    inp.scrollIntoView({block: 'center'});
                    inp.click();
                    inp.focus();
                    return true;
                }""",
                placeholder,
            )
            if not opened:
                return False, "找不到" + tab + "下拉框"
            page.wait_for_timeout(1200)
            picked = page.evaluate(
                """(text) => {
                    const popups = [...document.querySelectorAll('.el-select-dropdown')]
                        .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                    for (const popup of popups) {
                        const items = [...popup.querySelectorAll('.el-select-dropdown__item')]
                            .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                        const hit = items.find(e => (e.innerText || '').trim() === text);
                        if (hit) { hit.click(); return true; }
                    }
                    return false;
                }""",
                value,
            )
            if not picked:
                try:
                    page.keyboard.press("Escape")
                except Exception:  # noqa: BLE001
                    pass
                return False, "未找到可选的" + tab + "：" + value
            page.wait_for_timeout(700)
            read_back = str(
                page.evaluate(
                    """(ph) => {
                        const inp = [...document.querySelectorAll('input')].find(e => e.placeholder === ph);
                        return inp ? (inp.value || '') : '';
                    }""",
                    placeholder,
                )
                or ""
            )
            return (read_back == value), ("" if read_back == value else "回读不一致：" + read_back)
        except Exception as exc:  # noqa: BLE001
            return False, safe_error(exc, "选择" + tab + "失败")

    def _fill_form(self, page: Any, draft: dict[str, Any], cover_path: Path | None) -> dict[str, list[str]]:
        filled: list[str] = []
        skipped: list[str] = []
        failed: list[str] = []
        tags = _text_list(draft.get("tags"))
        columns = _text_list(draft.get("categories"))
        summary = str(draft.get("summary") or "").strip()
        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        mode = str(settings.get("csdn_publish_mode") or "publish").strip().lower()
        is_draft_mode = mode == "draft"

        if tags or not is_draft_mode:
            got_tags = self._select_tags(page, tags)
            got_set = {item.strip().lower() for item in got_tags}
            missing_tags = [item for item in tags[:8] if item.strip().lower() not in got_set]
            if got_tags and not missing_tags:
                filled.append("文章标签=" + ",".join(got_tags))
            elif got_tags:
                # CSDN may not have every suggested tag in its live tag library;
                # publish with the tags it actually accepted instead of aborting.
                filled.append("文章标签=" + ",".join(got_tags))
                skipped.append("未匹配标签（已跳过）：" + ",".join(missing_tags))
            else:
                failed.append("文章标签（实得：无）")
        else:
            skipped.append("文章标签（草稿可不填）")

        if cover_path is not None:
            cover_ok, cover_err = self._upload_cover(page, cover_path)
            (filled.append("添加封面") if cover_ok else failed.append("添加封面（" + cover_err + "）"))
        else:
            skipped.append("添加封面")

        if not summary and is_draft_mode:
            skipped.append("文章摘要（草稿可不填）")
        else:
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
                        const checks = [...document.querySelectorAll('input.tag__option-chk')];
                        const clickBox = (c) => {
                            const box = c.closest('label') || c.parentElement;
                            if (box) box.click(); else c.click();
                        };
                        // The editor may restore an autosaved selection; clear any
                        // other checked column first and only toggle the target
                        // when it is not already selected (clicking a checked
                        // checkbox would uncheck it).
                        for (const c of checks) {
                            if ((c.value || '') !== val && c.checked) clickBox(c);
                        }
                        const target = checks.find(c => (c.value || '') === val);
                        if (!target) return false;
                        if (!target.checked) clickBox(target);
                        return true;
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
        elif is_draft_mode:
            skipped.append("分类专栏（草稿可不填）")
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

        if article_type != "original":
            try:
                authorized = page.evaluate(
                    """() => {
                        const cb = document.getElementById('chkAuthorized');
                        if (!cb) return null;
                        const label = cb.closest('label') || document.querySelector('label[for="chkAuthorized"]');
                        if (!cb.checked) {
                            if (label) label.click(); else cb.click();
                        }
                        return cb.checked;
                    }"""
                )
                if authorized is True:
                    filled.append("原文授权=已确认")
                elif authorized is None:
                    failed.append("原文授权（找不到授权确认复选框）")
                else:
                    failed.append("原文授权（未勾选）")
            except Exception as exc:  # noqa: BLE001
                failed.append("原文授权（" + safe_error(exc) + "）")

        declaration = str(settings.get("csdn_declaration") or "none").strip()
        declaration_label = _DECLARATION_LABELS.get(declaration, _DECLARATION_LABELS["none"])
        decl_ok, decl_err = self._set_csdn_select_label(
            page, ".creation-statement-select", declaration_label
        )
        if decl_ok:
            filled.append("创作声明=" + declaration_label)
        else:
            failed.append("创作声明（" + (decl_err or "未选中") + "）")

        template = str(settings.get("csdn_template") or "simple").strip()
        template_label = _TEMPLATE_LABELS.get(template, _TEMPLATE_LABELS["simple"])
        try:
            template_result = page.evaluate(
                """(labelText) => {
                    const radios = [...document.querySelectorAll('input[type=radio][id^="article-template-"]')];
                    let target = null;
                    let targetLabel = null;
                    for (const r of radios) {
                        const l = document.querySelector(`label[for="${r.id}"]`);
                        const text = l ? (l.innerText || '').trim() : '';
                        if (text.startsWith(labelText)) { target = r; targetLabel = l; break; }
                    }
                    if (!target) return {ok: false, reason: 'not_found'};
                    if (target.disabled) return {ok: false, reason: 'disabled'};
                    if (targetLabel) targetLabel.click(); else target.click();
                    if (!target.checked) target.click();
                    return {ok: !!target.checked, reason: ''};
                }""",
                template_label,
            )
            if template_result and template_result.get("ok"):
                filled.append("文章模板=" + template_label)
            elif template_result and template_result.get("reason") == "disabled":
                failed.append("文章模板（" + template_label + "当前账号不可用）")
            else:
                failed.append("文章模板（未选中 " + template_label + "）")
        except Exception as exc:  # noqa: BLE001
            failed.append("文章模板（" + safe_error(exc) + "）")

        multi_enabled = bool(settings.get("csdn_multi_platform", False))
        multi_id = "multiPlatformPublishYes" if multi_enabled else "multiPlatformPublishNo"
        multi_label = "是" if multi_enabled else "否"
        try:
            multi_result = page.evaluate(
                """(id) => {
                    const inp = document.getElementById(id);
                    if (!inp) return false;
                    const label = document.querySelector(`label[for="${id}"]`);
                    if (label) label.click(); else if (!inp.checked) inp.click();
                    return !!inp.checked;
                }""",
                multi_id,
            )
            if multi_result:
                filled.append("多平台发布=" + multi_label)
            else:
                failed.append("多平台发布（未选中 " + multi_label + "）")
            page.wait_for_timeout(500)
        except Exception as exc:  # noqa: BLE001
            failed.append("多平台发布（" + safe_error(exc) + "）")

        gitcode_enabled = bool(settings.get("csdn_gitcode_backup", False))
        try:
            backup_state = page.evaluate(
                """(wanted) => {
                    const labels = [...document.querySelectorAll('label.el-checkbox, label, span')]
                        .filter(l => (l.innerText || '').includes('同时备份到GitCode'));
                    for (const l of labels) {
                        const holder = l.closest('label.el-checkbox') || l;
                        const cb = holder.querySelector('input[type=checkbox]');
                        if (!cb) continue;
                        const clickable = cb.closest('label') || holder;
                        if (cb.checked !== wanted) clickable.click();
                        return cb.checked;
                    }
                    return null;
                }""",
                gitcode_enabled,
            )
            if backup_state is None:
                if gitcode_enabled:
                    failed.append("文章备份（账号未开通 GitCode 备份）")
                else:
                    skipped.append("文章备份（账号未开通 GitCode 备份）")
            elif backup_state is gitcode_enabled:
                filled.append("文章备份=" + ("开启 GitCode 备份" if gitcode_enabled else "关闭"))
            else:
                failed.append("文章备份（GitCode 备份状态未生效）")
        except Exception as exc:  # noqa: BLE001
            failed.append("文章备份（" + safe_error(exc) + "）")

        access = str(draft.get("access") or "public").strip().lower()
        activity = str(settings.get("csdn_activity") or "").strip()
        topic = str(settings.get("csdn_topic") or "").strip()
        if article_type == "original" and access == "public":
            if activity:
                act_ok, act_err = self._select_csdn_activity_or_topic(
                    page, "活动", "请选择创作活动", activity
                )
                if act_ok:
                    filled.append("创作活动=" + activity)
                else:
                    failed.append("创作活动（" + (act_err or "未选中") + "）")
            elif topic:
                topic_ok, topic_err = self._select_csdn_activity_or_topic(
                    page, "话题", "请选择创作话题", topic
                )
                if topic_ok:
                    filled.append("创作话题=" + topic)
                else:
                    failed.append("创作话题（" + (topic_err or "未选中") + "）")
        elif activity or topic:
            skipped.append("创作活动/话题（仅原创且全部可见时可用）")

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

        return {"filled": filled, "skipped": skipped, "failed": failed}

    def _fill_scheduled_time(self, page: Any, publish_at: str) -> tuple[bool, str]:
        try:
            local = page.evaluate(
                """(iso) => {
                    const d = new Date(iso);
                    if (isNaN(d.getTime())) return null;
                    const p = (n) => String(n).padStart(2, '0');
                    return {
                        date: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`,
                        time: `${p(d.getHours())}:${p(d.getMinutes())}`,
                    };
                }""",
                publish_at,
            )
            if not local or not local.get("date") or not local.get("time"):
                return False, "定时发布时间解析失败"
            page.evaluate(
                """() => { const b = [...document.querySelectorAll('.modal__inner-2 button, .modal__publish-article button')]
                    .find(x => (x.innerText || '').trim() === '定时发布');
                    if (b) { b.scrollIntoView({block: 'center'}); b.click(); } }"""
            )
            page.wait_for_selector(".publish-timer-dialog", timeout=8000)
            page.wait_for_timeout(700)
            date_input = page.locator('.publish-timer-dialog input[placeholder="选择日期"]').first
            date_input.click()
            page.wait_for_timeout(400)
            date_input.fill(str(local["date"]))
            page.keyboard.press("Enter")
            page.wait_for_timeout(900)
            time_input = page.locator('.publish-timer-dialog input[placeholder="选择时间"]').first
            time_input.click()
            page.wait_for_timeout(700)
            picked = page.evaluate(
                """(t) => {
                    const items = [...document.querySelectorAll('.time-select-item')]
                        .filter(e => e.offsetParent !== null && (e.innerText || '').trim() === t);
                    if (!items.length) return false;
                    items[0].scrollIntoView({block: 'center'});
                    items[0].click();
                    return true;
                }""",
                str(local["time"]),
            )
            if not picked:
                return False, "找不到定时发布时间选项：" + str(local["time"])
            page.wait_for_timeout(700)
            values = page.evaluate(
                """() => [...document.querySelectorAll('.publish-timer-dialog input')]
                    .map(i => ({placeholder: i.placeholder, value: i.value || '', disabled: !!i.disabled}))"""
            )
            date_value = next((v["value"] for v in values if v["placeholder"] == "选择日期"), "")
            time_value = next((v["value"] for v in values if v["placeholder"] == "选择时间"), "")
            if date_value != local["date"] or time_value != local["time"]:
                return False, f"定时时间回读不一致：{date_value} {time_value}"
            return True, ""
        except Exception as exc:  # noqa: BLE001
            return False, safe_error(exc, "填写定时发布时间失败")

    def _verify_saved_draft(self, page: Any, edit_url: str, title: str) -> dict[str, Any]:
        result: dict[str, Any] = {"ok": False, "title": "", "detail": ""}
        try:
            page.goto(edit_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_selector('pre.editor__inner[contenteditable="true"]', timeout=30000)
            page.wait_for_timeout(1800)
            shown = ""
            try:
                shown = str(
                    page.evaluate(
                        """() => {
                            const disp = document.querySelector('.article-bar__title-display');
                            if (disp && (disp.innerText || '').trim()) return disp.innerText.trim();
                            const inp = document.querySelector('.article-bar__title--input');
                            return inp ? (inp.value || '') : '';
                        }"""
                    )
                    or ""
                ).strip()
            except Exception:  # noqa: BLE001
                shown = ""
            result["title"] = shown
            if _norm(title) and _norm(shown) and _norm(title) not in _norm(shown) and _norm(shown) not in _norm(title):
                result["detail"] = f"草稿标题回读不一致：{shown}"
                return result
            result["ok"] = True
            result["detail"] = "CSDN 草稿已保存，并已回读编辑器确认"
            return result
        except Exception as exc:  # noqa: BLE001
            result["detail"] = safe_error(exc, "CSDN 草稿回读失败")
            return result

    # ---------------- publish ----------------

    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        preflight = self.preflight(draft, user_id, strict=strict)
        if not preflight["ok"]:
            return _failure(draft, preflight["error"] or "发布前检查未通过")
        draft = self.prepare_content(draft)
        title = str(draft.get("title") or "").strip()
        content = str(draft.get("content_md") or "")
        cover = str(draft.get("featured_image") or "").strip()
        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        mode = str(settings.get("csdn_publish_mode") or "publish").strip().lower()
        publish_at = str(draft.get("publish_at") or "").strip()
        warnings: list[str] = []
        uploaded_images: list[dict[str, Any]] = []
        content, image_results, image_warnings = process_content_images(
            content,
            skip_domains=("csdnimg.cn", "csdn.net"),
            uploader=lambda image: self._upload_local_content_source(user_id, image.src),
        )
        uploaded_images = [item for item in image_results if item.get("ok") and not item.get("skipped")]
        warnings.extend(image_warnings)
        if mode == "draft" and settings.get("csdn_fast_draft") is True and content:
            fast = self._publish_fast_draft(
                user_id, draft, title=title, content=content, uploaded_images=uploaded_images, warnings=warnings
            )
            if fast is not None:
                return fast
        try:
            with tempfile.TemporaryDirectory(prefix="harbor-csdn-cover-") as cover_dir:
                cover_path: Path | None = None
                if cover.startswith(("http://", "https://")):
                    cover_path = _download_cover(cover, Path(cover_dir))
                    if cover_path is None:
                        return _failure(draft, "封面远程地址下载失败，请改用本地图片")
                elif cover:
                    cover_path = Path(cover)
                elif mode != "draft":
                    return _failure(draft, "缺少封面图片")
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
                    common_fields = {
                        "title": title,
                        "tags": _text_list(draft.get("tags")),
                        "categories": _text_list(draft.get("categories")),
                        "summary": str(draft.get("summary") or ""),
                        "featured_image": cover,
                        "article_type": str(draft.get("article_type") or "original").strip().lower(),
                        "source_url": str(draft.get("source_url") or "").strip(),
                        "access": str(draft.get("access") or "public").strip().lower(),
                        "platform_settings": dict(settings),
                        "publish_mode": mode,
                        "settings_filled": form["filled"],
                    }
                    cookies = page.context.cookies()
                    username = next((c.get("value") for c in cookies if c.get("name") == "UserName" and c.get("value")), "")

                    if mode == "draft":
                        saved_clicked = page.evaluate(
                            """() => {
                                const b = [...document.querySelectorAll('.modal__inner-2 button, .modal__publish-article button')]
                                    .find(x => (x.innerText || '').trim() === '保存为草稿');
                                if (b) { b.click(); return true; }
                                return false;
                            }"""
                        )
                        if not saved_clicked:
                            return _failure(draft, "找不到保存为草稿按钮")
                        article_id = ""
                        deadline = time.time() + 35
                        while time.time() < deadline:
                            page.wait_for_timeout(1000)
                            match = re.search(r"[?&]articleId=(\d+)", page.url or "")
                            if match:
                                article_id = match.group(1)
                                break
                        if not article_id:
                            return _failure(draft, "保存草稿未完成：未返回文章 ID，请到 CSDN 创作中心核对是否已生成草稿")
                        edit_url = _EDITOR_URL_WITH_ID.format(post_id=article_id)
                        verification = self._verify_saved_draft(page, edit_url, title)
                        status = "published" if verification.get("ok") else "verification_failed"
                        if not verification.get("ok"):
                            warnings.append("草稿已保存但回读未通过：" + str(verification.get("detail") or ""))
                        return {
                            "ok": verification.get("ok", False),
                            "status": status,
                            "post_id": article_id,
                            "post_type": "article",
                            "url": edit_url,
                            "edit_url": edit_url,
                            "draft": True,
                            "published": False,
                            "fields": {**common_fields, "draft": True},
                            "uploaded_images": uploaded_images,
                            "warnings": warnings,
                            "verification": verification,
                            "error": None if verification.get("ok") else "草稿保存后回读未通过",
                        }

                    if mode == "scheduled":
                        time_ok, time_err = self._fill_scheduled_time(page, publish_at)
                        if not time_ok:
                            return _failure(draft, time_err or "填写定时发布时间失败")
                        confirm_clicked = page.evaluate(
                            """() => {
                                const b = document.querySelector('.publish-timer-dialog .dialog-footer button.btn-b-red');
                                if (b) { b.click(); return true; }
                                return false;
                            }"""
                        )
                        if not confirm_clicked:
                            return _failure(draft, "找不到定时发布确认按钮")
                    else:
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

                    url = f"https://blog.csdn.net/{username}/article/details/{article_id}" if username else f"https://blog.csdn.net/article/details/{article_id}"
                    edit_url = _EDITOR_URL_WITH_ID.format(post_id=article_id)
                    if mode == "scheduled":
                        verification = {
                            "ok": True,
                            "url": url,
                            "post_id": article_id,
                            "detail": "CSDN 已接受定时发布，计划发布时间：" + publish_at,
                        }
                        warnings.append("文章已提交定时发布，将于 " + publish_at + " 自动公开；到点前勿重复发布")
                        return {
                            "ok": True,
                            "status": "published",
                            "post_id": article_id,
                            "post_type": "article",
                            "url": url,
                            "edit_url": edit_url,
                            "draft": False,
                            "published": True,
                            "fields": {**common_fields, "publish_at": publish_at, "scheduled": True},
                            "uploaded_images": uploaded_images,
                            "warnings": warnings,
                            "verification": verification,
                            "error": None,
                        }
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
                        "fields": common_fields,
                        "uploaded_images": uploaded_images,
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
                        result["missing_tags"] = missing_tags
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
