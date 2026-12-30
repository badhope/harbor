"""Per-platform publishing concurrency slots and failure backoff.

Inspired by Postiz/Mixpost provider-level concurrency controls (ideas only; no
code copied). Slots and exponential failure windows are persisted under the
Harbor base directory and guarded by ``fcntl.flock`` so limits are shared
across worker processes/instances instead of living in one Python process.
Rate-limit cooldowns are handled separately by ``account_state`` and are never
bypassed here.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

try:  # POSIX (production Linux); Windows falls back to in-process state.
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

from harbor.config.paths import get_paths

_SEMAPHORES: dict[str, asyncio.Semaphore] = {}
_FAILURE_UNTIL: dict[str, float] = {}
_FAILURE_COUNT: dict[str, int] = {}
_SLOT_POLL_SECONDS = 0.05
_STALE_SLOT_SECONDS = 3600.0


def platform_concurrency(platform: str) -> int:
    key = "".join(ch if ch.isalnum() else "_" for ch in (platform or "default").upper())
    raw = os.getenv(f"HARBOR_PUBLISH_CONCURRENCY_{key}", "").strip()
    try:
        value = int(raw)
    except ValueError:
        value = 2
    return max(1, min(value, 16))


def _platform_key(platform: str) -> str:
    raw = (platform or "default").lower()
    clean = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in raw)
    return clean or "default"


def _queue_dir() -> Path | None:
    try:
        base = get_paths().base_dir
    except Exception:  # noqa: BLE001
        return None
    path = base / "publishing_queue"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return path


def _state_path(platform: str) -> Path | None:
    directory = _queue_dir()
    return directory / f"{_platform_key(platform)}.json" if directory else None


def _lock_path(platform: str) -> Path | None:
    directory = _queue_dir()
    return directory / f"{_platform_key(platform)}.lock" if directory else None


class _FileStateLock:
    def __init__(self, path: Path | None):
        self.path = path
        self.handle: Any = None

    def __enter__(self) -> None:
        if self.path is None or fcntl is None:
            return
        try:
            self.handle = self.path.open("a+", encoding="utf-8")
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        except OSError:
            self.handle = None

    def __exit__(self, *args: object) -> None:
        if self.handle is not None:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                self.handle.close()
            except OSError:
                pass
            self.handle = None


def _read_state(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(path: Path | None, state: dict[str, Any]) -> None:
    if path is None:
        return
    temp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.chmod(temp, 0o600)
        temp.replace(path)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _live_slots(raw_slots: Any, now: float) -> list[dict[str, Any]]:
    live: list[dict[str, Any]] = []
    if not isinstance(raw_slots, list):
        return live
    for entry in raw_slots:
        if not isinstance(entry, dict):
            continue
        try:
            pid = int(entry.get("pid") or 0)
            ts = float(entry.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if now - ts > _STALE_SLOT_SECONDS or not _pid_alive(pid):
            continue
        live.append({"pid": pid, "ts": ts})
    return live


def _acquire_file_slot(platform: str) -> None:
    path = _state_path(platform)
    if path is None:
        return
    limit = platform_concurrency(platform)
    lock = _lock_path(platform)
    while True:
        with _FileStateLock(lock):
            state = _read_state(path)
            now = time.time()
            slots = _live_slots(state.get("slots"), now)
            if len(slots) < limit:
                slots.append({"pid": os.getpid(), "ts": now})
                state["slots"] = slots
                _write_state(path, state)
                return
            state["slots"] = slots
            _write_state(path, state)
        time.sleep(_SLOT_POLL_SECONDS)


def _release_file_slot(platform: str) -> None:
    path = _state_path(platform)
    if path is None:
        return
    lock = _lock_path(platform)
    with _FileStateLock(lock):
        state = _read_state(path)
        now = time.time()
        slots = _live_slots(state.get("slots"), now)
        removed = False
        for index in range(len(slots) - 1, -1, -1):
            if slots[index].get("pid") == os.getpid():
                slots.pop(index)
                removed = True
                break
        if removed:
            state["slots"] = slots
            _write_state(path, state)


def semaphore_for(platform: str) -> asyncio.Semaphore:
    key = (platform or "default").lower()
    sem = _SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(platform_concurrency(key))
        _SEMAPHORES[key] = sem
    return sem


def reset_semaphores() -> None:
    """Clear cached semaphores (tests or config reloads)."""
    _SEMAPHORES.clear()


@asynccontextmanager
async def platform_publish_slot(platform: str) -> AsyncIterator[None]:
    async with semaphore_for(platform):
        await asyncio.to_thread(_acquire_file_slot, platform)
        try:
            yield
        finally:
            await asyncio.to_thread(_release_file_slot, platform)


def record_failure(platform: str, *, base_seconds: float = 30.0, now: float | None = None) -> float:
    """Record a transient/rate-limit failure and return the exponential backoff window."""
    key = (platform or "default").lower()
    path = _state_path(platform)
    lock = _lock_path(platform)
    with _FileStateLock(lock):
        state = _read_state(path)
        count = max(int(state.get("failure_count") or 0), _FAILURE_COUNT.get(key, 0)) + 1
        delay = min(base_seconds * (2 ** min(count - 1, 5)), 30 * 60)
        until = (now if now is not None else time.time()) + delay
        state.update({"failure_count": count, "failure_until": until})
        _write_state(path, state)
    _FAILURE_COUNT[key] = count
    _FAILURE_UNTIL[key] = until
    return delay


def retry_after_seconds(platform: str, *, now: float | None = None) -> float:
    key = (platform or "default").lower()
    state = _read_state(_state_path(platform))
    try:
        until = float(state.get("failure_until"))
    except (TypeError, ValueError):
        until = _FAILURE_UNTIL.get(key, 0.0)
    current = now if now is not None else time.time()
    return max(0.0, until - current)


def clear_failures(platform: str) -> None:
    key = (platform or "default").lower()
    path = _state_path(platform)
    lock = _lock_path(platform)
    with _FileStateLock(lock):
        state = _read_state(path)
        state.pop("failure_count", None)
        state.pop("failure_until", None)
        _write_state(path, state)
    _FAILURE_UNTIL.pop(key, None)
    _FAILURE_COUNT.pop(key, None)


def reset_failures() -> None:
    _FAILURE_UNTIL.clear()
    _FAILURE_COUNT.clear()
    directory = _queue_dir()
    if directory is not None:
        for path in directory.glob("*.json"):
            try:
                path.unlink()
            except OSError:
                pass
