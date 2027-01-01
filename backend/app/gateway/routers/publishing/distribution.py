"""Publishing API routes: distribution."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import account_state, collab, operations, publish_queue
from app.publishing.adapters import browser_support
from app.publishing.adapters.base import PlatformError
from app.publishing.error_kinds import classify_record_error
from app.publishing.store import (
    get_draft,
    list_drafts,
    list_publications,
)

from .common import (
    _draft_account_alias,
    _now,
    _persist_publish_result,
    _publish_lock,
    _user_id,
    get_adapter_or_404,
)
from .schemas import (
    CalendarEventResponse,
    CalendarResponse,
    DistributionCreateRequest,
    DistributionPublishEntry,
    DistributionPublishRequest,
    DistributionPublishResponse,
    DistributionResponse,
    ReviewCreateRequest,
    ReviewResponse,
    TitleVariantCreateRequest,
    TitleVariantsResponse,
    WebhookResponse,
    WebhookTestRequest,
    WebhookTestResponse,
    WebhookUpdateRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/drafts/{draft_id}/distribution", response_model=DistributionResponse)
@require_permission("publishing", "read")
async def get_publishing_distribution(request: Request, draft_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(collab.get_distribution, _user_id(), draft_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/drafts/{draft_id}/distribution", response_model=DistributionResponse)
@require_permission("publishing", "write")
async def create_publishing_distribution(request: Request, draft_id: str, payload: DistributionCreateRequest) -> dict[str, Any]:
    try:
        return await run_drained_write("Create distribution", collab.create_distribution, (), _user_id(), draft_id, payload.platforms)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/drafts/{draft_id}/distribution/publish", response_model=DistributionPublishResponse)
@require_permission("publishing", "write")
async def publish_publishing_distribution(
    request: Request,
    draft_id: str,
    background_tasks: BackgroundTasks,
    payload: DistributionPublishRequest,
) -> DistributionPublishResponse:
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="批量发布需要明确确认（confirm=true）")
    try:
        matrix = await asyncio.to_thread(collab.get_distribution, _user_id(), draft_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    entries = list(matrix.get("entries") or [])
    if payload.platforms:
        wanted = {str(item).strip() for item in payload.platforms if str(item).strip()}
        entries = [entry for entry in entries if str(entry.get("platform") or "") in wanted]
        if not entries:
            raise HTTPException(status_code=400, detail="没有匹配的平台分发稿件")
    if len(entries) <= 0:
        raise HTTPException(status_code=404, detail="没有可发布的分发稿件")
    root_id = str(matrix.get("root_draft_id") or draft_id)
    try:
        root_review_status = str((await asyncio.to_thread(collab.get_review, _user_id(), root_id)).get("status") or "none")
    except KeyError:
        root_review_status = "none"
    await asyncio.to_thread(collab.clear_batch_cancel, _user_id(), root_id)
    run = await asyncio.to_thread(collab.start_batch_run, _user_id(), root_id, len(entries))
    results: list[DistributionPublishEntry] = []
    published = skipped = failed = 0
    for entry_index, entry in enumerate(entries):
        if await asyncio.to_thread(collab.is_batch_cancelled, _user_id(), root_id):
            for remaining in entries[entry_index:]:
                skipped += 1
                results.append(
                    DistributionPublishEntry(
                        draft_id=str(remaining.get("draft_id") or ""),
                        platform=str(remaining.get("platform") or "cnblogs"),
                        platform_label=str(remaining.get("platform_label") or remaining.get("platform") or ""),
                        title=str(remaining.get("title") or ""),
                        action="cancelled", status="cancelled", ok=False, error="批次已取消", error_kind="unknown",
                    )
                )
            break
        child_id = str(entry.get("draft_id") or "")
        platform = str(entry.get("platform") or "cnblogs")
        platform_label = str(entry.get("platform_label") or platform)
        title = str(entry.get("title") or "")
        try:
            child = await asyncio.to_thread(get_draft, _user_id(), child_id)
        except ValueError:
            child = None
        if child is None:
            failed += 1
            results.append(
                DistributionPublishEntry(
                    draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                    action="failed", status="failed", ok=False, error="分发稿件不存在", error_kind="validation",
                )
            )
            continue
        async with _publish_lock(_user_id(), child_id):
            previous = await asyncio.to_thread(list_publications, _user_id(), draft_id=child_id, limit=1)
            latest = previous[0] if previous else None
            if payload.only_failed and (
                latest is None
                or str(latest.get("status") or "") != "failed"
                or bool(latest.get("post_id"))
            ):
                skipped += 1
                results.append(
                    DistributionPublishEntry(
                        draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                        action="skipped", status=str(latest.get("status") or "draft") if latest else "draft", ok=True,
                        publication_id=str(latest.get("id") or "") if latest else None,
                        url=str(latest.get("url") or "") if latest else "",
                        error="仅重试失败批次：当前不是可安全重试的失败记录",
                    )
                )
                continue
            if latest is not None:
                latest_status = str(latest.get("status") or "failed")
                if latest_status in {"verified", "published"}:
                    skipped += 1
                    results.append(
                        DistributionPublishEntry(
                            draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                            action="skipped", status=latest_status, ok=True,
                            publication_id=str(latest.get("id") or "") or None, url=str(latest.get("url") or ""),
                        )
                    )
                    continue
                if latest_status == "verification_failed" or (latest_status == "failed" and latest.get("post_id")):
                    skipped += 1
                    results.append(
                        DistributionPublishEntry(
                            draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                            action="skipped", status=latest_status, ok=False,
                            publication_id=str(latest.get("id") or "") or None, url=str(latest.get("url") or ""),
                            error="上次结果待复检，先确认公开页再发布", error_kind="review",
                        )
                    )
                    continue
            pause = await asyncio.to_thread(account_state.get_account_state, _user_id(), platform)
            if pause.get("paused"):
                failed += 1
                results.append(
                    DistributionPublishEntry(
                        draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                        action="failed", status="failed", ok=False,
                        error=f"平台限流暂停中，暂停至 {pause.get('paused_until')}", error_kind="rate_limit",
                    )
                )
                continue
            wait_seconds = await asyncio.to_thread(publish_queue.retry_after_seconds, platform)
            if wait_seconds > 0 and not payload.only_failed:
                skipped += 1
                results.append(
                    DistributionPublishEntry(
                        draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                        action="skipped", status="failed", ok=False,
                        error=f"平台失败退避中，请约 {int(wait_seconds) + 1} 秒后再试", error_kind="transient",
                    )
                )
                continue
            review_status = str(entry.get("review_status") or "none")
            blocking_review = root_review_status if root_review_status in {"submitted", "changes_requested"} else review_status
            if blocking_review in {"submitted", "changes_requested"}:
                review_status = blocking_review
                skipped += 1
                results.append(
                    DistributionPublishEntry(
                        draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                        action="skipped", status="review_blocked", ok=False,
                        error="审核中，待通过后再发布" if review_status == "submitted" else "审核要求修改，未发布",
                        error_kind="review",
                    )
                )
                continue
            adapter = get_adapter_or_404(platform)
            account_alias = _draft_account_alias(child, strict=False)
            with browser_support.use_account_alias(account_alias):
                preflight = await asyncio.to_thread(adapter.preflight, child, _user_id(), strict=True)
            if not preflight.get("ok"):
                failed += 1
                results.append(
                    DistributionPublishEntry(
                        draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                        action="failed", status="failed", ok=False,
                        error=str(preflight.get("error") or "发布前检查未通过")[:300], error_kind="validation",
                    )
                )
                continue
            async with publish_queue.platform_publish_slot(platform):
                try:
                    with browser_support.use_account_alias(account_alias):
                        result = await asyncio.to_thread(adapter.publish, child, _user_id(), strict=True)
                except PlatformError as exc:
                    result = {
                        "ok": False, "status": "failed", "post_id": None, "post_type": str(child.get("type") or "article"),
                        "url": "", "edit_url": "", "draft": False, "published": False, "fields": {},
                        "uploaded_images": [], "warnings": [], "verification": None, "error": str(exc),
                    }
                saved = await _persist_publish_result(
                    child, result, adapter=adapter, strict=True, background_tasks=background_tasks, account_alias=account_alias
                )
        status = str(saved.get("status") or "failed")
        ok = status in {"verified", "published"}
        if ok:
            published += 1
        else:
            failed += 1
        results.append(
            DistributionPublishEntry(
                draft_id=child_id, platform=platform, platform_label=platform_label, title=title,
                action="published" if ok else "failed", status=status, ok=ok,
                publication_id=str(saved.get("id") or "") or None, url=str(saved.get("url") or ""),
                error=str(saved.get("error") or "") or None,
                error_kind=(classify_record_error(saved) or {}).get("code"),
            )
        )
    run_status = "cancelled" if any(item.action == "cancelled" for item in results) else "completed"
    await asyncio.to_thread(
        collab.finish_batch_run,
        _user_id(),
        root_id,
        status=run_status,
        published=published,
        failed=failed,
        skipped=skipped,
    )
    return DistributionPublishResponse(
        ok=failed == 0,
        root_draft_id=root_id,
        run_id=str(run.get("run_id") or ""),
        published=published,
        skipped=skipped,
        failed=failed,
        entries=results,
    )


@router.get("/calendar", response_model=CalendarResponse)
@require_permission("publishing", "read")
async def get_publishing_calendar(
    request: Request,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    platform: str | None = Query(default=None),
) -> CalendarResponse:
    month_key = month or _now()[:7]
    try:
        datetime.strptime(month_key, "%Y-%m")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="month 需为 YYYY-MM") from exc
    user_id = _user_id()
    drafts = await asyncio.to_thread(list_drafts, user_id)
    publications = await asyncio.to_thread(list_publications, user_id, limit=1000)
    events: list[CalendarEventResponse] = []
    for draft in drafts:
        if platform and str(draft.get("platform") or "cnblogs") != platform:
            continue
        publish_at = str(draft.get("publish_at") or "")
        if not publish_at or publish_at[:7] != month_key:
            continue
        plat = str(draft.get("platform") or "cnblogs")
        events.append(
            CalendarEventResponse(
                date=publish_at[:10], kind="draft", id=str(draft.get("id") or ""),
                title=str(draft.get("title") or ""), platform=plat,
                platform_label=str(collab.PLATFORM_LABELS.get(plat, plat)),
                status="scheduled" if publish_at >= _now() else "draft",
            )
        )
    for record in publications:
        if platform and str(record.get("platform") or "cnblogs") != platform:
            continue
        stamp = str(record.get("published_at") or record.get("created_at") or "")
        if stamp[:7] != month_key:
            continue
        plat = str(record.get("platform") or "cnblogs")
        error = classify_record_error(record) if record.get("error") else None
        events.append(
            CalendarEventResponse(
                date=stamp[:10], kind="publication", id=str(record.get("id") or ""),
                title=str(record.get("title") or record.get("draft_title") or ""), platform=plat,
                platform_label=str(record.get("platform_name") or collab.PLATFORM_LABELS.get(plat, plat)),
                status=str(record.get("status") or "failed"), url=str(record.get("url") or ""),
                error_kind=(error or {}).get("code"),
            )
        )
    try:
        repo = getattr(request.app.state, "scheduled_task_repo", None)
        if repo is not None:
            tasks = await repo.list_by_user(user_id, include_latest_occurrence=False)
            for task in operations.summarize_scheduled_tasks(tasks):
                next_run = str(task.get("next_run_at") or "")
                if next_run[:7] != month_key:
                    continue
                task_platform = str(task.get("platform") or "")
                if platform and task_platform and task_platform.lower() != platform.lower():
                    continue
                events.append(
                    CalendarEventResponse(
                        date=next_run[:10], kind="automation", id=str(task.get("id") or ""),
                        title=str(task.get("title") or "自动任务"), platform=task_platform,
                        platform_label=str(task.get("platform_label") or task_platform or "自动任务"),
                        status=str(task.get("status") or "scheduled"),
                    )
                )
    except Exception:
        logger.warning("Could not load scheduled tasks for calendar", exc_info=True)
    events.sort(key=lambda item: (item.date, item.kind, item.title))
    return CalendarResponse(month=month_key, events=events)


@router.get("/drafts/{draft_id}/distribution/compare")
@require_permission("publishing", "read")
async def compare_publishing_distribution(request: Request, draft_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(collab.compare_distribution, _user_id(), draft_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc


@router.get("/drafts/{draft_id}/distribution/run")
@require_permission("publishing", "read")
async def get_publishing_distribution_run(request: Request, draft_id: str) -> dict[str, Any]:
    try:
        matrix = await asyncio.to_thread(collab.get_distribution, _user_id(), draft_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    root_id = str(matrix.get("root_draft_id") or draft_id)
    return {"root_draft_id": root_id, "run": await asyncio.to_thread(collab.get_batch_run, _user_id(), root_id)}


@router.post("/drafts/{draft_id}/distribution/cancel")
@require_permission("publishing", "write")
async def cancel_publishing_distribution_batch(request: Request, draft_id: str) -> dict[str, Any]:
    try:
        matrix = await asyncio.to_thread(collab.get_distribution, _user_id(), draft_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    root_id = str(matrix.get("root_draft_id") or draft_id)
    await asyncio.to_thread(collab.mark_batch_cancel, _user_id(), root_id)
    return {"ok": True, "root_draft_id": root_id, "cancel_requested": True}


@router.get("/drafts/{draft_id}/title-variants", response_model=TitleVariantsResponse)
@require_permission("publishing", "read")
async def list_publishing_title_variants(request: Request, draft_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(collab.list_title_variants, _user_id(), draft_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/drafts/{draft_id}/title-variants", response_model=TitleVariantsResponse, status_code=201)
@require_permission("publishing", "write")
async def add_publishing_title_variant(request: Request, draft_id: str, payload: TitleVariantCreateRequest) -> dict[str, Any]:
    try:
        return await run_drained_write("Add title variant", collab.add_title_variant, (), _user_id(), draft_id, payload.title, payload.note)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/drafts/{draft_id}/title-variants/{variant_id}", status_code=204)
@require_permission("publishing", "write")
async def delete_publishing_title_variant(request: Request, draft_id: str, variant_id: str) -> Response:
    deleted = await run_drained_write("Delete title variant", collab.delete_title_variant, (), _user_id(), draft_id, variant_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="候选标题不存在")
    return Response(status_code=204)


@router.get("/drafts/{draft_id}/reviews", response_model=ReviewResponse)
@require_permission("publishing", "read")
async def get_publishing_review(request: Request, draft_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(collab.get_review, _user_id(), draft_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/drafts/{draft_id}/reviews", response_model=ReviewResponse, status_code=201)
@require_permission("publishing", "write")
async def create_publishing_review(request: Request, draft_id: str, payload: ReviewCreateRequest) -> dict[str, Any]:
    try:
        return await run_drained_write("Add review entry", collab.add_review, (), _user_id(), draft_id, payload.decision, payload.note)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/webhook", response_model=WebhookResponse)
@require_permission("publishing", "read")
async def get_publishing_webhook(request: Request) -> dict[str, Any]:
    return await asyncio.to_thread(collab.get_webhook, _user_id())


@router.put("/webhook", response_model=WebhookResponse)
@require_permission("publishing", "write")
async def save_publishing_webhook(request: Request, payload: WebhookUpdateRequest) -> dict[str, Any]:
    try:
        return await run_drained_write("Save webhook", collab.save_webhook, (), _user_id(), enabled=payload.enabled, url=payload.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/webhook/test", response_model=WebhookTestResponse)
@require_permission("publishing", "write")
async def test_publishing_webhook(request: Request, payload: WebhookTestRequest) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(collab.test_webhook, _user_id(), url=payload.url, enabled=payload.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

