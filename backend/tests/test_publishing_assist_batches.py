"""Tests for the persisted batch drafting queue."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.publishing import assist, assist_batches
from app.publishing.store import list_drafts
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    assist_batches._ACTIVE_IDS.clear()
    assist_batches._PENDING_DISPATCH.clear()
    yield
    assist_batches._ACTIVE_IDS.clear()
    assist_batches._PENDING_DISPATCH.clear()


async def _wait_for_batch(user_id: str, batch_id: str) -> dict[str, Any]:
    for _ in range(100):
        await asyncio.sleep(0.02)
        current = assist_batches.get_batch(user_id, batch_id)
        if current is not None and current.get("status") != "running":
            return current
    raise AssertionError("batch did not finish in time")


def test_create_batch_cleans_topics_and_rejects_duplicate_running_batch():
    batch = assist_batches.create_batch(
        "user-a",
        platform="csdn",
        instructions="写短一点",
        topics=[" 选题一 ", "选题一", "选题二", "  "],
    )
    assert batch["status"] == "running"
    assert batch["topics"] == ["选题一", "选题二"]
    assert [item["status"] for item in batch["items"]] == ["pending", "pending"]
    assert batch["items"][0]["index"] == 0

    assist_batches._ACTIVE_IDS.add(batch["id"])
    with pytest.raises(assist_batches.BatchConflictError):
        assist_batches.create_batch(
            "user-a", platform="csdn", instructions="", topics=["另一篇"]
        )

    with pytest.raises(ValueError):
        assist_batches.create_batch("user-a", platform="csdn", instructions="", topics=["", "  "])
    with pytest.raises(ValueError):
        assist_batches.create_batch(
            "user-a",
            platform="csdn",
            instructions="",
            topics=["1", "2", "3", "4", "5"],
        )


@pytest.mark.asyncio
async def test_run_batch_generates_drafts_sequentially(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict[str, Any]] = []

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(payload)
        index = len(calls)
        return {
            "title": f"批量标题 {index}",
            "summary": f"批量摘要 {index}",
            "content_md": f"## 批量正文 {index}\n\n这是第 {index} 篇批量生成稿件的正文内容，长度足够通过校验。",
            "tags": ["批量", "Harbor"],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    batch = assist_batches.create_batch(
        "user-a",
        platform="juejin",
        instructions="每篇 500 字以内",
        topics=["选题甲", "选题乙"],
    )
    assist_batches.start_batch_task("user-a", batch["id"])
    current = await _wait_for_batch("user-a", batch["id"])
    assert current["status"] == "completed"
    assert [item["status"] for item in current["items"]] == ["completed", "completed"]
    assert all(item["draft_id"] for item in current["items"])
    assert calls[0]["instructions"] == "选题：选题甲\n共享要求：每篇 500 字以内"
    assert calls[1]["instructions"] == "选题：选题乙\n共享要求：每篇 500 字以内"
    drafts = list_drafts("user-a")
    assert len(drafts) == 2
    titles = {draft["title"] for draft in drafts}
    assert titles == {"批量标题 1", "批量标题 2"}
    assert all(draft["platform"] == "juejin" for draft in drafts)
    assert all(draft["is_aigc"] is True for draft in drafts)


@pytest.mark.asyncio
async def test_run_batch_partial_failure_keeps_successful_draft(monkeypatch: pytest.MonkeyPatch):
    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if "失败选题" in payload["instructions"]:
            raise assist.ModelUnavailableError("模型暂时不可用：503")
        return {
            "title": "成功标题",
            "summary": "成功摘要",
            "content_md": "## 正文\n\n这是一篇足够长的批量生成正文，用于验证部分失败时仍保存成功稿件。",
            "tags": ["成功"],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    batch = assist_batches.create_batch(
        "user-a",
        platform="cnblogs",
        instructions="",
        topics=["失败选题", "成功选题"],
    )
    assist_batches.start_batch_task("user-a", batch["id"])
    current = await _wait_for_batch("user-a", batch["id"])
    assert current["status"] == "partial"
    assert current["items"][0]["status"] == "failed"
    assert "模型暂时不可用" in current["items"][0]["error"]
    assert current["items"][1]["status"] == "completed"
    assert current["items"][1]["draft_id"]
    drafts = list_drafts("user-a")
    assert [draft["title"] for draft in drafts] == ["成功标题"]


@pytest.mark.asyncio
async def test_run_batch_all_failed_marks_failed_and_stale_recovery(monkeypatch: pytest.MonkeyPatch):
    async def always_fail(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise assist.ModelUnavailableError("模型暂时不可用：503")

    monkeypatch.setattr(assist, "generate_assist", always_fail)
    batch = assist_batches.create_batch(
        "user-a", platform="csdn", instructions="", topics=["唯一选题"]
    )
    assist_batches.start_batch_task("user-a", batch["id"])
    current = await _wait_for_batch("user-a", batch["id"])
    assert current["status"] == "failed"
    assert current["items"][0]["status"] == "failed"
    assert "模型暂时不可用" in current["error"]
    assert list_drafts("user-a") == []

    stale = assist_batches.create_batch(
        "user-b", platform="cnblogs", instructions="", topics=["重启前选题"]
    )
    # Simulate a process restart: in-memory dispatch/active markers are gone.
    assist_batches._PENDING_DISPATCH.clear()
    assist_batches._ACTIVE_IDS.clear()
    recovered = assist_batches.get_batch("user-b", stale["id"])
    assert recovered is not None
    assert recovered["status"] == "failed"
    assert "服务重启" in recovered["error"]
    assert recovered["items"][0]["status"] == "failed"
    assert assist_batches.get_batch("user-b", "not-a-batch-id") is None


def test_new_batch_is_not_marked_stale_before_dispatch():
    batch = assist_batches.create_batch(
        "user-c", platform="cnblogs", instructions="", topics=["刚创建的选题"]
    )
    current = assist_batches.get_batch("user-c", batch["id"])
    assert current is not None
    assert current["status"] == "running"
    assert assist_batches.get_latest_batch("user-c")["status"] == "running"
    with pytest.raises(assist_batches.BatchConflictError):
        assist_batches.create_batch(
            "user-c", platform="cnblogs", instructions="", topics=["并发选题"]
        )


def test_undispatched_batch_expires_to_failed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(assist_batches, "_DISPATCH_GRACE_SECONDS", 0.0)
    batch = assist_batches.create_batch(
        "user-d", platform="cnblogs", instructions="", topics=["未调度选题"]
    )
    current = assist_batches.get_batch("user-d", batch["id"])
    assert current is not None
    assert current["status"] == "failed"
    assert "服务重启" in current["error"]


@pytest.mark.asyncio
async def test_cancelled_batch_fails_unfinished_items(monkeypatch: pytest.MonkeyPatch):
    started = asyncio.Event()
    never = asyncio.Event()

    async def hang(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        started.set()
        await never.wait()
        return {}

    monkeypatch.setattr(assist, "generate_assist", hang)
    batch = assist_batches.create_batch(
        "user-e", platform="cnblogs", instructions="", topics=["被取消一", "被取消二"]
    )
    assist_batches.start_batch_task("user-e", batch["id"])
    await asyncio.wait_for(started.wait(), timeout=2)
    task = assist_batches._TASKS[batch["id"]]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    current = assist_batches.get_batch("user-e", batch["id"])
    assert current is not None
    assert current["status"] == "failed"
    assert "服务关闭" in current["error"]
    assert [item["status"] for item in current["items"]] == ["failed", "failed"]
    assert all("服务关闭" in item["error"] for item in current["items"])
