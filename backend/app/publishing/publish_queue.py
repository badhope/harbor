"""Lightweight per-platform publishing concurrency slots.

Inspired by Postiz/Mixpost provider-level concurrency controls (ideas only; no
code copied). Harbor keeps this in-process and intentionally small: one
asyncio.Semaphore per platform, configurable via
``HARBOR_PUBLISH_CONCURRENCY_<PLATFORM>`` (default 2). Rate-limit cooldowns are
handled separately by ``account_state`` and are never bypassed here.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

_SEMAPHORES: dict[str, asyncio.Semaphore] = {}
_FAILURE_UNTIL: dict[str, float] = {}
_FAILURE_COUNT: dict[str, int] = {}


def platform_concurrency(platform: str) -> int:
    key = "".join(ch if ch.isalnum() else "_" for ch in (platform or "default").upper())
    raw = os.getenv(f"HARBOR_PUBLISH_CONCURRENCY_{key}", "").strip()
    try:
        value = int(raw)
    except ValueError:
        value = 2
    return max(1, min(value, 16))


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
        yield


def record_failure(platform: str, *, base_seconds: float = 30.0, now: float | None = None) -> float:
    """Record a transient/rate-limit failure and return the exponential backoff window."""
    key = (platform or "default").lower()
    count = _FAILURE_COUNT.get(key, 0) + 1
    _FAILURE_COUNT[key] = count
    delay = min(base_seconds * (2 ** min(count - 1, 5)), 30 * 60)
    _FAILURE_UNTIL[key] = (now if now is not None else time.time()) + delay
    return delay


def retry_after_seconds(platform: str, *, now: float | None = None) -> float:
    key = (platform or "default").lower()
    until = _FAILURE_UNTIL.get(key, 0.0)
    current = now if now is not None else time.time()
    return max(0.0, until - current)


def clear_failures(platform: str) -> None:
    key = (platform or "default").lower()
    _FAILURE_UNTIL.pop(key, None)
    _FAILURE_COUNT.pop(key, None)


def reset_failures() -> None:
    _FAILURE_UNTIL.clear()
    _FAILURE_COUNT.clear()
