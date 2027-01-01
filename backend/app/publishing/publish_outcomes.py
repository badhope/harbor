"""Shared account pause / failure-backoff transitions after a publish result."""

from __future__ import annotations

import logging
from typing import Any

from . import account_state, publish_queue

logger = logging.getLogger(__name__)


def apply_publish_outcome(user_id: str, platform: str, saved: dict[str, Any]) -> None:
    """Update per-account pause and platform failure backoff from a saved record."""
    try:
        error_kind = str(saved.get("error_kind") or "")
        status = str(saved.get("status") or "")
        if error_kind == "rate_limit":
            account_state.record_rate_limit(
                user_id,
                platform,
                reason=str(saved.get("error") or "平台触发限流")[:200],
            )
            publish_queue.record_failure(platform)
        elif error_kind == "transient" and status in {"failed", "verification_failed"}:
            publish_queue.record_failure(platform)
        elif status in {"verified", "published"}:
            account_state.clear_pause(user_id, platform)
            publish_queue.clear_failures(platform)
    except Exception:  # noqa: BLE001 - state update must not hide the publish result
        logger.warning("Could not update account rate-limit state", exc_info=True)
