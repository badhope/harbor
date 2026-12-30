"""Normalized publication lifecycle stages and error history helpers.

Inspired by Postiz's explicit post state machine (ideas only). Harbor keeps its
existing stored publication statuses unchanged for API compatibility and layers
a small derived stage plus bounded error history on top.
"""

from __future__ import annotations

from typing import Any

from .error_kinds import classify_publish_error
from .jsonio import now_iso

ERROR_HISTORY_LIMIT = 10

_STATUS_TO_STAGE = {
    "verified": "verified",
    "published": "published",
    "verification_failed": "reviewing",
    "failed": "failed",
}


def publication_stage(record: dict[str, Any] | None) -> str:
    """Return one of draft/scheduled/verified/published/reviewing/failed.

    A failed record that already carries a platform post id is treated as an
    uncertain result in review, never as a safe retry.
    """
    if not record:
        return "draft"
    if record.get("draft") is True:
        return "draft"
    status = str(record.get("status") or "failed")
    if status == "failed" and record.get("post_id"):
        return "reviewing"
    return _STATUS_TO_STAGE.get(status, "failed")


def append_error_history(
    existing: list[dict[str, Any]] | None,
    *,
    error: str | None,
    status: str,
    at: str | None = None,
) -> list[dict[str, Any]]:
    """Append a compact error entry, skipping consecutive duplicates; cap length."""
    history = [item for item in (existing or []) if isinstance(item, dict)][-ERROR_HISTORY_LIMIT:]
    message = str(error or "").strip()
    if not message:
        return history
    kind = classify_publish_error(message, status=status) or {}
    entry = {
        "at": at or now_iso(),
        "status": str(status or "failed"),
        "error": message[:500],
        "error_kind": kind.get("code") or "unknown",
    }
    if history and history[-1].get("error") == entry["error"] and history[-1].get("status") == entry["status"]:
        return history
    history.append(entry)
    return history[-ERROR_HISTORY_LIMIT:]
