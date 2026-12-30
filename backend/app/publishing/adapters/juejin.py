"""Juejin (稀土掘金) adapter for Harbor's publishing workbench.

Account discovery and draft creation use Juejin's own web APIs with the saved
browser session. Final publication goes through the real draft editor publish
panel, because the publish endpoint is not usable from the outside. Every
critical panel setting (category, tags, cover, summary) is read back before
submitting; a failed setup deletes the temporary draft instead of leaving junk.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import tempfile
import time
import uuid
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlparse, urlsplit

import httpx

from app.publishing.adapters.base import PlatformAdapter, PlatformError
from app.publishing.adapters.browser_support import (
    DEFAULT_USER_AGENT,
    bind_session_identity,
    has_repo_image_links,
    http_client,
    open_page,
    safe_error,
    session_configured,
)
from app.publishing.adapters.utils import (
    CAPTCHA_HINTS as _CAPTCHA_HINTS,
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

_PLATFORM_ID = "juejin"
_API = "https://api.juejin.cn"
_AID = "2608"
_HOME = "https://juejin.cn/"
_CATEGORY_ALIASES = {
    "ai编程": "AI 编程",
    "ai 编程": "AI 编程",
    "android": "Android",
    "安卓": "Android",
    "ios": "iOS",
    "ai": "人工智能",
    "大模型": "人工智能",
    "后端": "后端",
    "前端": "前端",
    "客户端": "客户端",
    "人工智能": "人工智能",
    "开发工具": "开发工具",
    "代码人生": "代码人生",
    "阅读": "阅读",
}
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


def _category_map() -> dict[str, str]:
    """Return {canonical display name: category_id} from Juejin's live API."""
    try:
        response = http_client(_PLATFORM_ID, referer=_HOME).get(f"{_API}/tag_api/v1/query_category_briefs?aid={_AID}")
        payload = response.json() if response.status_code == 200 else {}
        rows = payload.get("data") or []
        if isinstance(rows, list):
            mapping = {str(row.get("category_name") or "").strip(): str(row.get("category_id") or "") for row in rows if row.get("category_name") and row.get("category_id")}
            if mapping:
                return mapping
    except Exception:  # noqa: BLE001
        pass
    # Fallback pinned to the 2026-12 live API; get_options refreshes dynamically.
    return {
        "AI 编程": "7717586684593831946",
        "后端": "6809637769959178254",
        "前端": "6809637767543259144",
        "Android": "6809635626879549454",
        "客户端": "7717904997152718898",
        "iOS": "6809635626661445640",
        "人工智能": "6809637773935378440",
        "开发工具": "6809637771511070734",
        "代码人生": "6809637776263217160",
        "阅读": "6809637772874219534",
    }


def _canonical_category(name: str, categories: dict[str, str]) -> str:
    raw = (name or "").strip()
    if raw in categories:
        return raw
    alias = _CATEGORY_ALIASES.get(raw.casefold()) or _CATEGORY_ALIASES.get(raw.casefold().replace(" ", ""))
    if alias and alias in categories:
        return alias
    for display in categories:
        if display.casefold() == raw.casefold():
            return display
    return ""


_JUEJIN_IMAGEX_AID = "2608"
_JUEJIN_IMAGEX_SERVICE_ID = "73owjymdk6"


def _juejin_sign_aws4(
    method: str,
    url: str,
    *,
    access_key_id: str,
    secret_access_key: str,
    session_token: str = "",
    region: str = "cn-north-1",
    service: str = "imagex",
    body: bytes = b"",
) -> dict[str, str]:
    parsed = urlsplit(url)
    canonical_query = "&".join(
        f"{quote(key, safe='-_.~')}={quote(value, safe='-_.~')}"
        for key, value in sorted(parse_qsl(parsed.query, keep_blank_values=True))
    )
    now = datetime.now(UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    signed_headers: dict[str, str] = {"x-amz-date": amz_date}
    if session_token:
        signed_headers["x-amz-security-token"] = session_token
    canonical_headers = "".join(
        f"{key.lower()}:{value.strip()}\n" for key, value in sorted(signed_headers.items(), key=lambda item: item[0].lower())
    )
    signed_names = ";".join(sorted(key.lower() for key in signed_headers))
    payload_hash = hashlib.sha256(body).hexdigest()
    canonical_request = "\n".join(
        [method.upper(), parsed.path or "/", canonical_query, canonical_headers, signed_names, payload_hash]
    )
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest()]
    )

    def _hmac(key: bytes, message: str) -> bytes:
        return hmac.new(key, message.encode(), hashlib.sha256).digest()

    k_date = _hmac(("AWS4" + secret_access_key).encode(), date_stamp)
    k_region = _hmac(k_date, region)
    k_service = _hmac(k_region, service)
    k_signing = _hmac(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
    headers = {
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, "
            f"SignedHeaders={signed_names}, Signature={signature}"
        ),
        "x-amz-date": amz_date,
    }
    if session_token:
        headers["x-amz-security-token"] = session_token
    return headers


def _juejin_upload_image_bytes(client: httpx.Client, data: bytes, mime: str = "image/png") -> str:
    uuid_value = str(uuid.uuid4())
    try:
        token_res = client.get(
            f"https://api.juejin.cn/imagex/v2/gen_token?aid={_JUEJIN_IMAGEX_AID}&uuid={uuid_value}&client=web",
            headers={"Content-Type": "application/json"},
        )
        token_res.raise_for_status()
        token_json = token_res.json()
        token_data = ((token_json.get("data") or {}).get("token") if isinstance(token_json.get("data"), dict) else None) or {}
        access_key = str(token_data.get("AccessKeyId") or "")
        secret_key = str(token_data.get("SecretAccessKey") or "")
        session_token = str(token_data.get("SessionToken") or "")
        if token_json.get("err_no") not in (None, 0) or not access_key or not secret_key:
            raise PlatformError(f"掘金图片上传凭证获取失败：{str(token_json.get('err_msg') or '未返回凭证')[:160]}")
    except PlatformError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"掘金图片上传凭证获取失败：{safe_error(exc)}") from None

    signing = {
        "access_key_id": access_key,
        "secret_access_key": secret_key,
        "session_token": session_token,
    }
    try:
        apply_url = (
            "https://imagex.bytedanceapi.com/?Action=ApplyImageUpload&Version=2018-08-01"
            f"&ServiceId={_JUEJIN_IMAGEX_SERVICE_ID}"
        )
        apply_res = client.get(apply_url, headers=_juejin_sign_aws4("GET", apply_url, **signing))
        apply_res.raise_for_status()
        apply_json = apply_res.json()
        upload_address = ((apply_json.get("Result") or {}).get("UploadAddress") if isinstance(apply_json.get("Result"), dict) else None) or {}
        store_infos = upload_address.get("StoreInfos") or []
        upload_hosts = upload_address.get("UploadHosts") or []
        session_key = str(upload_address.get("SessionKey") or "")
        if not store_infos or not upload_hosts or not session_key:
            raise PlatformError("掘金图片上传申请未返回上传地址")
        store_info = store_infos[0] if isinstance(store_infos[0], dict) else {}
        store_uri = str(store_info.get("StoreUri") or "")
        if not store_uri:
            raise PlatformError("掘金图片上传申请缺少 StoreUri")
        upload_url = f"https://{upload_hosts[0]}/{store_uri.lstrip('/')}"
        put_res = client.put(
            upload_url,
            headers={
                "Authorization": str(store_info.get("Auth") or ""),
                "Content-Type": mime or "application/octet-stream",
                "Content-CRC32": str(zlib.crc32(data) & 0xFFFFFFFF),
            },
            content=data,
        )
        put_res.raise_for_status()
        commit_url = (
            "https://imagex.bytedanceapi.com/?Action=CommitImageUpload&Version=2018-08-01"
            f"&SessionKey={quote(session_key)}&ServiceId={_JUEJIN_IMAGEX_SERVICE_ID}"
        )
        commit_res = client.post(
            commit_url,
            headers={**_juejin_sign_aws4("POST", commit_url, **signing), "Content-Length": "0"},
        )
        commit_res.raise_for_status()
        commit_json = commit_res.json()
        if not commit_json.get("Result"):
            raise PlatformError("掘金图片上传提交失败")
        url_res = client.get(
            f"https://api.juejin.cn/imagex/v2/get_img_url?aid={_JUEJIN_IMAGEX_AID}&uuid={uuid_value}"
            f"&uri={quote(store_uri)}&img_type=private",
            headers={"Content-Type": "application/json"},
        )
        url_res.raise_for_status()
        url_json = url_res.json()
        url_data = url_json.get("data") if isinstance(url_json.get("data"), dict) else {}
        image_url = str(url_data.get("main_url") or url_data.get("backup_url") or "").strip()
        if url_json.get("err_no") not in (None, 0) or not image_url:
            raise PlatformError(f"掘金图片地址获取失败：{str(url_json.get('err_msg') or '未返回图片地址')[:160]}")
        return image_url
    except PlatformError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PlatformError(f"掘金图片上传失败：{safe_error(exc)}") from None


class JuejinAdapter(PlatformAdapter):
    id = _PLATFORM_ID
    name = "稀土掘金"
    description = "通过掘金草稿 API 与真实发布面板发布文章，支持分类、标签、封面、专栏与回读。"
    capabilities = ["publish", "verify", "cover_upload", "columns", "upload_content_image"]
    default_post_type = "article"
    account_mode = "browser_session"
    supports_credentials = False

    # ---------------- account & options ----------------

    def _api_user(self) -> dict[str, Any]:
        try:
            with http_client(self.id, referer=_HOME) as client:
                response = client.get(f"{_API}/user_api/v1/user/get?aid={_AID}")
            payload = response.json() if response.status_code == 200 else {}
            data = payload.get("data") or {}
            if response.status_code == 200 and payload.get("err_no") == 0 and data.get("user_id"):
                return {
                    "authenticated": True,
                    "user_id": str(data.get("user_id")),
                    "user_name": str(data.get("user_name") or ""),
                    "error": None,
                }
            return {
                "authenticated": False,
                "user_id": "",
                "user_name": "",
                "error": f"掘金账号校验失败（HTTP {response.status_code}）",
            }
        except Exception as exc:  # noqa: BLE001
            return {"authenticated": False, "user_id": "", "user_name": "", "error": safe_error(exc, "掘金账号校验失败")}

    def check_account(self, user_id: str) -> dict[str, Any]:
        configured = session_configured(self.id)
        base = {
            "platform": self.id,
            "name": self.name,
            "authenticated": False,
            "configured": configured,
            "display_name": "",
            "alias": "",
            "blog_title": "稀土掘金",
            "blog_url": "",
            "checked_at": _now(),
            "error": None,
        }
        if not configured:
            base["error"] = "尚未保存掘金登录会话"
            return base
        result = self._api_user()
        uid = result.get("user_id") or ""
        authenticated = bool(result.get("authenticated"))
        identity_mismatch = False
        error = result.get("error")
        if authenticated and uid:
            binding = bind_session_identity(self.id, {"user_id": uid})
            if binding.get("mismatch"):
                authenticated = False
                identity_mismatch = True
                error = "当前登录的掘金账号与已绑定会话不一致，请确认账号后重新导出会话"
        base.update(
            {
                "authenticated": authenticated,
                "identity_mismatch": identity_mismatch,
                "display_name": str(result.get("user_name") or ""),
                "alias": uid,
                "username": uid,
                "blog_url": f"https://juejin.cn/user/{uid}" if uid else "",
                "error": error,
            }
        )
        return base

    def _list_columns(self, juejin_user_id: str) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        seen: set[str] = set()
        cursor = "0"
        with http_client(self.id, referer=_HOME) as client:
            for _ in range(5):
                response = client.post(
                    f"{_API}/content_api/v1/column/self_center_list?aid={_AID}&spider=0",
                    json={"user_id": juejin_user_id, "cursor": cursor, "keyword": "", "limit": 50},
                    headers={"content-type": "application/json"},
                )
                try:
                    payload = response.json() if response.status_code == 200 else {}
                except Exception:  # noqa: BLE001
                    payload = {}
                if payload.get("err_no") not in (0, None):
                    raise PlatformError(
                        f"掘金专栏列表读取失败：{str(payload.get('err_msg') or response.status_code)[:120]}"
                    )
                rows = payload.get("data") or []
                if not isinstance(rows, list):
                    break
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    column = row.get("column") if isinstance(row.get("column"), dict) else row
                    version = row.get("column_version") if isinstance(row.get("column_version"), dict) else {}
                    column_id = str(column.get("column_id") or column.get("id") or "").strip()
                    title = str(version.get("title") or column.get("title") or column.get("name") or "").strip()
                    if not column_id or not title or column_id in seen:
                        continue
                    seen.add(column_id)
                    collected.append(
                        {
                            "id": column_id,
                            "title": title,
                            "path": "",
                            "parent_id": None,
                            "is_leaf": True,
                        }
                    )
                if not payload.get("has_more"):
                    break
                next_cursor = str(payload.get("cursor") or "").strip()
                if not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor
        return collected

    def upload_content_image(self, user_id: str, image_path: str) -> dict[str, Any]:
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise PlatformError("正文图片文件不存在")
        data = path.read_bytes()
        if not data:
            raise PlatformError("正文图片内容为空")
        if len(data) > 10 * 1024 * 1024:
            raise PlatformError("正文图片超过 10MB，未上传")
        mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        with http_client(self.id, referer="https://juejin.cn/") as client:
            url = _juejin_upload_image_bytes(client, data, mime)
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

    def get_options(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        if not session_configured(self.id):
            raise PlatformError("尚未保存掘金登录会话")
        categories = _category_map()
        items = [{"id": display, "title": display, "path": "", "parent_id": None, "is_leaf": True} for display in categories]
        account = self._api_user()
        if not account.get("authenticated"):
            raise PlatformError(str(account.get("error") or "掘金登录状态已失效，请重新登录"))
        columns = self._list_columns(str(account.get("user_id") or ""))
        return {"collections": columns, "article_categories": items, "post_categories": [], "site_categories": []}

    # ---------------- validation ----------------

    def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        title = str(draft.get("title") or "").strip()
        content = str(draft.get("content_md") or "").strip()
        summary = str(draft.get("summary") or "").strip()
        tags = _text_list(draft.get("tags"))
        raw_category = (_text_list(draft.get("categories")) or [""])[0]
        cover = str(draft.get("featured_image") or "").strip()
        if not session_configured(self.id):
            errors.append("尚未保存掘金登录会话")
        if not title or title == "未命名稿件":
            errors.append("标题 title")
        elif len(title) < 5:
            warnings.append("标题少于 5 字，掘金标题通常 5–100 字")
        elif len(title) > 100:
            errors.append("标题不能超过 100 字")
        if not content:
            errors.append("正文 content_md")
        elif len(content) < 800:
            warnings.append("正文少于 800 字，掘金教程建议 3000–6000 字")
        if not summary:
            errors.append("摘要 summary")
        elif len(summary) > 100:
            errors.append("摘要不能超过 100 字")
        elif strict and len(summary) < 10:
            errors.append("摘要至少需要 10 字")
        elif len(summary) < 50:
            warnings.append("摘要少于 50 字，建议 50–80 字")
        if not tags:
            errors.append("标签 tags（至少 2 个）")
        elif len(tags) > 3:
            errors.append("标签最多 3 个")
        elif strict and len(tags) < 2:
            errors.append("标签数量：严格模式要求至少 2 个")
        categories = _category_map()
        columns = _text_list(draft.get("collections"))
        if not raw_category:
            errors.append("分类 categories（例如 后端 / 前端 / AI 编程）")
        elif not _canonical_category(raw_category, categories):
            errors.append("分类不在掘金当前可选分类中：" + "、".join(categories))
        if len(columns) > 3:
            errors.append("专栏 collections 最多 3 个")
        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        topic = str(settings.get("juejin_topic") or "").strip()
        if len(topic) > 60:
            errors.append("创作话题 juejin_topic 不能超过 60 字")
        if str(draft.get("publish_at") or "").strip():
            warnings.append("掘金暂不通过本工作台设置定时发布，publish_at 会被忽略")
        if not cover:
            errors.append("封面 featured_image")
        elif not cover.startswith(("http://", "https://")) and not Path(cover).is_file():
            errors.append("封面图片文件不存在")
        elif cover.startswith(("http://", "https://")) and not _public_host(cover):
            errors.append("封面地址不可访问或指向内网")
        blocked = has_repo_image_links(content)
        if blocked:
            errors.append("正文含代码仓库图床链接：" + "、".join(sorted(set(blocked))))
        message = "；".join(errors) if errors else None
        return {"ok": not errors, "errors": errors, "warnings": warnings, "error": message}

    # ---------------- in-page API helpers ----------------

    def _ensure_home(self, page: Any) -> None:
        if "juejin.cn" not in (page.url or ""):
            page.goto(_HOME, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1500)

    def _api_post_in_page(self, page: Any, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = page.evaluate(
            """async ([u, body]) => {
                const r = await fetch(u, {
                    method: 'POST', credentials: 'include',
                    headers: {'content-type': 'application/json'},
                    body: JSON.stringify(body)
                });
                return {status: r.status, text: await r.text()};
            }""",
            [url, payload],
        )
        try:
            import json

            data = json.loads(result.get("text") or "{}")
        except Exception as exc:  # noqa: BLE001
            raise PlatformError("掘金接口返回非 JSON") from exc
        status = int(result.get("status") or 0)
        if status < 200 or status >= 300 or data.get("err_no") not in (0, None):
            raise PlatformError(f"掘金接口调用失败（{status}）：{str(data.get('err_msg') or '')[:120]}")
        return data

    def _resolve_tag_ids(self, page: Any, names: list[str]) -> dict[str, str]:
        resolved: dict[str, str] = {}
        for name in names[:5]:
            payload = self._api_post_in_page(
                page,
                f"{_API}/tag_api/v1/query_tag_list?aid={_AID}&spider=0",
                {"key_word": name, "cursor": "0", "limit": 10},
            )
            rows = payload.get("data") or []
            exact = ""
            fuzzy = ""
            for row in rows:
                if not isinstance(row, dict):
                    continue
                tag = row.get("tag") if isinstance(row.get("tag"), dict) else row
                tag_name = str(tag.get("tag_name") or tag.get("name") or "").strip()
                tag_id = str(row.get("tag_id") or tag.get("tag_id") or tag.get("id") or "").strip()
                if not tag_id or not tag_id.isdigit():
                    continue
                if tag_name.casefold() == name.casefold():
                    exact = tag_id
                    break
                if not fuzzy and tag_name:
                    fuzzy = tag_id
            hit = exact or fuzzy
            if hit:
                resolved[name] = hit
        missing = [name for name in names[:5] if name not in resolved]
        if missing:
            raise PlatformError("掘金标签未匹配到：" + "、".join(missing))
        return resolved

    def _delete_draft(self, page: Any, draft_id: str) -> None:
        try:
            self._api_post_in_page(
                page,
                f"{_API}/content_api/v1/article_draft/delete?aid={_AID}&spider=0",
                {"draft_id": draft_id},
            )
        except Exception:  # noqa: BLE001
            pass

    # ---------------- publish panel ----------------

    def _panel_text(self, page: Any) -> str:
        try:
            return str(page.locator("body").inner_text(timeout=3000) or "")
        except Exception:  # noqa: BLE001
            return ""

    def _pick_tag(self, page: Any, name: str) -> bool:
        for _ in range(3):
            try:
                opened = page.evaluate(
                    """() => {
                        const rows = [...document.querySelectorAll('.form-item')];
                        for (const r of rows) {
                            const t = (r.innerText || '').trim();
                            if (!t.startsWith('添加标签')) continue;
                            const inp = r.querySelector('input.byte-select__input');
                            if (!inp) continue;
                            if (inp.getBoundingClientRect().width < 5) continue;
                            inp.click();
                            return true;
                        }
                        return false;
                    }"""
                )
                if not opened:
                    page.wait_for_timeout(1500)
                    continue
                page.wait_for_timeout(1000)
                page.keyboard.type(name, delay=85)
                found = False
                for _ in range(14):
                    page.wait_for_timeout(450)
                    found = bool(
                        page.evaluate(
                            """(val) => [...document.querySelectorAll('.byte-select-option')]
                                .filter(e => e.getBoundingClientRect().height > 8)
                                .some(e => (e.innerText || '').trim().includes(val))""",
                            name,
                        )
                    )
                    if found:
                        break
                if not found:
                    continue
                picked = page.evaluate(
                    """(val) => {
                        const opts = [...document.querySelectorAll('.byte-select-option')]
                            .filter(e => e.getBoundingClientRect().height > 8);
                        const target = opts.find(e => (e.innerText || '').trim() === val)
                            || opts.find(e => (e.innerText || '').trim().includes(val));
                        if (!target) return false;
                        target.click();
                        return true;
                    }""",
                    name,
                )
                page.wait_for_timeout(1100)
                if picked:
                    return True
            except Exception:  # noqa: BLE001
                page.wait_for_timeout(1000)
        return False

    def _pick_byte_select(self, page: Any, label_text: str, value: str) -> bool:
        try:
            opened = page.evaluate(
                """(label) => {
                    const rows = [...document.querySelectorAll('.form-item')];
                    for (const r of rows) {
                        const t = (r.innerText || '').trim();
                        if (!t.startsWith(label)) continue;
                        const inp = r.querySelector('input.byte-select__input');
                        if (inp) { inp.click(); return true; }
                    }
                    return false;
                }""",
                label_text,
            )
            if not opened:
                return False
            page.wait_for_timeout(900)
            page.keyboard.type(value, delay=70)
            page.wait_for_timeout(1800)
            picked = page.evaluate(
                """(val) => {
                    const opts = [...document.querySelectorAll('.byte-select-option')]
                        .filter(e => e.getBoundingClientRect().height > 8);
                    if (!opts.length) return false;
                    const target = opts.find(e => (e.innerText || '').trim().includes(val));
                    if (!target) return false;
                    target.click();
                    return true;
                }""",
                value,
            )
            page.wait_for_timeout(1100)
            return bool(picked)
        except Exception:  # noqa: BLE001
            return False

    def _select_topic(self, page: Any, topic: str) -> bool:
        try:
            state = page.evaluate(
                """() => {
                    const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                    const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                    if (!row) return {found: false, tags: []};
                    const tags = [...row.querySelectorAll('.byte-select__tag')]
                        .map(e => (e.innerText || '').trim()).filter(Boolean);
                    return {found: true, tags};
                }"""
            )
            if not state or not state.get("found"):
                return False
            existing = [str(item).strip() for item in (state.get("tags") or [])]
            if topic in existing:
                return True
            if existing:
                page.evaluate(
                    """() => {
                        const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                        const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                        if (!row) return;
                        for (const close of row.querySelectorAll('.byte-tag__close')) close.click();
                    }"""
                )
                page.wait_for_timeout(500)
            opened = page.evaluate(
                """() => {
                    const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                    const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                    if (!row) return false;
                    const inp = row.querySelector('input.byte-select__input');
                    if (!inp) return false;
                    inp.scrollIntoView({block: 'center'});
                    inp.click();
                    return true;
                }"""
            )
            if not opened:
                return False
            page.wait_for_timeout(600)
            page.keyboard.type(topic, delay=60)
            found = False
            for _ in range(16):
                page.wait_for_timeout(450)
                found = bool(
                    page.evaluate(
                        """(val) => [...document.querySelectorAll('.byte-select-option')]
                            .filter(e => e.getBoundingClientRect().height > 8)
                            .some(e => (e.innerText || '').trim() === val)""",
                        topic,
                    )
                )
                if found:
                    break
            if not found:
                # Fall back to a containing match only when it is a single
                # unambiguous suggestion; never silently pick a different topic.
                options = page.evaluate(
                    """() => [...document.querySelectorAll('.byte-select-option')]
                        .filter(e => e.getBoundingClientRect().height > 8)
                        .map(e => (e.innerText || '').trim()).filter(Boolean)"""
                )
                matches = [item for item in (options or []) if topic in str(item)]
                if len(matches) != 1:
                    try:
                        page.keyboard.press("Escape")
                    except Exception:  # noqa: BLE001
                        pass
                    return False
            picked = page.evaluate(
                """(val) => {
                    const opts = [...document.querySelectorAll('.byte-select-option')]
                        .filter(e => e.getBoundingClientRect().height > 8);
                    const target = opts.find(e => (e.innerText || '').trim() === val)
                        || opts.find(e => (e.innerText || '').trim().includes(val));
                    if (!target) return false;
                    target.click();
                    return true;
                }""",
                topic,
            )
            if not picked:
                return False
            page.wait_for_timeout(1000)
            tags = page.evaluate(
                """() => {
                    const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                    const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                    return row ? [...row.querySelectorAll('.byte-select__tag')]
                        .map(e => (e.innerText || '').trim()).filter(Boolean) : [];
                }"""
            )
            return topic in [str(item).strip() for item in (tags or [])]
        except Exception:  # noqa: BLE001
            return False

    def _fill_panel(
        self,
        page: Any,
        draft: dict[str, Any],
        category: str,
        cover_path: Path | None,
    ) -> dict[str, list[str]]:
        filled: list[str] = []
        skipped: list[str] = []
        failed: list[str] = []
        tags = _text_list(draft.get("tags"))
        summary = str(draft.get("summary") or "").strip()
        columns = _text_list(draft.get("collections"))

        # 1) category: explicitly click the requested one, not just trust active.
        try:
            clicked = page.evaluate(
                """(name) => {
                    const items = [...document.querySelectorAll('.category-list .item')];
                    const target = items.find(e => (e.innerText || '').trim() === name);
                    if (!target) return false;
                    target.click();
                    return true;
                }""",
                category,
            )
            page.wait_for_timeout(500)
            active = page.evaluate("() => { const e = document.querySelector('.category-list .item.active'); return e ? (e.innerText||'').trim() : ''; }")
            (filled.append("分类=" + category) if clicked and active == category else failed.append("分类（期望 " + category + "，实际 " + str(active) + "）"))
        except Exception as exc:  # noqa: BLE001
            failed.append("分类（" + safe_error(exc) + "）")

        # 2) tags: API may or may not render chips; verify and fill missing in UI.
        try:
            current = page.evaluate(
                """() => [...document.querySelectorAll('.tag-input .byte-select__tag')]
                    .map(e => (e.innerText || '').trim()).filter(Boolean)"""
            )
            current_set = {str(item).strip().casefold() for item in (current or [])}
            for name in tags[:5]:
                if name.casefold() in current_set:
                    continue
                if self._pick_tag(page, name):
                    filled.append("标签=" + name)
                    current_set.add(name.casefold())
                else:
                    failed.append("标签（没选上 " + name + "）")
            if all(name.casefold() in current_set for name in tags[:5]):
                if not any(item.startswith("标签=") for item in filled):
                    filled.append("标签=" + ",".join(tags[:5]))
        except Exception as exc:  # noqa: BLE001
            failed.append("标签（" + safe_error(exc) + "）")

        # 3) cover: always uploaded through the panel so it lives on Juejin's own host.
        if cover_path is not None:
            try:
                # The cover input is the hidden file input next to the cover
                # preview, not the body image uploader (.file-input multiple).
                file_input = page.locator(".coverselector_container input[type=file]").first
                if file_input.count() == 0:
                    failed.append("文章封面（找不到上传控件）")
                else:
                    file_input.set_input_files(str(cover_path))
                    page.wait_for_timeout(2200)
                    ok = False
                    for _ in range(12):
                        page.wait_for_timeout(700)
                        ok = bool(
                            page.evaluate(
                                r"""() => [...document.querySelectorAll('.publish-popup .coverselector_container img')]
                                    .some(i => i.naturalWidth > 20
                                        && i.getBoundingClientRect().width > 40
                                        && !/add\.[a-f0-9]+\.svg/i.test(i.src)
                                        && !/add_cover/i.test(i.alt || ''))"""
                            )
                        )
                        if ok:
                            break
                    (filled.append("文章封面") if ok else failed.append("文章封面（上传后无预览）"))
            except Exception as exc:  # noqa: BLE001
                failed.append("文章封面（" + safe_error(exc) + "）")
        else:
            failed.append("文章封面（封面文件不可用）")

        # 4) columns (optional, up to 3 in Juejin)
        if columns:
            for column in columns[:3]:
                ok = self._pick_byte_select(page, "收录至专栏", column)
                (filled.append("收录至专栏=" + column) if ok else failed.append("收录至专栏（没选上 " + column + "）"))
        else:
            skipped.append("收录至专栏（未指定）")

        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        topic = str(settings.get("juejin_topic") or "").strip()
        if topic:
            (filled.append("创作话题=" + topic) if self._select_topic(page, topic) else failed.append("创作话题（没选上 " + topic + "）"))

        # 5) summary: verify value, set via native setter if missing.
        try:
            shown = str(page.evaluate("() => { const ta = document.querySelector('textarea.byte-input__textarea'); return ta ? (ta.value||'').trim() : ''; }") or "")
            if shown != summary:
                page.evaluate(
                    """(text) => { const ta = document.querySelector('textarea.byte-input__textarea');
                        if (!ta) return;
                        const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                        setter.call(ta, text);
                        ta.dispatchEvent(new Event('input', {bubbles: true}));
                        ta.dispatchEvent(new Event('change', {bubbles: true}));
                    }""",
                    summary,
                )
                page.wait_for_timeout(700)
                shown = str(page.evaluate("() => { const ta = document.querySelector('textarea.byte-input__textarea'); return ta ? (ta.value||'').trim() : ''; }") or "")
            (filled.append("摘要=" + str(len(summary)) + "字") if shown == summary else failed.append("摘要（回读不一致）"))
        except Exception as exc:  # noqa: BLE001
            failed.append("摘要（" + safe_error(exc) + "）")

        return {"filled": filled, "skipped": skipped, "failed": failed}

    # ---------------- publish ----------------

    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        preflight = self.preflight(draft, user_id, strict=strict)
        if not preflight["ok"]:
            return _failure(draft, preflight["error"] or "发布前检查未通过")
        draft = self.prepare_content(draft)
        title = str(draft.get("title") or "").strip()
        content = str(draft.get("content_md") or "")
        summary = str(draft.get("summary") or "").strip()
        tags = _text_list(draft.get("tags"))
        raw_category = (_text_list(draft.get("categories")) or [""])[0]
        columns = _text_list(draft.get("collections"))
        cover = str(draft.get("featured_image") or "").strip()
        categories = _category_map()
        category = _canonical_category(raw_category, categories)
        if not category:
            return _failure(draft, "分类不在掘金当前可选分类中：" + raw_category)
        warnings: list[str] = []
        uploaded_images: list[dict[str, Any]] = []
        content, image_results, image_warnings = process_content_images(
            content,
            skip_domains=("juejin.cn", "byteimg.com", "bytedanceapi.com"),
            uploader=lambda image: self._upload_local_content_source(user_id, image.src),
        )
        uploaded_images = [item for item in image_results if item.get("ok") and not item.get("skipped")]
        warnings.extend(image_warnings)
        try:
            with tempfile.TemporaryDirectory(prefix="harbor-juejin-cover-") as cover_dir:
                cover_path: Path | None = None
                if cover.startswith(("http://", "https://")):
                    cover_path = _download_cover(cover, Path(cover_dir))
                    if cover_path is None:
                        return _failure(draft, "封面远程地址下载失败，请改用可直接访问的图片 URL")
                else:
                    cover_path = Path(cover)
                    if not cover_path.is_file():
                        return _failure(draft, "封面图片文件不存在")
                with open_page(self.id) as page:
                    self._ensure_home(page)
                    tag_map = self._resolve_tag_ids(page, tags)
                    tag_ids = [tag_map[name] for name in tags if name in tag_map]
                    payload = {
                        "category_id": categories[category],
                        "tag_ids": tag_ids,
                        "link_url": "",
                        "cover_image": "",
                        "title": title,
                        "brief_content": summary[:100],
                        "edit_type": 10,
                        "html_content": "deprecated",
                        "mark_content": content,
                        "theme_ids": [],
                    }
                    created = self._api_post_in_page(
                        page,
                        f"{_API}/content_api/v1/article_draft/create?aid={_AID}&spider=0",
                        payload,
                    )
                    draft_id = str((created.get("data") or {}).get("id") or "")
                    if not draft_id:
                        return _failure(draft, "创建掘金草稿失败：接口未返回草稿 ID")

                    def abort(message: str) -> dict[str, Any]:
                        self._delete_draft(page, draft_id)
                        return _failure(draft, message)

                    editor_url = f"https://juejin.cn/editor/drafts/{draft_id}"
                    page.goto(editor_url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(6000)
                    editor_body = _norm(self._panel_text(page))
                    fragments = _key_fragments(content)
                    if fragments and not any(fragment in editor_body for fragment in fragments):
                        page.wait_for_timeout(3000)
                        editor_body = _norm(self._panel_text(page))
                    if fragments and not any(fragment in editor_body for fragment in fragments):
                        return abort("掘金草稿正文未同步，已删除临时草稿")

                    # The header trigger reads "发布" on a new draft and "更新"
                    # once Juejin autosaves it; both open the same .panel.
                    trigger = page.locator(".publish-popup > button").first
                    if trigger.count() == 0:
                        return abort("找不到掘金发布按钮，已删除临时草稿")
                    trigger.click(timeout=8000)
                    try:
                        page.wait_for_function(
                            """() => { const p = document.querySelector('.publish-popup .panel');
                                if (!p) return false;
                                const r = p.getBoundingClientRect();
                                return getComputedStyle(p).display !== 'none' && r.height > 20; }""",
                            timeout=12000,
                        )
                    except Exception:  # noqa: BLE001
                        return abort("掘金发布面板未打开，已删除临时草稿")
                    page.wait_for_timeout(1500)

                    panel = self._fill_panel(page, draft, category, cover_path)
                    if panel["failed"]:
                        return abort("发布设置未填好，已删除临时草稿：" + "；".join(panel["failed"]))
                    warnings.extend("跳过设置：" + item for item in panel["skipped"])

                    confirm = page.locator(".publish-popup .panel button.ui-btn.primary").filter(has_text=re.compile("确定并")).first
                    if confirm.count() == 0:
                        return abort("找不到掘金发布面板的确认按钮，已删除临时草稿")

                    # Clicking confirm fires POST .../article/publish, whose JSON
                    # carries the published article_id, then the editor lands on
                    # /published ("发布成功"). Watching the response is the most
                    # reliable signal; older builds redirected to /post/<id>.
                    article_id = ""
                    publish_error = ""
                    publish_payload: dict[str, Any] = {}
                    try:
                        with page.expect_response(
                            lambda r: "/content_api/v1/article/publish" in r.url and r.request.method == "POST",
                            timeout=45000,
                        ) as response_info:
                            confirm.click(timeout=8000)
                        response = response_info.value
                        try:
                            publish_payload = response.json()
                        except Exception:  # noqa: BLE001
                            publish_payload = {}
                        if publish_payload.get("err_no") == 0:
                            article_id = str((publish_payload.get("data") or {}).get("article_id") or "")
                        else:
                            publish_error = str(publish_payload.get("err_msg") or "")
                    except Exception:  # noqa: BLE001
                        # Fall back to URL / toast inspection when the response
                        # was not observed (e.g. network replay or UI error).
                        pass

                    captcha = False
                    error_hint = ""
                    deadline = time.time() + 25
                    while not article_id and time.time() < deadline:
                        page.wait_for_timeout(800)
                        current_url = page.url or ""
                        if "/post/" in current_url:
                            candidate = current_url.split("/post/")[-1].split("?")[0].split("/")[0]
                            if candidate:
                                article_id = candidate
                                break
                        body_text = self._panel_text(page)
                        # 2026-12 builds return an empty 200 body for
                        # /article/publish and redirect to /published instead
                        # of /post/<id>; the draft detail endpoint still holds
                        # the real article_id created alongside the draft.
                        if "/published" in current_url or "发布成功" in body_text:
                            try:
                                detail = self._api_post_in_page(
                                    page,
                                    f"{_API}/content_api/v1/article_draft/detail?aid={_AID}&spider=0",
                                    {"draft_id": draft_id},
                                )
                                article_draft = ((detail.get("data") or {}).get("article_draft") or {})
                                candidate = str(article_draft.get("article_id") or "")
                                if candidate and candidate != "0":
                                    article_id = candidate
                                    break
                            except Exception:  # noqa: BLE001 - retry on next poll
                                pass
                        if any(hint in body_text for hint in _CAPTCHA_HINTS):
                            captcha = True
                            break
                        if publish_error:
                            break
                        if not error_hint:
                            error_hint = str(
                                page.evaluate(
                                    """() => [...document.querySelectorAll('[class*=message], [class*=toast], [class*=error-tip]')]
                                        .filter(e => e.getBoundingClientRect().height > 0)
                                        .map(e => (e.innerText || '').trim()).filter(Boolean).slice(-2).join('；')"""
                                )
                                or ""
                            )
                    if not article_id and publish_error:
                        return _failure(
                            draft,
                            f"掘金接口拒绝发布：{publish_error[:120]}；草稿保留在 {editor_url}",
                        )
                    if not article_id:
                        if captcha:
                            return _failure(draft, f"发布被掘金验证码拦截；草稿保留在 {editor_url}")
                        hint = f"（页面提示：{error_hint[:120]}）" if error_hint else ""
                        return _failure(draft, f"掘金发布未取得文章 ID{hint}；草稿保留在 {editor_url}")

                    url = f"https://juejin.cn/post/{article_id}"
                    verification = self._verify_in_page(page, article_id, url, draft)
                    status = "verified" if verification.get("ok") else "verification_failed"
                    if not verification.get("ok"):
                        warnings.append("发布已提交但回读未通过：" + str(verification.get("detail") or ""))
                    return {
                        "ok": status in {"verified", "published"},
                        "status": status,
                        "post_id": article_id,
                        "post_type": "article",
                        "url": url,
                        "edit_url": editor_url,
                        "draft": False,
                        "published": True,
                        "fields": {
                            "title": title,
                            "category": category,
                            "tags": tags,
                            "collections": columns,
                            "summary": summary,
                            "featured_image": cover,
                            "platform_settings": draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {},
                            "settings_filled": panel["filled"],
                        },
                        "uploaded_images": uploaded_images,
                        "warnings": warnings,
                        "verification": verification,
                        "error": None if verification.get("ok") else "发布成功但回读校验未通过",
                    }
        except PlatformError as exc:
            return _failure(draft, str(exc))
        except Exception as exc:  # noqa: BLE001
            return _failure(draft, safe_error(exc, "掘金发布失败"))

    # ---------------- verify ----------------

    def _verify_in_page(self, page: Any, post_id: str, url: str, draft: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {
            "ok": False,
            "url": url,
            "post_id": post_id,
            "title": "",
            "failures": [],
            "detail": "",
        }
        try:
            body = ""
            current = url
            # Newly published Juejin posts can briefly 404 on the CDN edge while
            # the article is being indexed; retry a few times before declaring
            # the page missing. Login redirects are final and not retried.
            for attempt in range(5):
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2600)
                current = page.url or url
                result["url"] = current
                body = str(page.locator("body").inner_text(timeout=10000) or "")
                if any(marker in current.lower() for marker in ("/login", "/passport")):
                    result["detail"] = "文章页被重定向到登录页，回读失败"
                    result["failures"].append(result["detail"])
                    return result
                not_found = "找不到页面" in body or "页面不存在" in body or "/404" in current.lower()
                if not not_found:
                    break
                if attempt < 4:
                    page.wait_for_timeout(3000 * (attempt + 1))
            if "找不到页面" in body or "页面不存在" in body or "/404" in current.lower():
                result["detail"] = "文章页暂时找不到（可能仍在审核或 CDN 尚未刷新）"
                result["failures"].append(result["detail"])
                return result
            if len(body.strip()) < 30:
                result["detail"] = "文章页正文为空或尚未渲染"
                result["failures"].append(result["detail"])
                return result
            title = ""
            if page.locator("h1").count():
                title = str(page.locator("h1").first.inner_text(timeout=5000) or "").strip()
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
            # Do not scan body text for "审核中": the word often appears inside
            # the article itself. A missing/404 page is the only review signal.
            result["ok"] = not result["failures"]
            result["detail"] = "回读通过：标题与正文都对得上" if result["ok"] else "；".join(result["failures"])
        except Exception as exc:  # noqa: BLE001
            result["detail"] = safe_error(exc, "掘金回读失败")
            result["failures"].append(result["detail"])
        return result

    def verify(self, publication: dict[str, Any], user_id: str) -> dict[str, Any]:
        post_id = str(publication.get("post_id") or "").strip()
        if not post_id:
            raise ValueError("这条发布记录没有掘金文章 ID，无法复检")
        url = str(publication.get("url") or "").strip() or f"https://juejin.cn/post/{post_id}"
        draft = {
            "title": publication.get("title") or publication.get("draft_title") or "",
            "content_md": str((publication.get("fields") or {}).get("content_md") or ""),
        }
        if not draft["content_md"]:
            try:
                from app.publishing.store import get_draft

                stored = get_draft(user_id, str(publication.get("draft_id") or ""))
                if stored:
                    draft = {
                        "title": stored.get("title") or draft["title"],
                        "content_md": stored.get("content_md") or "",
                    }
            except Exception:  # noqa: BLE001
                pass
        with open_page(self.id) as page:
            verification = self._verify_in_page(page, post_id, url, draft)
        return {
            "ok": bool(verification.get("ok")),
            "status": "verified" if verification.get("ok") else "verification_failed",
            "verification": verification,
            "error": None if verification.get("ok") else str(verification.get("detail") or "回读校验未通过"),
            "verified_at": _now(),
        }
