"""Small atomic JSON/text helpers shared by publishing-domain stores.

Every publishing store keeps one record per file. Centralising the write
protocol here prevents subtle divergence between modules (some previously
lacked fsync or private permissions) while keeping the storage format plain
UTF-8 JSON that can be inspected and backed up without a database.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def read_json(
    path: Path,
    *,
    default: Any = None,
    strict: bool = False,
    logger: logging.Logger | None = None,
) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        if strict:
            raise
        if logger is not None:
            logger.warning("Ignoring unreadable record %s: %s", path, exc)
        return default


def write_json(
    path: Path,
    data: Any,
    *,
    mode: int = 0o600,
    dir_mode: int | None = None,
    fsync: bool = True,
) -> None:
    """Write JSON atomically, optionally setting private file/directory modes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None:
        try:
            path.parent.chmod(dir_mode)
        except OSError:
            pass
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            if fsync:
                handle.flush()
                os.fsync(handle.fileno())
        os.replace(temp_path, path)
        if mode is not None:
            try:
                path.chmod(mode)
            except OSError:
                pass
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def write_text_atomic(path: Path, text: str, *, mode: int = 0o600, fsync: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            if fsync:
                handle.flush()
                os.fsync(handle.fileno())
        os.replace(temp_path, path)
        if mode is not None:
            try:
                path.chmod(mode)
            except OSError:
                pass
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
