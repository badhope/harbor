"""Unified Markdown content-image upload pipeline.

Inspired by Wechatsync's CodeAdapter.processImages (ideas only; no code copied):
resolves Markdown images outside fenced code, skips images already hosted on the
platform's own domains, uploads the rest through an adapter-provided uploader,
and always falls back to the original URL when an upload fails.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

_FENCED_BLOCK_RE = re.compile(r"(?ms)^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*(?=\n|\Z)")
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((\S+?)(?:\s+\"([^\"]*)\")?\)")


@dataclass(frozen=True)
class ContentImage:
    alt: str
    src: str
    title: str | None


def _stash_fences(markdown: str) -> tuple[str, list[str]]:
    blocks: list[str] = []

    def stash(match: re.Match[str]) -> str:
        blocks.append(match.group(0))
        return f"\x00HARBOR_IMG_FENCE_{len(blocks) - 1}\x00"

    return _FENCED_BLOCK_RE.sub(stash, markdown), blocks


def _restore_fences(text: str, blocks: list[str]) -> str:
    for index, block in enumerate(blocks):
        text = text.replace(f"\x00HARBOR_IMG_FENCE_{index}\x00", block)
    return text


def extract_markdown_images(markdown: str) -> list[ContentImage]:
    protected, _blocks = _stash_fences(markdown or "")
    return [
        ContentImage(alt=match.group(1), src=match.group(2), title=match.group(3))
        for match in _MD_IMAGE_RE.finditer(protected)
    ]


def _host_allowed(src: str, skip_domains: tuple[str, ...]) -> bool:
    parsed = urlparse(src)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    host = (parsed.hostname or "").lower()
    for domain in skip_domains:
        value = domain.lower().strip().lstrip(".")
        if value and (host == value or host.endswith("." + value)):
            return True
    return False


def process_content_images(
    markdown: str,
    *,
    uploader: Callable[[ContentImage], dict[str, Any]],
    skip_domains: tuple[str, ...] = (),
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Upload non-hosted Markdown images and return (markdown, results, warnings).

    ``uploader`` receives a ContentImage and must return ``{"url": "..."}`` on
    success; any exception or missing URL keeps the original image untouched.
    """
    if not isinstance(markdown, str) or not markdown:
        return markdown or "", [], []
    protected, blocks = _stash_fences(markdown)
    results: list[dict[str, Any]] = []
    warnings: list[str] = []
    cache: dict[str, str | None] = {}

    def replace(match: re.Match[str]) -> str:
        alt, src, title = match.group(1), match.group(2), match.group(3)
        if src in cache:
            new_url = cache[src]
        elif _host_allowed(src, skip_domains):
            cache[src] = None
            results.append({"source": src, "url": src, "ok": True, "skipped": True})
            new_url = None
        else:
            try:
                data = uploader(ContentImage(alt=alt, src=src, title=title))
                url = str((data or {}).get("url") or "").strip()
                if not url:
                    raise ValueError("uploader returned no url")
                cache[src] = url
                results.append({"source": src, "url": url, "ok": True, "skipped": False})
                new_url = url
            except Exception as exc:  # noqa: BLE001 - image failure must fall back to original
                cache[src] = None
                warnings.append(f"正文图片上传失败，已保留原链接：{src[:120]}（{str(exc)[:120]}）")
                results.append({"source": src, "url": src, "ok": False, "error": str(exc)[:200]})
                new_url = None
        if not new_url or new_url == src:
            return match.group(0)
        suffix = f' "{title}"' if title else ""
        return f"![{alt}]({new_url}{suffix})"

    updated = _MD_IMAGE_RE.sub(replace, protected)
    return _restore_fences(updated, blocks), results, warnings
