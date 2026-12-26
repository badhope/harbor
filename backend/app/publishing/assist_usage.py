"""Per-user usage ledger for the publishing writing assistant.

The ledger stores lifetime counters, a short daily series, per-model totals
and the latest generation records under each user's publishing directory.
It never stores prompts or generated content.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .store import publishing_user_root

_LOCK = threading.RLock()
_MAX_RECENT = 20
_MAX_DAILY_KEYS = 30
_CST = timezone(timedelta(hours=8))
_COUNTER_KEYS = ("requests", "succeeded", "failed", "prompt_tokens", "completion_tokens", "total_tokens")


def _now() -> datetime:
    return datetime.now(UTC)


def _today_key(now: datetime | None = None) -> str:
    current = (now or _now()).astimezone(_CST)
    return current.strftime("%Y-%m-%d")


def _empty_counters() -> dict[str, int]:
    return {key: 0 for key in _COUNTER_KEYS}


def _empty_daily(date: str) -> dict[str, Any]:
    return {"date": date, **_empty_counters()}


def _usage_path(user_id: str) -> Path:
    return publishing_user_root(user_id) / "assist_usage.json"


def _clean_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _normalize_counters(raw: Any) -> dict[str, int]:
    source = raw if isinstance(raw, dict) else {}
    return {key: _clean_int(source.get(key)) for key in _COUNTER_KEYS}


def _normalize_daily_entry(date: str, raw: Any) -> dict[str, Any]:
    return {"date": date, **_normalize_counters(raw)}


def _normalize_model_entry(name: str, raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    label = str(source.get("model_label") or name).strip() or name
    return {"model": name, "model_label": label[:120], **_normalize_counters(source)}


def _normalize_recent(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    return {
        "id": str(raw.get("id") or uuid.uuid4().hex),
        "created_at": str(raw.get("created_at") or ""),
        "date": str(raw.get("date") or ""),
        "action": str(raw.get("action") or ""),
        "platform": str(raw.get("platform") or ""),
        "model": str(raw.get("model") or ""),
        "model_label": str(raw.get("model_label") or raw.get("model") or ""),
        "success": bool(raw.get("success")),
        "attempts": _clean_int(raw.get("attempts")) or 1,
        "duration_ms": _clean_int(raw.get("duration_ms")),
        "prompt_tokens": _clean_int(raw.get("prompt_tokens")),
        "completion_tokens": _clean_int(raw.get("completion_tokens")),
        "total_tokens": _clean_int(raw.get("total_tokens")),
        "failed_models": [str(item)[:120] for item in (raw.get("failed_models") or []) if str(item).strip()],
        "error": str(raw.get("error") or "")[:240],
    }


def _empty_store() -> dict[str, Any]:
    return {
        "version": 1,
        "totals": _empty_counters(),
        "daily": {},
        "models": {},
        "recent": [],
    }


def _load(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty_store()
    except (OSError, ValueError):
        return _empty_store()
    if not isinstance(raw, dict):
        return _empty_store()
    daily = {}
    for date, entry in (raw.get("daily") or {}).items():
        date_key = str(date)[:10]
        if len(date_key) == 10:
            daily[date_key] = _normalize_daily_entry(date_key, entry)
    models = {}
    for name, entry in (raw.get("models") or {}).items():
        model_name = str(name)[:120]
        if model_name:
            models[model_name] = _normalize_model_entry(model_name, entry)
    recent = []
    for item in raw.get("recent") or []:
        normalized = _normalize_recent(item)
        if normalized is not None:
            recent.append(normalized)
    return {
        "version": 1,
        "totals": _normalize_counters(raw.get("totals")),
        "daily": daily,
        "models": models,
        "recent": recent[:_MAX_RECENT],
    }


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


def _add_counters(target: dict[str, Any], prompt_tokens: int, completion_tokens: int, total_tokens: int, success: bool) -> None:
    target["requests"] = _clean_int(target.get("requests")) + 1
    if success:
        target["succeeded"] = _clean_int(target.get("succeeded")) + 1
    else:
        target["failed"] = _clean_int(target.get("failed")) + 1
    target["prompt_tokens"] = _clean_int(target.get("prompt_tokens")) + prompt_tokens
    target["completion_tokens"] = _clean_int(target.get("completion_tokens")) + completion_tokens
    target["total_tokens"] = _clean_int(target.get("total_tokens")) + total_tokens


def record_generation(
    user_id: str,
    *,
    action: str,
    platform: str,
    model: str,
    model_label: str,
    success: bool,
    attempts: int,
    duration_ms: int,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    failed_models: list[str] | None = None,
    error: str = "",
) -> dict[str, Any]:
    """Append one generation outcome to the user's usage ledger."""
    now = _now()
    local = now.astimezone(_CST)
    date_key = local.strftime("%Y-%m-%d")
    prompt = _clean_int(prompt_tokens)
    completion = _clean_int(completion_tokens)
    total = _clean_int(total_tokens) or prompt + completion
    model_name = (model or "unknown")[:120]
    label = (model_label or model_name)[:120]
    failed = [str(item)[:120] for item in (failed_models or []) if str(item).strip()]
    record = {
        "id": uuid.uuid4().hex,
        "created_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "date": date_key,
        "action": str(action or "")[:32],
        "platform": str(platform or "")[:32],
        "model": model_name,
        "model_label": label,
        "success": bool(success),
        "attempts": max(1, _clean_int(attempts)),
        "duration_ms": _clean_int(duration_ms),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
        "failed_models": failed,
        "error": str(error or "")[:240],
    }
    path = _usage_path(user_id)
    with _LOCK:
        data = _load(path)
        _add_counters(data["totals"], prompt, completion, total, bool(success))
        daily = data["daily"].setdefault(date_key, _empty_daily(date_key))
        _add_counters(daily, prompt, completion, total, bool(success))
        model_entry = data["models"].setdefault(
            model_name,
            {"model": model_name, "model_label": label, **_empty_counters()},
        )
        model_entry["model_label"] = label
        _add_counters(model_entry, prompt, completion, total, bool(success))
        data["recent"].insert(0, record)
        data["recent"] = data["recent"][:_MAX_RECENT]
        # Keep a rolling 30-day window while preserving lifetime totals.
        for old_key in sorted(data["daily"])[:-_MAX_DAILY_KEYS]:
            data["daily"].pop(old_key, None)
        _write_json(path, data)
    return record


def get_usage_summary(user_id: str, *, days: int = 7) -> dict[str, Any]:
    """Return today, lifetime, 7-day, per-model and recent usage views."""
    span = max(1, min(30, int(days or 7)))
    data = _load(_usage_path(user_id))
    today_key = _today_key()
    today_entry = data["daily"].get(today_key) or _empty_daily(today_key)
    today = _normalize_daily_entry(today_key, today_entry)
    series = []
    base = datetime.strptime(today_key, "%Y-%m-%d")
    for offset in range(span - 1, -1, -1):
        date_key = (base - timedelta(days=offset)).strftime("%Y-%m-%d")
        series.append(_normalize_daily_entry(date_key, data["daily"].get(date_key)))
    models = sorted(
        data["models"].values(),
        key=lambda item: (-item.get("requests", 0), item.get("model", "")),
    )
    recent = data["recent"][:10]
    return {
        "today": today,
        "totals": data["totals"],
        "daily": series,
        "models": models,
        "recent": recent,
    }
