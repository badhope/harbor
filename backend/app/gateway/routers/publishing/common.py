"""Shared helpers for publishing API route modules."""

from __future__ import annotations

import asyncio
import logging
import sys
import weakref
from datetime import UTC, datetime
from io import BytesIO
from typing import Any

from fastapi import BackgroundTasks, HTTPException
from PIL import Image, UnidentifiedImageError

from app.gateway.persistent_writes import run_drained_write
from app.publishing import account_state, collab, publish_queue, registry, structure_health
from app.publishing import results as publish_results
from app.publishing.adapters import browser_support
from app.publishing.adapters.base import PlatformError
from app.publishing.error_kinds import classify_publish_error, classify_record_error
from app.publishing.status_machine import append_error_history, publication_stage
from app.publishing.store import create_publication
from harbor.runtime.user_context import get_effective_user_id

from .schemas import (
    AccountStatusResponse,
    DraftFields,
    DraftResponse,
    DraftSummary,
    MediaResponse,
    PublicationResponse,
)

logger = logging.getLogger(__name__)


_PUBLISH_LOCKS: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def _publish_lock(user_id: str, draft_id: str) -> asyncio.Lock:
    key = f"{user_id}:{draft_id}"
    lock = _PUBLISH_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _PUBLISH_LOCKS[key] = lock
    return lock


MAX_MEDIA_BYTES = 10 * 1024 * 1024
_ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
_MIME_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}


def max_media_bytes() -> int:
    pkg = sys.modules.get("app.gateway.routers.publishing")
    if pkg is None:
        return MAX_MEDIA_BYTES
    return int(getattr(pkg, "MAX_MEDIA_BYTES", MAX_MEDIA_BYTES))


def _real_get_adapter_or_404(platform_id: str):
    try:
        return registry.get_adapter(platform_id)
    except PlatformError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def get_adapter_or_404(platform_id: str):
    pkg = sys.modules.get("app.gateway.routers.publishing")
    resolver = getattr(pkg, "_get_adapter_or_404", _real_get_adapter_or_404) if pkg else _real_get_adapter_or_404
    return resolver(platform_id)


def _validate_image_content(content: bytes) -> None:
    """Reject files whose bytes are not a decodable image, regardless of suffix."""
    try:
        with Image.open(BytesIO(content)) as image:
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="图片文件内容无效或已损坏") from exc


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _user_id() -> str:
    return get_effective_user_id()


def _summary(draft: dict[str, Any]) -> DraftSummary:
    return DraftSummary(
        id=draft["id"],
        platform=str(draft.get("platform") or "cnblogs"),
        title=str(draft.get("title") or ""),
        summary=str(draft.get("summary") or ""),
        type=str(draft.get("type") or "article"),
        tags=list(draft.get("tags") or []),
        revision=int(draft.get("revision") or 1),
        created_at=str(draft.get("created_at") or ""),
        updated_at=str(draft.get("updated_at") or ""),
    )


def _draft_response(draft: dict[str, Any]) -> DraftResponse:
    fields = {
        key: (draft.get(key) if draft.get(key) is not None else field.get_default(call_default_factory=True))
        for key, field in DraftFields.model_fields.items()
    }
    if not fields.get("platform"):
        fields["platform"] = "cnblogs"
    return DraftResponse(
        **fields,
        id=draft["id"],
        revision=int(draft.get("revision") or 1),
        created_at=str(draft.get("created_at") or ""),
        updated_at=str(draft.get("updated_at") or ""),
    )


def _publication_response(record: dict[str, Any]) -> PublicationResponse:
    classified = classify_record_error(record) or {}
    return PublicationResponse(
        id=record["id"],
        draft_id=str(record.get("draft_id") or ""),
        draft_title=str(record.get("draft_title") or ""),
        platform=str(record.get("platform") or "cnblogs"),
        platform_name=str(record.get("platform_name") or "博客园"),
        title=str(record.get("title") or ""),
        post_id=record.get("post_id"),
        post_type=str(record.get("post_type") or "article"),
        url=str(record.get("url") or ""),
        edit_url=str(record.get("edit_url") or ""),
        status=record.get("status") or "failed",
        draft=bool(record.get("draft", False)),
        published=bool(record.get("published", False)),
        fields=record.get("fields") if isinstance(record.get("fields"), dict) else {},
        uploaded_images=record.get("uploaded_images") if isinstance(record.get("uploaded_images"), list) else [],
        warnings=[str(item) for item in (record.get("warnings") or [])],
        verification=record.get("verification") if isinstance(record.get("verification"), dict) else None,
        error=record.get("error"),
        error_kind=classified.get("code"),
        error_label=classified.get("label"),
        error_hint=classified.get("hint"),
        error_retryable=bool(classified.get("retryable", False)),
        status_stage=publication_stage(record),
        error_history=[item for item in (record.get("error_history") or []) if isinstance(item, dict)],
        created_at=str(record.get("created_at") or ""),
        published_at=record.get("published_at"),
        verified_at=record.get("verified_at"),
    )


def _media_response(record: dict[str, Any]) -> MediaResponse:
    return MediaResponse(
        id=record["id"],
        platform=str(record.get("platform") or "cnblogs"),
        platform_name=str(record.get("platform_name") or "博客园"),
        url=str(record.get("url") or ""),
        image_id=record.get("image_id"),
        width=int(record["width"]) if isinstance(record.get("width"), int) else None,
        height=int(record["height"]) if isinstance(record.get("height"), int) else None,
        bytes=int(record.get("bytes") or 0),
        name=str(record.get("name") or ""),
        mime=str(record.get("mime") or ""),
        original_name=str(record.get("original_name") or ""),
        folder=str(record.get("folder") or ""),
        favorite=bool(record.get("favorite", False)),
        created_at=str(record.get("created_at") or ""),
    )


def _account_status_response(status: dict[str, Any], *, account_alias: str | None = None) -> AccountStatusResponse:
    platform = str(status.get("platform") or "")
    state = account_state.get_account_state(_user_id(), platform) if platform else {}
    structure: dict[str, Any] = {}
    if platform and status.get("authenticated"):
        structure = structure_health.evaluate_structure(
            _user_id(), platform, status.get("structure_signature")
        )
    merged = {
        **status,
        **{k: state.get(k) for k in ("paused", "paused_until", "pause_reason")},
        **structure,
        "account_alias": account_alias or "",
    }
    if merged.get("paused"):
        health = "rate_limited"
    elif bool(merged.get("identity_mismatch")):
        health = "identity_mismatch"
    elif bool(merged.get("structure_changed")):
        health = "structure_changed"
    elif not merged.get("configured"):
        health = "not_configured"
    elif merged.get("authenticated"):
        health = "ok"
    else:
        health = "needs_login"
    merged["health_status"] = health
    return AccountStatusResponse(**merged)


def _batch_public(batch: dict[str, Any]) -> dict[str, Any]:
    return {
        **batch,
        "generated_draft_ids": [
            str(item.get("draft_id"))
            for item in (batch.get("items") or [])
            if item.get("draft_id")
        ],
    }


def _draft_account_alias(draft: dict[str, Any], *, strict: bool = False) -> str | None:
    settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
    raw = settings.get("account_alias") or draft.get("account_alias")
    try:
        return browser_support.normalize_alias(raw)
    except ValueError:
        if strict:
            raise HTTPException(status_code=400, detail="account_alias 只能包含字母、数字、下划线和短横线") from None
        return None


async def _persist_publish_result(
    draft: dict[str, Any],
    result: dict[str, Any],
    *,
    adapter: Any,
    strict: bool,
    background_tasks: BackgroundTasks | None = None,
    account_alias: str | None = None,
) -> dict[str, Any]:
    now = _now()
    record = {
        "draft_id": draft["id"],
        "draft_title": str(draft.get("title") or ""),
        "platform": adapter.id,
        "platform_name": adapter.name,
        "title": str(draft.get("title") or ""),
        "post_id": result.get("post_id"),
        "post_type": result.get("post_type") or draft.get("type") or "article",
        "url": result.get("url") or "",
        "edit_url": result.get("edit_url") or "",
        "status": result.get("status") or "failed",
        "draft": bool(result.get("draft", False)),
        "published": bool(result.get("published", False)),
        "fields": result.get("fields") or {},
        "uploaded_images": result.get("uploaded_images") or [],
        "warnings": result.get("warnings") or [],
        "verification": result.get("verification"),
        "error": result.get("error"),
        "error_kind": (classify_publish_error(result.get("error"), status=result.get("status")) or {}).get("code"),
        "error_history": append_error_history(
            [], error=result.get("error"), status=str(result.get("status") or "failed"), at=now
        ),
        "account_alias": account_alias or _draft_account_alias(draft) or "",
        "strict": strict,
        "draft_revision": int(draft.get("revision") or 1),
        "published_at": now if result.get("post_id") else None,
        "verified_at": now if result.get("status") == "verified" else None,
    }
    saved = await run_drained_write("Save publication record", create_publication, (), _user_id(), record)
    try:
        await asyncio.to_thread(publish_results.write_result_snapshot, _user_id(), saved)
    except Exception:  # noqa: BLE001 - snapshot is an auxiliary audit artifact
        logger.warning("Could not write publication result snapshot", exc_info=True)
    try:
        if saved.get("error_kind") == "rate_limit":
            await asyncio.to_thread(
                account_state.record_rate_limit,
                _user_id(),
                adapter.id,
                reason=str(saved.get("error") or "平台触发限流")[:200],
            )
            publish_queue.record_failure(adapter.id)
        elif saved.get("error_kind") == "transient" and saved.get("status") in {"failed", "verification_failed"}:
            publish_queue.record_failure(adapter.id)
        elif saved.get("status") in {"verified", "published"}:
            await asyncio.to_thread(account_state.clear_pause, _user_id(), adapter.id)
            publish_queue.clear_failures(adapter.id)
    except Exception:  # noqa: BLE001
        logger.warning("Could not update account rate-limit state", exc_info=True)
    event = "publish_verified" if saved.get("status") == "verified" else "publish_failed" if saved.get("status") in {"failed", "verification_failed"} else "publish_completed"
    if background_tasks is not None:
        background_tasks.add_task(
            collab.send_webhook,
            _user_id(),
            event,
            {
                "draft_id": saved.get("draft_id"),
                "title": saved.get("title"),
                "platform": saved.get("platform"),
                "status": saved.get("status"),
                "url": saved.get("url"),
                "error": saved.get("error"),
            },
        )
    return saved

