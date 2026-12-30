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


def test_account_alias_uses_separate_session_and_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    default_file = browser_support.session_file("csdn")
    alias_file = browser_support.session_file("csdn", "work")
    assert default_file == tmp_path / "csdn" / "session.json"
    assert alias_file == tmp_path / "csdn" / "accounts" / "work.json"
    assert browser_support.identity_file("csdn", "work").name == "work.identity.json"
    with pytest.raises(ValueError):
        browser_support.normalize_alias("../escape")
    with browser_support.use_account_alias("work"):
        assert browser_support.active_account_alias() == "work"
        assert browser_support.session_file("csdn") == alias_file
    assert browser_support.active_account_alias() is None
