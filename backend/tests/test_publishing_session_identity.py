from pathlib import Path

import pytest

from app.publishing.adapters import browser_support
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


def test_session_identity_binds_first_account_and_flags_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    session = browser_support.session_file("csdn")
    session.parent.mkdir(parents=True, exist_ok=True)
    session.write_text("{}", encoding="utf-8")

    first = browser_support.bind_session_identity("csdn", {"username": "alice"})
    assert first["ok"] is True and first["mismatch"] is False
    assert browser_support.load_session_identity("csdn") == {"username": "alice"}

    same = browser_support.bind_session_identity("csdn", {"username": "alice"})
    assert same["ok"] is True and same["mismatch"] is False

    changed = browser_support.bind_session_identity("csdn", {"username": "bob"})
    assert changed["ok"] is False
    assert changed["mismatch"] is True
    assert changed["changed_keys"] == ["username"]
    assert browser_support.load_session_identity("csdn") == {"username": "alice"}
