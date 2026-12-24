"""Per-user publishing content profile and SOP preferences.

These preferences live outside the public skill text so an individual writer
can keep voice, taboos, tag habits and extra rules across agents and drafts.
The publishing workbench preflight and the ``publishing_profile`` agent tool
both read this single store.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harbor.community.publishing.store import read_profile_file

from .store import publishing_user_root

_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _profile_path(user_id: str) -> Path:
    return publishing_user_root(user_id) / "profile.json"


def _write_profile(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    finally:
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass


def get_profile(user_id: str) -> dict[str, Any]:
    return read_profile_file(_profile_path(user_id))


def save_profile(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    record = {
        "voice": str(payload.get("voice") or "").strip(),
        "taboos": [str(item).strip() for item in (payload.get("taboos") or []) if str(item).strip()],
        "signature_tags": [str(item).strip() for item in (payload.get("signature_tags") or []) if str(item).strip()],
        "extra_rules": str(payload.get("extra_rules") or "").strip(),
        "updated_at": _now(),
    }
    with _LOCK:
        _write_profile(_profile_path(user_id), record)
    return record


def check_content_against_profile(draft: dict[str, Any], profile: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return ``(errors, warnings)`` from deterministic profile checks."""
    errors: list[str] = []
    warnings: list[str] = []
    title = str(draft.get("title") or "")
    summary = str(draft.get("summary") or "")
    content = str(draft.get("content_md") or "")
    tags = [str(item) for item in (draft.get("tags") or [])]
    combined = "\n".join([title, summary, content, " ".join(tags)]).casefold()
    for taboo in profile.get("taboos") or []:
        term = str(taboo).strip()
        if term and term.casefold() in combined:
            message = f"内容画像禁区「{term}」出现在稿件中"
            if message not in errors:
                errors.append(message)
    preferred = [str(item).strip() for item in (profile.get("signature_tags") or []) if str(item).strip()]
    if preferred:
        tag_set = {item.casefold() for item in tags}
        if not any(item.casefold() in tag_set for item in preferred):
            warnings.append(f"内容画像建议标签：{', '.join(preferred[:6])}")
    return errors, warnings
