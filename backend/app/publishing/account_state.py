"""Per-account rate-limit/pause state for publishing platforms.

Inspired by Mixpost's provider rate-limit release state (ideas only; no code
copied). When a platform classifies a failure as rate_limit, Harbor records a
short pause window instead of retrying immediately or bypassing the platform's
risk control.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .jsonio import now_iso, read_json, write_json
from .store import publishing_user_root

DEFAULT_RATE_LIMIT_PAUSE_MINUTES = 30
MAX_PAUSE_MINUTES = 24 * 60


def _state_path(user_id: str, platform: str) -> Path:
    safe = "".join(ch for ch in (platform or "unknown").lower() if ch.isalnum() or ch in {"_", "-"}) or "unknown"
    return publishing_user_root(user_id) / "account_states" / f"{safe}.json"


def _parse_iso(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def get_account_state(user_id: str, platform: str, *, now: datetime | None = None) -> dict[str, Any]:
    data = read_json(_state_path(user_id, platform), default={})
    if not isinstance(data, dict):
        data = {}
    current = now or datetime.now(UTC)
    paused_until = _parse_iso(data.get("paused_until"))
    active = paused_until is not None and paused_until > current
    return {
        "platform": platform,
        "paused": active,
        "paused_until": data.get("paused_until") if active else None,
        "pause_reason": str(data.get("pause_reason") or "") if active else "",
        "updated_at": data.get("updated_at"),
    }


def record_rate_limit(
    user_id: str,
    platform: str,
    *,
    reason: str = "",
    minutes: int = DEFAULT_RATE_LIMIT_PAUSE_MINUTES,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = now or datetime.now(UTC)
    bounded = max(1, min(int(minutes), MAX_PAUSE_MINUTES))
    until = current + timedelta(minutes=bounded)
    payload = {
        "platform": platform,
        "paused_until": until.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "pause_reason": str(reason or "平台触发限流，暂停发布").strip()[:200],
        "updated_at": now_iso(),
    }
    write_json(_state_path(user_id, platform), payload, mode=0o600, dir_mode=0o700)
    return get_account_state(user_id, platform, now=current)


def clear_pause(user_id: str, platform: str) -> dict[str, Any]:
    path = _state_path(user_id, platform)
    payload = {"platform": platform, "paused_until": None, "pause_reason": "", "updated_at": now_iso()}
    try:
        if path.exists():
            write_json(path, payload, mode=0o600)
    except OSError:
        pass
    return get_account_state(user_id, platform)
