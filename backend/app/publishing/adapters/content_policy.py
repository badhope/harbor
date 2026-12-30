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
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_LAZY_SRC_RE = re.compile(r"\bdata-(?:src|original)\s*=\s*([\"'])([^\"']+)\1", re.IGNORECASE)
_SRC_ATTR_RE = re.compile(r"(?:^|\s)src\s*=\s*([\"'])[^\"']*\1", re.IGNORECASE)
_LOADING_ATTR_RE = re.compile(r"\sloading\s*=\s*([\"'])lazy\1", re.IGNORECASE)
_BULLET_RE = re.compile(r"^(\s*)[*+]\s+")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)(?:\s+\"[^\"]*\")?\)")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")


@dataclass(frozen=True)
class ContentPolicy:
    platform_id: str
    output_format: str = "markdown"
    supports_tables: bool = True
    strip_html_comments: bool = True
    strip_unsafe_html: bool = True
    remove_empty_images: bool = True
    max_blank_lines: int = 1
    normalize_bullets: bool = True
    convert_tables_to_text: bool = False
    fix_lazy_images: bool = True
    allow_external_links: bool = True

    def summary(self) -> dict[str, Any]:
        return asdict(self)


_POLICIES: dict[str, ContentPolicy] = {
    "cnblogs": ContentPolicy(platform_id="cnblogs", output_format="markdown", supports_tables=True),
    "csdn": ContentPolicy(platform_id="csdn", output_format="markdown", supports_tables=True),
    "juejin": ContentPolicy(platform_id="juejin", output_format="markdown", supports_tables=True),
    # MetaWeblog targets arbitrary self-hosted blogs with unknown theme CSS:
    # degrade pipe tables into readable "表头：值；…" lines so they never
    # overflow or render unstyled, while native Markdown platforms keep tables.
    "metaweblog": ContentPolicy(
        platform_id="metaweblog",
        output_format="markdown",
        supports_tables=True,
        convert_tables_to_text=True,
    ),
}


def content_policy_for(platform_id: str) -> ContentPolicy:
    key = (platform_id or "").strip().lower()
    return _POLICIES.get(key) or ContentPolicy(platform_id=key or "unknown")


def content_policy_summary(platform_id: str) -> dict[str, Any]:
    return content_policy_for(platform_id).summary()


def _split_table_row(line: str) -> list[str]:
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [cell.strip() for cell in row.split("|")]


def _convert_markdown_tables(text: str) -> str:
    """Convert simple pipe tables into readable lines for table-less editors."""
    lines = text.split("\n")
    out: list[str] = []
    index = 0
    while index < len(lines):
        current = lines[index]
        if "|" in current and index + 1 < len(lines) and _TABLE_SEP_RE.match(lines[index + 1]):
            headers = _split_table_row(current)
            index += 2
            rows: list[list[str]] = []
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                rows.append(_split_table_row(lines[index]))
                index += 1
            for row in rows:
                cells = []
                for cell_index, header in enumerate(headers):
                    value = row[cell_index] if cell_index < len(row) else ""
                    if value:
                        cells.append(f"{header}：{value}" if header else value)
                if cells:
                    out.append("；".join(cells))
            continue
        out.append(current)
        index += 1
    return "\n".join(out)


def _fix_lazy_images(text: str) -> str:
    def repair(match: re.Match[str]) -> str:
        tag = match.group(0)
        if _SRC_ATTR_RE.search(tag):
            return _LOADING_ATTR_RE.sub("", tag)
        lazy = _LAZY_SRC_RE.search(tag)
        if not lazy:
            return tag
        tag = _LOADING_ATTR_RE.sub("", tag)
        tag = re.sub(r"\sdata-(?:src|original)\s*=\s*([\"'])[^\"']*\1", "", tag, flags=re.IGNORECASE)
        return re.sub(
            r"<img\b",
            f'<img src="{lazy.group(2)}"',
            tag,
            count=1,
            flags=re.IGNORECASE,
        )

    return _IMG_TAG_RE.sub(repair, text)


def _normalize_bullets(text: str) -> str:
    return "\n".join(_BULLET_RE.sub(r"\1- ", line) for line in text.split("\n"))


def _strip_external_links(text: str) -> str:
    return _MD_LINK_RE.sub(lambda match: match.group(1), text)


def _sanitize_plain_text(text: str, policy: ContentPolicy) -> str:
    if policy.strip_html_comments:
        text = _COMMENT_RE.sub("", text)
    if policy.strip_unsafe_html:
        text = _BLOCK_TAG_RE.sub("", text)
        text = _SELF_CLOSING_BLOCK_RE.sub("", text)
    if policy.remove_empty_images:
        text = _EMPTY_MD_IMAGE_RE.sub("", text)
        text = _EMPTY_HTML_IMAGE_RE.sub("", text)
    if policy.fix_lazy_images:
        text = _fix_lazy_images(text)
    if policy.convert_tables_to_text:
        text = _convert_markdown_tables(text)
    if policy.normalize_bullets:
        text = _normalize_bullets(text)
    if not policy.allow_external_links:
        text = _strip_external_links(text)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    blank_limit = max(0, int(policy.max_blank_lines)) + 1
    text = re.sub(r"\n{" + str(blank_limit + 1) + r",}", "\n" * blank_limit, text)
    return text.strip("\n")


def preprocess_markdown(
    platform_id: str,
    content: str,
    *,
    policy_override: ContentPolicy | None = None,
) -> str:
    """Normalize platform content without touching fenced code blocks."""
    if not isinstance(content, str) or not content:
        return ""
    policy = policy_override or content_policy_for(platform_id)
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
