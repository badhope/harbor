"""Deterministic checks for templated / AI-sounding Chinese article phrasing."""

from __future__ import annotations

import re

_AI_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"首先[\s，,、：:]"),
    re.compile(r"其次[\s，,、：:]"),
    re.compile(r"最后[\s，,、：:]"),
    re.compile(r"最后[，,].{0,10}(我们|可以|总结|整体)"),
    re.compile(r"综上所述|总而言之|总的来说|由此可见|值得注意的是|不难发现"),
    re.compile(r"不是.{1,24}而是"),
    re.compile(r"在当今|随着.{1,24}的发展|本文将|让我们一起|希望(?:这篇|对你有)|无论你是|看完这篇|带领读者|帮助读者|引导读者"),
    re.compile(r"总之[，,]"),
    re.compile(r"这意味着.{0,18}(?:时代|未来|变革)"),
    re.compile(r"赋能|抓手|护城河|未来可期|一文讲透|深度解析|全景解析|多维度|全方位"),
    re.compile(r"极大提升|显著优化|显著提升|质的飞跃"),
    re.compile(r"不仅.{1,24}而且|既.{1,16}又|一方面.{1,32}另一方面"),
    re.compile(r"不难发现|需要注意的是|需要指出的是|值得一提的是"),
    re.compile(r"在.{1,20}的背景下|在.{1,20}时代"),
    re.compile(r"希望.{0,8}(?:对你|对大家|能帮|可以帮)"),
]


def _paragraph_style_issues(text: str) -> list[str]:
    """Catch essay-like uniform paragraphs even when no template phrase hit."""
    cleaned = re.sub(r"```.*?```", "", text or "", flags=re.DOTALL)
    paragraphs = []
    for raw in re.split(r"\n\s*\n", cleaned):
        para = " ".join(line.strip() for line in raw.splitlines() if line.strip()).strip()
        if not para or len(para) < 40:
            continue
        if para.startswith(("#", "-", "*", ">", "|", "1.", "2.", "3.", "4.", "5.")):
            continue
        paragraphs.append(para)
    issues: list[str] = []
    long_paragraphs = 0
    sentence_counts: list[int] = []
    for para in paragraphs:
        count = len(re.findall(r"[。！？!?]", para)) or 1
        sentence_counts.append(count)
        if len(para) >= 180 and count >= 5:
            long_paragraphs += 1
    if long_paragraphs:
        issues.append(f"大段落（{long_paragraphs} 段超过 5 句）")
    if len(sentence_counts) >= 4:
        uniform = sum(1 for n in sentence_counts if 3 <= n <= 5) / len(sentence_counts)
        if uniform >= 0.65:
            issues.append("段落长度过于整齐")
    return issues


def find_ai_style_hits(text: str) -> list[str]:
    """Return distinct template-like phrases found outside fenced code blocks."""
    cleaned = re.sub(r"```.*?```", "", text or "", flags=re.DOTALL)
    hits: list[str] = []
    for pattern in _AI_PATTERNS:
        for match in pattern.finditer(cleaned):
            snippet = match.group(0).strip()
            if snippet and snippet not in hits:
                hits.append(snippet)
    for issue in _paragraph_style_issues(text):
        if issue not in hits:
            hits.append(issue)
    return hits


_NUMERIC_CLAIM_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(篇|条|次|秒|毫秒|分钟|字|%|个|台|人|天|周|个月|年|行|万|k|K|tokens|Token|token|GB|GiB|MB|ms|B\b|倍)"
)
_BENCHMARK_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?\s*±\s*\d+(?:\.\d+)?")


def content_completeness_issues(text: str) -> list[str]:
    """Catch truncated drafts, unclosed code fences and foreign image embeds.

    This runs before publishing so a partial model response never reaches a
    platform merely because it crossed the minimum character count.
    """
    raw = str(text or "").strip()
    if not raw:
        return ["正文为空"]
    issues: list[str] = []
    lines = raw.splitlines()
    fence_lines = [line for line in lines if line.lstrip().startswith("```")]
    if len(fence_lines) % 2 != 0:
        issues.append("代码块未闭合（``` 数量为奇数）")
    external_images = re.findall(r"!\[[^\]]*\]\(https?://[^)\s]+\)", raw, flags=re.IGNORECASE)
    if external_images:
        issues.append(f"包含外部图片链接（{len(external_images)} 处）")
    html_images = re.findall(r"<img\b[^>]*src=[\"']https?://", raw, flags=re.IGNORECASE)
    if html_images:
        issues.append(f"包含外部 HTML 图片（{len(html_images)} 处）")
    nonempty = [line.strip() for line in lines if line.strip()]
    if nonempty:
        last = nonempty[-1]
        inside_fence = len(fence_lines) % 2 != 0
        if not inside_fence and not last.startswith("```"):
            terminal = "。！？.!?|）)]】》」』”\"`"
            if last[-1] not in terminal:
                issues.append("正文结尾不完整（最后一行没有收束）")
    return issues


def unsupported_numeric_claims(text: str, brief: str) -> list[str]:
    """Return factual-looking quantities not present in the topic brief.

    Small structural counts (<= 10) are ignored because lists and steps often
    legitimately use them; larger quantities must come from the supplied brief.
    """
    fenced_blocks = re.findall(r"```.*?```", text or "", flags=re.DOTALL)
    cleaned = re.sub(r"```.*?```", "", text or "", flags=re.DOTALL)
    cleaned = re.sub(r"`[^`]*`", "", cleaned)
    brief_numbers = set(re.findall(r"\d+(?:\.\d+)?", brief or ""))
    # Numbers that appear in runnable code examples are grounded by the
    # example itself (sleep durations, buffer sizes, thresholds), so prose may
    # cite them without being flagged as fabricated statistics.
    brief_numbers |= set(re.findall(r"\d+(?:\.\d+)?", "\n".join(fenced_blocks)))
    count_units = {
        "篇", "条", "次", "个", "台", "人", "天", "周", "个月", "年", "行", "万", "倍", "k", "K",
        "字", "字符", "句", "段", "张", "份", "组", "处", "类", "种", "位", "层", "页", "步", "轮", "列", "项",
    }
    found: list[str] = []
    for match in _NUMERIC_CLAIM_RE.finditer(cleaned):
        number = match.group(1)
        unit = match.group(2)
        try:
            numeric = float(number)
        except ValueError:
            continue
        if number in brief_numbers:
            continue
        if numeric <= 10 and unit in count_units:
            continue
        claim = match.group(0).strip()
        if claim not in found:
            found.append(claim)
    for match in _BENCHMARK_NUMBER_RE.finditer(cleaned):
        numbers = re.findall(r"\d+(?:\.\d+)?", match.group(0))
        if all(number in brief_numbers for number in numbers):
            continue
        claim = match.group(0).strip()
        if claim not in found:
            found.append(claim)
    return found
