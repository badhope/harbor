"""Outbound URL validation shared by user-configured publishing endpoints."""

from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlparse

_ALLOW_PRIVATE_ENV = "HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS"


def _allow_private() -> bool:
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
