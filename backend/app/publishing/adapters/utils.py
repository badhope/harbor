"""Shared pure helpers for browser-driven publishing adapters."""

from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path
from typing import Any

import httpx

from ..jsonio import now_iso

CAPTCHA_HINTS = ("验证码", "滑动验证", "安全验证", "人机验证", "请完成验证")


def now_utc() -> str:
    return now_iso()


def cookie_value(cookies: list[dict[str, Any]], name: str) -> str:
    for cookie in cookies:
        if cookie.get("name") == name and cookie.get("value"):
            return str(cookie["value"])
    return ""


def text_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [item.strip() for item in re.split(r"[,，\n]", value) if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def norm(text: str) -> str:
    return re.sub(r"[\s*_`#>~|\[\]()!\-]+", "", text or "")


def key_fragments(markdown: str, limit: int = 3) -> list[str]:
    lines: list[tuple[str, int]] = []
    for index, raw in enumerate((markdown or "").splitlines()):
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw)
        line = re.sub(r"(?<!!)\[([^\]]*)\]\([^)]*\)", r"\1", line)
        flat = norm(line)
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


def failure_result(draft: dict[str, Any], message: str) -> dict[str, Any]:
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


def public_host(url: str) -> bool:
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


_IMAGE_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}


def image_suffix(content_type: str, url: str = "") -> str:
    """Pick a local suffix from the response content type, then the URL path."""
    suffix = _IMAGE_SUFFIXES.get((content_type or "").split(";")[0].strip().lower())
    if suffix:
        return suffix
    try:
        suffix = Path(httpx.URL(url).path).suffix.lower()
    except Exception:  # noqa: BLE001
        suffix = ""
    if suffix == ".jpeg":
        return ".jpg"
    return suffix if suffix in set(_IMAGE_SUFFIXES.values()) else ".png"
