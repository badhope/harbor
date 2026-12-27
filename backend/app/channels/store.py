"""ChannelStore — persists IM chat-to-Harbor thread bindings.

``ChannelManager`` maps every unbound IM conversation
(``channel_name:chat_id[:topic_id]``) to the Harbor thread it runs on. Two
implementations share the :class:`ChannelStore` protocol:

- :class:`SqlChannelStore` keeps the bindings in the ``channel_thread_bindings``
  table of the application database (SQLite or PostgreSQL). Every Gateway
  replica sharing that database sees the same bindings, so a conversation
  created on one replica continues on the same thread when the next message
  lands on another. This is the store for every non-``memory`` database.
- :class:`JsonChannelStore` is the single file at
  ``{base_dir}/channels/store.json``, used when ``database.backend: memory``
  (no database to share). With several Gateway processes each loads its own
  copy: bindings created on one are invisible to the others, so tests and
  single-process deployments only.

Selection (:func:`resolve_channel_store`) follows ``database.backend``:
``memory`` -> JSON; ``sqlite`` / ``postgres`` -> SQL whenever the persistence
engine is initialised, else JSON with a warning (a bare ``ChannelService``
without the Gateway lifespan).
"""

from __future__ import annotations

import asyncio
import json
import logging
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harbor.persistence.channel_thread_bindings import ChannelThreadBinding, SqlChannelThreadBindingRepository, binding_key, split_binding_key

logger = logging.getLogger(__name__)


class ChannelStore(Protocol):
    """Async mapping from an IM conversation/topic to its Harbor ``thread_id``."""

    async def get_thread_id(self, channel_name: str, chat_id: str, topic_id: str | None = None) -> str | None:
        """Look up the Harbor thread_id for a given IM conversation/topic."""
        ...

    async def set_thread_id(self, channel_name: str, chat_id: str, thread_id: str, *, topic_id: str | None = None, user_id: str = "") -> None:
        """Create or update the mapping for an IM conversation/topic (an update keeps ``created_at``)."""
        ...

    async def claim_thread_id(self, channel_name: str, chat_id: str, thread_id: str, *, topic_id: str | None = None, user_id: str = "") -> str:
        """Map the conversation/topic to ``thread_id`` unless it is mapped already; return the mapped thread."""
        ...

    async def remove(self, channel_name: str, chat_id: str, topic_id: str | None = None) -> bool:
        """Remove one topic mapping, or — without ``topic_id`` — the base mapping and every topic of that chat."""
        ...

    async def list_entries(self, channel_name: str | None = None) -> list[dict[str, Any]]:
        """List all stored mappings, optionally filtered by channel."""
        ...


def default_store_path() -> Path:
    """``{base_dir}/channels/store.json`` (resolves ``base_dir`` through realpath: call off the loop)."""
    from harbor.config.paths import get_paths

    return Path(get_paths().base_dir) / "channels" / "store.json"


class JsonChannelStore:
    """JSON-file-backed store that maps IM conversations to Harbor threads.

    Data layout (on disk)::

        {
            "<channel_name>:<chat_id>[:<topic_id>]": {
                "thread_id": "<uuid>",
                "user_id": "<platform_user>",
                "created_at": 1700000000.0,
                "updated_at": 1700000000.0
            },
            ...
        }

    The file is read once (lazily, on the first access) and atomically
    rewritten on every mutation, with the lock held across the mutation and the
    write so concurrent writers in this process serialize. Nothing re-reads the
    file afterwards, so processes sharing one file do not see each other's
    bindings — use :class:`SqlChannelStore` whenever an application database
    exists. Construction is I/O-free; every operation runs its file work in a
    worker thread.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path is not None else default_store_path()
        self._data: dict[str, dict[str, Any]] | None = None
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    @property
    def channels_dir(self) -> Path:
        """The directory sibling channel state files (Discord thread map, Buzz seen events) live in."""
        return self._path.parent

    # -- persistence (worker thread, lock held by the caller) ---------------

    def _ensure_loaded(self) -> dict[str, dict[str, Any]]:
        if self._data is None:
            self._data = _read_store_file(self._path) or {}
        return self._data

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=self._path.parent, suffix=".tmp", delete=False)
        try:
            json.dump(self._data, fd, indent=2)
            fd.close()
            Path(fd.name).replace(self._path)
        except BaseException:
            # Cleanup is best-effort: a failing close or unlink must not take the
            # original save error with it, and the unlink is still attempted after
            # a failed close.
            try:
                fd.close()
            except OSError:
                with suppress(Exception):
                    logger.warning("Failed to close temporary channel store file %s", fd.name, exc_info=True)
            try:
                Path(fd.name).unlink(missing_ok=True)
            except OSError:
                with suppress(Exception):
                    logger.warning("Failed to remove temporary channel store file %s", fd.name, exc_info=True)
            raise

    # -- sync bodies -------------------------------------------------------

    def _get_sync(self, key: str) -> str | None:
        with self._lock:
            entry = self._ensure_loaded().get(key)
            return entry["thread_id"] if entry else None

    def _set_sync(self, key: str, thread_id: str, user_id: str) -> None:
        with self._lock:
            data = self._ensure_loaded()
            now = time.time()
            existing = data.get(key)
            data[key] = {
                "thread_id": thread_id,
                "user_id": user_id,
                "created_at": existing["created_at"] if existing else now,
                "updated_at": now,
            }
            self._save()

    def _claim_sync(self, key: str, thread_id: str, user_id: str) -> str:
        with self._lock:
            data = self._ensure_loaded()
            existing = data.get(key)
            if existing:
                return existing["thread_id"]
            now = time.time()
            data[key] = {"thread_id": thread_id, "user_id": user_id, "created_at": now, "updated_at": now}
            self._save()
            return thread_id

    def _remove_sync(self, channel_name: str, chat_id: str, topic_id: str | None) -> bool:
        with self._lock:
            data = self._ensure_loaded()
            if topic_id is not None:
                key = binding_key(channel_name, chat_id, topic_id)
                if key not in data:
                    return False
                del data[key]
                self._save()
                return True
            prefix = binding_key(channel_name, chat_id)
            keys_to_delete = [k for k in data if k == prefix or k.startswith(prefix + ":")]
            if not keys_to_delete:
                return False
            for k in keys_to_delete:
                del data[k]
            self._save()
            return True

    def _list_sync(self, channel_name: str | None) -> list[dict[str, Any]]:
        # Snapshot under the lock, format after release: a concurrent writer
        # cannot resize the dict while this iterates.
        with self._lock:
            entries = [(key, entry.copy()) for key, entry in self._ensure_loaded().items()]
        results = []
        for key, entry in entries:
            ch, chat, topic = split_binding_key(key)
            if channel_name and ch != channel_name:
                continue
            item: dict[str, Any] = {"channel_name": ch, "chat_id": chat, **entry}
            if topic is not None:
                item["topic_id"] = topic
            results.append(item)
        return results

    # -- public API --------------------------------------------------------

    async def get_thread_id(self, channel_name: str, chat_id: str, topic_id: str | None = None) -> str | None:
        return await asyncio.to_thread(self._get_sync, binding_key(channel_name, chat_id, topic_id))

    async def set_thread_id(self, channel_name: str, chat_id: str, thread_id: str, *, topic_id: str | None = None, user_id: str = "") -> None:
        await asyncio.to_thread(self._set_sync, binding_key(channel_name, chat_id, topic_id), thread_id, user_id)

    async def claim_thread_id(self, channel_name: str, chat_id: str, thread_id: str, *, topic_id: str | None = None, user_id: str = "") -> str:
        return await asyncio.to_thread(self._claim_sync, binding_key(channel_name, chat_id, topic_id), thread_id, user_id)

    async def remove(self, channel_name: str, chat_id: str, topic_id: str | None = None) -> bool:
        return await asyncio.to_thread(self._remove_sync, channel_name, chat_id, topic_id)

    async def list_entries(self, channel_name: str | None = None) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._list_sync, channel_name)


class SqlChannelStore:
    """Database-backed store over ``channel_thread_bindings``, shared by every replica using the database."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], *, channels_dir: str | Path | None = None) -> None:
        self._repo = SqlChannelThreadBindingRepository(session_factory)
        self._channels_dir = Path(channels_dir) if channels_dir is not None else None

    @property
    def channels_dir(self) -> Path | None:
        """Directory sibling channel state files (Discord thread map, Buzz seen events) live in."""
        return self._channels_dir

    async def get_thread_id(self, channel_name: str, chat_id: str, topic_id: str | None = None) -> str | None:
        return await self._repo.get_thread_id(binding_key(channel_name, chat_id, topic_id))

    async def set_thread_id(self, channel_name: str, chat_id: str, thread_id: str, *, topic_id: str | None = None, user_id: str = "") -> None:
        await self._repo.upsert(ChannelThreadBinding.build(channel_name, chat_id, thread_id, topic_id=topic_id, user_id=user_id, now=time.time()))

    async def claim_thread_id(self, channel_name: str, chat_id: str, thread_id: str, *, topic_id: str | None = None, user_id: str = "") -> str:
        return await self._repo.claim(ChannelThreadBinding.build(channel_name, chat_id, thread_id, topic_id=topic_id, user_id=user_id, now=time.time()))

    async def remove(self, channel_name: str, chat_id: str, topic_id: str | None = None) -> bool:
        if topic_id is not None:
            return await self._repo.delete(binding_key(channel_name, chat_id, topic_id))
        return await self._repo.delete_prefix(binding_key(channel_name, chat_id)) > 0

    async def list_entries(self, channel_name: str | None = None) -> list[dict[str, Any]]:
        return [binding.to_entry() for binding in await self._repo.list(channel_name)]


def _read_store_file(path: Path) -> dict[str, Any] | None:
    """Parse ``store.json``; ``None`` when missing or corrupt."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        logger.warning("Corrupt channel store at %s, starting fresh", path)
        return None
    except OSError:
        logger.warning("Corrupt channel store at %s, starting fresh", path, exc_info=True)
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Corrupt channel store at %s, starting fresh", path)
        return None
    if not isinstance(data, dict):
        logger.warning("Corrupt channel store at %s, starting fresh", path)
        return None
    return data


_UNRESOLVED = object()


def resolve_channel_store(app_config: Any | None, *, session_factory: Any = _UNRESOLVED, path: str | Path | None = None) -> ChannelStore:
    """Pick the store for ``database.backend``: JSON for ``memory`` (or no config), SQL for a database.

    ``session_factory`` defaults to the process engine's
    (``harbor.persistence.engine.get_session_factory``); passing ``None``
    models a configured database whose engine is not initialised, which falls
    back to the JSON file with a warning so a bare ``ChannelService`` keeps
    working. ``path`` is the JSON file (default ``{base_dir}/channels/store.json``),
    and the directory sibling channel state files live in.
    """
    backend = getattr(getattr(app_config, "database", None), "backend", None)
    store_path = Path(path) if path is not None else default_store_path()
    if backend in ("sqlite", "postgres"):
        if session_factory is _UNRESOLVED:
            from harbor.persistence.engine import get_session_factory

            session_factory = get_session_factory()
        if session_factory is not None:
            logger.info("IM chat-to-thread bindings use the shared channel_thread_bindings table (database.backend=%s)", backend)
            return SqlChannelStore(session_factory, channels_dir=store_path.parent)
        logger.warning("database.backend=%s but no persistence engine is initialised; IM chat-to-thread bindings fall back to %s for this process", backend, store_path)
    return JsonChannelStore(store_path)


__all__ = [
    "ChannelStore",
    "JsonChannelStore",
    "SqlChannelStore",
    "binding_key",
    "default_store_path",
    "resolve_channel_store",
    "split_binding_key",
]
