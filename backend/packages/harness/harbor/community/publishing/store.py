"""Shared storage helpers for the per-user publishing content profile.

Both the publishing workbench API and the ``publishing_profile`` agent tool
read the same ``publishing/profile.json`` file, so normalization lives here
instead of being duplicated in two layers.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def empty_profile() -> dict[str, Any]:
    return {
        "voice": "",
        "taboos": [],
        "signature_tags": [],
        "extra_rules": "",
        "updated_at": None,
    }


def normalize_profile(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return empty_profile()
    return {
        "voice": str(data.get("voice") or ""),
        "taboos": [str(item) for item in (data.get("taboos") or []) if str(item).strip()],
        "signature_tags": [str(item) for item in (data.get("signature_tags") or []) if str(item).strip()],
        "extra_rules": str(data.get("extra_rules") or ""),
        "updated_at": data.get("updated_at"),
    }


def read_profile_file(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return empty_profile()
    return normalize_profile(data)
