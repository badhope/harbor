"""Regression anchors: the chat-to-thread binding store must not block the event loop.

``ChannelManager`` resolves and records a conversation's thread on the Gateway
event loop for every inbound IM message (``_lookup_thread_id`` /
``_store_thread_id``). The SQL store runs every statement through the async
session (aiosqlite / asyncpg); the JSON store keeps the whole file on disk and
offloads its reads and atomic rewrites through ``asyncio.to_thread``. If either
regresses onto the loop — a synchronous driver call, a file read or rewrite, a
contended ``threading.Lock`` acquired from the loop — the strict Blockbuster
gate raises ``BlockingError`` here.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

# Pre-import so lazy imports inside the store are cached no-ops under the gate.
import harbor.persistence.models  # noqa: F401
from app.channels.connection_identity import lookup_thread_id
from app.channels.manager import ChannelManager
from app.channels.message_bus import InboundMessage, MessageBus
from app.channels.store import ChannelStore, JsonChannelStore, SqlChannelStore
from harbor.persistence.base import Base
from harbor.persistence.channel_thread_bindings import ChannelThreadBindingRow

pytestmark = pytest.mark.asyncio


def _build_sqlite_engine(path: Path) -> AsyncEngine:
    """Create the schema with a sync engine and return the async one (runs in a worker thread)."""
    sync_engine = sa.create_engine(f"sqlite:///{path.as_posix()}")
    try:
        Base.metadata.create_all(sync_engine, tables=[ChannelThreadBindingRow.__table__])
    finally:
        sync_engine.dispose()
    return create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")

@pytest_asyncio.fixture(params=["json", "sql"])
async def store(request, tmp_path) -> AsyncIterator[ChannelStore]:
    engine: AsyncEngine | None = None
    if request.param == "json":
        store: ChannelStore = JsonChannelStore(tmp_path / "channels" / "store.json")
    else:
        engine = await asyncio.to_thread(_build_sqlite_engine, tmp_path / "bindings.db")
        store = SqlChannelStore(async_sessionmaker(engine, expire_on_commit=False), channels_dir=tmp_path / "channels")
    try:
        yield store
    finally:
        if engine is not None:
            await engine.dispose()


async def test_store_round_trip_does_not_block_loop(store) -> None:
    """get / claim / set / overwrite / list / remove on the loop, including the JSON file's atomic rewrite."""
    assert await store.get_thread_id("slack", "C1") is None
    assert await store.claim_thread_id("slack", "C1", "thread-0", user_id="U1") == "thread-0"
    assert await store.claim_thread_id("slack", "C1", "thread-peer", user_id="U1") == "thread-0"
    await store.set_thread_id("slack", "C1", "thread-1", user_id="U1")
    await store.set_thread_id("slack", "C1", "thread-1b", topic_id="171.1", user_id="U1")
    await store.set_thread_id("slack", "C1", "thread-2", user_id="U2")  # overwrite
    assert await store.get_thread_id("slack", "C1") == "thread-2"
    assert await store.get_thread_id("slack", "C1", topic_id="171.1") == "thread-1b"
    assert {entry["thread_id"] for entry in await store.list_entries("slack")} == {"thread-2", "thread-1b"}
    assert await store.remove("slack", "C1", topic_id="171.1") is True
    assert await store.remove("slack", "C1") is True
    assert await store.list_entries() == []


async def test_manager_lookup_and_store_do_not_block_loop(store) -> None:
    """The production callers: ``ChannelManager`` resolving and recording a chat's thread."""
    manager = ChannelManager(bus=MessageBus(), store=store)
    msg = InboundMessage(channel_name="slack", chat_id="C1", user_id="U1", text="hi", topic_id="171.1")
    assert await manager._lookup_thread_id(msg) is None
    assert await lookup_thread_id(msg, repo=None, store=store) is None
    assert await manager._claim_thread_id(msg, "thread-0") == "thread-0"
    await manager._store_thread_id(msg, "thread-1")
    assert await manager._lookup_thread_id(msg) == "thread-1"
    assert await lookup_thread_id(msg, repo=None, store=store) == "thread-1"
