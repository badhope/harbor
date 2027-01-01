"""Outbound URL validation shared by user-configured publishing endpoints."""

from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urljoin, urlparse

import httpx

_ALLOW_PRIVATE_ENV = "HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS"
_MAX_REDIRECTS = 5


def _allow_private() -> bool:
    return os.environ.get(_ALLOW_PRIVATE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _looks_private(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    return not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified


def validate_outbound_url(raw: str, *, label: str = "地址") -> str:
    """Validate an http(s) URL with a hostname and block private/reserved IPs."""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValueError(f"请填写{label}")
    if len(cleaned) > 500:
        raise ValueError(f"{label}过长")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"{label}必须是 http/https URL")
    if parsed.username or parsed.password:
        raise ValueError(f"{label}里不要包含用户名或密码")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise ValueError(f"{label}端口无效") from None
    if not (1 <= port <= 65535):
        raise ValueError(f"{label}端口无效")
    if not _allow_private():
        try:
            infos = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
        except OSError:
            raise ValueError(f"无法解析{label}域名") from None
        for info in infos:
            if _looks_private(str(info[4][0])):
                raise ValueError(
                    f"不允许访问内网、回环或保留地址；如确需本机/内网地址，请由管理员设置 {_ALLOW_PRIVATE_ENV}=1"
                )
    return cleaned


def fetch_outbound_bytes(
    url: str,
    *,
    label: str = "地址",
    timeout: float = 15.0,
    max_bytes: int = 10 * 1024 * 1024,
    headers: dict[str, str] | None = None,
    allowed_content_types: tuple[str, ...] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> tuple[bytes, str]:
    """Fetch an http(s) resource while validating every redirect hop.

    Returns ``(content, content_type)``. Redirect targets go through the same
    private-network guard as the original URL, and the response body is bounded
    while streaming so a hostile URL cannot exhaust memory or redirect the
    server into an internal network.
    """
    current = validate_outbound_url(url, label=label)
    with httpx.Client(timeout=timeout, follow_redirects=False, transport=transport) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            with client.stream("GET", current, headers=headers or {}) as response:
                status = response.status_code
                if status in {301, 302, 303, 307, 308}:
                    location = str(response.headers.get("location") or "").strip()
                    if not location:
                        raise ValueError(f"{label}重定向缺少 Location")
                    current = validate_outbound_url(urljoin(current, location), label=label)
                    continue
                if status != 200:
                    raise ValueError(f"{label}返回 HTTP {status}")
                content_type = str(response.headers.get("content-type") or "").split(";")[0].strip().lower()
                if allowed_content_types and not content_type.startswith(allowed_content_types):
                    raise ValueError(f"{label}返回的内容类型不是允许的类型")
                declared = str(response.headers.get("content-length") or "").strip()
                if declared.isdigit() and int(declared) > max_bytes:
                    raise ValueError(f"{label}文件超过 {_limit_label(max_bytes)}")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError(f"{label}文件超过 {_limit_label(max_bytes)}")
                    chunks.append(chunk)
                return b"".join(chunks), content_type
    raise ValueError(f"{label}重定向次数过多")


def _limit_label(max_bytes: int) -> str:
    if max_bytes >= 1024 * 1024 and max_bytes % (1024 * 1024) == 0:
        return f"{max_bytes // (1024 * 1024)}MB"
    return f"{max_bytes} 字节"
