"""Publishing API routes: assist."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.gateway.authz import require_permission
from app.publishing import assist, assist_batches, assist_usage

from .common import (
    _batch_public,
    _user_id,
)
from .schemas import (
    AssistBatchCreateRequest,
    AssistBatchResponse,
    AssistRequest,
    AssistResponse,
    AssistUsageResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/assist", response_model=AssistResponse)
@require_permission("publishing", "write")
async def assist_writing(request: Request, payload: AssistRequest) -> AssistResponse:
    try:
        result = await assist.generate_assist(_user_id(), payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except assist.ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return AssistResponse(**result)


@router.post("/assist/stream")
@require_permission("publishing", "write")
async def assist_writing_stream(request: Request, payload: AssistRequest) -> StreamingResponse:
    user_id = _user_id()

    async def event_stream():
        try:
            async for event in assist.generate_assist_stream(user_id, payload.model_dump()):
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - surface stream failures as one NDJSON event
            logger.exception("Publishing assist stream failed")
            yield json.dumps({"type": "error", "message": "生成失败，请稍后重试"}, ensure_ascii=False) + "\n"

    return StreamingResponse(
        event_stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/assist/batches", response_model=AssistBatchResponse, status_code=201)
@require_permission("publishing", "write")
async def create_assist_batch(
    request: Request, payload: AssistBatchCreateRequest
) -> AssistBatchResponse:
    user_id = _user_id()
    try:
        batch = await asyncio.to_thread(
            assist_batches.create_batch,
            user_id,
            platform=payload.platform,
            instructions=payload.instructions,
            topics=payload.topics,
        )
    except assist_batches.BatchConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assist_batches.start_batch_task(user_id, str(batch["id"]))
    return AssistBatchResponse(**_batch_public(batch))


@router.get("/assist/batches/latest", response_model=AssistBatchResponse | None)
@require_permission("publishing", "read")
async def get_latest_assist_batch(request: Request) -> AssistBatchResponse | None:
    batch = await asyncio.to_thread(assist_batches.get_latest_batch, _user_id())
    return AssistBatchResponse(**_batch_public(batch)) if batch is not None else None


@router.get("/assist/batches/{batch_id}", response_model=AssistBatchResponse)
@require_permission("publishing", "read")
async def get_assist_batch(request: Request, batch_id: str) -> AssistBatchResponse:
    batch = await asyncio.to_thread(assist_batches.get_batch, _user_id(), batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="批量任务不存在")
    return AssistBatchResponse(**_batch_public(batch))


@router.get("/assist/usage", response_model=AssistUsageResponse)
@require_permission("publishing", "read")
async def get_assist_usage(request: Request) -> AssistUsageResponse:
    summary = await asyncio.to_thread(assist_usage.get_usage_summary, _user_id())
    return AssistUsageResponse(**summary)

