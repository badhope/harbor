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


def test_content_policy_platform_differences_and_overrides():
    from app.publishing.adapters.content_policy import ContentPolicy

    raw = (
        "## 对比\n\n"
        "* 第一项\n"
        "+ 第二项\n\n"
        "| 指标 | 值 |\n| --- | --- |\n| 延迟 | 12ms |\n\n"
        '<p><img data-src="https://cdn.example.com/a.png" loading="lazy" alt="图"></p>\n\n'
        "看[外部文档](https://docs.example.com/a)。\n\n"
        "```\n* 保持星号\n| 表格 | 原样 |\n```"
    )
    cleaned = preprocess_markdown("cnblogs", raw)
    assert "- 第一项" in cleaned and "- 第二项" in cleaned
    assert '<img src="https://cdn.example.com/a.png"' in cleaned
    assert 'loading="lazy"' not in cleaned
    assert "[外部文档](https://docs.example.com/a)" in cleaned
    assert "* 保持星号" in cleaned and "| 表格 | 原样 |" in cleaned
    meta_cleaned = preprocess_markdown("metaweblog", raw)
    assert "| 指标 | 值 |" not in meta_cleaned
    assert "指标：延迟；值：12ms" in meta_cleaned
    assert "| 表格 | 原样 |" in meta_cleaned

    csdn_cleaned = preprocess_markdown("csdn", raw)
    assert "| 指标 | 值 |" in csdn_cleaned and "| --- | --- |" in csdn_cleaned

    table_policy = ContentPolicy(
        platform_id="demo",
        supports_tables=False,
        convert_tables_to_text=True,
        allow_external_links=False,
    )
    converted = preprocess_markdown("demo", raw, policy_override=table_policy)
    assert "| 指标 | 值 |" not in converted
    assert "指标：延迟；值：12ms" in converted
    assert "外部文档" in converted and "https://docs.example.com/a" not in converted
    assert "| 表格 | 原样 |" in converted
