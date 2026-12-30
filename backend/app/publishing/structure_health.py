"""Page/API structure drift detection for publishing accounts.

Each adapter may attach a compact ``structure_signature`` (top-level and
one-level nested response keys) to its account check result.  We persist the
first healthy signature as a per-account baseline and flag later changes as
``structure_changed`` so a platform UI/API refactor never silently degrades
into generic publish failures.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .jsonio import now_iso, read_json, write_json
from .store import publishing_user_root


def build_signature(payload_keys: list[str], nested: dict[str, list[str]] | None = None) -> dict[str, Any]:
    clean_nested = {
        str(key): sorted({str(item) for item in values if str(item)})
        for key, values in (nested or {}).items()
    }
    return {
        "keys": sorted({str(item) for item in payload_keys if str(item)}),
        "nested": clean_nested,
    }


def _baseline_path(user_id: str, platform: str) -> Path:
    safe = "".join(ch for ch in (platform or "unknown").lower() if ch.isalnum() or ch in {"_", "-"}) or "unknown"
    return publishing_user_root(user_id) / "structure_baselines" / f"{safe}.json"


def _diff(expected: list[str], actual: list[str]) -> tuple[list[str], list[str]]:
    expected_set, actual_set = set(expected), set(actual)
    return sorted(actual_set - expected_set), sorted(expected_set - actual_set)


def evaluate_structure(
    user_id: str,
    platform: str,
    signature: Any,
) -> dict[str, Any]:
    if not isinstance(signature, dict) or not signature.get("keys"):
        return {}
    path = _baseline_path(user_id, platform)
    stored = read_json(path, default={})
    baseline = stored.get("signature") if isinstance(stored, dict) else None
    if not isinstance(baseline, dict) or not baseline.get("keys"):
        write_json(
            path,
            {
                "platform": platform,
                "signature": signature,
                "confirmed_at": now_iso(),
                "updated_at": now_iso(),
            },
            mode=0o600,
            dir_mode=0o700,
        )
        return {"structure_status": "stable", "structure_changed": False, "structure_warning": ""}

    added, removed = _diff(baseline.get("keys") or [], signature.get("keys") or [])
    nested_changes: list[str] = []
    baseline_nested = baseline.get("nested") or {}
    current_nested = signature.get("nested") or {}
    for key in sorted(set(baseline_nested) | set(current_nested)):
        nested_added, nested_removed = _diff(
            baseline_nested.get(key) or [], current_nested.get(key) or []
        )
        if nested_added:
            nested_changes.append(f"{key} +{','.join(nested_added)}")
        if nested_removed:
            nested_changes.append(f"{key} -{','.join(nested_removed)}")
    changed = bool(added or removed or nested_changes)
    if not changed:
        return {"structure_status": "stable", "structure_changed": False, "structure_warning": ""}
    parts: list[str] = []
    if added:
        parts.append("新增 " + "、".join(added))
    if removed:
        parts.append("缺少 " + "、".join(removed))
    parts.extend(nested_changes)
    warning = "平台接口/页面结构可能变化：" + "；".join(parts[:6]) + "。请人工确认账号与发布链路。"
    return {
        "structure_status": "changed",
        "structure_changed": True,
        "structure_warning": warning,
        "structure_added": added,
        "structure_removed": removed,
        "structure_nested_changes": nested_changes[:12],
    }


def confirm_structure(user_id: str, platform: str, signature: Any | None = None) -> dict[str, Any]:
    """Accept the current signature as the new baseline (user-confirmed)."""
    path = _baseline_path(user_id, platform)
    existing = read_json(path, default={})
    use_signature = signature if isinstance(signature, dict) else (
        existing.get("signature") if isinstance(existing, dict) else None
    )
    if not isinstance(use_signature, dict) or not use_signature.get("keys"):
        return {}
    write_json(
        path,
        {
            "platform": platform,
            "signature": use_signature,
            "confirmed_at": now_iso(),
            "updated_at": now_iso(),
        },
        mode=0o600,
        dir_mode=0o700,
    )
    return {"platform": platform, "signature": use_signature, "confirmed_at": now_iso()}
