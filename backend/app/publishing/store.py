"""File-backed storage for the user's publishing drafts and publication records.

The generic chat runtime already owns conversations, runs and scheduled tasks.
This module stores only publishing-domain state: editable drafts and the
platform-specific outcomes of publishing them. Every record is a separate JSON
file under the caller's Harbor user directory so concurrent edits to different
drafts never contend and no dashboard database migration is required.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harbor.config.paths import get_paths, make_safe_user_id

logger = logging.getLogger(__name__)

_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_WRITE_LOCK = threading.RLock()


class DraftRevisionConflict(Exception):
    """Raised when an update was prepared against an older draft revision."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _user_root(user_id: str) -> Path:
    safe_user_id = make_safe_user_id(user_id)
    return get_paths().user_dir(safe_user_id) / "publishing"


def _drafts_dir(user_id: str) -> Path:
    return _user_root(user_id) / "drafts"


def _publications_dir(user_id: str) -> Path:
    return _user_root(user_id) / "publications"


def _validate_id(record_id: str) -> str:
    if not isinstance(record_id, str) or not _ID_RE.fullmatch(record_id):
        raise ValueError("invalid record id")
    return record_id


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("Ignoring unreadable publishing record: %s", path)
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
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
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass


def _draft_path(user_id: str, draft_id: str) -> Path:
    return _drafts_dir(user_id) / f"{_validate_id(draft_id)}.json"


def _publication_path(user_id: str, publication_id: str) -> Path:
    return _publications_dir(user_id) / f"{_validate_id(publication_id)}.json"


def create_draft(user_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    now = _now()
    draft = {
        "id": uuid.uuid4().hex,
        **fields,
        "revision": 1,
        "created_at": now,
        "updated_at": now,
    }
    with _WRITE_LOCK:
        _write_json(_draft_path(user_id, draft["id"]), draft)
    return draft


def get_draft(user_id: str, draft_id: str) -> dict[str, Any] | None:
    return _read_json(_draft_path(user_id, draft_id))


def list_drafts(user_id: str) -> list[dict[str, Any]]:
    directory = _drafts_dir(user_id)
    if not directory.is_dir():
        return []
    drafts: list[dict[str, Any]] = []
    for path in directory.glob("*.json"):
        if not _ID_RE.fullmatch(path.stem):
            continue
        data = _read_json(path)
        if data is not None:
            drafts.append(data)
    drafts.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return drafts


def update_draft(
    user_id: str,
    draft_id: str,
    fields: dict[str, Any],
    *,
    expected_revision: int | None = None,
) -> dict[str, Any] | None:
    with _WRITE_LOCK:
        path = _draft_path(user_id, draft_id)
        current = _read_json(path)
        if current is None:
            return None
        current_revision = current.get("revision", 1)
        if expected_revision is not None and current_revision != expected_revision:
            raise DraftRevisionConflict
        updated = {
            **current,
            **fields,
            "id": current["id"],
            "revision": int(current_revision) + 1,
            "created_at": current["created_at"],
            "updated_at": _now(),
        }
        _write_json(path, updated)
        return updated


def delete_draft(user_id: str, draft_id: str) -> bool:
    with _WRITE_LOCK:
        path = _draft_path(user_id, draft_id)
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False


def create_publication(user_id: str, record: dict[str, Any]) -> dict[str, Any]:
    publication = {
        "id": uuid.uuid4().hex,
        "created_at": _now(),
        **record,
    }
    with _WRITE_LOCK:
        _write_json(_publication_path(user_id, publication["id"]), publication)
    return publication


def get_publication(user_id: str, publication_id: str) -> dict[str, Any] | None:
    return _read_json(_publication_path(user_id, publication_id))


def update_publication(user_id: str, publication_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    with _WRITE_LOCK:
        path = _publication_path(user_id, publication_id)
        current = _read_json(path)
        if current is None:
            return None
        updated = {**current, **fields, "id": current["id"], "created_at": current["created_at"]}
        _write_json(path, updated)
        return updated


def list_publications(user_id: str, *, draft_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    directory = _publications_dir(user_id)
    if not directory.is_dir():
        return []
    records: list[dict[str, Any]] = []
    for path in directory.glob("*.json"):
        if not _ID_RE.fullmatch(path.stem):
            continue
        data = _read_json(path)
        if data is None:
            continue
        if draft_id is not None and data.get("draft_id") != draft_id:
            continue
        records.append(data)
    records.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return records[: max(1, limit)]
