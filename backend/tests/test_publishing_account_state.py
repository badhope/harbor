from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.publishing import account_state
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


def test_account_rate_limit_pause_and_expiry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    now = datetime(2026, 12, 30, 8, 0, tzinfo=UTC)
    state = account_state.record_rate_limit("user-a", "csdn", reason="请求频繁", minutes=30, now=now)
    assert state["paused"] is True
    assert state["paused_until"] == "2026-12-30T08:30:00Z"
    assert state["pause_reason"] == "请求频繁"
    assert account_state.get_account_state("user-a", "csdn", now=now + timedelta(minutes=10))["paused"] is True
    assert account_state.get_account_state("user-a", "csdn", now=now + timedelta(minutes=31))["paused"] is False
    cleared = account_state.clear_pause("user-a", "csdn")
    assert cleared["paused"] is False
