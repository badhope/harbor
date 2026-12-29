"""Tests for per-platform publishing content preprocessing policies."""

from __future__ import annotations

from app.publishing import registry
from app.publishing.adapters.content_policy import (
    content_policy_summary,
    preprocess_markdown,
)


def test_preprocess_strips_unsafe_blocks_outside_code_fences():
    raw = (
        "<!-- hidden -->\n"
        "<iframe src='https://ads.example'></iframe>\n"
        "<script>alert(1)</script>\n"
        "第一段。  \n\n\n\n"
        "![空图]()\n"
        "```html\n"
        "<!-- keep this comment -->\n"
        "<iframe src='keep'></iframe>\n\n\n"
        "```\n"
        "结尾。"
    )
    cleaned = preprocess_markdown("juejin", raw)
    assert "hidden" not in cleaned
    assert "alert(1)" not in cleaned
    assert "ads.example" not in cleaned
    assert "![空图]()" not in cleaned
    assert "<!-- keep this comment -->" in cleaned
    assert "<iframe src='keep'></iframe>" in cleaned
    assert "第一段。\n\n![空图]" not in cleaned
    assert cleaned.endswith("结尾。")


def test_preprocess_preserves_clean_content_and_platform_summary():
    content = "## 标题\n\n正文段落。\n\n```python\nprint('ok')\n```"
    assert preprocess_markdown("csdn", content) == content
    summary = content_policy_summary("cnblogs")
    assert summary["output_format"] == "markdown"
    assert summary["strip_unsafe_html"] is True
    for item in registry.platform_catalog():
        assert item["content_policy"]["platform_id"] == item["id"]
