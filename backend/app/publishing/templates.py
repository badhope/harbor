"""Per-user reusable publishing templates for the drafting workbench."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .store import publishing_user_root

_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_LOCK = threading.RLock()
MAX_TEMPLATES = 50


class TemplateLimitExceeded(ValueError):
    """Raised when a user already has the maximum number of templates."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _templates_dir(user_id: str) -> Path:
    return publishing_user_root(user_id) / "templates"


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".template-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        Path(temp_name).replace(path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def _read(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _clean_text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _clean_tags(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    tags: list[str] = []
    seen: set[str] = set()
    for raw in value:
        tag = _clean_text(raw, 80)
        if not tag or tag in seen:
            continue
        seen.add(tag)
        tags.append(tag)
        if len(tags) >= 20:
            break
    return tags


def list_templates(user_id: str) -> list[dict[str, Any]]:
    directory = _templates_dir(user_id)
    if not directory.is_dir():
        return []
    records: list[dict[str, Any]] = []
    for path in directory.glob("*.json"):
        if not _ID_RE.fullmatch(path.stem):
            continue
        record = _read(path)
        if record is not None:
            records.append(record)
    records.sort(key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""), reverse=True)
    return records


def create_template(user_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    name = _clean_text(fields.get("name"), 80)
    if not name:
        raise ValueError("模板名称不能为空")
    now = _now()
    record = {
        "id": uuid.uuid4().hex,
        "name": name,
        "description": _clean_text(fields.get("description"), 300),
        "platform": _clean_text(fields.get("platform"), 32) or "cnblogs",
        "type": "post" if fields.get("type") == "post" else "article",
        "title": _clean_text(fields.get("title"), 200),
        "summary": _clean_text(fields.get("summary"), 1000),
        "content_md": str(fields.get("content_md") or "")[:100_000],
        "tags": _clean_tags(fields.get("tags")),
        "created_at": now,
        "updated_at": now,
    }
    with _LOCK:
        if len(list_templates(user_id)) >= MAX_TEMPLATES:
            raise TemplateLimitExceeded(f"最多保存 {MAX_TEMPLATES} 个模板")
        _write_json(_templates_dir(user_id) / f"{record['id']}.json", record)
    return record


def delete_template(user_id: str, template_id: str) -> bool:
    if not _ID_RE.fullmatch(template_id):
        return False
    path = _templates_dir(user_id) / f"{template_id}.json"
    with _LOCK:
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False
