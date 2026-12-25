"""Generic MetaWeblog/XML-RPC adapter for self-hosted blogs.

WordPress, Typecho and Halo expose the MetaWeblog API, so a writer can publish
with endpoint + username + application password without a browser session.
Credentials are stored per user and encrypted through Harbor's credentials
cipher. Endpoint URLs are checked against private/loopback addresses unless the
operator explicitly enables ``HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS``.
"""

from __future__ import annotations

import ipaddress
import os
import socket
import xmlrpc.client
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from markdown_it import MarkdownIt

from .. import credentials
from .base import PlatformAdapter, PlatformError

_ALLOW_PRIVATE_ENV = "HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS"
_TIMEOUT_SECONDS = 20


class _TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self._timeout
        return connection


class _TimeoutSafeTransport(xmlrpc.client.SafeTransport):
    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self._timeout
        return connection


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _allow_private_endpoints() -> bool:
    return os.environ.get(_ALLOW_PRIVATE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _looks_private(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_endpoint(endpoint: str) -> str:
    raw = (endpoint or "").strip()
    if not raw:
        raise PlatformError("请填写自建博客 XML-RPC 地址")
    if len(raw) > 500:
        raise PlatformError("XML-RPC 地址过长")
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise PlatformError("XML-RPC 地址必须是 http/https URL")
    if parsed.username or parsed.password:
        raise PlatformError("XML-RPC 地址里不要包含用户名或密码")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise PlatformError("XML-RPC 地址端口无效") from None
    if not (1 <= port <= 65535):
        raise PlatformError("XML-RPC 地址端口无效")
    if not _allow_private_endpoints():
        host = parsed.hostname
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise PlatformError("无法解析自建博客域名") from None
        for info in infos:
            address = str(info[4][0])
            if _looks_private(address):
                raise PlatformError(
                    "不允许访问内网、回环或保留地址；如确需本机/内网自建博客，请由管理员设置 "
                    f"{_ALLOW_PRIVATE_ENV}=1"
                )
    return raw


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
    capabilities = ["draft", "publish", "verify"]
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
            base.update(
                {
                    "authenticated": True,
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

    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        preflight = self.preflight(draft, user_id, strict=strict)
        if not preflight["ok"]:
            return _failure(draft, preflight["error"] or "发布前检查未通过")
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
            struct: dict[str, Any] = {
                "title": title,
                "description": _render_html(str(draft.get("content_md") or "")),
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
        warnings: list[str] = []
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
            "uploaded_images": [],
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
