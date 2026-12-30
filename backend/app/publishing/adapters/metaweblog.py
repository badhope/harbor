"""Generic MetaWeblog/XML-RPC adapter for self-hosted blogs.

WordPress, Typecho and Halo expose the MetaWeblog API, so a writer can publish
with endpoint + username + application password without a browser session.
Credentials are stored per user and encrypted through Harbor's credentials
cipher. Endpoint URLs are checked against private/loopback addresses unless the
operator explicitly enables ``HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS``.
"""

from __future__ import annotations

import mimetypes
import socket
import xmlrpc.client
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx
from defusedxml.xmlrpc import DefusedExpatParser
from markdown_it import MarkdownIt

from .. import credentials
from ..content_images import process_content_images
from ..jsonio import now_iso as _now
from ..net_guard import validate_outbound_url
from .base import PlatformAdapter, PlatformError

_TIMEOUT_SECONDS = 20


class _DefusedParserMixin:
    """Use defusedxml's entity/DTD-hardened parser for provider responses."""

    def getparser(self):
        _parser, target = xmlrpc.client.getparser(
            use_datetime=self._use_datetime,
            use_builtin_types=self._use_builtin_types,
        )
        return DefusedExpatParser(target), target


class _TimeoutTransport(_DefusedParserMixin, xmlrpc.client.Transport):
    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self._timeout
        return connection


class _TimeoutSafeTransport(_DefusedParserMixin, xmlrpc.client.SafeTransport):
    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self._timeout
        return connection


def validate_endpoint(endpoint: str) -> str:
    try:
        return validate_outbound_url(endpoint, label="XML-RPC 地址")
    except ValueError as exc:
        raise PlatformError(str(exc)) from None


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, xmlrpc.client.Fault):
        fault = " ".join(str(exc.faultString or "").split())
        return f"XML-RPC 错误 {exc.faultCode}：{fault[:240]}"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "连接自建博客超时，请检查 XML-RPC 地址与网络"
    if isinstance(exc, OSError):
        return f"无法连接自建博客接口：{' '.join(str(exc).split())[:200]}"
    if isinstance(exc, xmlrpc.client.ProtocolError):
        return f"自建博客返回 HTTP {exc.errcode}"
    return " ".join(str(exc).split())[:240] or "自建博客接口调用失败"


def _proxy(endpoint: str) -> xmlrpc.client.ServerProxy:
    transport: xmlrpc.client.Transport
    if endpoint.lower().startswith("https://"):
        transport = _TimeoutSafeTransport(_TIMEOUT_SECONDS)
    else:
        transport = _TimeoutTransport(_TIMEOUT_SECONDS)
    return xmlrpc.client.ServerProxy(endpoint, transport=transport, allow_none=False, encoding="utf-8")


def _blogs_for(proxy: xmlrpc.client.ServerProxy, creds: dict[str, Any]) -> list[dict[str, Any]]:
    blogs = proxy.blogger.getUsersBlogs("", creds["username"], creds["password"])
    if not isinstance(blogs, list):
        return []
    return [item for item in blogs if isinstance(item, dict)]


def _choose_blog(proxy: xmlrpc.client.ServerProxy, creds: dict[str, Any]) -> dict[str, Any]:
    blogs = _blogs_for(proxy, creds)
    if not blogs:
        raise PlatformError("MetaWeblog 没有返回博客，请检查 XML-RPC 地址与账号")
    first = blogs[0]
    if not first.get("blogid"):
        raise PlatformError("MetaWeblog 返回的博客缺少 blogid")
    return first


def _categories(proxy: xmlrpc.client.ServerProxy, creds: dict[str, Any], blog_id: str) -> list[dict[str, Any]]:
    try:
        raw = proxy.metaWeblog.getCategories(blog_id, creds["username"], creds["password"])
    except xmlrpc.client.Fault as exc:
        if exc.faultCode == -32601:
            return []
        raise
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("categoryName") or item.get("title") or item.get("description") or "").strip()
        if not title or title in seen:
            continue
        seen.add(title)
        result.append(
            {
                "id": item.get("categoryId") or item.get("slug") or title,
                "title": title,
                "path": "",
                "parent_id": item.get("parentId"),
                "is_leaf": True,
            }
        )
    return result


def _render_html(markdown_text: str) -> str:
    parser = MarkdownIt("commonmark", {"html": False}).enable("table")
    return parser.render(markdown_text or "")


def _date_created(value: Any) -> xmlrpc.client.DateTime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return xmlrpc.client.DateTime(parsed)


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
        "error": message,
    }


class MetaWeblogAdapter(PlatformAdapter):
    id = "metaweblog"
    name = "自建博客"
    description = "通过 MetaWeblog XML-RPC 发布到 WordPress / Typecho / Halo 等自建博客，凭据加密保存。"
    capabilities = ["draft", "publish", "verify", "upload_content_image", "get_drafts", "update_post", "delete_post"]
    default_post_type = "article"
    account_mode = "credentials"
    supports_credentials = True

    def check_account(self, user_id: str) -> dict[str, Any]:
        meta = credentials.metaweblog_credentials_meta(user_id)
        base: dict[str, Any] = {
            "platform": self.id,
            "name": self.name,
            "authenticated": False,
            "configured": meta is not None,
            "display_name": "",
            "alias": "",
            "blog_title": "",
            "blog_url": "",
            "endpoint": meta.get("endpoint", "") if meta else "",
            "username": meta.get("username", "") if meta else "",
            "checked_at": _now(),
            "error": None,
        }
        if meta is None:
            return base
        try:
            creds = credentials.load_metaweblog_credentials(user_id)
            if creds is None:
                return base
            endpoint = validate_endpoint(creds["endpoint"])
            proxy = _proxy(endpoint)
            blog = _choose_blog(proxy, creds)
            from ..structure_health import build_signature

            base.update(
                {
                    "authenticated": True,
                    "structure_signature": build_signature(list(blog.keys())),
                    "display_name": creds["username"],
                    "blog_title": str(blog.get("blogName") or blog.get("blogTitle") or "").strip(),
                    "blog_url": str(blog.get("url") or endpoint).strip(),
                    "endpoint": endpoint,
                }
            )
        except Exception as exc:  # noqa: BLE001 - adapters must not crash the account list
            base["error"] = str(exc) if isinstance(exc, PlatformError) else _safe_error(exc)
        return base

    def get_options(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        creds = credentials.load_metaweblog_credentials(user_id)
        if creds is None:
            raise PlatformError("请先配置自建博客账号")
        endpoint = validate_endpoint(creds["endpoint"])
        try:
            proxy = _proxy(endpoint)
            blog = _choose_blog(proxy, creds)
            categories = _categories(proxy, creds, str(blog["blogid"]))
        except PlatformError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PlatformError(_safe_error(exc)) from None
        return {
            "collections": [],
            "article_categories": categories,
            "post_categories": [],
            "site_categories": [],
        }

    def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        meta = credentials.metaweblog_credentials_meta(user_id)
        if meta is None:
            errors.append("请先在平台账号里配置自建博客")
        else:
            try:
                creds = credentials.load_metaweblog_credentials(user_id)
                if creds is None:
                    errors.append("请先在平台账号里配置自建博客")
                else:
                    validate_endpoint(creds["endpoint"])
            except PlatformError as exc:
                errors.append(str(exc))
        title = str(draft.get("title") or "").strip()
        content = str(draft.get("content_md") or "").strip()
        summary = str(draft.get("summary") or "").strip()
        tags = [str(item).strip() for item in (draft.get("tags") or []) if str(item).strip()]
        if not title or title == "未命名稿件":
            errors.append("标题 title")
        if not content:
            errors.append("正文 content_md")
        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        status = str(settings.get("metaweblog_post_status") or "").strip().lower()
        if status and status not in {"publish", "draft"}:
            errors.append("发布状态 metaweblog_post_status 只能是 publish 或 draft")
        publish_at = str(draft.get("publish_at") or "").strip()
        if publish_at:
            try:
                datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
            except ValueError:
                errors.append("定时发布时间 publish_at 需为 ISO 8601 时间格式")
        if strict:
            if not summary:
                errors.append("摘要 summary")
            if not tags:
                errors.append("标签 tags")
            elif len(tags) > 10:
                warnings.append("标签超过 10 个，建议精简")
        message = "；".join(errors) if errors else None
        return {"ok": not errors, "errors": errors, "warnings": warnings, "error": message}

    def _upload_bytes(
        self,
        proxy: xmlrpc.client.ServerProxy,
        creds: dict[str, Any],
        blog_id: str,
        *,
        filename: str,
        data: bytes,
        mime: str,
    ) -> str:
        if not data:
            raise PlatformError("图片内容为空")
        if len(data) > 10 * 1024 * 1024:
            raise PlatformError("正文图片超过 10MB，未上传")
        response = proxy.metaWeblog.newMediaObject(
            blog_id,
            creds["username"],
            creds["password"],
            {"name": filename, "type": mime, "bits": xmlrpc.client.Binary(data)},
        )
        url = str((response or {}).get("url") or "").strip() if isinstance(response, dict) else ""
        if not url:
            raise PlatformError("MetaWeblog 没有返回图片地址")
        return url

    def upload_content_image(self, user_id: str, image_path: str) -> dict[str, Any]:
        creds = credentials.load_metaweblog_credentials(user_id)
        if creds is None:
            raise PlatformError("请先配置自建博客账号")
        endpoint = validate_endpoint(creds["endpoint"])
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise PlatformError("正文图片文件不存在")
        filename = path.name
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        data = path.read_bytes()
        try:
            proxy = _proxy(endpoint)
            blog = _choose_blog(proxy, creds)
            url = self._upload_bytes(proxy, creds, str(blog["blogid"]), filename=filename, data=data, mime=mime)
        except PlatformError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PlatformError(_safe_error(exc)) from None
        return {"ok": True, "url": url, "name": filename}

    def _upload_source_image(
        self,
        proxy: xmlrpc.client.ServerProxy,
        creds: dict[str, Any],
        blog_id: str,
        source: str,
        blog_host: str,
    ) -> dict[str, Any]:
        parsed = urlparse(source)
        if parsed.scheme in {"http", "https"}:
            if blog_host and (parsed.hostname or "").lower() == blog_host.lower():
                return {"url": source, "skipped": True}
            validate_endpoint(source)
            with httpx.Client(timeout=15, follow_redirects=True) as client:
                response = client.get(source)
                response.raise_for_status()
                content_type = str(response.headers.get("content-type") or "").split(";")[0].strip()
                if not content_type.startswith("image/"):
                    raise PlatformError("正文图片地址返回的不是图片")
                data = response.content
            name = Path(unquote(parsed.path)).name or "content-image.png"
            mime = content_type
        else:
            raw_path = unquote(parsed.path) if parsed.scheme == "file" else source
            path = Path(raw_path).expanduser()
            if not path.is_file():
                raise PlatformError("正文图片文件不存在")
            name = path.name
            mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
            data = path.read_bytes()
        url = self._upload_bytes(proxy, creds, blog_id, filename=name, data=data, mime=mime)
        return {"url": url, "ok": True, "name": name}

    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        preflight = self.preflight(draft, user_id, strict=strict)
        if not preflight["ok"]:
            return _failure(draft, preflight["error"] or "发布前检查未通过")
        draft = self.prepare_content(draft)
        creds = credentials.load_metaweblog_credentials(user_id)
        if creds is None:
            return _failure(draft, "请先配置自建博客账号")
        try:
            endpoint = validate_endpoint(creds["endpoint"])
            proxy = _proxy(endpoint)
            blog = _choose_blog(proxy, creds)
            blog_id = str(blog["blogid"])
            title = str(draft.get("title") or "").strip()
            tags = [str(item).strip() for item in (draft.get("tags") or []) if str(item).strip()]
            categories = [
                str(item).strip()
                for item in [*(draft.get("categories") or []), *(draft.get("collections") or [])]
                if str(item).strip()
            ]
            warnings: list[str] = []
            uploaded_images: list[dict[str, Any]] = []
            content_markdown = str(draft.get("content_md") or "")
            blog_host = urlparse(str(blog.get("url") or endpoint)).hostname or ""
            content_markdown, image_results, image_warnings = process_content_images(
                content_markdown,
                skip_domains=(blog_host,) if blog_host else (),
                uploader=lambda image: self._upload_source_image(proxy, creds, blog_id, image.src, blog_host),
            )
            uploaded_images = [item for item in image_results if item.get("ok") and not item.get("skipped")]
            warnings.extend(image_warnings)
            struct: dict[str, Any] = {
                "title": title,
                "description": _render_html(content_markdown),
                "mt_keywords": ", ".join(tags),
            }
            summary = str(draft.get("summary") or "").strip()
            if summary:
                struct["excerpt"] = summary
            slug = str(draft.get("slug") or "").strip()
            if slug:
                struct["wp_slug"] = slug
            if categories:
                struct["categories"] = categories
            date_created = _date_created(draft.get("publish_at"))
            if date_created is not None:
                struct["dateCreated"] = date_created
            settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
            post_status = str(settings.get("metaweblog_post_status") or "").strip().lower()
            if post_status not in {"publish", "draft"}:
                post_status = "draft" if str(draft.get("access") or "public") == "private" else "publish"
            publish_flag = post_status != "draft"
            post_id = str(
                proxy.metaWeblog.newPost(blog_id, creds["username"], creds["password"], struct, publish_flag)
            )
            if not post_id:
                return _failure(draft, "MetaWeblog 没有返回文章 ID")
        except PlatformError as exc:
            return _failure(draft, str(exc))
        except Exception as exc:  # noqa: BLE001
            return _failure(draft, _safe_error(exc))

        fallback_url = f"{endpoint}?p={post_id}"
        edit_url = f"{endpoint}?p={post_id}&action=edit"
        verification: dict[str, Any] | None = None
        try:
            verification = self._verify_with_proxy(
                proxy, post_id, username=creds["username"], password=creds["password"], expected_title=title
            )
            url = str(verification.get("url") or fallback_url)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"发布成功但回读失败：{_safe_error(exc)}")
            url = fallback_url
        if verification is not None:
            status = "verified" if verification.get("ok") else "verification_failed"
            error = None if verification.get("ok") else "; ".join(verification.get("failures") or []) or "回读校验未通过"
        else:
            status = "published"
            error = None
        return {
            "ok": status in {"verified", "published"},
            "status": status,
            "post_id": post_id,
            "post_type": str(draft.get("type") or "article"),
            "url": url,
            "edit_url": edit_url,
            "draft": not publish_flag,
            "published": publish_flag,
            "fields": {
                "title": title,
                "tags": tags,
                "categories": categories,
                "slug": str(draft.get("slug") or "").strip(),
                "publish_at": draft.get("publish_at"),
                "post_status": "draft" if not publish_flag else "publish",
                "platform_settings": draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {},
            },
            "uploaded_images": uploaded_images,
            "warnings": warnings,
            "verification": verification,
            "error": error,
        }

    def _verify_with_proxy(
        self,
        proxy: xmlrpc.client.ServerProxy,
        post_id: str,
        *,
        username: str,
        password: str,
        expected_title: str,
    ) -> dict[str, Any]:
        post = proxy.metaWeblog.getPost(post_id, username, password)
        if not isinstance(post, dict):
            failure = {"ok": False, "post_id": post_id, "failures": ["回读没有返回文章"], "checks": {"post_exists": False}}
            return {**failure, "url": ""}
        title = str(post.get("title") or "").strip()
        description = str(post.get("description") or "").strip()
        checks = {
            "post_exists": True,
            "title_matches": title == expected_title.strip(),
            "content_present": bool(description),
        }
        failures: list[str] = []
        if not checks["title_matches"]:
            failures.append("标题与发布时不一致")
        if not checks["content_present"]:
            failures.append("回读正文为空")
        return {
            "ok": all(checks.values()),
            "post_id": str(post.get("postid") or post_id),
            "title": title,
            "url": str(post.get("link") or ""),
            "checks": checks,
            "failures": failures,
        }

    def verify(self, publication: dict[str, Any], user_id: str) -> dict[str, Any]:
        post_id = str(publication.get("post_id") or "").strip()
        if not post_id:
            raise ValueError("这条发布记录没有文章 ID，无法复检")
        expected_title = str(publication.get("title") or "").strip()
        try:
            creds = credentials.load_metaweblog_credentials(user_id)
            if creds is None:
                raise PlatformError("请先配置自建博客账号")
            endpoint = validate_endpoint(creds["endpoint"])
            proxy = _proxy(endpoint)
            verification = self._verify_with_proxy(
                proxy,
                post_id,
                username=creds["username"],
                password=creds["password"],
                expected_title=expected_title,
            )
        except Exception as exc:  # noqa: BLE001
            message = str(exc) if isinstance(exc, PlatformError) else _safe_error(exc)
            return {
                "ok": False,
                "status": "verification_failed",
                "verification": {"ok": False, "post_id": post_id, "failures": [message]},
                "error": message,
                "verified_at": _now(),
            }
        ok = bool(verification.get("ok"))
        return {
            "ok": ok,
            "status": "verified" if ok else "verification_failed",
            "verification": verification,
            "error": None if ok else "; ".join(verification.get("failures") or []) or "回读校验未通过",
            "verified_at": _now(),
        }

    def _remote_context(self, user_id: str) -> tuple[xmlrpc.client.ServerProxy, dict[str, Any], str]:
        creds = credentials.load_metaweblog_credentials(user_id)
        if creds is None:
            raise PlatformError("请先配置自建博客账号")
        endpoint = validate_endpoint(creds["endpoint"])
        proxy = _proxy(endpoint)
        blog = _choose_blog(proxy, creds)
        return proxy, creds, str(blog["blogid"])

    def get_drafts(self, user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        try:
            proxy, creds, blog_id = self._remote_context(user_id)
            raw = proxy.metaWeblog.getRecentPosts(blog_id, creds["username"], creds["password"], max(1, min(limit, 50)))
        except PlatformError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PlatformError(_safe_error(exc)) from None
        items: list[dict[str, Any]] = []
        for post in raw or []:
            if not isinstance(post, dict):
                continue
            post_id = str(post.get("postid") or post.get("postId") or "").strip()
            if not post_id:
                continue
            raw_status = str(post.get("post_status") or post.get("status") or "").strip().lower()
            is_draft = raw_status in {"draft", "future", "pending"} or post.get("publish") is False
            if not is_draft:
                continue
            items.append(
                {
                    "id": post_id,
                    "title": str(post.get("title") or "").strip(),
                    "status": "draft" if is_draft else "publish",
                    "url": str(post.get("permaLink") or post.get("link") or "").strip(),
                    "updated_at": str(post.get("dateCreated") or ""),
                }
            )
        return items

    @staticmethod
    def _publication_post_id(publication: dict[str, Any] | str) -> str:
        if isinstance(publication, dict):
            return str(publication.get("post_id") or publication.get("id") or "").strip()
        return str(publication or "").strip()

    def update_post(self, user_id: str, publication: dict[str, Any] | str, draft: dict[str, Any]) -> dict[str, Any]:
        post_id = self._publication_post_id(publication)
        if not post_id:
            raise PlatformError("更新 MetaWeblog 草稿缺少文章 ID")
        prepared = self.prepare_content(draft)
        title = str(prepared.get("title") or "").strip()
        content_md = str(prepared.get("content_md") or "")
        if not title:
            raise PlatformError("更新远端文章需要标题")
        struct: dict[str, Any] = {
            "title": title,
            "description": _render_html(content_md),
            "mt_keywords": ", ".join(str(item).strip() for item in (prepared.get("tags") or []) if str(item).strip()),
        }
        summary = str(prepared.get("summary") or "").strip()
        if summary:
            struct["excerpt"] = summary
        categories = [
            str(item).strip()
            for item in [*(prepared.get("categories") or []), *(prepared.get("collections") or [])]
            if str(item).strip()
        ]
        if categories:
            struct["categories"] = categories
        settings = prepared.get("platform_settings") if isinstance(prepared.get("platform_settings"), dict) else {}
        post_status = str(settings.get("metaweblog_post_status") or "").strip().lower()
        if post_status not in {"publish", "draft"}:
            post_status = "draft" if str(prepared.get("access") or "public") == "private" else "publish"
        try:
            proxy, creds, _blog_id = self._remote_context(user_id)
            updated = proxy.metaWeblog.editPost(
                post_id, creds["username"], creds["password"], struct, post_status != "draft"
            )
        except PlatformError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PlatformError(_safe_error(exc)) from None
        return {"ok": bool(updated), "post_id": post_id, "status": post_status, "error": None if updated else "MetaWeblog 编辑文章返回 false"}

    def delete_post(self, user_id: str, publication: dict[str, Any] | str) -> dict[str, Any]:
        post_id = self._publication_post_id(publication)
        if not post_id:
            raise PlatformError("删除 MetaWeblog 草稿缺少文章 ID")
        try:
            proxy, creds, _blog_id = self._remote_context(user_id)
            deleted = proxy.blogger.deletePost("", post_id, creds["username"], creds["password"], True)
        except PlatformError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PlatformError(_safe_error(exc)) from None
        return {"ok": bool(deleted), "post_id": post_id, "error": None if deleted else "MetaWeblog 删除文章返回 false"}

    def save_credentials(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        endpoint = validate_endpoint(str(payload.get("endpoint") or ""))
        credentials.save_metaweblog_credentials(
            user_id,
            endpoint=endpoint,
            username=str(payload.get("username") or ""),
            password=str(payload.get("password") or ""),
        )
        return self.check_account(user_id)

    def delete_credentials(self, user_id: str) -> None:
        credentials.delete_metaweblog_credentials(user_id)
