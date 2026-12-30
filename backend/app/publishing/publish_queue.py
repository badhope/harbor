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
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

_SEMAPHORES: dict[str, asyncio.Semaphore] = {}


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
