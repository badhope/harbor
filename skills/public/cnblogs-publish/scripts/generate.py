#!/usr/bin/env python3
"""Publish and maintain CNBlogs (博客园) articles through the admin API.

The browser editor and the public MetaWeblog endpoint only cover a subset of
CNBlogs fields. This script uses the same account API as the modern editor
(``https://i.cnblogs.com/api/...``) with a saved browser login session, so a
publish can set the title, Markdown body, summary, slug, tags, collections,
personal categories, site category, featured image, AI declaration, visibility,
RSS and homepage options in one call.

The script itself uses only the Python standard library. ``login`` optionally
uses Playwright (sync API) to obtain the session once; every other command
works with plain HTTP and a session file kept outside the repository.
"""

from __future__ import annotations

import argparse
import copy
import getpass
import json
import mimetypes
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

API_BASE = "https://i.cnblogs.com"
UPLOAD_URL = "https://upload.cnblogs.com/v2/images/cors-upload"
LOGIN_URL = "https://account.cnblogs.com/signin?returnUrl=https://i.cnblogs.com/"
MARKDOWN_CATEGORY = "[Markdown]"
TAG_SEPARATORS = (",", "，", ";", "；", "\n")
SLUG_RE = re.compile(r"^~?[A-Za-z0-9_-]{1,150}$")
IMAGE_HOSTS_ALLOWED_SUFFIXES = ("cnblogs.com",)
FORBIDDEN_IMAGE_HOSTS = (
    "raw.githubusercontent.com",
    "gist.githubusercontent.com",
    "raw.gitmirror.com",
    "hub.gitmirror.com",
)
FORBIDDEN_IMAGE_SITE_HOSTS = ("gitee.com", "gitcode.com")
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)
MIN_CANDIDATE_TEXT_CHARS = 300

CONTENT_KEYS = ("content_md", "content", "postBody", "body")
SUMMARY_KEYS = ("summary", "description")
SLUG_KEYS = ("slug", "entry_name", "entryName")
COLLECTION_KEYS = ("collections", "collection_ids", "collectionIds")
CATEGORY_KEYS = ("categories", "category_ids", "categoryIds")
SITE_CATEGORY_KEYS = ("site_category", "siteCategory", "site_category_id", "siteCategoryId")
FEATURED_KEYS = ("featured_image", "featuredImage", "cover_image", "coverImage", "cover")
TYPE_KEYS = ("type", "post_type", "postType")
AIGC_KEYS = ("is_aigc", "isAigc", "aigc")
ACCESS_KEYS = ("access", "access_permission", "accessPermission")
DISPLAY_HOME_KEYS = ("display_on_home", "displayOnHomePage", "blog_home_display")
ALLOW_COMMENTS_KEYS = ("allow_comments", "isAllowComments")
RSS_KEYS = ("rss", "include_in_main_syndication", "includeInMainSyndication")
PINNED_KEYS = ("pinned", "isPinned")
CANDIDATE_KEYS = ("in_site_candidate", "inSiteCandidate", "site_candidate")
SITE_HOME_KEYS = ("in_site_home", "inSiteHome", "site_home")
PASSWORD_KEYS = ("password", "pwd")
PUBLISH_AT_KEYS = ("publish_at", "publishAt")


class CnblogsError(RuntimeError):
    """A user-actionable CNBlogs publishing error."""


class CnblogsApiError(CnblogsError):
    """An HTTP error returned by the CNBlogs admin API."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class SessionFile:
    path: Path
    data: dict[str, Any]

    @property
    def cookies(self) -> list[dict[str, Any]]:
        return [c for c in self.data.get("cookies", []) if isinstance(c, dict) and c.get("name")]


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _first_present(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> tuple[bool, Any]:
    for key in keys:
        if key in mapping:
            return True, mapping[key]
    return False, None


def _parse_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "y", "on", "是", "开启"}:
            return True
        if lowered in {"0", "false", "no", "n", "off", "否", "关闭"}:
            return False
    return default


def _first_nonempty_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _strip_leading_h1(text: str, title: str) -> bool:
    """Return True when the body repeats the title on its first non-empty line."""
    first = _first_nonempty_line(text)
    if not first or not title:
        return False
    plain = re.sub(r"^#{1,6}\s+", "", first).strip().strip("*_`")
    return plain == title.strip().strip("*_`")


def normalize_tags(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = [value]
        for sep in TAG_SEPARATORS:
            parts = [chunk for part in parts for chunk in part.split(sep)]
    elif isinstance(value, (list, tuple, set)):
        parts = [str(item) for item in value]
    else:
        raise ValueError("tags 必须是字符串或字符串数组")
    seen: list[str] = []
    for part in parts:
        tag = part.strip().lstrip("#").strip()
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def _normalize_refs(value: Any) -> list[Any]:
    """Normalize collection/category references while preserving numeric IDs."""
    if value is None:
        return []
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        raw = [value]
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raise ValueError("合集/分类必须是字符串、数字或数组")
    out: list[Any] = []
    for item in raw:
        if isinstance(item, int) and not isinstance(item, bool):
            if item not in out:
                out.append(item)
            continue
        text = str(item).strip()
        if not text:
            continue
        pieces = [text]
        for sep in TAG_SEPARATORS:
            pieces = [chunk for part in pieces for chunk in part.split(sep)]
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            if piece.isdigit():
                piece = int(piece)
            if piece not in out:
                out.append(piece)
    return out


def parse_post_type(value: Any, default: int = 2) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, int) and not isinstance(value, bool):
        if value in (1, 2):
            return value
        raise ValueError("type 只能是 1（随笔）或 2（文章）")
    lowered = _clean(value).lower()
    if lowered in {"2", "article", "articles", "文章"}:
        return 2
    if lowered in {"1", "post", "posts", "随笔", "博文"}:
        return 1
    raise ValueError(f"无法识别文章类型：{value!r}（可用 article/文章 或 post/随笔）")


def parse_access(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, int) and not isinstance(value, bool):
        if value in (0, 8, 268435456):
            return value
        raise ValueError("access 只能是 public(0)、login(8) 或 private(268435456)")
    lowered = _clean(value).lower()
    if lowered in {"0", "public", "公开"}:
        return 0
    if lowered in {"8", "login", "registered", "仅登录用户", "仅登录"}:
        return 8
    if lowered in {"268435456", "private", "onlyme", "只有我", "私密"}:
        return 268435456
    raise ValueError(f"无法识别访问权限：{value!r}")


def default_session_path(environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    explicit = _clean(env.get("CNBLOGS_SESSION_FILE"))
    if explicit:
        return Path(explicit).expanduser()
    harbor_home = _clean(env.get("HARBOR_HOME"))
    if harbor_home:
        return Path(harbor_home).expanduser() / "cnblogs" / "session.json"
    cwd = Path.cwd()
    candidates = [
        cwd / ".harbor" / "cnblogs" / "session.json",
        cwd / "backend" / ".harbor" / "cnblogs" / "session.json",
        Path.home() / ".harbor" / "cnblogs" / "session.json",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    if (cwd / "backend" / ".harbor").is_dir():
        return candidates[1]
    if (cwd / ".harbor").is_dir():
        return candidates[0]
    return candidates[-1]


def save_session(path: str | Path, cookies: list[dict[str, Any]], *, login_name: str = "", source: str = "") -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        pass
    payload = {
        "version": 1,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "login_name": login_name,
        "source": source,
        "cookies": cookies,
    }
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return target


def load_session(path: str | Path) -> SessionFile:
    target = Path(path).expanduser()
    if not target.is_file():
        raise CnblogsError(
            f"未找到博客园登录会话：{target}。请先运行 login 命令（或设置 CNBLOGS_SESSION_FILE 指向有效会话文件）"
        )
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CnblogsError(f"无法读取博客园登录会话 {target}：{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("cookies"), list):
        raise CnblogsError(f"博客园登录会话格式无效：{target}")
    session = SessionFile(target, data)
    if not session.cookies:
        raise CnblogsError(f"博客园登录会话为空：{target}")
    return session


def _host_matches_domain(host: str, domain: str) -> bool:
    host = (host or "").lower()
    domain = (domain or "").lower().lstrip(".")
    if not host or not domain:
        return False
    return host == domain or host.endswith("." + domain)


def cookie_header(cookies: list[dict[str, Any]], host: str, path: str = "/") -> str:
    """Build a Cookie header with RFC-style domain/path matching."""
    matched: list[tuple[int, int, dict[str, Any]]] = []
    for cookie in cookies:
        name = _clean(cookie.get("name"))
        if not name:
            continue
        if not _host_matches_domain(host, _clean(cookie.get("domain"))):
            continue
        cookie_path = _clean(cookie.get("path")) or "/"
        if path and not path.startswith(cookie_path):
            continue
        specificity = len(_clean(cookie.get("domain")).lstrip(".")) + len(cookie_path)
        matched.append((specificity, len(cookie_path), cookie))
    matched.sort(key=lambda item: (item[0], item[1]), reverse=True)
    parts: list[str] = []
    seen_names: set[str] = set()
    for _, _, cookie in matched:
        name = _clean(cookie.get("name"))
        if name in seen_names:
            continue
        seen_names.add(name)
        parts.append(f"{name}={cookie.get('value', '')}")
    return "; ".join(parts)


def xsrf_token(cookies: list[dict[str, Any]], host: str = "i.cnblogs.com") -> str:
    candidates = [
        c for c in cookies if _clean(c.get("name")) == "XSRF-TOKEN" and _host_matches_domain(host, _clean(c.get("domain")))
    ]
    if not candidates:
        candidates = [c for c in cookies if _clean(c.get("name")) == "XSRF-TOKEN"]
    if not candidates:
        return ""
    candidates.sort(key=lambda c: len(_clean(c.get("domain"))), reverse=True)
    return urllib.parse.unquote(_clean(candidates[0].get("value")))


def _urlopen(request: urllib.request.Request, timeout: float = 30.0) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)


def _format_api_error(status: int, text: str) -> CnblogsApiError:
    message = ""
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            errors = data.get("errors")
            if isinstance(errors, list):
                message = "；".join(str(e).strip() for e in errors if str(e).strip())
            elif isinstance(errors, str):
                message = errors.strip()
            message = message or _clean(data.get("message") or data.get("error") or data.get("title"))
    except Exception:
        pass
    if not message:
        plain = re.sub(r"<[^>]+>", " ", text or "")
        message = re.sub(r"\s+", " ", plain).strip()[:240]
    lowered = (text or "").lower()
    if status == 401 or "signin" in lowered or "登录已失效" in message:
        return CnblogsApiError(status, "博客园登录已失效，请重新运行 login 命令")
    return CnblogsApiError(status, f"博客园 API 拒绝请求（HTTP {status}）：{message or '未知错误'}")


class CnblogsSession:
    """Thin client around the CNBlogs admin API using a saved cookie session."""

    def __init__(
        self,
        session: SessionFile | list[dict[str, Any]],
        *,
        api_base: str = API_BASE,
        upload_url: str = UPLOAD_URL,
        timeout: float = 30.0,
    ) -> None:
        if isinstance(session, SessionFile):
            self.session_file: SessionFile | None = session
            self.cookies = session.cookies
            self.login_name = _clean(session.data.get("login_name"))
        else:
            self.session_file = None
            self.cookies = [c for c in session if isinstance(c, dict) and c.get("name")]
            self.login_name = ""
        self.api_base = api_base.rstrip("/")
        self.upload_url = upload_url
        self.timeout = timeout
        self._collections_cache: list[dict[str, Any]] | None = None
        self._site_categories_cache: list[dict[str, Any]] | None = None

    @classmethod
    def from_file(cls, path: str | Path, **kwargs: Any) -> CnblogsSession:
        return cls(load_session(path), **kwargs)

    def _headers(self, method: str, url: str, *, content_type: str | None = None) -> dict[str, str]:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname or ""
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Cookie": cookie_header(self.cookies, host, parsed.path or "/"),
        }
        if content_type:
            headers["Content-Type"] = content_type
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            token = xsrf_token(self.cookies, host if host.endswith("cnblogs.com") else "i.cnblogs.com")
            if token:
                headers["X-XSRF-TOKEN"] = token
            headers["Origin"] = "https://i.cnblogs.com"
            headers["Referer"] = "https://i.cnblogs.com/"
        return headers

    def _request_raw(
        self,
        method: str,
        url: str,
        *,
        data: bytes | None = None,
        content_type: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        headers = self._headers(method, url, content_type=content_type)
        last_error: Exception | None = None
        for attempt in range(3):
            request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
            try:
                return _urlopen(request, timeout=timeout or self.timeout)
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", "replace")
                except Exception:
                    pass
                if exc.code in (502, 503, 504) and attempt < 2:
                    last_error = exc
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise _format_api_error(exc.code, body) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise CnblogsError(f"无法连接博客园：{exc}") from exc
        raise CnblogsError(f"无法连接博客园：{last_error}")

    def request_json(self, method: str, path_or_url: str, payload: Any = None, *, timeout: float | None = None) -> Any:
        url = path_or_url if path_or_url.startswith("http") else f"{self.api_base}{path_or_url}"
        body = None
        content_type = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            content_type = "application/json"
        resp = self._request_raw(method, url, data=body, content_type=content_type, timeout=timeout)
        final_url = _clean(getattr(resp, "geturl", lambda: url)())
        if "account.cnblogs.com" in final_url:
            raise CnblogsError("博客园登录已失效，请重新运行 login 命令")
        raw = resp.read()
        if not raw:
            return None
        text = raw.decode("utf-8", "replace")
        content_type_header = ""
        try:
            content_type_header = resp.headers.get("Content-Type", "")
        except Exception:
            pass
        if "text/html" in content_type_header.lower() or text.lstrip().lower().startswith("<!doctype html"):
            raise CnblogsError("博客园登录已失效或接口返回了登录页，请重新运行 login 命令")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise CnblogsError(f"博客园接口返回了无法解析的内容：{text[:160]}") from exc

    # -- account / metadata -------------------------------------------------

    def get_user(self) -> dict[str, Any]:
        data = self.request_json("GET", "/api/user")
        return data if isinstance(data, dict) else {}

    def get_settings(self) -> dict[str, Any]:
        data = self.request_json("GET", "/api/settings")
        return data if isinstance(data, dict) else {}

    def get_collections(self) -> list[dict[str, Any]]:
        if self._collections_cache is None:
            data = self.request_json("GET", "/api/collections")
            items = data.get("items") if isinstance(data, dict) else []
            self._collections_cache = [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
        return self._collections_cache

    def get_site_categories(self) -> list[dict[str, Any]]:
        if self._site_categories_cache is None:
            data = self.request_json("GET", "/api/category/site")
            nodes = data if isinstance(data, list) else []
            self._site_categories_cache = _flatten_categories(nodes)
        return self._site_categories_cache

    def get_personal_categories(self, post_type: int) -> list[dict[str, Any]]:
        data = self.request_json("GET", f"/api/v2/blog-category-types/{post_type}/categories?parent=")
        nodes = data.get("categories") if isinstance(data, dict) else []
        return _flatten_categories(nodes if isinstance(nodes, list) else [], include_parents=False)

    def get_template(self, post_type: int) -> dict[str, Any]:
        kind = "articles" if post_type == 2 else "posts"
        data = self.request_json("GET", f"/api/{kind}/-1")
        post = data.get("blogPost") if isinstance(data, dict) else None
        if not isinstance(post, dict):
            raise CnblogsError(f"博客园没有返回 {kind} 编辑器模板")
        return post

    def fetch_post(self, post_id: str | int, post_type: int | None = None) -> dict[str, Any]:
        candidates = [post_type] if post_type in (1, 2) else [2, 1]
        last_exc: CnblogsError | None = None
        for candidate in candidates:
            kind = "articles" if candidate == 2 else "posts"
            try:
                data = self.request_json("GET", f"/api/{kind}/{post_id}")
            except CnblogsApiError as exc:
                if exc.status == 404:
                    last_exc = exc
                    continue
                raise
            if isinstance(data, dict) and isinstance(data.get("blogPost"), dict):
                return data
            last_exc = CnblogsError(f"博客园没有返回文章 {post_id}")
        raise last_exc or CnblogsError(f"找不到文章 {post_id}")

    def save_post(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        data = self.request_json("POST", "/api/posts", dict(payload))
        if not isinstance(data, dict) or data.get("id") is None:
            raise CnblogsError("博客园保存接口没有返回文章 id")
        return data

    def delete_post(self, post_id: str | int) -> None:
        self.request_json("DELETE", f"/api/posts/{post_id}")

    def list_posts(self, post_type: int = 2, *, page: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {
                "p": max(page - 1, 0),
                "cid": "",
                "t": post_type,
                "cfg": 0,
                "search": "",
                "orderBy": "",
                "s": "",
                "scid": "",
            }
        )
        data = self.request_json("GET", f"/api/posts/list?{query}")
        items = data.get("postList") if isinstance(data, dict) else []
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, dict)][: max(limit, 0)]

    # -- images -------------------------------------------------------------

    def upload_image(self, file_path: str | Path, *, name: str | None = None, mime: str | None = None) -> dict[str, Any]:
        image_path = Path(file_path)
        try:
            content = image_path.read_bytes()
        except OSError as exc:
            raise CnblogsError(f"无法读取图片 {image_path}：{exc}") from exc
        if not content:
            raise CnblogsError(f"图片文件为空：{image_path}")
        filename = name or image_path.name
        mime_type = mime or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        if not mime_type.startswith("image/"):
            raise ValueError(f"不是图片文件：{filename} ({mime_type})")
        boundary = f"----HarborBoundary{random.getrandbits(64):016x}"
        parts: list[bytes] = []
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
                f"Content-Type: {mime_type}\r\n\r\n"
            ).encode()
            + content
            + b"\r\n"
        )
        for field, value in (("app", "blog"), ("uploadType", "2")):
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{field}"\r\n\r\n'
                    f"{value}\r\n"
                ).encode()
            )
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        resp = self._request_raw(
            "POST",
            self.upload_url,
            data=body,
            content_type=f"multipart/form-data; boundary={boundary}",
            timeout=60,
        )
        text = resp.read().decode("utf-8", "replace")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CnblogsError(f"博客园图片上传返回无法解析：{text[:160]}") from exc
        url = _clean(data.get("imageUrl")) if isinstance(data, dict) else ""
        if not url:
            raise CnblogsError("博客园图片上传没有返回 imageUrl")
        return {
            "ok": True,
            "url": url,
            "image_id": data.get("id"),
            "width": data.get("width"),
            "height": data.get("height"),
            "bytes": len(content),
            "name": filename,
            "mime": mime_type,
        }

    # -- name resolution ----------------------------------------------------

    def resolve_collections(self, values: list[Any]) -> list[int]:
        items = self.get_collections()
        by_title = {_clean(i.get("title")): int(i["id"]) for i in items if i.get("id") is not None}
        ids = {int(i["id"]) for i in items if i.get("id") is not None}
        out: list[int] = []
        for value in values:
            if isinstance(value, int) and not isinstance(value, bool):
                if value not in ids:
                    raise CnblogsError(f"找不到合集 ID：{value}；现有合集：{', '.join(by_title) or '无'}")
                resolved = value
            else:
                text = _clean(value)
                if text.isdigit() and int(text) in ids:
                    resolved = int(text)
                elif text in by_title:
                    resolved = by_title[text]
                else:
                    raise CnblogsError(f"找不到合集：{text}；现有合集：{', '.join(by_title) or '无'}")
            if resolved not in out:
                out.append(resolved)
        return out

    def resolve_categories(self, post_type: int, values: list[Any]) -> list[int]:
        items = self.get_personal_categories(post_type)
        by_title = {_clean(i.get("title")): int(i["id"]) for i in items if i.get("id") is not None}
        ids = {int(i["id"]) for i in items if i.get("id") is not None}
        out: list[int] = []
        for value in values:
            if isinstance(value, int) and not isinstance(value, bool):
                if value not in ids:
                    raise CnblogsError(f"找不到个人分类 ID：{value}；现有分类：{', '.join(by_title) or '无'}")
                resolved = value
            else:
                text = _clean(value)
                if text.isdigit() and int(text) in ids:
                    resolved = int(text)
                elif text in by_title:
                    resolved = by_title[text]
                else:
                    label = "文章" if post_type == 2 else "随笔"
                    raise CnblogsError(f"找不到{label}个人分类：{text}；现有分类：{', '.join(by_title) or '无'}")
            if resolved not in out:
                out.append(resolved)
        return out

    def resolve_site_category(self, value: Any) -> int:
        items = self.get_site_categories()
        by_id = {int(i["id"]): i for i in items if i.get("id") is not None}
        if isinstance(value, int) and not isinstance(value, bool):
            if value not in by_id:
                raise CnblogsError(f"找不到网站分类 ID：{value}")
            return value
        text = _clean(value)
        if text.isdigit() and int(text) in by_id:
            return int(text)
        matches = [i for i in items if _clean(i.get("title")) == text or _clean(i.get("path")) == text]
        if not matches:
            sample = "、".join(_clean(i.get("path")) for i in items[:20])
            raise CnblogsError(f"找不到网站分类：{text}。可用示例：{sample}")
        if len(matches) > 1:
            paths = "、".join(_clean(i.get("path")) for i in matches)
            raise CnblogsError(f"网站分类重名：{text}，请改用 ID 或完整路径：{paths}")
        return int(matches[0]["id"])


def _flatten_categories(nodes: list[dict[str, Any]], *, include_parents: bool = True, parent_path: str = "") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        if node_id is None:
            node_id = node.get("categoryId")
        title = _clean(node.get("title"))
        path = f"{parent_path}/{title}" if parent_path else title
        children = node.get("children") or []
        is_leaf = not isinstance(children, list) or not children
        if include_parents or is_leaf:
            out.append(
                {
                    "id": node_id,
                    "title": title,
                    "path": path,
                    "parent_id": node.get("parentId"),
                    "is_leaf": is_leaf,
                }
            )
        out.extend(_flatten_categories(children if isinstance(children, list) else [], include_parents=include_parents, parent_path=path))
    return out


def _spec_from_post(post: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": post.get("id"),
        "title": _clean(post.get("title")),
        "content_md": post.get("postBody") or "",
        "summary": _clean(post.get("description")),
        "slug": _clean(post.get("entryName")),
        "tags": normalize_tags(post.get("tags")),
        "collections": _normalize_refs(post.get("collectionIds")),
        "categories": _normalize_refs(post.get("categoryIds")),
        "site_category": post.get("siteCategoryId"),
        "featured_image": _clean(post.get("featuredImage")),
        "post_type": int(post.get("postType") or 2),
        "is_aigc": bool(post.get("isAigc")),
        "access": parse_access(post.get("accessPermission"), 0),
        "display_on_home": bool(post.get("displayOnHomePage")),
        "allow_comments": bool(post.get("isAllowComments")),
        "rss": bool(post.get("includeInMainSyndication")),
        "pinned": bool(post.get("isPinned")),
        "in_site_candidate": bool(post.get("inSiteCandidate")),
        "in_site_home": bool(post.get("inSiteHome")),
        "password": post.get("password") or "",
        "publish_at": post.get("publishAt"),
        "_base_dir": None,
        "_source_keys": set(),
    }


def _new_spec() -> dict[str, Any]:
    return {
        "id": None,
        "title": "",
        "content_md": "",
        "summary": "",
        "slug": "",
        "tags": [],
        "collections": [],
        "categories": [],
        "site_category": None,
        "featured_image": "",
        "post_type": 2,
        "is_aigc": True,
        "access": 0,
        "display_on_home": True,
        "allow_comments": True,
        "rss": True,
        "pinned": False,
        "in_site_candidate": False,
        "in_site_home": False,
        "password": "",
        "publish_at": None,
        "_base_dir": None,
        "_source_keys": set(),
    }


def apply_article_overrides(spec: dict[str, Any], article: Mapping[str, Any]) -> None:
    """Overlay only fields explicitly present in *article* onto *spec*."""
    present = spec.setdefault("_source_keys", set())
    found, value = _first_present(article, ("title",))
    if found:
        spec["title"] = _clean(value)
        present.add("title")
    found, value = _first_present(article, CONTENT_KEYS)
    if found:
        spec["content_md"] = "" if value is None else str(value)
        present.add("content_md")
    found, value = _first_present(article, SUMMARY_KEYS)
    if found:
        spec["summary"] = _clean(value)
        present.add("summary")
    found, value = _first_present(article, SLUG_KEYS)
    if found:
        spec["slug"] = _clean(value)
        present.add("slug")
    found, value = _first_present(article, ("tags",))
    if found:
        spec["tags"] = normalize_tags(value)
        present.add("tags")
    found, value = _first_present(article, COLLECTION_KEYS)
    if found:
        spec["collections"] = _normalize_refs(value)
        present.add("collections")
    found, value = _first_present(article, CATEGORY_KEYS)
    if found:
        spec["categories"] = _normalize_refs(value)
        present.add("categories")
    found, value = _first_present(article, SITE_CATEGORY_KEYS)
    if found:
        spec["site_category"] = None if value in (None, "") else value
        present.add("site_category")
    found, value = _first_present(article, FEATURED_KEYS)
    if found:
        spec["featured_image"] = _clean(value)
        present.add("featured_image")
    found, value = _first_present(article, TYPE_KEYS)
    if found:
        spec["post_type"] = parse_post_type(value, default=spec.get("post_type", 2))
        present.add("post_type")
    found, value = _first_present(article, AIGC_KEYS)
    if found:
        spec["is_aigc"] = _parse_bool(value, spec.get("is_aigc", True))
        present.add("is_aigc")
    found, value = _first_present(article, ACCESS_KEYS)
    if found:
        spec["access"] = parse_access(value, spec.get("access", 0))
        present.add("access")
    found, value = _first_present(article, DISPLAY_HOME_KEYS)
    if found:
        spec["display_on_home"] = _parse_bool(value, True)
        present.add("display_on_home")
    found, value = _first_present(article, ALLOW_COMMENTS_KEYS)
    if found:
        spec["allow_comments"] = _parse_bool(value, True)
        present.add("allow_comments")
    found, value = _first_present(article, RSS_KEYS)
    if found:
        spec["rss"] = _parse_bool(value, True)
        present.add("rss")
    found, value = _first_present(article, PINNED_KEYS)
    if found:
        spec["pinned"] = _parse_bool(value, False)
        present.add("pinned")
    found, value = _first_present(article, CANDIDATE_KEYS)
    if found:
        spec["in_site_candidate"] = _parse_bool(value, False)
        present.add("in_site_candidate")
    found, value = _first_present(article, SITE_HOME_KEYS)
    if found:
        spec["in_site_home"] = _parse_bool(value, False)
        present.add("in_site_home")
    found, value = _first_present(article, PASSWORD_KEYS)
    if found:
        spec["password"] = _clean(value)
        present.add("password")
    found, value = _first_present(article, PUBLISH_AT_KEYS)
    if found:
        spec["publish_at"] = _clean(value) or None
        present.add("publish_at")


def _markdown_image_sources(content: str) -> list[str]:
    sources: list[str] = []
    for match in re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", content):
        raw = match.group(1).strip()
        dest = raw.split()[0].strip().strip("<>") if raw else ""
        if dest:
            sources.append(dest)
    for match in re.finditer(r"<img\b[^>]*\bsrc\s*=\s*['\"]([^'\"]+)['\"]", content, re.IGNORECASE):
        if match.group(1):
            sources.append(match.group(1).strip())
    return list(dict.fromkeys(sources))


def _forbidden_image_source(source: str) -> bool:
    parsed = urllib.parse.urlparse(source)
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if host in FORBIDDEN_IMAGE_HOSTS:
        return True
    if host in FORBIDDEN_IMAGE_SITE_HOSTS:
        path = parsed.path.lower()
        return "raw" in path or "blob" in path or "images" in path or path.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))
    return False


def _is_cnblogs_image_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        return False
    return any(host == suffix or host.endswith("." + suffix) for suffix in IMAGE_HOSTS_ALLOWED_SUFFIXES)


def _host_is_cnblogs(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (host == "cnblogs.com" or host.endswith(".cnblogs.com"))


def _content_text_length(content: str) -> int:
    without_images = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", content)
    without_html = re.sub(r"<img\b[^>]*>", "", without_images, flags=re.IGNORECASE)
    return len(re.sub(r"\s+", "", without_html))


def _validate_spec(spec: dict[str, Any], *, strict: bool, dry_run: bool = False) -> list[str]:
    warnings: list[str] = []
    title = _clean(spec.get("title"))
    content = spec.get("content_md") or ""
    if not title:
        raise ValueError("文章缺少 title")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("文章缺少 content_md 或 content")

    if _strip_leading_h1(content, title):
        raise CnblogsError("正文首行重复了标题；博客园 SOP 禁止在正文第一行再写 H1，请删除首行标题")

    images = _markdown_image_sources(content)
    featured = _clean(spec.get("featured_image"))
    for source in images + ([featured] if featured else []):
        if _forbidden_image_source(source):
            raise CnblogsError(f"禁止使用代码仓库作为图床：{source}。请先上传到博客园图床并替换链接")

    slug = _clean(spec.get("slug"))
    if slug and not SLUG_RE.fullmatch(slug):
        raise CnblogsError("slug 只允许字母、数字、_、-，长度不超过 150；以 ~ 开头可生成不带 PostId 的地址")

    post_type = int(spec.get("post_type") or 2)
    if post_type == 2:
        if spec.get("in_site_candidate") or spec.get("in_site_home") or spec.get("site_category"):
            raise CnblogsError(
                "博客园限制：文章（postType=2）不能投稿到首页候选区/原创精品，也不能设置网站分类。"
                "请关闭这些字段保持“文章”形态；如确需按 SOP 获取首页候选曝光，请显式使用 --type post（随笔）"
            )
    if spec.get("access", 0) != 0 and (spec.get("site_category") or spec.get("in_site_candidate") or spec.get("in_site_home")):
        raise CnblogsError("非公开文章不能设置网站分类或投稿首页候选区")

    if spec.get("in_site_candidate") and not spec.get("display_on_home"):
        raise CnblogsError("投稿到网站首页候选区要求同时开启 display_on_home（博客主页显示）")

    if strict:
        missing: list[str] = []
        if not _clean(spec.get("summary")):
            missing.append("摘要 summary")
        if not slug:
            missing.append("slug")
        tags = spec.get("tags") or []
        if not (6 <= len(tags) <= 10):
            missing.append("标签 tags（SOP 要求 8 个左右，严格校验按 6-10 个）")
        if not spec.get("collections"):
            missing.append("合集 collections")
        if not featured:
            missing.append("题图 featured_image")
        if not spec.get("is_aigc"):
            missing.append("is_aigc=true（AI 生成内容声明）")
        if not spec.get("allow_comments"):
            missing.append("允许评论 allow_comments=true")
        if not spec.get("rss"):
            missing.append("RSS rss=true")
        if not spec.get("display_on_home"):
            missing.append("博客主页显示 display_on_home=true")
        if len(images) < 2:
            missing.append("正文至少 2 张图片")
        if post_type == 1:
            if not spec.get("site_category"):
                missing.append("网站分类 site_category")
            if not spec.get("in_site_candidate"):
                missing.append("首页候选区 in_site_candidate=true")
            if _content_text_length(content) < MIN_CANDIDATE_TEXT_CHARS:
                missing.append(f"投稿候选区正文至少约 {MIN_CANDIDATE_TEXT_CHARS} 字（不含图片）")
        if featured and not dry_run and not _is_cnblogs_image_url(featured):
            missing.append("题图必须使用博客园图床 URL")
        if post_type == 2:
            warnings.append("当前为文章形态：博客园不允许文章投稿首页候选区/设置网站分类；如需该曝光请显式 --type post")
        if missing:
            raise CnblogsError("SOP 严格校验未通过：" + "；".join(missing))
    else:
        if not _clean(spec.get("summary")):
            warnings.append("未设置摘要 summary")
        if not slug:
            warnings.append("未设置 slug")
        if not spec.get("tags"):
            warnings.append("未设置 tags")
        if not spec.get("collections"):
            warnings.append("未设置合集 collections")
        if not featured:
            warnings.append("未设置题图 featured_image")
        if len(images) < 2:
            warnings.append(f"正文图片 {len(images)} 张，SOP 要求至少 2 张")
        if featured and re.match(r"^(?:https?:)?//", featured, re.IGNORECASE) and not _is_cnblogs_image_url(featured):
            warnings.append(f"题图不是博客园图床地址：{featured}")
        if spec.get("in_site_candidate") and _content_text_length(content) < MIN_CANDIDATE_TEXT_CHARS:
            warnings.append("投稿候选区但正文较短，博客园可能拒绝")
    return warnings


def _materialize_images(
    session: CnblogsSession | None,
    spec: dict[str, Any],
    *,
    dry_run: bool,
    upload_local_images: bool,
    warnings: list[str],
) -> list[dict[str, Any]]:
    """Upload local Markdown/HTML images and a local cover, replacing paths with CNBlogs URLs."""
    uploaded: list[dict[str, Any]] = []
    base_dir: Path | None = spec.get("_base_dir")
    content = spec.get("content_md") or ""
    sources = _markdown_image_sources(content)
    for source in sources:
        if re.match(r"^(?:https?:)?//|^data:|^#", source, re.IGNORECASE):
            continue
        local = Path(urllib.parse.unquote(source))
        if not local.is_absolute():
            local = (base_dir or Path.cwd()) / local
        if not local.is_file():
            raise CnblogsError(f"正文引用的本地图片不存在：{source}")
        if dry_run:
            warnings.append(f"dry-run 未上传本地图片：{source}")
            continue
        if not upload_local_images:
            warnings.append(f"未上传本地图片（--no-upload-local-images）：{source}")
            continue
        if session is None:
            raise CnblogsError("上传本地图片需要有效的博客园登录会话")
        result = session.upload_image(local)
        url = result["url"]
        uploaded.append({"source": source, "url": url, "bytes": result.get("bytes")})
        content = content.replace(source, url)
    spec["content_md"] = content

    featured = _clean(spec.get("featured_image"))
    if featured and not re.match(r"^(?:https?:)?//|^data:", featured, re.IGNORECASE):
        local = Path(urllib.parse.unquote(featured))
        if not local.is_absolute():
            local = (base_dir or Path.cwd()) / local
        if not local.is_file():
            raise CnblogsError(f"题图文件不存在：{featured}")
        if dry_run:
            warnings.append(f"dry-run 未上传本地题图：{featured}")
        elif upload_local_images:
            if session is None:
                raise CnblogsError("上传本地题图需要有效的博客园登录会话")
            result = session.upload_image(local)
            uploaded.append({"source": featured, "url": result["url"], "bytes": result.get("bytes")})
            spec["featured_image"] = result["url"]
        else:
            warnings.append(f"未上传本地题图（--no-upload-local-images）：{featured}")
    return uploaded


def _dedupe_warnings(warnings: list[str]) -> list[str]:
    out: list[str] = []
    for warning in warnings:
        if warning and warning not in out:
            out.append(warning)
    return out


def _resolve_ids(session: CnblogsSession | None, spec: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    if dry_run or session is None:
        collections = [i if isinstance(i, int) else i for i in spec.get("collections", [])]
        categories = [i if isinstance(i, int) else i for i in spec.get("categories", [])]
        site_category = spec.get("site_category")
        if isinstance(site_category, str) and site_category.isdigit():
            site_category = int(site_category)
        return {"collection_ids": collections, "category_ids": categories, "site_category_id": site_category}
    collections = session.resolve_collections(_normalize_refs(spec.get("collections")))
    categories = session.resolve_categories(int(spec.get("post_type") or 2), _normalize_refs(spec.get("categories")))
    site_value = spec.get("site_category")
    site_category_id = session.resolve_site_category(site_value) if site_value not in (None, "") else None
    return {"collection_ids": collections, "category_ids": categories, "site_category_id": site_category_id}


def build_post_payload(
    template: Mapping[str, Any],
    spec: Mapping[str, Any],
    *,
    draft: bool,
    resolved: Mapping[str, Any],
    warnings: list[str],
) -> dict[str, Any]:
    payload = copy.deepcopy(dict(template))
    post_type = int(spec.get("post_type") or 2)
    payload.update(
        {
            "id": spec.get("id") if spec.get("id") is not None else template.get("id"),
            "postType": post_type,
            "accessPermission": int(spec.get("access") or 0),
            "title": _clean(spec.get("title")),
            "postBody": spec.get("content_md") or "",
            "categoryIds": list(resolved.get("category_ids") or []),
            "categories": None,
            "collectionIds": list(resolved.get("collection_ids") or []),
            "isPublished": not draft,
            "displayOnHomePage": bool(spec.get("display_on_home")),
            "isAllowComments": bool(spec.get("allow_comments")),
            "includeInMainSyndication": bool(spec.get("rss")),
            "isPinned": bool(spec.get("pinned")),
            "entryName": _clean(spec.get("slug")) or None,
            "description": _clean(spec.get("summary")) or None,
            "featuredImage": _clean(spec.get("featured_image")) or None,
            "tags": list(spec.get("tags") or []),
            "password": _clean(spec.get("password")) or None,
            "publishAt": spec.get("publish_at") or None,
            "isMarkdown": True,
            "isDraft": draft,
            "isAigc": bool(spec.get("is_aigc")),
            "changePostType": False,
        }
    )

    wants_candidate = bool(spec.get("in_site_candidate"))
    wants_home = bool(spec.get("in_site_home"))
    wants_site_category = resolved.get("site_category_id")
    if post_type == 1 and not draft:
        payload["inSiteCandidate"] = wants_candidate
        payload["inSiteHome"] = wants_home
        payload["siteCategoryId"] = wants_site_category
    else:
        payload["inSiteCandidate"] = False
        payload["inSiteHome"] = False
        payload["siteCategoryId"] = None
        if draft and (wants_candidate or wants_home or wants_site_category):
            warnings.append("草稿不会保存首页候选/网站分类设置；发布时请去掉 --draft 重新提交")
    return payload


def _save_with_fallback(
    session: CnblogsSession,
    payload: dict[str, Any],
    *,
    strict: bool,
    warnings: list[str],
) -> dict[str, Any]:
    try:
        return session.save_post(payload)
    except CnblogsApiError as exc:
        message = str(exc)
        if not strict and payload.get("inSiteCandidate") and ("候选" in message or "文字少" in message):
            warnings.append(f"首页候选设置被博客园拒绝（{message}），已回退为不投候选发布")
            retry = dict(payload)
            retry["inSiteCandidate"] = False
            try:
                return session.save_post(retry)
            except CnblogsApiError as exc2:
                if "候选" in str(exc2) or "文字少" in str(exc2):
                    warnings.append(f"首页候选回退后仍被拒绝（{exc2}）")
                    retry["inSiteHome"] = False
                    return session.save_post(retry)
                raise
        if not strict and payload.get("inSiteHome") and ("精品" in message or "首页" in message):
            warnings.append(f"首页原创精品投稿被拒绝（{message}），已回退为不投原创精品发布")
            retry = dict(payload)
            retry["inSiteHome"] = False
            return session.save_post(retry)
        raise


def _public_get(url: str, timeout: float = 20.0) -> tuple[int, str, str]:
    if not _host_is_cnblogs(url):
        raise CnblogsError(f"拒绝访问非博客园地址：{url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
    try:
        with _urlopen(request, timeout=timeout) as resp:
            raw = resp.read()
            return int(getattr(resp, "status", 200) or 200), raw.decode("utf-8", "replace"), _clean(resp.geturl())
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return int(exc.code), body, url


def _public_get_with_retry(url: str, *, attempts: int = 4, delay: float = 1.5) -> tuple[int, str, str]:
    """Newly published pages can briefly return 404 while the public cache catches up."""
    last: tuple[int, str, str] = (0, "", url)
    for attempt in range(max(attempts, 1)):
        last = _public_get(url)
        if last[0] == 200:
            return last
        if last[0] in (404, 429, 502, 503, 504) and attempt < attempts - 1:
            time.sleep(delay)
            continue
        return last
    return last


def _image_http_ok(url: str, timeout: float = 15.0) -> tuple[bool, str]:
    if not _host_is_cnblogs(url):
        return False, "非博客园图床地址"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*,*/*"})
    try:
        with _urlopen(request, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            content_type = ""
            try:
                content_type = resp.headers.get("Content-Type", "")
            except Exception:
                pass
            data = resp.read(64)
            if status != 200 or not content_type.lower().startswith("image/"):
                return False, f"HTTP {status} {content_type or 'unknown content-type'}"
            return bool(data), ""
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, str(exc)


def _extract_og_image(html: str) -> str:
    for match in re.finditer(r"<meta\b[^>]*>", html, re.IGNORECASE):
        block = match.group(0)
        if re.search(r"""(?:property|name)\s*=\s*["']og:image["']""", block, re.IGNORECASE):
            content = re.search(r"""content\s*=\s*["']([^"']+)["']""", block, re.IGNORECASE)
            if content:
                return content.group(1)
    return ""


def _normalize_public_url(url: str) -> str:
    value = (url or "").strip().replace("&amp;", "&")
    if value.startswith("//"):
        value = "https:" + value
    return value


def _extract_cnblogs_body_images(html: str) -> list[str]:
    sources = re.findall(r"""<img\b[^>]*\bsrc\s*=\s*["']([^"']+)["']""", html, re.IGNORECASE)
    out: list[str] = []
    for raw in sources:
        source = _normalize_public_url(raw)
        if "cnblogs.com/blog/" in source or "images.cnblogs.com/cnblogs_com" in source:
            if source not in out:
                out.append(source)
    return out


def _browser_images(url: str) -> list[dict[str, Any]]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise CnblogsError("未安装 Playwright，无法执行浏览器图片检查；去掉 --browser 重试或安装 browser extra") from exc
    executable = _find_chrome_executable()
    proxy_url = _clean(os.getenv("CNBLOGS_PROXY") or os.getenv("HTTPS_PROXY") or os.getenv("https_proxy"))
    with sync_playwright() as p:
        kwargs: dict[str, Any] = {
            "headless": True,
            "args": ["--no-sandbox", "--disable-gpu", "--ignore-certificate-errors"],
        }
        if executable:
            kwargs["executable_path"] = str(executable)
        if proxy_url:
            kwargs["proxy"] = {"server": proxy_url}
        browser = p.chromium.launch(**kwargs)
        try:
            context = browser.new_context(
                viewport={"width": 1366, "height": 900}, locale="zh-CN", ignore_https_errors=True
            )
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(1500)
            return page.evaluate(
                """() => [...document.querySelectorAll('#cnblogs_post_body img')].map(img => ({
                    src: img.currentSrc || img.src,
                    naturalWidth: img.naturalWidth,
                    naturalHeight: img.naturalHeight,
                    complete: img.complete,
                }))"""
            )
        finally:
            browser.close()


def verify_post(
    session: CnblogsSession,
    post_id: str | int,
    *,
    post_type: int | None = None,
    strict: bool = False,
    browser: bool = False,
) -> dict[str, Any]:
    data = session.fetch_post(post_id, post_type)
    post = data.get("blogPost") if isinstance(data, dict) else None
    if not isinstance(post, dict):
        raise CnblogsError(f"博客园没有返回文章 {post_id} 的详情")
    pt = int(post.get("postType") or 2)
    url = _clean(post.get("url"))
    result: dict[str, Any] = {
        "ok": True,
        "post_id": post.get("id") or post_id,
        "post_type": "article" if pt == 2 else "post",
        "post_type_id": pt,
        "url": url,
        "checks": {},
        "failures": [],
        "notes": [],
    }

    def check(name: str, passed: bool, detail: str = "", *, required: bool = True) -> None:
        record: dict[str, Any] = {"ok": bool(passed), "detail": "" if passed else detail}
        if not required:
            record["required"] = False
        result["checks"][name] = record
        if required and not passed:
            result["failures"].append(f"{name}: {detail}" if detail else name)

    check("published", bool(post.get("isPublished")) and not bool(post.get("isDraft")), "文章必须已公开发布")
    check("public_access", int(post.get("accessPermission") or 0) == 0, "访问权限必须为公开")
    body_text = str(post.get("postBody") or "")
    title_text = _clean(post.get("title"))
    check("markdown_body", bool(body_text.strip()), "正文不能为空")
    check("no_leading_title", not _strip_leading_h1(body_text, title_text), "正文第一行重复了标题")
    if pt == 1 and strict:
        check("site_category", post.get("siteCategoryId") is not None, "随笔需设置网站分类")
        check("site_home_candidate", bool(post.get("inSiteCandidate")), "随笔需投稿至首页候选区")
    elif pt == 2 and strict:
        result["checks"]["site_home_candidate"] = {
            "ok": None,
            "skipped": True,
            "detail": "文章形态不支持投稿首页候选区/网站分类；需要该曝光请显式使用 --type post",
        }
        result["notes"].append("文章形态不支持投稿首页候选区/网站分类")
    if strict:
        check("summary", bool(_clean(post.get("description"))), "缺少摘要")
        slug = _clean(post.get("entryName"))
        check("slug", bool(slug and SLUG_RE.fullmatch(slug)), f"slug 无效：{slug or '空'}")
        tags = normalize_tags(post.get("tags"))
        check("tags", 6 <= len(tags) <= 10, f"标签数量 {len(tags)}，SOP 要求 6-10 个")
        check("collections", bool(post.get("collectionIds")), "缺少合集")
        featured = _clean(post.get("featuredImage"))
        check("featured_image", bool(featured) and _is_cnblogs_image_url(featured), "缺少题图或不是博客园图床")
        check("is_aigc", bool(post.get("isAigc")), "isAigc 应为 true")
        check("display_on_home", bool(post.get("displayOnHomePage")), "博客主页显示应为 true（否则不能投稿）")
        check("allow_comments", bool(post.get("isAllowComments")), "允许评论应为 true")
        check("rss", bool(post.get("includeInMainSyndication")), "RSS 聚合应为 true")

    content = str(post.get("postBody") or "")
    content_sources = _markdown_image_sources(content)
    forbidden = [s for s in content_sources if _forbidden_image_source(s)]
    check("no_repo_image_links", not forbidden, "存在代码仓库图床链接：" + ", ".join(forbidden))
    non_cnblogs = [s for s in content_sources if re.match(r"^https?://", s) and not _is_cnblogs_image_url(s)]
    check("images_on_cnblogs", not non_cnblogs, "正文存在非博客园图床图片：" + ", ".join(non_cnblogs), required=strict)
    if strict:
        check("content_images", len(content_sources) >= 2, f"正文图片 {len(content_sources)} 张，SOP 要求至少 2 张")

    if not url:
        check("public_url", False, "文章详情没有公开 url")
        html = ""
    else:
        try:
            status, html, final_url = _public_get_with_retry(url)
            check("public_url", status == 200, f"公开页 HTTP {status} {final_url}")
        except Exception as exc:
            check("public_url", False, str(exc))
            html = ""
    if html:
        title = _clean(post.get("title"))
        check("public_title", title in html, "公开页中未找到文章标题")
        featured = _clean(post.get("featuredImage"))
        if featured:
            og_image = _extract_og_image(html)
            check("og_image", og_image == featured, f"og:image 为 {og_image or '空'}，题图为 {featured}")
        public_images = _extract_cnblogs_body_images(html)
        check("public_body_images", not content_sources or bool(public_images), "公开页未检测到正文图片")
        normalized_public = {_normalize_public_url(item) for item in public_images}
        normalized_content = [_normalize_public_url(item) for item in content_sources if re.match(r"^(?:https?:)?//", item)]
        missing_on_page = [item for item in normalized_content if item not in normalized_public]
        check(
            "content_images_on_page",
            not missing_on_page,
            "公开页缺少正文图片：" + "；".join(missing_on_page),
            required=strict,
        )
        failed_images: list[str] = []
        checked_images = list(dict.fromkeys(public_images + normalized_content))
        for image_url in checked_images[:30]:
            if not _is_cnblogs_image_url(image_url):
                failed_images.append(f"{image_url}(非博客园图床)")
                continue
            ok, detail = _image_http_ok(image_url)
            if not ok:
                failed_images.append(f"{image_url}({detail})")
        check("images_http", not failed_images, "图片不可访问：" + "；".join(failed_images))
    if browser and url:
        try:
            browser_result = _browser_images(url)
            broken = [i for i in browser_result if not i.get("complete") or int(i.get("naturalWidth") or 0) <= 0]
            result["browser_images"] = browser_result
            check("images_natural_width", not broken, f"{len(broken)} 张图片 naturalWidth 为 0")
        except Exception as exc:
            check("images_natural_width", False, str(exc))

    result["ok"] = not result["failures"]
    return result


def _find_chrome_executable() -> Path | None:
    explicit = _clean(os.getenv("CNBLOGS_CHROME_PATH"))
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return p
    candidates: list[Path] = []
    cache = Path.home() / ".cache" / "ms-playwright"
    if cache.is_dir():
        candidates.extend(sorted(cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
        candidates.extend(sorted(cache.glob("chromium-*/chrome-linux/chrome"), reverse=True))
    for raw in (
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        candidates.append(Path(raw))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _human_move(page: Any, target_x: float, target_y: float, state: dict[str, Any]) -> None:
    width, height = page.evaluate("[window.innerWidth, window.innerHeight]")
    if "x" not in state:
        state["x"] = width * random.uniform(0.35, 0.65)
        state["y"] = height * random.uniform(0.35, 0.65)
        page.mouse.move(state["x"], state["y"])
        time.sleep(random.uniform(0.04, 0.09))
    start_x, start_y = state["x"], state["y"]
    dx, dy = target_x - start_x, target_y - start_y
    distance = (dx * dx + dy * dy) ** 0.5
    if distance >= 2:
        nx, ny = -dy / distance, dx / distance
        c1 = (
            start_x + dx * 0.3 + nx * random.uniform(-0.15, 0.15) * distance,
            start_y + dy * 0.3 + ny * random.uniform(-0.15, 0.15) * distance,
        )
        c2 = (
            start_x + dx * 0.7 + nx * random.uniform(-0.1, 0.1) * distance,
            start_y + dy * 0.7 + ny * random.uniform(-0.1, 0.1) * distance,
        )
        steps = max(22, min(55, int(distance / 8) + random.randint(10, 18)))
        for i in range(1, steps + 1):
            t = i / steps
            eased = t * t * (3 - 2 * t)
            inv = 1 - eased
            bx = inv**3 * start_x + 3 * inv**2 * eased * c1[0] + 3 * inv * eased**2 * c2[0] + eased**3 * target_x
            by = inv**3 * start_y + 3 * inv**2 * eased * c1[1] + 3 * inv * eased**2 * c2[1] + eased**3 * target_y
            tremor = max(0.25, 1.6 * (1 - 0.7 * t))
            page.mouse.move(bx + nx * random.uniform(-tremor, tremor), by + ny * random.uniform(-tremor, tremor))
            time.sleep(random.uniform(0.006, 0.015))
    for _ in range(2):
        page.mouse.move(target_x + random.uniform(-1, 1), target_y + random.uniform(-1, 1))
        time.sleep(random.uniform(0.02, 0.045))
    page.mouse.move(target_x, target_y)
    time.sleep(random.uniform(0.03, 0.06))
    state["x"], state["y"] = target_x, target_y


def _human_click(page: Any, locator: Any, state: dict[str, Any]) -> None:
    box = locator.bounding_box()
    if not box:
        raise CnblogsError("页面元素不可见，无法点击")
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    _human_move(page, x, y, state)
    time.sleep(random.uniform(0.06, 0.12))
    page.mouse.down()
    time.sleep(random.uniform(0.06, 0.12))
    page.mouse.up()


def _human_type(page: Any, text: str) -> None:
    for ch in text:
        page.keyboard.type(ch)
        time.sleep(random.uniform(0.055, 0.12))
    time.sleep(random.uniform(0.15, 0.3))


def _visible_credentials_inputs(page: Any) -> tuple[Any, Any]:
    user = page.locator("#mat-input-0")
    password = page.locator("#mat-input-1")
    if user.count() and password.count() and user.first.is_visible() and password.first.is_visible():
        return user.first, password.first
    user_loc = None
    password_loc = None
    inputs = page.locator("input")
    for index in range(inputs.count()):
        loc = inputs.nth(index)
        try:
            if not loc.is_visible():
                continue
            input_type = (loc.get_attribute("type") or "text").lower()
            if input_type == "password" and password_loc is None:
                password_loc = loc
            elif input_type in {"text", "email", "tel"} and user_loc is None:
                user_loc = loc
        except Exception:
            continue
    if user_loc is None or password_loc is None:
        raise CnblogsError("博客园登录页找不到用户名/密码输入框")
    return user_loc, password_loc


def login_with_playwright(
    email: str,
    password: str,
    *,
    session_file: str | Path | None = None,
    headless: bool = True,
    timeout: float = 90.0,
) -> dict[str, Any]:
    """Log in once in a clean browser context and save cookies for API calls."""
    if not _clean(email) or not password:
        raise ValueError("登录需要邮箱和密码")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise CnblogsError("未安装 Playwright，无法执行浏览器登录；请使用 backend/.venv 或安装 browser extra") from exc
    executable = _find_chrome_executable()
    proxy_url = _clean(os.getenv("CNBLOGS_PROXY") or os.getenv("HTTPS_PROXY") or os.getenv("https_proxy"))
    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {
            "headless": headless,
            "args": [
                "--no-sandbox",
                "--disable-gpu",
                "--disable-blink-features=AutomationControlled",
                "--ignore-certificate-errors",
            ],
            "ignore_default_args": ["--enable-automation"],
        }
        if executable:
            launch_kwargs["executable_path"] = str(executable)
        if proxy_url:
            launch_kwargs["proxy"] = {"server": proxy_url}
        browser = p.chromium.launch(**launch_kwargs)
        context = None
        try:
            context = browser.new_context(
                viewport={"width": 1366, "height": 900},
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                user_agent=USER_AGENT,
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page = context.new_page()
            page.goto(LOGIN_URL, timeout=60000, wait_until="domcontentloaded")
            try:
                page.wait_for_selector("input", state="visible", timeout=20000)
            except Exception as exc:
                raise CnblogsError("博客园登录页加载失败") from exc
            time.sleep(1.0)
            user_input, password_input = _visible_credentials_inputs(page)
            state: dict[str, Any] = {}
            _human_click(page, user_input, state)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            _human_type(page, email)
            _human_click(page, password_input, state)
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            _human_type(page, password)
            submit = page.locator("button[type=submit]").filter(has_text="登").first
            if not submit.count():
                submit = page.get_by_role("button", name=re.compile("登")).first
            _human_click(page, submit, state)
            time.sleep(1.2)

            deadline = time.time() + timeout
            captcha_clicks = 0
            last_body = ""
            while time.time() < deadline:
                current_url = page.url
                if "i.cnblogs.com" in current_url:
                    cookies = context.cookies()
                    target = save_session(
                        session_file or default_session_path(),
                        cookies,
                        login_name=email,
                        source="playwright",
                    )
                    return {
                        "ok": True,
                        "session_file": str(target),
                        "cookie_count": len(cookies),
                        "login_name": email,
                        "url": current_url,
                    }
                try:
                    last_body = page.locator("body").inner_text(timeout=2000) or ""
                except Exception:
                    last_body = ""
                if "用户名或密码错误" in last_body:
                    raise CnblogsError("博客园登录失败：用户名或密码错误")
                if "用户名不存在" in last_body:
                    raise CnblogsError("博客园登录失败：用户名不存在")
                if "账号已被锁定" in last_body or "账号被锁定" in last_body:
                    raise CnblogsError("博客园登录失败：账号已被锁定，请先手动处理")
                captcha = page.locator(
                    "#aliyunCaptcha-checkbox-icon, #aliyunCaptcha-checkbox-background, "
                    ".aliyun-captcha-checkbox, [class*=aliyunCaptcha] [class*=checkbox]"
                )
                if captcha.count() and captcha.first.is_visible():
                    if captcha_clicks < 3:
                        _human_click(page, captcha.first, state)
                        captcha_clicks += 1
                        time.sleep(3.0)
                        continue
                for frame in page.frames:
                    frame_url = frame.url or ""
                    if "recaptcha" in frame_url and "bframe" in frame_url:
                        raise CnblogsError(
                            "博客园登录遇到需要人工处理的 reCAPTCHA 图片验证，已停止；请手动完成一次登录或重跑 login"
                        )
                time.sleep(0.8)
            detail = re.sub(r"\s+", " ", last_body).strip()[:160]
            raise CnblogsError(f"博客园登录超时：{detail or '未跳转到后台'}")
        finally:
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass
            browser.close()


def _publish(
    args: argparse.Namespace,
    env: Mapping[str, str],
    *,
    update_mode: bool = False,
) -> dict[str, Any]:
    session_path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    article_path = Path(args.file).expanduser() if getattr(args, "file", None) else None
    article: dict[str, Any] | None = None
    if article_path is not None:
        try:
            article = json.loads(article_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ValueError(f"文章 JSON 不存在：{article_path}") from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f"文章 JSON 解析失败：{exc.msg}（第 {exc.lineno} 行）") from exc
        if not isinstance(article, dict):
            raise ValueError("文章 JSON 顶层必须是对象")
    post_id = getattr(args, "post_id", None)
    if article is None and not post_id:
        raise ValueError("publish/update 需要 --file，或使用 --post-id 指定已有文章")

    dry_run = bool(getattr(args, "dry_run", False))
    session: CnblogsSession | None = None
    if not dry_run:
        session = CnblogsSession.from_file(session_path)

    existing_post: dict[str, Any] | None = None
    if post_id:
        if session is None:
            spec = _new_spec()
            spec["id"] = post_id
        else:
            data = session.fetch_post(post_id, parse_post_type(args.type) if getattr(args, "type", None) else None)
            existing_post = data["blogPost"]
            spec = _spec_from_post(existing_post)
    else:
        spec = _new_spec()

    if getattr(args, "type", None):
        requested_type = parse_post_type(args.type)
        if existing_post is not None and requested_type != int(existing_post.get("postType") or 2):
            raise CnblogsError("不支持在更新已有内容时切换文章/随笔类型；请新建一篇内容")
        spec["post_type"] = requested_type

    if article is not None:
        apply_article_overrides(spec, article)
        spec["_base_dir"] = article_path.parent if article_path is not None else None
    elif existing_post is not None:
        spec["_base_dir"] = Path.cwd()

    if getattr(args, "type", None):
        spec["post_type"] = parse_post_type(args.type)

    if getattr(args, "draft", False):
        draft = True
    elif getattr(args, "publish", False):
        draft = False
    elif existing_post is not None:
        draft = bool(existing_post.get("isDraft"))
    elif article is not None and any(k in article for k in ("draft", "is_draft", "isDraft")):
        found, value = _first_present(article, ("draft", "is_draft", "isDraft"))
        draft = _parse_bool(value, False) if found else False
    else:
        draft = False

    if dry_run:
        warnings = _validate_spec(spec, strict=args.strict, dry_run=True)
        uploaded = _materialize_images(
            None,
            spec,
            dry_run=True,
            upload_local_images=not args.no_upload_local_images,
            warnings=warnings,
        )
        template_post = existing_post if existing_post is not None else _new_template_for(spec["post_type"])
        resolved = _resolve_ids(None, spec, dry_run=True)
        payload = build_post_payload(template_post, spec, draft=draft, resolved=resolved, warnings=warnings)
        return {
            "ok": True,
            "dry_run": True,
            "draft": draft,
            "post_type": "article" if spec["post_type"] == 2 else "post",
            "post": payload,
            "resolved": resolved,
            "uploaded_images": uploaded,
            "warnings": warnings,
        }

    assert session is not None
    warnings = _validate_spec(spec, strict=args.strict, dry_run=True)
    uploaded = _materialize_images(
        session,
        spec,
        dry_run=False,
        upload_local_images=not args.no_upload_local_images,
        warnings=warnings,
    )
    warnings = _dedupe_warnings(warnings + _validate_spec(spec, strict=args.strict, dry_run=False))
    resolved = _resolve_ids(session, spec, dry_run=False)

    template_post = existing_post if existing_post is not None else session.get_template(int(spec["post_type"]))

    payload = build_post_payload(template_post, spec, draft=draft, resolved=resolved, warnings=warnings)
    saved = _save_with_fallback(session, payload, strict=args.strict, warnings=warnings)
    saved_id = saved.get("id")
    detail = session.fetch_post(saved_id, int(spec["post_type"]))
    stored = detail.get("blogPost") if isinstance(detail, dict) else {}
    if not isinstance(stored, dict):
        stored = {}
    url = _clean(saved.get("url") or stored.get("url"))
    kind = "articles" if int(spec["post_type"]) == 2 else "posts"
    result: dict[str, Any] = {
        "ok": True,
        "post_id": saved_id,
        "post_type": "article" if int(spec["post_type"]) == 2 else "post",
        "post_type_id": int(spec["post_type"]),
        "url": url,
        "edit_url": f"https://i.cnblogs.com/{kind}/edit;postId={saved_id}",
        "draft": draft,
        "published": not draft,
        "fields": _stored_fields_summary(stored),
        "uploaded_images": uploaded,
        "warnings": warnings,
    }
    if not draft and args.verify:
        verification = verify_post(
            session,
            saved_id,
            post_type=int(spec["post_type"]),
            strict=args.strict,
            browser=bool(getattr(args, "browser", False)),
        )
        result["verification"] = verification
        result["ok"] = bool(verification.get("ok"))
        if not verification.get("ok"):
            result["warnings"] = warnings + ["发布后复检未通过：" + "；".join(verification.get("failures", []))]
    return result


def _new_template_for(post_type: int) -> dict[str, Any]:
    """Skeleton matching the API's new-post object for dry-run without a session."""
    return {
        "id": None,
        "postType": post_type,
        "accessPermission": 0,
        "title": None,
        "url": None,
        "postBody": None,
        "categoryIds": None,
        "categories": None,
        "collectionIds": None,
        "inSiteCandidate": False,
        "inSiteHome": False,
        "siteCategoryId": None,
        "blogTeamIds": None,
        "isPublished": False,
        "displayOnHomePage": post_type == 1,
        "isAllowComments": True,
        "includeInMainSyndication": post_type == 1,
        "isPinned": False,
        "showBodyWhenPinned": False,
        "isOnlyForRegisterUser": False,
        "isUpdateDateAdded": False,
        "entryName": None,
        "description": None,
        "featuredImage": None,
        "tags": None,
        "password": None,
        "publishAt": None,
        "datePublished": None,
        "dateUpdated": None,
        "isMarkdown": True,
        "isDraft": True,
        "isAigc": False,
        "autoDesc": None,
        "changePostType": False,
        "blogId": 0,
        "author": None,
        "removeScript": False,
        "clientInfo": None,
        "changeCreatedTime": False,
        "canChangeCreatedTime": False,
        "isContributeToImpressiveBugActivity": False,
        "usingEditorId": None,
        "sourceUrl": None,
    }


def _stored_fields_summary(post: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "title": post.get("title"),
        "url": post.get("url"),
        "slug": post.get("entryName"),
        "summary": post.get("description"),
        "tags": post.get("tags") or [],
        "collections": post.get("collectionIds") or [],
        "categories": post.get("categoryIds") or [],
        "site_category_id": post.get("siteCategoryId"),
        "in_site_candidate": bool(post.get("inSiteCandidate")),
        "in_site_home": bool(post.get("inSiteHome")),
        "featured_image": post.get("featuredImage"),
        "is_aigc": bool(post.get("isAigc")),
        "display_on_home": bool(post.get("displayOnHomePage")),
        "allow_comments": bool(post.get("isAllowComments")),
        "rss": bool(post.get("includeInMainSyndication")),
        "pinned": bool(post.get("isPinned")),
        "access_permission": int(post.get("accessPermission") or 0),
        "is_published": bool(post.get("isPublished")),
        "is_draft": bool(post.get("isDraft")),
    }


def _audit_issues(post: Mapping[str, Any], post_type: int) -> list[str]:
    issues: list[str] = []
    if not bool(post.get("isPublished")) or bool(post.get("isDraft")):
        issues.append("未公开发布")
    if int(post.get("accessPermission") or 0) != 0:
        issues.append("访问权限不是公开")
    title = _clean(post.get("title"))
    body = str(post.get("postBody") or "")
    if not body.strip():
        issues.append("正文为空")
    if _strip_leading_h1(body, title):
        issues.append("正文第一行重复标题")
    if not _clean(post.get("description")):
        issues.append("缺少摘要")
    slug = _clean(post.get("entryName"))
    if not slug or not SLUG_RE.fullmatch(slug):
        issues.append("缺少或无效 slug")
    tags = normalize_tags(post.get("tags"))
    if not (6 <= len(tags) <= 10):
        issues.append(f"标签数量 {len(tags)}，SOP 要求 6-10")
    if not post.get("collectionIds"):
        issues.append("缺少合集")
    featured = _clean(post.get("featuredImage"))
    if not featured:
        issues.append("缺少题图")
    elif not _is_cnblogs_image_url(featured):
        issues.append("题图不是博客园图床")
    if not post.get("isAigc"):
        issues.append("未开启 isAigc 声明")
    if not post.get("displayOnHomePage"):
        issues.append("未开启博客主页显示")
    if not post.get("isAllowComments"):
        issues.append("未开启评论")
    if not post.get("includeInMainSyndication"):
        issues.append("未开启 RSS 聚合")
    sources = _markdown_image_sources(body)
    if any(_forbidden_image_source(item) for item in sources):
        issues.append("正文含代码仓库图床链接")
    if len(sources) < 2:
        issues.append(f"正文图片 {len(sources)} 张，SOP 要求至少 2 张")
    if post_type == 1:
        if not post.get("siteCategoryId"):
            issues.append("随笔缺少网站分类")
        if not post.get("inSiteCandidate"):
            issues.append("随笔未投稿首页候选区")
    return issues


def audit_posts(
    session: CnblogsSession,
    post_type: int = 2,
    limit: int = 10,
    *,
    fix: bool = False,
) -> dict[str, Any]:
    items = session.list_posts(post_type, page=1, limit=limit)
    rows: list[dict[str, Any]] = []
    fixed_count = 0
    for item in items:
        post_id = item.get("id")
        if post_id is None:
            continue
        data = session.fetch_post(post_id, post_type)
        post = data.get("blogPost") if isinstance(data, dict) else None
        if not isinstance(post, dict):
            continue
        issues = _audit_issues(post, post_type)
        fixed_fields: list[str] = []
        if fix and issues and bool(post.get("isPublished")) and not bool(post.get("isDraft")):
            spec = _spec_from_post(post)
            pending_fixes: list[str] = []
            if not post.get("includeInMainSyndication"):
                spec["rss"] = True
                pending_fixes.append("已开启 RSS")
            if not post.get("displayOnHomePage"):
                spec["display_on_home"] = True
                pending_fixes.append("已开启博客主页显示")
            if not post.get("isAllowComments"):
                spec["allow_comments"] = True
                pending_fixes.append("已开启评论")
            if pending_fixes:
                resolved = {
                    "collection_ids": [int(i) for i in spec.get("collections", []) if isinstance(i, int) or str(i).isdigit()],
                    "category_ids": [int(i) for i in spec.get("categories", []) if isinstance(i, int) or str(i).isdigit()],
                    "site_category_id": spec.get("site_category"),
                }
                warnings: list[str] = []
                payload = build_post_payload(
                    post,
                    spec,
                    draft=False,
                    resolved=resolved,
                    warnings=warnings,
                )
                session.save_post(payload)
                updated = session.fetch_post(post_id, post_type).get("blogPost") or {}
                if isinstance(updated, dict):
                    post = updated
                fixed_fields = pending_fixes
                fixed_count += 1
        rows.append(
            {
                "post_id": post_id,
                "title": post.get("title"),
                "url": post.get("url"),
                "issues": _audit_issues(post, post_type),
                "fixed_fields": fixed_fields,
            }
        )
    return {
        "ok": True,
        "post_type": "article" if post_type == 2 else "post",
        "scanned": len(rows),
        "posts_with_issues": sum(1 for row in rows if row["issues"]),
        "fixed_count": fixed_count,
        "posts": rows,
    }


def _login(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    email = _clean(args.email or env.get("CNBLOGS_LOGIN_EMAIL") or env.get("CNBLOGS_EMAIL"))
    if not email:
        raise ValueError("login 需要 --email 或 CNBLOGS_LOGIN_EMAIL")
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = _clean(env.get("CNBLOGS_LOGIN_PASSWORD") or env.get("CNBLOGS_PASSWORD"))
    if not password:
        if sys.stdin.isatty():
            password = getpass.getpass("博客园登录密码（不会保存）：")
        else:
            raise ValueError("login 需要 CNBLOGS_LOGIN_PASSWORD，或使用 --password-stdin 从标准输入提供密码")
    session_target = (
        Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    )
    headless = bool(args.headless) if args.headless is not None else not bool(os.getenv("DISPLAY"))
    return login_with_playwright(
        email,
        password,
        session_file=session_target,
        headless=headless,
        timeout=args.timeout,
    )


def _check(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    session = CnblogsSession.from_file(path)
    user = session.get_user()
    settings = session.get_settings()
    blog_site = settings.get("blogSite") if isinstance(settings, dict) else {}
    blog_site = blog_site if isinstance(blog_site, dict) else {}
    return {
        "ok": True,
        "session_file": str(path),
        "login_name": user.get("loginName") or session.login_name,
        "display_name": user.get("displayName"),
        "alias": user.get("alias"),
        "blog_title": blog_site.get("title"),
        "cookie_count": len(session.cookies),
    }


def _options(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    session = CnblogsSession.from_file(path)
    return {
        "ok": True,
        "collections": [{"id": i.get("id"), "title": i.get("title")} for i in session.get_collections()],
        "article_categories": session.get_personal_categories(2),
        "post_categories": session.get_personal_categories(1),
        "site_categories": session.get_site_categories(),
    }


def _upload_image(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    session = CnblogsSession.from_file(path)
    return session.upload_image(args.file, name=args.name, mime=args.mime)


def _verify(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    session = CnblogsSession.from_file(path)
    post_type = parse_post_type(args.type) if getattr(args, "type", None) else None
    return verify_post(
        session,
        args.post_id,
        post_type=post_type,
        strict=bool(args.strict),
        browser=bool(args.browser),
    )


def _list(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    session = CnblogsSession.from_file(path)
    post_type = parse_post_type(args.type) if getattr(args, "type", None) else 2
    items = session.list_posts(post_type, page=args.page, limit=args.limit)
    return {
        "ok": True,
        "post_type": "article" if post_type == 2 else "post",
        "posts": [
            {
                "post_id": item.get("id"),
                "title": item.get("title"),
                "url": item.get("url"),
                "is_published": bool(item.get("isPublished")),
                "is_draft": bool(item.get("isDraft")),
                "in_site_candidate": bool(item.get("isInSiteCandidate", item.get("inSiteCandidate"))),
                "is_in_site_home": bool(item.get("isInSiteHome", item.get("inSiteHome"))),
                "is_aigc": bool(item.get("isAigc")),
                "slug": item.get("entryName"),
                "date_published": item.get("datePublished"),
                "view_count": item.get("viewCount"),
            }
            for item in items
        ],
    }


def _audit(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    session = CnblogsSession.from_file(path)
    post_type = parse_post_type(args.type) if getattr(args, "type", None) else 2
    return audit_posts(session, post_type, limit=args.limit, fix=bool(args.fix))


def _delete(args: argparse.Namespace, env: Mapping[str, str]) -> dict[str, Any]:
    path = Path(args.session_file).expanduser() if getattr(args, "session_file", None) else default_session_path(env)
    session = CnblogsSession.from_file(path)
    session.delete_post(args.post_id)
    return {"ok": True, "deleted_post_id": args.post_id}


def _emit(payload: Mapping[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--session-file", default=None, help="登录会话文件（默认读取 CNBLOGS_SESSION_FILE）")
    parser = argparse.ArgumentParser(
        description="通过博客园后台 API 发布/更新文章、上传图片并复检（默认文章，非随笔）"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_login = sub.add_parser("login", parents=[common], help="浏览器登录一次并保存会话")
    p_login.add_argument("--email", default=None, help="博客园登录邮箱（也可用 CNBLOGS_LOGIN_EMAIL）")
    p_login.add_argument("--password-stdin", action="store_true", help="从标准输入读取密码")
    p_login.add_argument("--timeout", type=float, default=90.0)
    login_headless = p_login.add_mutually_exclusive_group()
    login_headless.add_argument("--headless", dest="headless", action="store_true", default=None)
    login_headless.add_argument("--headed", dest="headless", action="store_false")
    p_login.set_defaults(handler=_login)

    p_check = sub.add_parser("check", parents=[common], help="校验登录会话与账号状态")
    p_check.set_defaults(handler=_check)

    p_options = sub.add_parser("options", parents=[common], help="列出合集、个人分类与网站分类")
    p_options.set_defaults(handler=_options)

    p_publish = sub.add_parser("publish", parents=[common], help="发布新文章，或带 --post-id 重新提交已有文章")
    p_publish.add_argument("--file", default=None, help="文章 JSON 文件路径")
    p_publish.add_argument("--post-id", default=None, help="已有文章/随笔 ID（更新并重新发布）")
    p_publish.add_argument("--type", choices=["article", "post", "文章", "随笔"], default=None, help="默认 article（文章）；post 为随笔")
    publish_state = p_publish.add_mutually_exclusive_group()
    publish_state.add_argument("--draft", action="store_true", help="保存为草稿")
    publish_state.add_argument("--publish", action="store_true", help="强制公开发布")
    p_publish.add_argument("--strict", action="store_true", help="按博客园每日 SOP 严格校验字段")
    p_publish.add_argument("--dry-run", action="store_true", help="只校验并打印将提交的结构，不发请求")
    p_publish.add_argument("--no-upload-local-images", action="store_true", help="不自动上传正文/题图中的本地图片")
    p_publish.add_argument("--no-verify", dest="verify", action="store_false", default=True, help="发布后不自动复检")
    p_publish.add_argument("--browser", action="store_true", help="复检时用浏览器检查图片 naturalWidth")
    p_publish.set_defaults(handler=_publish)

    p_update = sub.add_parser("update", parents=[common], help="局部更新已有文章/随笔，缺省字段保持原值")
    p_update.add_argument("--post-id", required=True)
    p_update.add_argument("--file", default=None, help="要覆盖的文章 JSON 文件路径")
    p_update.add_argument("--type", choices=["article", "post", "文章", "随笔"], default=None)
    update_state = p_update.add_mutually_exclusive_group()
    update_state.add_argument("--draft", action="store_true", help="保存为草稿")
    update_state.add_argument("--publish", action="store_true", help="公开发布")
    p_update.add_argument("--strict", action="store_true")
    p_update.add_argument("--dry-run", action="store_true")
    p_update.add_argument("--no-upload-local-images", action="store_true")
    p_update.add_argument("--no-verify", dest="verify", action="store_false", default=True)
    p_update.add_argument("--browser", action="store_true")
    p_update.set_defaults(handler=lambda args, env: _publish(args, env, update_mode=True))

    p_verify = sub.add_parser("verify", parents=[common], help="复检已发布文章（公开页、og:image、图片、字段）")
    p_verify.add_argument("--post-id", required=True)
    p_verify.add_argument("--type", choices=["article", "post", "文章", "随笔"], default=None)
    p_verify.add_argument("--strict", action="store_true")
    p_verify.add_argument("--browser", action="store_true", help="用浏览器检查正文图片 naturalWidth")
    p_verify.set_defaults(handler=_verify)

    p_list = sub.add_parser("list", parents=[common], help="列出最近文章/随笔")
    p_list.add_argument("--type", choices=["article", "post", "文章", "随笔"], default="article")
    p_list.add_argument("--limit", type=int, default=10)
    p_list.add_argument("--page", type=int, default=1)
    p_list.set_defaults(handler=_list)

    p_audit = sub.add_parser("audit", parents=[common], help="审计最近文章/随笔的 SOP 字段完整性，可安全修复 RSS/主页显示/评论")
    p_audit.add_argument("--type", choices=["article", "post", "文章", "随笔"], default="article")
    p_audit.add_argument("--limit", type=int, default=10)
    p_audit.add_argument("--fix", action="store_true", help="自动开启缺失的 RSS、博客主页显示和评论")
    p_audit.set_defaults(handler=_audit)

    p_upload = sub.add_parser("upload-image", parents=[common], help="上传图片到博客园图床并返回 URL")
    p_upload.add_argument("--file", required=True)
    p_upload.add_argument("--name", default=None)
    p_upload.add_argument("--mime", default=None)
    p_upload.set_defaults(handler=_upload_image)

    p_delete = sub.add_parser("delete", parents=[common], help="删除文章/随笔（测试清理用）")
    p_delete.add_argument("--post-id", required=True)
    p_delete.set_defaults(handler=_delete)
    return parser


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        payload = args.handler(args, env)
        _emit(payload)
        if isinstance(payload, Mapping) and payload.get("ok") is False:
            return 1
        return 0
    except (CnblogsError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())