"""Private per-publication structured result snapshots for read-only rechecks.

Inspired by social-auto-upload's structured publish result snapshots (ideas only).
The snapshot is a small sidecar JSON kept beside the publishing user store; it
never contains cookies, tokens, or raw session state.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .jsonio import now_iso, write_json
from .store import publishing_user_root


def results_dir(user_id: str) -> Path:
    return publishing_user_root(user_id) / "results"


def snapshot_path(user_id: str, publication_id: str) -> Path:
    return results_dir(user_id) / f"{publication_id}.json"


def write_result_snapshot(user_id: str, publication: dict[str, Any]) -> Path:
    publication_id = str(publication.get("id") or "").strip()
    if not publication_id:
        raise ValueError("publication id is required")
    payload = {
        "id": publication_id,
        "draft_id": str(publication.get("draft_id") or ""),
        "title": str(publication.get("title") or publication.get("draft_title") or ""),
        "platform": str(publication.get("platform") or "cnblogs"),
        "platform_name": str(publication.get("platform_name") or ""),
        "account": publication.get("account") or publication.get("account_alias") or "",
        "post_id": publication.get("post_id"),
        "url": str(publication.get("url") or ""),
        "edit_url": str(publication.get("edit_url") or ""),
        "status": str(publication.get("status") or "failed"),
        "error": publication.get("error"),
        "error_kind": publication.get("error_kind"),
        "created_at": publication.get("created_at"),
        "published_at": publication.get("published_at"),
        "verified_at": publication.get("verified_at"),
        "updated_at": now_iso(),
        "readonly_recheck": True,
    }
    path = snapshot_path(user_id, publication_id)
    write_json(path, payload, mode=0o600, dir_mode=0o700)
    return path


def read_result_snapshot(user_id: str, publication_id: str) -> dict[str, Any] | None:
    import json

    path = snapshot_path(user_id, publication_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
