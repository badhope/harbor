"""File-backed storage for the user's publishing drafts and publication records.

The generic chat runtime already owns conversations, runs and scheduled tasks.
This module stores only publishing-domain state: editable drafts and the
platform-specific outcomes of publishing them. Every record is a separate JSON
file under the caller's Harbor user directory so concurrent edits to different
drafts never contend and no dashboard database migration is required.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from harbor.config.paths import get_paths, make_safe_user_id

from .jsonio import now_iso, read_json, write_json

logger = logging.getLogger(__name__)

_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_WRITE_LOCK = threading.RLock()
MAX_DRAFT_VERSIONS = 50

DRAFT_FIELD_KEYS = (
    "platform",
    "title",
    "content_md",
    "summary",
    "slug",
    "tags",
    "collections",
    "categories",
    "site_category",
    "featured_image",
    "type",
    "article_type",
    "source_url",
    "password",
    "is_aigc",
    "access",
    "display_on_home",
    "allow_comments",
    "rss",
    "pinned",
    "in_site_candidate",
    "in_site_home",
    "publish_at",
    "platform_settings",
)


class DraftRevisionConflict(Exception):
    """Raised when an update was prepared against an older draft revision."""


def _user_root(user_id: str) -> Path:
    safe_user_id = make_safe_user_id(user_id)
    return get_paths().user_dir(safe_user_id) / "publishing"


def publishing_user_root(user_id: str) -> Path:
    """Public accessor for sibling publishing-domain stores (credentials, profile)."""
    return _user_root(user_id)


def _drafts_dir(user_id: str) -> Path:
    return _user_root(user_id) / "drafts"


def _publications_dir(user_id: str) -> Path:
    return _user_root(user_id) / "publications"


def _versions_dir(user_id: str, draft_id: str) -> Path:
    return _user_root(user_id) / "draft_versions" / _validate_id(draft_id)


def _media_dir(user_id: str) -> Path:
    return _user_root(user_id) / "media"


def _validate_id(record_id: str) -> str:
    if not isinstance(record_id, str) or not _ID_RE.fullmatch(record_id):
        raise ValueError("invalid record id")
    return record_id


def _read_json(path: Path) -> dict[str, Any] | None:
    data = read_json(path, logger=logger)
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    write_json(path, data)


def _draft_path(user_id: str, draft_id: str) -> Path:
    return _drafts_dir(user_id) / f"{_validate_id(draft_id)}.json"


def _publication_path(user_id: str, publication_id: str) -> Path:
    return _publications_dir(user_id) / f"{_validate_id(publication_id)}.json"


def _snapshot_draft_version(user_id: str, draft: dict[str, Any]) -> None:
    """Persist the full draft snapshot for its current revision, pruning old ones."""
    revision = int(draft.get("revision") or 1)
    directory = _versions_dir(user_id, draft["id"])
    directory.mkdir(parents=True, exist_ok=True)
    _write_json(directory / f"{revision}.json", draft)
    revisions: list[int] = []
    for path in directory.glob("*.json"):
        if path.stem.isdigit():
            revisions.append(int(path.stem))
    revisions.sort()
    for stale in revisions[:-MAX_DRAFT_VERSIONS]:
        try:
            (directory / f"{stale}.json").unlink()
        except FileNotFoundError:
            pass


def create_draft(user_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    now = now_iso()
    draft = {
        "id": uuid.uuid4().hex,
        **fields,
        "revision": 1,
        "created_at": now,
        "updated_at": now,
    }
    with _WRITE_LOCK:
        _write_json(_draft_path(user_id, draft["id"]), draft)
        _snapshot_draft_version(user_id, draft)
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
            "updated_at": now_iso(),
        }
        _write_json(path, updated)
        _snapshot_draft_version(user_id, updated)
        return updated


def list_draft_versions(user_id: str, draft_id: str) -> list[dict[str, Any]]:
    directory = _versions_dir(user_id, draft_id)
    if not directory.is_dir():
        return []
    versions: list[dict[str, Any]] = []
    for path in directory.glob("*.json"):
        if not path.stem.isdigit():
            continue
        snapshot = _read_json(path)
        if snapshot is None:
            continue
        versions.append(
            {
                "revision": int(path.stem),
                "title": str(snapshot.get("title") or ""),
                "type": str(snapshot.get("type") or "article"),
                "chars": len(str(snapshot.get("content_md") or "")),
                "updated_at": str(snapshot.get("updated_at") or ""),
            }
        )
    versions.sort(key=lambda item: item["revision"], reverse=True)
    return versions


def get_draft_version(user_id: str, draft_id: str, revision: int) -> dict[str, Any] | None:
    if revision < 1:
        raise ValueError("invalid revision")
    return _read_json(_versions_dir(user_id, draft_id) / f"{revision}.json")


def restore_draft_version(
    user_id: str,
    draft_id: str,
    revision: int,
    *,
    expected_revision: int | None = None,
) -> dict[str, Any] | None:
    """Restore a draft from a saved version as a new current revision."""
    with _WRITE_LOCK:
        path = _draft_path(user_id, draft_id)
        current = _read_json(path)
        if current is None:
            return None
        current_revision = int(current.get("revision", 1))
        if expected_revision is not None and current_revision != expected_revision:
            raise DraftRevisionConflict
        snapshot = get_draft_version(user_id, draft_id, revision)
        if snapshot is None:
            return None
        restored = {
            **current,
            **{key: snapshot.get(key) for key in DRAFT_FIELD_KEYS if key in snapshot},
            "id": current["id"],
            "revision": current_revision + 1,
            "created_at": current["created_at"],
            "updated_at": now_iso(),
        }
        _write_json(path, restored)
        _snapshot_draft_version(user_id, restored)
        return restored


def delete_draft(user_id: str, draft_id: str) -> bool:
    with _WRITE_LOCK:
        path = _draft_path(user_id, draft_id)
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        version_dir = _versions_dir(user_id, draft_id)
        if version_dir.is_dir():
            for version_path in version_dir.glob("*.json"):
                try:
                    version_path.unlink()
                except FileNotFoundError:
                    pass
            try:
                version_dir.rmdir()
            except OSError:
                pass
        return True


def create_publication(user_id: str, record: dict[str, Any]) -> dict[str, Any]:
    publication = {
        "id": uuid.uuid4().hex,
        "created_at": now_iso(),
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


def _sorted_publications(user_id: str, *, draft_id: str | None = None) -> list[dict[str, Any]]:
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
    return records


def list_publications(
    user_id: str,
    *,
    draft_id: str | None = None,
    limit: int = 30,
    offset: int = 0,
) -> list[dict[str, Any]]:
    records, _ = list_publications_page(user_id, draft_id=draft_id, limit=limit, offset=offset)
    return records


def list_publications_page(
    user_id: str,
    *,
    draft_id: str | None = None,
    limit: int = 30,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Return one newest-first page plus the total count before slicing."""
    records = _sorted_publications(user_id, draft_id=draft_id)
    total = len(records)
    start = max(0, offset)
    return records[start : start + max(1, limit)], total


def list_all_publications(user_id: str, *, draft_id: str | None = None) -> list[dict[str, Any]]:
    return _sorted_publications(user_id, draft_id=draft_id)


def create_media(user_id: str, record: dict[str, Any]) -> dict[str, Any]:
    media = {
        "id": uuid.uuid4().hex,
        "created_at": now_iso(),
        **record,
    }
    with _WRITE_LOCK:
        _write_json(_media_dir(user_id) / f"{media['id']}.json", media)
    return media


def list_media(
    user_id: str,
    *,
    limit: int = 100,
    folder: str | None = None,
    favorite_only: bool = False,
) -> list[dict[str, Any]]:
    directory = _media_dir(user_id)
    if not directory.is_dir():
        return []
    records: list[dict[str, Any]] = []
    folder_filter = (folder or "").strip().lower()
    for path in directory.glob("*.json"):
        if not _ID_RE.fullmatch(path.stem):
            continue
        data = _read_json(path)
        if data is None:
            continue
        if favorite_only and not bool(data.get("favorite")):
            continue
        if folder_filter and str(data.get("folder") or "").strip().lower() != folder_filter:
            continue
        records.append(data)
    # favorites first, then newest first within each group
    records.sort(
        key=lambda item: (bool(item.get("favorite")), str(item.get("created_at") or "")),
        reverse=True,
    )
    return records[: max(1, limit)]


def update_media(user_id: str, media_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    with _WRITE_LOCK:
        try:
            path = _media_dir(user_id) / f"{_validate_id(media_id)}.json"
        except ValueError:
            return None
        current = _read_json(path)
        if current is None:
            return None
        updated = {**current, **fields, "id": current["id"], "created_at": current["created_at"]}
        _write_json(path, updated)
        return updated


def delete_media(user_id: str, media_id: str) -> bool:
    with _WRITE_LOCK:
        try:
            path = _media_dir(user_id) / f"{_validate_id(media_id)}.json"
        except ValueError:
            return False
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False
