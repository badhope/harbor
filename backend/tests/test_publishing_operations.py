"""Tests for the publishing operations overview aggregator."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.publishing import operations
from app.publishing.store import create_draft, create_publication, publishing_user_root
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    yield


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_load_operations_summarizes_all_sources_and_strips_raw_previews():
    root = publishing_user_root("user-a")
    _write(
        root / "analytics" / "latest.json",
        {
            "date": "2026-12-26",
            "generated_at": "2026-12-26T20:15:03+08:00",
            "guidance": "博客园：近 7 天中位 32 阅读；掘金降频。",
            "report_path": "/secret/report.md",
            "platforms": {
                "juejin": {
                    "total_articles": 178,
                    "last_7d": {"count": 12, "views": 640, "median_views": 22, "mature_median_views": 25},
                    "previous_7d": {"count": 5, "views": 396, "median_views": 62},
                    "recent_vs_baseline_pct": -55.8,
                    "suggested_daily": 1,
                    "frequency_reason": "48h 展现中位 12 < 100",
                    "top_concepts": [{"keyword": "SQLite", "count": 4, "median_views": 66.5}],
                    "bottom_concepts": [{"keyword": "测试", "count": 2, "median_views": 20}],
                    "top_30d": [{"id": "1", "title": "高流量", "url": "https://example.com/1", "views": 300, "likes": 2, "displays": 5091}],
                    "bottom_30d": [{"id": "2", "title": "低流量", "url": "https://example.com/2", "views": 7}],
                    "error": None,
                },
                "csdn": {"total_articles": 779, "error": "采集失败"},
            },
        },
    )
    _write(
        root / "analytics" / "rewrites.json",
        {
            "date": "2026-12-26",
            "items": [
                {
                    "platform": "cnblogs",
                    "id": "24015057",
                    "old_title": "旧标题",
                    "new_title": "新标题",
                    "fields": ["title", "summary"],
                    "verified": True,
                }
            ],
        },
    )
    _write(
        root / "engagement" / "2026-12-25" / "juejin.json",
        {"date": "2026-12-25", "platform": "juejin", "status": "failed", "actions": {"signin": {"status": "failed"}}, "errors": []},
    )
    _write(
        root / "engagement" / "2026-12-26" / "juejin.json",
        {
            "date": "2026-12-26",
            "platform": "juejin",
            "status": "completed",
            "started_at": "2026-12-26T21:50:00+08:00",
            "actions": {
                "signin": {"status": "already_signed", "preview": "RAW-SECRET-PAGE"},
                "feed_likes": {"status": "done", "items": [{"id": "1"}, {"id": "2"}]},
                "follow_back": {"status": "done", "clicked": 0},
            },
            "errors": [],
        },
    )
    _write(
        root / "engagement" / "2026-12-26" / "csdn.json",
        {
            "date": "2026-12-26",
            "platform": "csdn",
            "status": "completed",
            "actions": {"traffic_coupon": {"status": "no_available_coupon"}, "comment_reply": {"status": "skipped_no_question"}},
            "errors": ["timeout"],
        },
    )
    _write(
        root / "automation" / "runs" / "2026-12-26" / "juejin-tutorial.json",
        {
            "date": "2026-12-26",
            "platform": "juejin",
            "kind": "tutorial",
            "status": "published_unverified",
            "title": "教程标题",
            "url": "https://juejin.cn/post/1",
            "warnings": ["初稿偏短"],
            "updated_at": "2026-12-26T12:30:00Z",
        },
    )
    _write(
        root / "automation" / "runs" / "2026-12-25" / "csdn-story.json",
        {"date": "2026-12-25", "platform": "csdn", "kind": "story", "status": "failed", "error": "preflight", "updated_at": "2026-12-25T21:15:00Z"},
    )
    _write(
        root / "resources" / "2026-12-26" / "state.json",
        {
            "date": "2026-12-26",
            "pack": {"ok": True, "title": "工具检查模板", "description": "desc", "tags": ["Agent", "Python"], "category": "人工智能", "zip_bytes": 1734, "zip_path": "/secret/a.zip"},
            "upload": {"status": "submitted", "verified": "CSDN 上传成功", "manage_url": "https://mp.csdn.net/manage"},
        },
    )

    result = operations.load_operations("user-a")

    assert result["analytics"]["date"] == "2026-12-26"
    by_platform = {item["platform"]: item for item in result["analytics"]["platforms"]}
    assert by_platform["juejin"]["label"] == "稀土掘金"
    assert by_platform["juejin"]["suggested_daily"] == 1
    assert by_platform["juejin"]["top_articles"][0]["title"] == "高流量"
    assert by_platform["csdn"]["error"] == "采集失败"
    assert result["analytics"]["rewrites"][0]["new_title"] == "新标题"
    assert "/secret/report.md" not in json.dumps(result, ensure_ascii=False)

    engagement = result["engagement"]
    assert engagement["date"] == "2026-12-26"
    assert [item["platform"] for item in engagement["platforms"]] == ["csdn", "juejin"]
    juejin = engagement["platforms"][1]
    actions = {item["name"]: item for item in juejin["actions"]}
    assert actions["signin"]["status"] == "already_signed"
    assert actions["feed_likes"]["count"] == 2
    assert actions["follow_back"]["count"] == 0
    assert "RAW-SECRET-PAGE" not in json.dumps(result, ensure_ascii=False)

    recent = result["automation"]["recent_runs"]
    assert result["automation"]["latest_date"] == "2026-12-26"
    assert recent[0]["kind_label"] == "教程"
    assert recent[1]["error"] == "preflight"
    assert result["resources"]["title"] == "工具检查模板"
    assert result["resources"]["zip_bytes"] == 1734
    assert "/secret/a.zip" not in json.dumps(result, ensure_ascii=False)


def test_load_operations_includes_only_future_schedule_items():
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    create_draft(
        "user-a",
        {
            "platform": "juejin",
            "title": "未来稿件",
            "publish_at": (now + timedelta(hours=3)).isoformat(),
            "platform_settings": {},
        },
    )
    create_draft(
        "user-a",
        {
            "platform": "cnblogs",
            "title": "过去稿件",
            "publish_at": (now - timedelta(hours=3)).isoformat(),
            "platform_settings": {},
        },
    )
    create_publication(
        "user-a",
        {
            "draft_id": "d1",
            "platform": "csdn",
            "title": "定时发布记录",
            "fields": {"publish_mode": "scheduled", "publish_at": (now + timedelta(days=1)).isoformat()},
            "url": "",
        },
    )
    result = operations.load_operations("user-a", now=now)
    upcoming = result["upcoming"]
    assert {item["title"] for item in upcoming} == {"未来稿件", "定时发布记录"}
    assert upcoming[0]["title"] == "未来稿件"  # sorted by publish_at
    assert result["analytics"] is None
    assert result["engagement"] is None
    assert result["resources"] is None
    assert result["automation"]["recent_runs"] == []


def test_summarize_scheduled_tasks_filters_publishing_tasks_and_parses_role_platform():
    now = datetime(2026, 12, 28, 2, 0, tzinfo=UTC)
    tasks = [
        {
            "id": "task-daily",
            "title": "CSDN 每日教程",
            "prompt": '请只调用一次工具 publishing_daily_run，参数 platform="csdn", kind="tutorial", dry_run=false。',
            "schedule_type": "cron",
            "schedule_spec": {"cron": "35 20 * * *"},
            "timezone": "Asia/Shanghai",
            "status": "enabled",
            "next_run_at": "2026-12-28T12:35:00+00:00",
            "last_run_at": "2026-12-27T12:35:04+00:00",
            "last_error": "Error code: 400 - prompt too long",
            "active_run_status": None,
        },
        {
            "id": "task-unrelated",
            "title": "每日天气提醒",
            "prompt": "提醒我查看天气",
            "schedule_spec": {"cron": "0 8 * * *"},
            "status": "enabled",
            "next_run_at": "2026-12-28T00:00:00+00:00",
        },
        {
            "id": "task-engage",
            "title": "博客园每日互动",
            "prompt": 'publishing_engage_run platform="cnblogs"',
            "schedule_spec": {"cron": "20 17 * * *"},
            "status": "paused",
            "next_run_at": "2026-12-27T09:20:00+00:00",
            "last_error": "",
        },
    ]
    result = operations.summarize_scheduled_tasks(tasks, now=now)
    assert [item["id"] for item in result] == ["task-daily", "task-engage"]
    daily, engage = result
    assert daily["role"] == "daily" and daily["platform"] == "csdn" and daily["platform_label"] == "CSDN"
    assert daily["next_run_at"] == "2026-12-28T12:35:00+00:00"
    assert "prompt too long" in (daily["last_error"] or "")
    assert engage["role"] == "engage" and engage["platform"] == "cnblogs"
    assert engage["next_run_at"] is None  # past next_run_at is hidden
    assert engage["status"] == "paused"
    # no raw prompt leaks through
    assert "dry_run" not in json.dumps(result, ensure_ascii=False)


def test_render_markdown_report_contains_sections_and_no_raw_preview():
    report = operations.render_markdown_report(
        {
            "generated_at": "2026-12-28T02:00:00Z",
            "analytics": {
                "date": "2026-12-27",
                "guidance": "维持三平台节奏，掘金降频。",
                "platforms": [
                    {
                        "platform": "juejin",
                        "label": "稀土掘金",
                        "total_articles": 178,
                        "last_7d": {"count": 12, "views": 640, "median_views": 22, "mature_median_views": 25},
                        "recent_vs_baseline_pct": -55.8,
                        "suggested_daily": 1,
                        "top_concepts": [{"keyword": "SQLite"}],
                        "bottom_concepts": [{"keyword": "测试"}],
                        "low_articles": [{"title": "低流量样例", "views": 7}],
                        "error": None,
                    }
                ],
                "rewrites": [{"platform_label": "博客园", "id": "1", "old_title": "旧", "new_title": "新", "verified": True}],
            },
            "engagement": {
                "date": "2026-12-27",
                "platforms": [{"label": "掘金", "status": "completed", "actions": [{"name": "signin", "status": "already_signed", "count": None}], "errors": []}],
            },
            "automation": {"recent_runs": [{"date": "2026-12-27", "platform_label": "CSDN", "kind_label": "教程", "status": "published_unverified", "title": "标题", "url": "https://example.com/a", "error": ""}]},
            "resources": {"date": "2026-12-27", "title": "资源包", "status": "submitted"},
            "upcoming": [],
            "scheduled_tasks": [{"title": "掘金每日教程", "role_label": "自动发稿", "cron": "30 12 * * *", "next_run_at": "2026-12-28T04:30:00Z", "status": "enabled", "last_error": ""}],
        }
    )
    assert "# Harbor 发布运营报告" in report
    assert "| 稀土掘金 | 178 | 12 | 640 | 25 | -55.8% | 1 |" in report
    assert "旧 → 新" in report
    assert "掘金每日教程" in report
    assert "RAW-SECRET-PAGE" not in report
    assert "/opt/harbor" not in report
