"""Publishing API routes: publications."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import results as publish_results
from app.publishing import revisit as publish_revisit
from app.publishing.adapters import browser_support
from app.publishing.adapters.base import PlatformError
from app.publishing.error_kinds import classify_publish_error
from app.publishing.status_machine import append_error_history
from app.publishing.store import (
    get_publication,
    list_publications_page,
    update_publication,
)

from .common import (
    _publication_response,
    _user_id,
    get_adapter_or_404,
)
from .schemas import (
    PublicationListResponse,
    PublicationResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/publications", response_model=PublicationListResponse)
@require_permission("publishing", "read")
async def list_publication_records(
    request: Request,
    draft_id: str | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PublicationListResponse:
    records, total = await asyncio.to_thread(
        list_publications_page, _user_id(), draft_id=draft_id, limit=limit, offset=offset
    )
    return PublicationListResponse(
        publications=[_publication_response(record) for record in records],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/publications/{publication_id}/snapshot")
@require_permission("publishing", "read")
async def get_publication_result_snapshot(request: Request, publication_id: str) -> dict[str, Any]:
    try:
        record = await asyncio.to_thread(get_publication, _user_id(), publication_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="发布记录不存在") from exc
    if record is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    snapshot = await asyncio.to_thread(publish_results.read_result_snapshot, _user_id(), publication_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="结果快照尚未生成")
    return snapshot


@router.get("/publications/{publication_id}/revisit")
@require_permission("publishing", "read")
async def get_publication_revisit(request: Request, publication_id: str) -> dict[str, Any]:
    try:
        payload = await asyncio.to_thread(publish_revisit.publication_revisit, _user_id(), publication_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="发布记录不存在") from exc
    if payload is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    return payload


@router.post("/publications/{publication_id}/verify", response_model=PublicationResponse)
@require_permission("publishing", "write")
async def verify_publication_record(request: Request, publication_id: str) -> PublicationResponse:
    try:
        record = await asyncio.to_thread(get_publication, _user_id(), publication_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="发布记录不存在") from exc
    if record is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    adapter = get_adapter_or_404(str(record.get("platform") or "cnblogs"))
    account_alias = str(record.get("account_alias") or "").strip() or None
    try:
        with browser_support.use_account_alias(account_alias):
            result = await asyncio.to_thread(adapter.verify, record, _user_id())
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    history = append_error_history(
        record.get("error_history") if isinstance(record.get("error_history"), list) else [],
        error=result.get("error"),
        status=str(result.get("status") or "failed"),
    )
    classified = classify_publish_error(result.get("error"), status=result.get("status")) or {}
    updated = await run_drained_write(
        "Update publication verification",
        update_publication,
        (),
        _user_id(),
        publication_id,
        {
            "status": result["status"],
            "verification": result.get("verification"),
            "error": result.get("error"),
            "error_kind": classified.get("code") if result.get("error") else None,
            "error_history": history,
            "verified_at": result.get("verified_at"),
        },
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    try:
        await asyncio.to_thread(publish_results.write_result_snapshot, _user_id(), updated)
    except Exception:  # noqa: BLE001
        logger.warning("Could not write publication result snapshot", exc_info=True)
    return _publication_response(updated)

