"""Concurrency and locking regressions for publishing collaboration state."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from app.publishing import collab
from app.publishing.store import create_draft, list_drafts
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))


def test_concurrent_create_distribution_reuses_single_child(monkeypatch: pytest.MonkeyPatch):
    root = create_draft(
        "user-a",
        {
            "platform": "cnblogs",
            "title": "并发分发根稿",
            "content_md": "正文内容",
            "summary": "摘要",
            "tags": ["并发"],
            "type": "article",
        },
    )
    original_matrix = collab._matrix_entries
    original_create = collab.create_draft

    def slow_matrix(*args, **kwargs):
        time.sleep(0.05)
        return original_matrix(*args, **kwargs)

    def slow_create(*args, **kwargs):
        time.sleep(0.05)
        return original_create(*args, **kwargs)

    monkeypatch.setattr(collab, "_matrix_entries", slow_matrix)
    monkeypatch.setattr(collab, "create_draft", slow_create)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []
    outputs: list[dict] = []

    def worker() -> None:
        barrier.wait()
        try:
            outputs.append(collab.create_distribution("user-a", root["id"], ["csdn"]))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    assert len(outputs) == 2
    matrix = collab.get_distribution("user-a", root["id"])
    csdn_entries = [entry for entry in matrix["entries"] if entry["platform"] == "csdn"]
    assert len(csdn_entries) == 1
    csdn_drafts = [draft for draft in list_drafts("user-a") if draft.get("platform") == "csdn"]
    assert len(csdn_drafts) == 1


def test_batch_cancel_flag_survives_finish():
    root_id = "a" * 32
    run = collab.start_batch_run("user-a", root_id, total=2)
    collab.mark_batch_cancel("user-a", root_id)
    cancelled = collab.get_batch_run("user-a", root_id)
    assert cancelled is not None
    assert cancelled["run_id"] == run["run_id"]
    assert cancelled["cancel_requested"] is True
    finished = collab.finish_batch_run(
        "user-a", root_id, status="cancelled", published=1, failed=0, skipped=1
    )
    assert finished is not None
    assert finished["status"] == "cancelled"
    assert finished["cancel_requested"] is True
    collab.clear_batch_cancel("user-a", root_id)
    assert collab.is_batch_cancelled("user-a", root_id) is False
