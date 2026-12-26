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


def find_ai_style_hits(text: str) -> list[str]:
    """Return distinct template-like phrases found outside fenced code blocks."""
    cleaned = re.sub(r"```.*?```", "", text or "", flags=re.DOTALL)
    hits: list[str] = []
    for pattern in _AI_PATTERNS:
        for match in pattern.finditer(cleaned):
            snippet = match.group(0).strip()
            if snippet and snippet not in hits:
                hits.append(snippet)
    return hits


_NUMERIC_CLAIM_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(篇|条|次|秒|分钟|字|%|个|台|人|天|周|个月|年|行|万|k|K|tokens|Token|token)"
)


def unsupported_numeric_claims(text: str, brief: str) -> list[str]:
    """Return factual-looking quantities not present in the topic brief.

    Small structural counts (<= 10) are ignored because lists and steps often
    legitimately use them; larger quantities must come from the supplied brief.
    """
    cleaned = re.sub(r"```.*?```", "", text or "", flags=re.DOTALL)
    cleaned = re.sub(r"`[^`]*`", "", cleaned)
    brief_numbers = set(re.findall(r"\d+(?:\.\d+)?", brief or ""))
    found: list[str] = []
    for match in _NUMERIC_CLAIM_RE.finditer(cleaned):
        number = match.group(1)
        try:
            numeric = float(number)
        except ValueError:
            continue
        if numeric <= 10 or number in brief_numbers:
            continue
        claim = match.group(0).strip()
        if claim not in found:
            found.append(claim)
    return found
