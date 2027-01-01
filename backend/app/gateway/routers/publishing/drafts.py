"""Publishing API routes: drafts."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import account_state, collab, publish_queue
from app.publishing import article as publish_article
from app.publishing import profile as publishing_profile
from app.publishing.adapters import browser_support
from app.publishing.adapters.base import PlatformError
from app.publishing.store import (
    DraftRevisionConflict,
    create_draft,
    delete_draft,
    get_draft,
    get_draft_version,
    list_draft_versions,
    list_drafts,
    list_publications,
    restore_draft_version,
    update_draft,
)

from .common import (
    _draft_account_alias,
    _draft_response,
    _persist_publish_result,
    _publication_response,
    _publish_lock,
    _summary,
    _user_id,
    get_adapter_or_404,
)
from .schemas import (
    DraftBatchEntry,
    DraftBatchRequest,
    DraftBatchResponse,
    DraftCreateRequest,
    DraftResponse,
    DraftSummary,
    DraftUpdateRequest,
    DraftVersionSummary,
    PreflightRequest,
    PreflightResponse,
    PublicationResponse,
    PublishRequest,
    RestoreVersionRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/drafts", response_model=list[DraftSummary])
@require_permission("publishing", "read")
async def list_draft_records(
    request: Request,
    platform: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    q: str | None = Query(default=None),
) -> list[DraftSummary]:
    drafts = await asyncio.to_thread(list_drafts, _user_id())
    platform_filter = (platform or "").strip().lower()
    tag_filter = (tag or "").strip().lower()
    query_filter = (q or "").strip().lower()
    results: list[DraftSummary] = []
    for draft in drafts:
        if platform_filter and str(draft.get("platform") or "cnblogs").lower() != platform_filter:
            continue
        tags = [str(item).strip().lower() for item in (draft.get("tags") or []) if str(item).strip()]
        if tag_filter and tag_filter not in tags:
            continue
        if query_filter:
            haystack = " ".join(
                [
                    str(draft.get("title") or ""),
                    str(draft.get("summary") or ""),
                    str(draft.get("content_md") or "")[:2000],
                    " ".join(tags),
                ]
            ).lower()
            if query_filter not in haystack:
                continue
        results.append(_summary(draft))
    return results


@router.post("/drafts/batch", response_model=DraftBatchResponse)
@require_permission("publishing", "write")
async def batch_manage_drafts(
    request: Request,
    payload: DraftBatchRequest,
    background_tasks: BackgroundTasks,
) -> DraftBatchResponse:
    draft_ids = list(dict.fromkeys(str(item).strip() for item in payload.draft_ids if str(item).strip()))
    if not draft_ids:
        raise HTTPException(status_code=400, detail="draft_ids 不能为空")
    if payload.action in {"publish", "delete"} and not payload.confirm:
        raise HTTPException(status_code=400, detail="批量发布/删除需要明确确认（confirm=true）")
    entries: list[DraftBatchEntry] = []
    success = failed = 0
    for draft_id in draft_ids:
        try:
            draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
        except ValueError:
            draft = None
        if draft is None:
            failed += 1
            entries.append(DraftBatchEntry(draft_id=draft_id, action=payload.action, ok=False, status="not_found", error="稿件不存在"))
            continue
        platform_id = str(draft.get("platform") or "cnblogs")
        title = str(draft.get("title") or "")
        if payload.action == "delete":
            deleted = await asyncio.to_thread(delete_draft, _user_id(), draft_id)
            entries.append(
                DraftBatchEntry(
                    draft_id=draft_id, platform=platform_id, title=title, action="delete",
                    ok=deleted, status="deleted" if deleted else "not_found",
                    error=None if deleted else "稿件不存在",
                )
            )
            success += 1 if deleted else 0
            failed += 0 if deleted else 1
            continue
        if payload.action == "preflight":
            adapter = get_adapter_or_404(platform_id)
            result = await asyncio.to_thread(adapter.preflight, draft, _user_id(), strict=payload.strict)
            errors = [str(item) for item in (result.get("errors") or [])]
            warnings = [str(item) for item in (result.get("warnings") or [])]
            profile = await asyncio.to_thread(publishing_profile.get_profile, _user_id())
            profile_errors, profile_warnings = publishing_profile.check_content_against_profile(draft, profile)
            for item in profile_errors:
                if item not in errors:
                    errors.append(item)
            for item in profile_warnings:
                if item not in warnings:
                    warnings.append(item)
            ok = bool(result.get("ok")) and not profile_errors
            error = str(result.get("error") or "；".join(errors) or "") or None
            entries.append(
                DraftBatchEntry(
                    draft_id=draft_id, platform=platform_id, title=title, action="preflight",
                    ok=ok, status="preflight", error=error, warnings=warnings,
                )
            )
            success += 1 if ok else 0
            failed += 0 if ok else 1
            continue
        async with _publish_lock(_user_id(), draft_id):
            # publish
            try:
                draft_review = str((await asyncio.to_thread(collab.get_review, _user_id(), draft_id)).get("status") or "none")
            except KeyError:
                draft_review = "none"
            if not payload.force and draft_review in {"submitted", "changes_requested"}:
                failed += 1
                entries.append(
                    DraftBatchEntry(
                        draft_id=draft_id, platform=platform_id, title=title, action="publish",
                        ok=False, status="skipped",
                        error="审核中，待通过后再发布" if draft_review == "submitted" else "审核要求修改，未发布",
                    )
                )
                continue
            previous = await asyncio.to_thread(list_publications, _user_id(), draft_id=draft_id, limit=20)
            if not payload.force:
                revision = int(draft.get("revision") or 1)
                already = next(
                    (
                        item
                        for item in previous
                        if item.get("status") in {"verified", "published"}
                        and int(item.get("draft_revision") or 0) == revision
                        and item.get("draft") is not True
                    ),
                    None,
                )
                if already is not None:
                    failed += 1
                    entries.append(
                        DraftBatchEntry(
                            draft_id=draft_id, platform=platform_id, title=title, action="publish",
                            ok=False, status="skipped", error="当前版本已经发布过", publication_id=str(already.get("id") or ""),
                            url=str(already.get("url") or ""),
                        )
                    )
                    continue
                uncertain = next(
                    (
                        item
                        for item in previous
                        if item.get("status") == "verification_failed"
                        or (item.get("status") == "failed" and item.get("post_id"))
                    ),
                    None,
                )
                if uncertain is not None:
                    failed += 1
                    entries.append(
                        DraftBatchEntry(
                            draft_id=draft_id, platform=platform_id, title=title, action="publish",
                            ok=False, status="skipped", error="上次发布结果待复检，请先复检",
                            publication_id=str(uncertain.get("id") or ""), url=str(uncertain.get("url") or ""),
                        )
                    )
                    continue
            pause = await asyncio.to_thread(account_state.get_account_state, _user_id(), platform_id)
            if pause.get("paused"):
                failed += 1
                entries.append(
                    DraftBatchEntry(
                        draft_id=draft_id, platform=platform_id, title=title, action="publish",
                        ok=False, status="skipped", error=f"平台限流暂停中，暂停至 {pause.get('paused_until')}",
                    )
                )
                continue
            wait_seconds = await asyncio.to_thread(publish_queue.retry_after_seconds, platform_id)
            if wait_seconds > 0 and not payload.force:
                entries.append(
                    DraftBatchEntry(
                        draft_id=draft_id, platform=platform_id, title=title, action="publish",
                        ok=False, status="skipped", error=f"平台失败退避中，请约 {int(wait_seconds) + 1} 秒后再试",
                    )
                )
                continue
            adapter = get_adapter_or_404(platform_id)
            account_alias = _draft_account_alias(draft, strict=False)
            with browser_support.use_account_alias(account_alias):
                preflight = await asyncio.to_thread(adapter.preflight, draft, _user_id(), strict=True)
            batch_profile = await asyncio.to_thread(publishing_profile.get_profile, _user_id())
            profile_errors, profile_warnings = publishing_profile.check_content_against_profile(draft, batch_profile)
            if not preflight.get("ok") or profile_errors:
                failed += 1
                entries.append(
                    DraftBatchEntry(
                        draft_id=draft_id, platform=platform_id, title=title, action="publish",
                        ok=False, status="failed",
                        error=str(preflight.get("error") or "；".join([*(preflight.get("errors") or []), *profile_errors]) or "发布前检查未通过")[:300],
                        warnings=profile_warnings,
                    )
                )
                continue
            async with publish_queue.platform_publish_slot(platform_id):
                try:
                    with browser_support.use_account_alias(account_alias):
                        result = await asyncio.to_thread(adapter.publish, draft, _user_id(), strict=True)
                except PlatformError as exc:
                    result = {
                        "ok": False, "status": "failed", "post_id": None, "post_type": str(draft.get("type") or "article"),
                        "url": "", "edit_url": "", "draft": False, "published": False, "fields": {},
                        "uploaded_images": [], "warnings": [], "verification": None, "error": str(exc),
                    }
                saved = await _persist_publish_result(
                    draft, result, adapter=adapter, strict=True, background_tasks=background_tasks, account_alias=account_alias
                )
        ok = str(saved.get("status") or "") in {"verified", "published"}
        success += 1 if ok else 0
        failed += 0 if ok else 1
        entries.append(
            DraftBatchEntry(
                draft_id=draft_id, platform=platform_id, title=title, action="publish",
                ok=ok, status=str(saved.get("status") or "failed"), error=saved.get("error"),
                post_id=saved.get("post_id"), url=str(saved.get("url") or ""), publication_id=str(saved.get("id") or ""),
            )
        )
    return DraftBatchResponse(action=payload.action, success=success, failed=failed, entries=entries)


@router.get("/drafts/{draft_id}/article")
@require_permission("publishing", "read")
async def get_publishing_article_projection(request: Request, draft_id: str) -> dict[str, Any]:
    try:
        draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
    except ValueError:
        draft = None
    if draft is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    try:
        matrix = await asyncio.to_thread(collab.get_distribution, _user_id(), draft_id)
        root_id = str(matrix.get("root_draft_id") or draft_id)
        root = await asyncio.to_thread(get_draft, _user_id(), root_id) or draft
        entries = [entry for entry in (matrix.get("entries") or []) if isinstance(entry, dict)]
        loaded_children = await asyncio.gather(
            *(asyncio.to_thread(get_draft, _user_id(), str(entry.get("draft_id") or "")) for entry in entries)
        )
        children = [
            {**entry, **child}
            for entry, child in zip(entries, loaded_children, strict=True)
            if child is not None
        ]
        return publish_article.article_mapping(root, children)
    except KeyError:
        return publish_article.article_mapping(draft, [draft])


@router.post("/drafts", response_model=DraftResponse, status_code=201)
@require_permission("publishing", "write")
async def create_draft_record(request: Request, payload: DraftCreateRequest) -> DraftResponse:
    fields = payload.model_dump()
    if not fields["title"]:
        fields["title"] = "未命名稿件"
    draft = await run_drained_write("Create publishing draft", create_draft, (), _user_id(), fields)
    return _draft_response(draft)


@router.get("/drafts/{draft_id}", response_model=DraftResponse)
@require_permission("publishing", "read")
async def get_draft_record(request: Request, draft_id: str) -> DraftResponse:
    try:
        draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    if draft is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    return _draft_response(draft)


@router.put("/drafts/{draft_id}", response_model=DraftResponse)
@require_permission("publishing", "write")
async def update_draft_record(request: Request, draft_id: str, payload: DraftUpdateRequest) -> DraftResponse:
    changes = {key: value for key, value in payload.model_dump(exclude_unset=True).items() if value is not None}
    expected_revision = payload.expected_revision
    for key in ("title", "summary", "slug", "site_category", "featured_image", "source_url", "password", "content_md"):
        if key in changes and changes[key] is not None:
            changes[key] = changes[key].strip()
    if changes.get("title") == "":
        changes["title"] = "未命名稿件"
    try:
        updated = await run_drained_write(
            "Update publishing draft",
            update_draft,
            (DraftRevisionConflict,),
            _user_id(),
            draft_id,
            changes,
            expected_revision=expected_revision,
        )
    except DraftRevisionConflict as exc:
        raise HTTPException(status_code=409, detail="稿件已被其他页面更新，请刷新后再保存") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    return _draft_response(updated)


@router.delete("/drafts/{draft_id}", status_code=204)
@require_permission("publishing", "write")
async def delete_draft_record(request: Request, draft_id: str) -> Response:
    try:
        deleted = await run_drained_write("Delete publishing draft", delete_draft, (), _user_id(), draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="稿件不存在")
    await asyncio.to_thread(collab.delete_draft_links, _user_id(), draft_id)
    return Response(status_code=204)


@router.get("/drafts/{draft_id}/versions", response_model=list[DraftVersionSummary])
@require_permission("publishing", "read")
async def list_draft_version_records(request: Request, draft_id: str) -> list[DraftVersionSummary]:
    try:
        draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    if draft is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    versions = await asyncio.to_thread(list_draft_versions, _user_id(), draft_id)
    return [DraftVersionSummary(**item) for item in versions]


@router.get("/drafts/{draft_id}/versions/{revision}", response_model=DraftResponse)
@require_permission("publishing", "read")
async def get_draft_version_record(request: Request, draft_id: str, revision: int) -> DraftResponse:
    try:
        draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
        snapshot = await asyncio.to_thread(get_draft_version, _user_id(), draft_id, revision)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="版本不存在") from exc
    if draft is None or snapshot is None:
        raise HTTPException(status_code=404, detail="版本不存在")
    return _draft_response(snapshot)


@router.post("/drafts/{draft_id}/versions/{revision}/restore", response_model=DraftResponse)
@require_permission("publishing", "write")
async def restore_draft_version_record(
    request: Request,
    draft_id: str,
    revision: int,
    payload: RestoreVersionRequest | None = None,
) -> DraftResponse:
    expected_revision = None if payload is None else payload.expected_revision
    try:
        restored = await run_drained_write(
            "Restore publishing draft version",
            restore_draft_version,
            (DraftRevisionConflict,),
            _user_id(),
            draft_id,
            revision,
            expected_revision=expected_revision,
        )
    except DraftRevisionConflict as exc:
        raise HTTPException(status_code=409, detail="稿件已被其他页面更新，请刷新后再恢复") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="版本不存在") from exc
    if restored is None:
        raise HTTPException(status_code=404, detail="版本不存在")
    return _draft_response(restored)


@router.post("/drafts/{draft_id}/preflight", response_model=PreflightResponse)
@require_permission("publishing", "write")
async def preflight_draft_record(
    request: Request,
    draft_id: str,
    payload: PreflightRequest | None = None,
) -> PreflightResponse:
    try:
        draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    if draft is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    strict = True if payload is None else payload.strict
    adapter = get_adapter_or_404(str(draft.get("platform") or "cnblogs"))
    try:
        result = await asyncio.to_thread(adapter.preflight, draft, _user_id(), strict=strict)
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    errors = [str(item) for item in (result.get("errors") or [])]
    warnings = [str(item) for item in (result.get("warnings") or [])]
    profile = await asyncio.to_thread(publishing_profile.get_profile, _user_id())
    profile_errors, profile_warnings = publishing_profile.check_content_against_profile(draft, profile)
    for item in profile_errors:
        if item not in errors:
            errors.append(item)
    for item in profile_warnings:
        if item not in warnings:
            warnings.append(item)
    raw_publish_at = str(draft.get("publish_at") or "").strip()
    if raw_publish_at:
        try:
            target_time = datetime.fromisoformat(raw_publish_at.replace("Z", "+00:00"))
            if target_time.tzinfo is None:
                target_time = target_time.replace(tzinfo=UTC)
            same_platform = [
                other
                for other in await asyncio.to_thread(list_drafts, _user_id())
                if other.get("id") != draft.get("id")
                and str(other.get("platform") or "cnblogs") == str(draft.get("platform") or "cnblogs")
                and str(other.get("publish_at") or "").strip()
            ]
            conflicts = []
            for other in same_platform:
                try:
                    other_time = datetime.fromisoformat(str(other.get("publish_at")).replace("Z", "+00:00"))
                    if other_time.tzinfo is None:
                        other_time = other_time.replace(tzinfo=UTC)
                except ValueError:
                    continue
                if abs((other_time - target_time).total_seconds()) < 3600:
                    conflicts.append(str(other.get("title") or other.get("id") or "未命名稿件"))
            if conflicts:
                warnings.append("同平台相近时间已有排期稿件：" + "、".join(conflicts[:3]))
        except ValueError:
            pass
    ok = bool(result.get("ok")) and not errors
    if not ok and not errors and not result.get("error"):
        errors.append("发布前检查未通过")
    error = result.get("error") or ("；".join(errors) if errors else None)
    return PreflightResponse(ok=ok, errors=errors, warnings=warnings, error=error)


@router.post("/drafts/{draft_id}/publish", response_model=PublicationResponse)
@require_permission("publishing", "write")
async def publish_draft_record(
    request: Request,
    draft_id: str,
    background_tasks: BackgroundTasks,
    payload: PublishRequest | None = None,
) -> PublicationResponse:
    strict = True if payload is None else payload.strict
    force = bool(payload and payload.force)
    async with _publish_lock(_user_id(), draft_id):
        try:
            draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="稿件不存在") from exc
        if draft is None:
            raise HTTPException(status_code=404, detail="稿件不存在")
        if not force:
            revision = int(draft.get("revision") or 1)
            previous = await asyncio.to_thread(list_publications, _user_id(), draft_id=draft_id, limit=20)
            already = next(
                (
                    item
                    for item in previous
                    if item.get("status") in {"verified", "published"}
                    and int(item.get("draft_revision") or 0) == revision
                    and item.get("draft") is not True
                ),
                None,
            )
            if already is not None:
                raise HTTPException(
                    status_code=409,
                    detail="当前版本已经发布过；如需再次发布，请确认后重试（force=true）",
                )
            uncertain = next(
                (
                    item
                    for item in previous
                    if item.get("status") == "verification_failed"
                    or (item.get("status") == "failed" and item.get("post_id"))
                ),
                None,
            )
            if uncertain is not None:
                raise HTTPException(
                    status_code=409,
                    detail="上次发布结果待复检，请先复检；确认要再次发布时带上 force=true",
                )
            pause = await asyncio.to_thread(
                account_state.get_account_state, _user_id(), str(draft.get("platform") or "cnblogs")
            )
            if pause.get("paused"):
                raise HTTPException(
                    status_code=429,
                    detail=f"平台限流暂停中，暂停至 {pause.get('paused_until')}；确认后可用 force=true 强制尝试",
                )
            wait_seconds = await asyncio.to_thread(
                publish_queue.retry_after_seconds, str(draft.get("platform") or "cnblogs")
            )
            if wait_seconds > 0:
                raise HTTPException(
                    status_code=429,
                    detail=f"平台失败退避中，请约 {int(wait_seconds) + 1} 秒后再试；确认后可用 force=true 强制尝试",
                )
        try:
            review_status = str((await asyncio.to_thread(collab.get_review, _user_id(), draft_id)).get("status") or "none")
        except KeyError:
            review_status = "none"
        if not force and review_status in {"submitted", "changes_requested"}:
            raise HTTPException(
                status_code=409,
                detail="审核中，待通过后再发布" if review_status == "submitted" else "审核要求修改，请处理后重试（force=true 可强制）",
            )
        platform_id = str(draft.get("platform") or "cnblogs")
        adapter = get_adapter_or_404(platform_id)
        account_alias = _draft_account_alias(draft, strict=True)
        async with publish_queue.platform_publish_slot(platform_id):
            try:
                with browser_support.use_account_alias(account_alias):
                    result = await asyncio.to_thread(adapter.publish, draft, _user_id(), strict=strict)
            except PlatformError as exc:
                result = {
                    "ok": False,
                    "status": "failed",
                    "post_id": None,
                    "post_type": str(draft.get("type") or "article"),
                    "url": "",
                    "edit_url": "",
                    "draft": False,
                    "published": False,
                    "fields": {},
                    "uploaded_images": [],
                    "warnings": [],
                    "verification": None,
                    "error": str(exc),
                }
            saved = await _persist_publish_result(
                draft, result, adapter=adapter, strict=strict, background_tasks=background_tasks, account_alias=account_alias
            )
    return _publication_response(saved)

