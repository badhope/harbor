"""Per-platform lightweight content preprocessing policies.

Inspired by the ``PreprocessConfig`` contract in Wechatsync (ideas only; no code
copied), Harbor keeps a small, explicit policy per platform instead of letting
each adapter silently strip different HTML fragments.  Code fences are always
left byte-for-byte untouched.

The normalizer is deliberately conservative: it removes structures that the
Chinese publishing platforms' editors commonly render as blank blocks (HTML
comments, iframes, script/style tags, empty image shells) and normalizes
trailing whitespace and blank lines outside fenced code.  It never rewrites
prose, tables, links or images with real sources.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

_FENCE_MARKERS = ("```", "~~~")

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_BLOCK_TAG_RE = re.compile(
    r"<(script|style|iframe)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_SELF_CLOSING_BLOCK_RE = re.compile(r"<(iframe|script|style)\b[^>]*/\s*>", re.IGNORECASE)
_EMPTY_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*\)")
_EMPTY_HTML_IMAGE_RE = re.compile(
    r"<img\b[^>]*\bsrc\s*=\s*([\"'])\s*\1[^>]*>",
    re.IGNORECASE,
)
_FENCED_BLOCK_RE = re.compile(
    r"(?ms)^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*(?=\n|\Z)"
)


@dataclass(frozen=True)
class ContentPolicy:
    platform_id: str
    output_format: str = "markdown"
    supports_tables: bool = True
    strip_html_comments: bool = True
    strip_unsafe_html: bool = True
    remove_empty_images: bool = True
    max_blank_lines: int = 1

    def summary(self) -> dict[str, Any]:
        return asdict(self)


_POLICIES: dict[str, ContentPolicy] = {
    "cnblogs": ContentPolicy(platform_id="cnblogs", output_format="markdown", supports_tables=True),
    "csdn": ContentPolicy(platform_id="csdn", output_format="markdown", supports_tables=True),
    "juejin": ContentPolicy(platform_id="juejin", output_format="markdown", supports_tables=True),
    "metaweblog": ContentPolicy(platform_id="metaweblog", output_format="markdown", supports_tables=True),
}


def content_policy_for(platform_id: str) -> ContentPolicy:
    key = (platform_id or "").strip().lower()
    return _POLICIES.get(key) or ContentPolicy(platform_id=key or "unknown")


def content_policy_summary(platform_id: str) -> dict[str, Any]:
    return content_policy_for(platform_id).summary()


def _sanitize_plain_text(text: str, policy: ContentPolicy) -> str:
    if policy.strip_html_comments:
        text = _COMMENT_RE.sub("", text)
    if policy.strip_unsafe_html:
        text = _BLOCK_TAG_RE.sub("", text)
        text = _SELF_CLOSING_BLOCK_RE.sub("", text)
    if policy.remove_empty_images:
        text = _EMPTY_MD_IMAGE_RE.sub("", text)
        text = _EMPTY_HTML_IMAGE_RE.sub("", text)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    blank_limit = max(0, int(policy.max_blank_lines)) + 1
    text = re.sub(r"\n{" + str(blank_limit + 1) + r",}", "\n" * blank_limit, text)
    return text.strip("\n")


def preprocess_markdown(platform_id: str, content: str) -> str:
    """Normalize platform content without touching fenced code blocks."""
    if not isinstance(content, str) or not content:
        return ""
    policy = content_policy_for(platform_id)
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[str] = []

    def stash(match: re.Match[str]) -> str:
        blocks.append(match.group(0))
        return f"\x00HARBOR_FENCE_{len(blocks) - 1}\x00"

    protected = _FENCED_BLOCK_RE.sub(stash, normalized)
    cleaned = _sanitize_plain_text(protected, policy)
    for index, block in enumerate(blocks):
        cleaned = cleaned.replace(f"\x00HARBOR_FENCE_{index}\x00", block)
    return cleaned.strip()
