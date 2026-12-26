"""Tests for the publishing writing-assistant usage ledger."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.publishing import assist_usage
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    yield


def test_empty_usage_summary_returns_seven_zero_days():
    summary = assist_usage.get_usage_summary("user-a")
    assert summary["today"]["requests"] == 0
    assert summary["today"]["total_tokens"] == 0
    assert summary["totals"]["requests"] == 0
    assert len(summary["daily"]) == 7
    assert all(day["requests"] == 0 for day in summary["daily"])
    assert summary["models"] == []
    assert summary["recent"] == []


def test_records_success_failure_models_and_user_isolation():
    assist_usage.record_generation(
        "user-a",
        action="draft",
        platform="cnblogs",
        model="orca-free-deepseek",
        model_label="Orca 免费 · DeepSeek",
        success=True,
        attempts=1,
        duration_ms=1200,
        prompt_tokens=500,
        completion_tokens=700,
        total_tokens=1200,
    )
    assist_usage.record_generation(
        "user-a",
        action="polish",
        platform="csdn",
        model="zai-free-glm",
        model_label="Z.ai 免费 · GLM",
        success=False,
        attempts=2,
        duration_ms=800,
        failed_models=["orca-free-deepseek", "zai-free-glm"],
        error="全部模型失败",
    )
    assist_usage.record_generation(
        "user-a",
        action="metadata",
        platform="juejin",
        model="orca-free-deepseek",
        model_label="Orca 免费 · DeepSeek",
        success=True,
        attempts=2,
        duration_ms=900,
        prompt_tokens=100,
        completion_tokens=150,
        total_tokens=250,
        failed_models=["zai-free-glm"],
    )

    summary = assist_usage.get_usage_summary("user-a")
    assert summary["totals"]["requests"] == 3
    assert summary["totals"]["succeeded"] == 2
    assert summary["totals"]["failed"] == 1
    assert summary["totals"]["total_tokens"] == 1450
    assert summary["today"]["requests"] == 3
    assert summary["models"][0]["model"] == "orca-free-deepseek"
    assert summary["models"][0]["requests"] == 2
    assert summary["models"][0]["total_tokens"] == 1450
    assert summary["models"][1]["model"] == "zai-free-glm"
    assert summary["models"][1]["failed"] == 1
    assert len(summary["recent"]) == 3
    assert summary["recent"][0]["action"] == "metadata"
    assert summary["recent"][0]["failed_models"] == ["zai-free-glm"]
    assert summary["recent"][1]["success"] is False
    assert summary["recent"][1]["error"] == "全部模型失败"

    other = assist_usage.get_usage_summary("user-b")
    assert other["totals"]["requests"] == 0
    assert other["recent"] == []


def test_recent_records_are_capped_and_ledger_survives_corrupt_file(monkeypatch: pytest.MonkeyPatch):
    for index in range(25):
        assist_usage.record_generation(
            "user-a",
            action="metadata",
            platform="cnblogs",
            model="orca-free-deepseek",
            model_label="Orca",
            success=True,
            attempts=1,
            duration_ms=index,
            total_tokens=10,
        )
    summary = assist_usage.get_usage_summary("user-a")
    assert summary["totals"]["requests"] == 25
    assert len(summary["recent"]) == 10
    assert summary["recent"][0]["duration_ms"] == 24

    path = assist_usage._usage_path("user-a")
    path.write_text("{not json", encoding="utf-8")
    recovered = assist_usage.get_usage_summary("user-a")
    assert recovered["totals"]["requests"] == 0
    assert recovered["recent"] == []
