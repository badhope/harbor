"""Persisted batch drafting queue for the publishing workbench.

Each batch stores up to four topics, runs them sequentially through the
writing assistant's fallback chain, and saves every successful result as a
normal draft. Jobs live in-process and persist state under the user's
publishing directory so progress survives across HTTP requests and can be
recovered after a Gateway restart.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import assist
from .jsonio import now_iso, read_json, write_json
from .store import create_draft, publishing_user_root

logger = logging.getLogger(__name__)

MAX_BATCH_TOPICS = 4
_TOPIC_MAX_LENGTH = 200
_DISPATCH_GRACE_SECONDS = 60.0
_BATCH_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_LOCK = threading.RLock()
_ACTIVE_IDS: set[str] = set()
_PENDING_DISPATCH: dict[str, float] = {}
_TASKS: dict[str, asyncio.Task[Any]] = {}


class BatchConflictError(RuntimeError):
    """Raised when the user already has a running batch drafting job."""


def _now() -> str:
    return now_iso()


def _batches_dir(user_id: str) -> Path:
    return publishing_user_root(user_id) / "assist_batches"


def _validate_batch_id(batch_id: str) -> str:
    if not isinstance(batch_id, str) or not _BATCH_ID_RE.fullmatch(batch_id):
        raise ValueError("invalid batch id")
    return batch_id


def _batch_path(user_id: str, batch_id: str) -> Path:
    return _batches_dir(user_id) / f"{_validate_batch_id(batch_id)}.json"


def _read_json(path: Path) -> dict[str, Any] | None:
    data = read_json(path, logger=logger)
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    write_json(path, data)


def _clean_topics(topics: list[str]) -> list[str]:
    if len(topics) > MAX_BATCH_TOPICS:
        raise ValueError(f"最多支持 {MAX_BATCH_TOPICS} 个选题")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in topics:
        item = " ".join(str(raw or "").split()).strip()
        if not item:
            continue
        if len(item) > _TOPIC_MAX_LENGTH:
            raise ValueError(f"单个选题不能超过 {_TOPIC_MAX_LENGTH} 字")
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item)
    if not cleaned:
        raise ValueError("请至少填写一个选题")
    return cleaned


def _mark_stale_failed(data: dict[str, Any]) -> dict[str, Any]:
    batch_id = str(data.get("id") or "")
    if data.get("status") != "running" or batch_id in _ACTIVE_IDS:
        return data
    # A freshly created batch may be read before the route schedules its task.
    # Keep it alive briefly instead of falsely marking it as interrupted.
    pending_since = _PENDING_DISPATCH.get(batch_id)
    if pending_since is not None and time.monotonic() - pending_since < _DISPATCH_GRACE_SECONDS:
        return data
    _PENDING_DISPATCH.pop(batch_id, None)
    now = _now()
    data["status"] = "failed"
    data["error"] = "服务重启导致批量任务中断，请重新发起"
    data["updated_at"] = now
    for item in data.get("items") or []:
        if item.get("status") in {"pending", "running"}:
            item["status"] = "failed"
            item["error"] = data["error"]
            item["finished_at"] = now
    return data


def _load_batch(path: Path) -> dict[str, Any] | None:
    data = _read_json(path)
    if data is None:
        return None
    before = data.get("status")
    _mark_stale_failed(data)
    if data.get("status") != before:
        _write_json(path, data)
    return data


def create_batch(
    user_id: str,
    *,
    platform: str,
    instructions: str,
    topics: list[str],
) -> dict[str, Any]:
    cleaned = _clean_topics(topics)
    with _LOCK:
        latest = get_latest_batch(user_id)
        if latest is not None and latest.get("status") == "running":
            raise BatchConflictError("已有批量写稿任务正在运行，请等待完成")
        now = _now()
        batch_id = uuid.uuid4().hex
        batch = {
            "id": batch_id,
            "status": "running",
            "platform": (platform or "cnblogs").strip()[:32] or "cnblogs",
            "instructions": (instructions or "").strip()[:2000],
            "topics": cleaned,
            "items": [
                {
                    "index": index,
                    "topic": topic,
                    "status": "pending",
                    "draft_id": None,
                    "title": "",
                    "error": "",
                    "started_at": None,
                    "finished_at": None,
                }
                for index, topic in enumerate(cleaned)
            ],
            "created_at": now,
            "updated_at": now,
            "error": "",
        }
        _PENDING_DISPATCH[batch_id] = time.monotonic()
        try:
            _write_json(_batch_path(user_id, batch_id), batch)
        except BaseException:
            _PENDING_DISPATCH.pop(batch_id, None)
            raise
        return batch


def get_batch(user_id: str, batch_id: str) -> dict[str, Any] | None:
    try:
        path = _batch_path(user_id, batch_id)
    except ValueError:
        return None
    with _LOCK:
        return _load_batch(path)


def get_latest_batch(user_id: str) -> dict[str, Any] | None:
    directory = _batches_dir(user_id)
    if not directory.is_dir():
        return None
    candidates: list[dict[str, Any]] = []
    with _LOCK:
        for path in sorted(directory.glob("*.json"), key=lambda item: item.name, reverse=True):
            if not _BATCH_ID_RE.fullmatch(path.stem):
                continue
            data = _load_batch(path)
            if data is not None:
                candidates.append(data)
    if not candidates:
        return None
    candidates.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")), reverse=True)
    return candidates[0]


def _update_batch(user_id: str, batch_id: str, mutator: Any) -> dict[str, Any] | None:
    path = _batch_path(user_id, batch_id)
    with _LOCK:
        batch = _read_json(path)
        if batch is None:
            return None
        mutator(batch)
        batch["updated_at"] = _now()
        _write_json(path, batch)
        return batch


def _set_item(
    user_id: str,
    batch_id: str,
    index: int,
    *,
    status: str,
    draft_id: str | None = None,
    title: str = "",
    error: str = "",
    started_at: str | None = None,
    finished_at: str | None = None,
) -> None:
    def mutate(batch: dict[str, Any]) -> None:
        for item in batch.get("items") or []:
            if item.get("index") != index:
                continue
            item["status"] = status
            if draft_id is not None:
                item["draft_id"] = draft_id
            if title:
                item["title"] = title
            item["error"] = error
            if started_at is not None:
                item["started_at"] = started_at
            if finished_at is not None:
                item["finished_at"] = finished_at
            return

    _update_batch(user_id, batch_id, mutate)


def _draft_fields(platform: str, topic: str, result: dict[str, Any]) -> dict[str, Any]:
    content_md = str(result.get("content_md") or "").strip()
    if not content_md:
        raise ValueError("模型返回空正文")
    title = str(result.get("title") or "").strip() or topic
    tags = [str(item).strip() for item in (result.get("tags") or []) if str(item).strip()]
    return {
        "platform": platform or "cnblogs",
        "title": title[:200],
        "content_md": content_md[:300_000],
        "summary": str(result.get("summary") or "").strip()[:1000],
        "slug": "",
        "tags": list(dict.fromkeys(tags))[:10],
        "collections": [],
        "categories": [],
        "site_category": "",
        "featured_image": "",
        "type": "article",
        "article_type": "original",
        "source_url": "",
        "password": "",
        "is_aigc": True,
        "access": "public",
        "display_on_home": True,
        "allow_comments": True,
        "rss": True,
        "pinned": False,
        "in_site_candidate": False,
        "in_site_home": False,
        "publish_at": None,
        "platform_settings": {},
    }


async def run_batch(user_id: str, batch_id: str) -> None:
    """Generate and save drafts for every topic in one batch, sequentially."""
    batch = get_batch(user_id, batch_id)
    if batch is None or batch.get("status") != "running":
        return
    try:
        for item in batch.get("items") or []:
            index = int(item.get("index") or 0)
            topic = str(item.get("topic") or "")
            started_at = _now()
            _set_item(user_id, batch_id, index, status="running", started_at=started_at)
            combined = f"选题：{topic}"
            if batch.get("instructions"):
                combined += f"\n共享要求：{batch['instructions']}"
            try:
                result = await assist.generate_assist(
                    user_id,
                    {
                        "action": "draft",
                        "platform": batch.get("platform") or "cnblogs",
                        "instructions": combined[:2000],
                        "title": "",
                        "summary": "",
                        "content_md": "",
                        "tags": [],
                    },
                )
                fields = _draft_fields(str(batch.get("platform") or "cnblogs"), topic, result)
                draft = await asyncio.to_thread(create_draft, user_id, fields)
                _set_item(
                    user_id,
                    batch_id,
                    index,
                    status="completed",
                    draft_id=str(draft["id"]),
                    title=str(draft.get("title") or ""),
                    finished_at=_now(),
                )
            except Exception as exc:  # noqa: BLE001 - one failed topic must not stop the batch
                logger.warning("Batch drafting item %s/%s failed: %s", batch_id, index, str(exc)[:200])
                _set_item(
                    user_id,
                    batch_id,
                    index,
                    status="failed",
                    error=str(exc)[:240] or "生成失败",
                    finished_at=_now(),
                )
        final = _read_json(_batch_path(user_id, batch_id))
        if final is not None:
            items = final.get("items") or []
            success_count = sum(1 for item in items if item.get("status") == "completed")
            if success_count == len(items) and items:
                status = "completed"
                error = ""
            elif success_count > 0:
                status = "partial"
                error = "部分选题生成失败，可查看失败原因后重试"
            else:
                status = "failed"
                errors = [str(item.get("error") or "") for item in items if item.get("error")]
                error = errors[0] if errors else "批量生成失败"
            _update_batch(
                user_id,
                batch_id,
                lambda current: current.update({"status": status, "error": error}),
            )
    except asyncio.CancelledError:
        _update_batch(user_id, batch_id, _mark_batch_cancelled)
        raise
    finally:
        _ACTIVE_IDS.discard(batch_id)


def _mark_batch_cancelled(current: dict[str, Any]) -> None:
    now = _now()
    message = "服务关闭导致批量任务取消"
    current.update({"status": "failed", "error": message})
    for item in current.get("items") or []:
        if item.get("status") in {"pending", "running"}:
            item.update({"status": "failed", "error": message, "finished_at": now})


def start_batch_task(user_id: str, batch_id: str) -> None:
    """Schedule the in-process batch runner on the current event loop."""
    if batch_id in _TASKS:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _PENDING_DISPATCH.pop(batch_id, None)
        raise
    _PENDING_DISPATCH.pop(batch_id, None)
    _ACTIVE_IDS.add(batch_id)
    try:
        task = loop.create_task(run_batch(user_id, batch_id))
    except BaseException:
        _ACTIVE_IDS.discard(batch_id)
        raise
    _TASKS[batch_id] = task

    def _cleanup(_: asyncio.Task[Any]) -> None:
        _TASKS.pop(batch_id, None)
        _ACTIVE_IDS.discard(batch_id)

    task.add_done_callback(_cleanup)
