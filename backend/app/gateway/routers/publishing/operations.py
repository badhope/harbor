"""Publishing API routes: operations."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import account_state, collab, operations, registry
from app.publishing.error_kinds import classify_record_error
from app.publishing.store import (
    list_all_publications,
)

from .common import (
    _user_id,
)
from .schemas import (
    InboxItemResponse,
    InboxListResponse,
    InboxSyncResponse,
    InboxUpdateRequest,
    OperationsResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _count_paused_accounts(user_id: str) -> int:
    return sum(
        1
        for adapter in registry.list_adapters()
        if account_state.get_account_state(user_id, adapter.id).get("paused")
    )


async def _operations_payload(request: Request) -> dict[str, Any]:
    user_id = _user_id()
    data = await asyncio.to_thread(operations.load_operations, user_id)
    try:
        repo = getattr(request.app.state, "scheduled_task_repo", None)
        if repo is not None:
            tasks = await repo.list_by_user(user_id, include_latest_occurrence=False)
            data["scheduled_tasks"] = operations.summarize_scheduled_tasks(tasks)
    except Exception:
        logger.warning("Could not load publishing scheduled tasks for operations overview", exc_info=True)
        data["scheduled_tasks"] = []
    try:
        publications = await asyncio.to_thread(list_all_publications, user_id)
        tasks = data.get("scheduled_tasks") or []
        runs = (data.get("automation") or {}).get("recent_runs") or []
        error_buckets: dict[str, dict[str, Any]] = {}
        recent_errors: list[dict[str, Any]] = []
        for item in publications:
            classified = classify_record_error(item) or {}
            if not item.get("error") and item.get("status") not in {"failed", "verification_failed"}:
                continue
            code = str(classified.get("code") or "unknown")
            bucket = error_buckets.setdefault(
                code,
                {"code": code, "label": str(classified.get("label") or "未知错误"), "hint": str(classified.get("hint") or ""), "count": 0},
            )
            bucket["count"] += 1
            if len(recent_errors) < 5:
                recent_errors.append(
                    {
                        "id": str(item.get("id") or ""),
                        "title": str(item.get("title") or item.get("draft_title") or ""),
                        "platform": str(item.get("platform") or "cnblogs"),
                        "platform_name": str(item.get("platform_name") or ""),
                        "status": str(item.get("status") or "failed"),
                        "error": str(item.get("error") or "")[:200],
                        "error_kind": code,
                        "error_label": bucket["label"],
                        "created_at": str(item.get("created_at") or ""),
                    }
                )
        data["error_stats"] = {
            "total": sum(bucket["count"] for bucket in error_buckets.values()),
            "by_kind": sorted(error_buckets.values(), key=lambda item: (-item["count"], item["code"])),
            "recent": recent_errors,
        }
        data["system_status"] = {
            "publications_total": len(publications),
            "published_verified": sum(1 for item in publications if item.get("status") in {"verified", "published"}),
            "pending_review": sum(
                1
                for item in publications
                if item.get("status") == "verification_failed"
                or (item.get("status") == "failed" and item.get("post_id"))
            ),
            "failed_publications": sum(
                1 for item in publications if item.get("status") == "failed" and not item.get("post_id")
            ),
            "scheduled_tasks_total": len(tasks),
            "failed_tasks": sum(1 for item in tasks if item.get("last_error")),
            "paused_accounts": await asyncio.to_thread(_count_paused_accounts, user_id),
            "last_run_at": (runs[0].get("updated_at") if runs and isinstance(runs[0], dict) else None),
        }
    except Exception:
        logger.warning("Could not build publishing system status", exc_info=True)
        data["system_status"] = {}
    return data


@router.get("/operations")
@require_permission("publishing", "read")
async def get_operations_overview(request: Request) -> OperationsResponse:
    data = await _operations_payload(request)
    return OperationsResponse(**data)


@router.get("/operations/report")
@require_permission("publishing", "read")
async def export_operations_report(request: Request) -> Response:
    data = await _operations_payload(request)
    report = await asyncio.to_thread(operations.render_markdown_report, data)
    day = str(data.get("generated_at") or "report")[:10]
    return Response(
        content=report,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="harbor-operations-{day}.md"'},
    )


@router.get("/inbox", response_model=InboxListResponse)
@require_permission("publishing", "read")
async def list_publishing_inbox(request: Request, platform: str | None = None, status: str | None = None) -> InboxListResponse:
    items = await asyncio.to_thread(collab.list_inbox, _user_id(), platform=platform, status=status)
    return {"items": items}


@router.post("/inbox/sync", response_model=InboxSyncResponse)
@require_permission("publishing", "write")
async def sync_publishing_inbox(request: Request) -> dict[str, Any]:
    return await asyncio.to_thread(collab.sync_inbox, _user_id())


@router.patch("/inbox/{item_id}", response_model=InboxItemResponse)
@require_permission("publishing", "write")
async def update_publishing_inbox_item(request: Request, item_id: str, payload: InboxUpdateRequest) -> dict[str, Any]:
    try:
        item = await run_drained_write("Update inbox item", collab.update_inbox_item, (), _user_id(), item_id, status=payload.status, reply_text=payload.reply_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="收件箱条目不存在")
    return item

