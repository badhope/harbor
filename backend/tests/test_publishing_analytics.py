"""Tests for traffic analysis and the weekly review feedback loop."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.publishing import analytics
from harbor.config import paths as paths_module
from harbor.config.paths import Paths

CST = ZoneInfo("Asia/Shanghai")


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    yield


def _snapshot() -> dict:
    now = datetime(2026, 12, 26, 20, 0, tzinfo=CST)
    articles = []
    specs = [
        ("csdn", "高1", "MCP 教程：Python 写一个带错误处理的 MCP Server", 400, 2.0),
        ("csdn", "高2", "SQLite WAL 下 busy_timeout 失效：一次写锁排查", 360, 4.0),
        ("csdn", "高3", "SQLite 索引优化：一次慢查询排查", 330, 6.0),
        ("csdn", "低1", "我给发布中台补了 14 条回读测试", 80, 3.0),
        ("csdn", "低2", "版本历史写了三个月才发现：裁剪从没跑过", 70, 5.0),
        ("juejin", "掘1", "Agent 说发布成功，文章却 404：我补了 4 张回读收据", 300, 3.0),
        ("juejin", "掘2", "SSE 断线重连后任务卡住：环形缓冲补回事件", 110, 5.0),
        ("juejin", "掘低", "同义标签越攒越乱：我写了 427 行治理", 7, 0.2),
        ("cnblogs", "博1", "DeepSeek API 接入教程：流式输出与 Function Calling", 249, 2.0),
        ("cnblogs", "博2", "SQLite WAL 写锁排查", 190, 8.0),
    ]
    for platform, aid, title, views, days_ago in specs:
        articles.append(
            {
                "platform": platform,
                "id": aid,
                "title": title,
                "url": f"https://example.com/{platform}/{aid}",
                "published_at": (now.timestamp() - days_ago * 86400),
                "views": views,
                "likes": 1,
                "comments": 0,
                "collects": 0,
                "displays": 30 if platform == "juejin" else None,
            }
        )
    return {
        "date": "2026-12-26",
        "platforms": {
            p: {"ok": True, "count": len([a for a in articles if a["platform"] == p]), "articles": [a for a in articles if a["platform"] == p], "error": None}
            for p in ("cnblogs", "csdn", "juejin")
        },
    }


def test_analyze_traffic_builds_platform_insights_and_recommends_juejin_slowdown():
    insights = analytics.analyze_traffic(_snapshot(), now=datetime(2026, 12, 26, 20, 0, tzinfo=CST))
    assert insights["platforms"]["csdn"]["last_30d_mature_median"] > 0
    assert insights["platforms"]["csdn"]["top_concepts"]
    keywords = [item["keyword"] for item in insights["platforms"]["csdn"]["top_concepts"]]
    assert "SQLite" in keywords or "MCP" in keywords
    assert insights["platforms"]["juejin"]["suggested_daily"] == 1
    assert "展现中位" in insights["platforms"]["juejin"]["frequency_reason"]
    assert "MCP" in insights["guidance"] or "SQLite" in insights["guidance"]
    report = analytics.build_report(insights)
    assert "三平台内容流量周报" in report
    assert "高流量主题词" in report
    assert "下周写作策略" in report


def test_traffic_guidance_and_frequency_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    snapshot = _snapshot()
    for p, entry in snapshot["platforms"].items():
        for article in entry["articles"]:
            if isinstance(article["published_at"], float):
                article["published_at"] = datetime.fromtimestamp(article["published_at"], tz=CST).isoformat()
    insights = analytics.analyze_traffic(snapshot, now=datetime(2026, 12, 26, 20, 0, tzinfo=CST))
    root = analytics._analytics_dir("user-a")
    analytics._write_private(root / "latest.json", __import__("json").dumps(insights, ensure_ascii=False))
    assert analytics.traffic_guidance("user-a")
    assert "每天 1 篇" in analytics.should_skip_slot("user-a", "juejin", "opinion")
    assert analytics.should_skip_slot("user-a", "juejin", "tutorial") == ""
    assert analytics.should_skip_slot("user-a", "csdn", "tutorial") == ""


def test_model_priority_env_orders_writing_models(monkeypatch: pytest.MonkeyPatch):
    from app.publishing import assist

    class M:
        def __init__(self, name, fallbacks=None):
            self.name = name
            self.fallbacks = fallbacks or []

    config = type("C", (), {"models": [M("chat-default"), M("strong-a"), M("strong-b"), M("backup")]})()
    monkeypatch.setenv("HARBOR_PUBLISHING_MODELS", "strong-b,strong-a,missing")
    names = [name for name, _ in assist._model_candidates(config, None)]
    assert names[:3] == ["strong-b", "strong-a", "chat-default"]


def test_pin_text_and_daily_topics_are_traffic_oriented(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.publishing import daily, engagement
    text = engagement._pin_text("user-a")
    assert 80 <= len(text) <= 300
    topics = [t["id"] for t in daily._TOPICS["tutorial"]]
    assert "mcp-python-tool" in topics and "ollama-local-qwen" in topics
    instructions = daily._build_instructions(
        "juejin", "tutorial", daily.select_topic("juejin", "tutorial", "2026-12-27"), "2026-12-27", "高流量主题：MCP、SQLite"
    )
    assert "流量复盘约束" in instructions
    assert "前 15 字" in instructions
