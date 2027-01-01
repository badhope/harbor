"""Publishing API routes: platforms."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import profile as publishing_profile
from app.publishing import registry, structure_health
from app.publishing.adapters import browser_support
from app.publishing.adapters.base import PlatformError
from app.publishing.store import (
    get_draft,
)

from .common import (
    _account_status_response,
    _now,
    _user_id,
    get_adapter_or_404,
)
from .schemas import (
    AccountStatusResponse,
    PlatformCredentialsRequest,
    PlatformOptionsResponse,
    PlatformResponse,
    PlatformSessionResponse,
    PublishingProfilePayload,
    PublishingProfileResponse,
    RemoteDraftResponse,
    RemoteDraftUpdateRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/platforms", response_model=list[PlatformResponse])
@require_permission("publishing", "read")
async def list_platforms(request: Request) -> list[PlatformResponse]:
    return [PlatformResponse(**item) for item in registry.platform_catalog()]


@router.get("/platforms/{platform_id}/options", response_model=PlatformOptionsResponse)
@require_permission("publishing", "read")
async def get_platform_options(request: Request, platform_id: str) -> PlatformOptionsResponse:
    adapter = get_adapter_or_404(platform_id)
    try:
        options = await asyncio.to_thread(adapter.get_options, _user_id())
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return PlatformOptionsResponse(**options)


@router.get("/accounts", response_model=list[AccountStatusResponse])
@require_permission("publishing", "read")
async def list_accounts(
    request: Request,
    alias: str | None = Query(default=None),
) -> list[AccountStatusResponse]:
    try:
        account_alias = browser_support.normalize_alias(alias)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    adapters = registry.list_adapters()
    with browser_support.use_account_alias(account_alias):
        statuses = await asyncio.gather(
            *(asyncio.to_thread(adapter.check_account, _user_id()) for adapter in adapters)
        )
    return [_account_status_response(status, account_alias=account_alias) for status in statuses]


@router.get("/accounts/health")
@require_permission("publishing", "read")
async def get_accounts_health(request: Request) -> dict[str, Any]:
    adapters = registry.list_adapters()
    statuses = await asyncio.gather(
        *(asyncio.to_thread(adapter.check_account, _user_id()) for adapter in adapters)
    )
    items = [_account_status_response(status).model_dump() for status in statuses]
    summary: dict[str, int] = {}
    for item in items:
        key = str(item.get("health_status") or "unknown")
        summary[key] = summary.get(key, 0) + 1
    return {
        "ok": bool(items) and all(item.get("health_status") in {"ok", "rate_limited"} for item in items),
        "generated_at": _now(),
        "summary": summary,
        "accounts": items,
    }


@router.get("/accounts/{platform_id}/remote-drafts", response_model=list[RemoteDraftResponse])
@require_permission("publishing", "read")
async def list_remote_drafts(request: Request, platform_id: str) -> list[RemoteDraftResponse]:
    adapter = get_adapter_or_404(platform_id)
    if "get_drafts" not in adapter.capabilities:
        raise HTTPException(status_code=400, detail="该平台不支持读取远端草稿")
    try:
        items = await asyncio.to_thread(adapter.get_drafts, _user_id())
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return [RemoteDraftResponse(**item) for item in items]


@router.post("/accounts/{platform_id}/remote-drafts/{post_id}/update")
@require_permission("publishing", "write")
async def update_remote_draft(
    request: Request,
    platform_id: str,
    post_id: str,
    payload: RemoteDraftUpdateRequest,
) -> dict[str, Any]:
    adapter = get_adapter_or_404(platform_id)
    if "update_post" not in adapter.capabilities:
        raise HTTPException(status_code=400, detail="该平台不支持更新远端草稿")
    try:
        draft = await asyncio.to_thread(get_draft, _user_id(), payload.draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    if draft is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    try:
        result = await asyncio.to_thread(adapter.update_post, _user_id(), {"post_id": post_id}, draft)
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.delete("/accounts/{platform_id}/remote-drafts/{post_id}")
@require_permission("publishing", "write")
async def delete_remote_draft(request: Request, platform_id: str, post_id: str) -> dict[str, Any]:
    adapter = get_adapter_or_404(platform_id)
    if "delete_post" not in adapter.capabilities:
        raise HTTPException(status_code=400, detail="该平台不支持删除远端草稿")
    try:
        result = await asyncio.to_thread(adapter.delete_post, _user_id(), {"post_id": post_id})
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.post("/accounts/{platform_id}/structure/confirm", response_model=AccountStatusResponse)
@require_permission("publishing", "write")
async def confirm_account_structure(request: Request, platform_id: str) -> AccountStatusResponse:
    adapter = get_adapter_or_404(platform_id)
    status = await asyncio.to_thread(adapter.check_account, _user_id())
    signature = status.get("structure_signature")
    if isinstance(signature, dict) and signature.get("keys"):
        await asyncio.to_thread(structure_health.confirm_structure, _user_id(), platform_id, signature)
    return _account_status_response(status)


@router.put("/platforms/{platform_id}/credentials", response_model=AccountStatusResponse)
@require_permission("publishing", "write")
async def save_platform_credentials(
    request: Request,
    platform_id: str,
    payload: PlatformCredentialsRequest,
) -> AccountStatusResponse:
    adapter = get_adapter_or_404(platform_id)
    if adapter.account_mode != "credentials" or not adapter.supports_credentials:
        raise HTTPException(status_code=404, detail="该平台不支持保存凭据")
    try:
        status = await asyncio.to_thread(adapter.save_credentials, _user_id(), payload.model_dump())
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _account_status_response(status)


@router.put("/platforms/{platform_id}/session", response_model=PlatformSessionResponse)
@require_permission("publishing", "write")
async def import_platform_session(
    request: Request,
    platform_id: str,
    payload: dict[str, Any],
    alias: str | None = Query(default=None),
) -> PlatformSessionResponse:
    adapter = get_adapter_or_404(platform_id)
    if adapter.account_mode == "credentials":
        raise HTTPException(status_code=400, detail="该平台使用加密凭据，不需要导入浏览器会话")
    try:
        account_alias = browser_support.normalize_alias(alias)
        state = await asyncio.to_thread(browser_support.save_storage_state, platform_id, payload, account_alias)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="保存会话文件失败") from exc
    return PlatformSessionResponse(
        ok=True,
        platform=platform_id,
        account_alias=account_alias or "",
        cookies=len(state.get("cookies") or []),
    )


@router.delete("/platforms/{platform_id}/session", status_code=204)
@require_permission("publishing", "write")
async def delete_platform_session(
    request: Request,
    platform_id: str,
    alias: str | None = Query(default=None),
) -> Response:
    adapter = get_adapter_or_404(platform_id)
    if adapter.account_mode == "credentials":
        raise HTTPException(status_code=400, detail="该平台使用加密凭据，不需要删除浏览器会话")
    try:
        account_alias = browser_support.normalize_alias(alias)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await asyncio.to_thread(browser_support.delete_storage_state, platform_id, account_alias)
    return Response(status_code=204)


@router.delete("/platforms/{platform_id}/credentials", status_code=204)
@require_permission("publishing", "write")
async def delete_platform_credentials(request: Request, platform_id: str) -> Response:
    adapter = get_adapter_or_404(platform_id)
    if adapter.account_mode != "credentials" or not adapter.supports_credentials:
        raise HTTPException(status_code=404, detail="该平台不支持清除凭据")
    try:
        await asyncio.to_thread(adapter.delete_credentials, _user_id())
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(status_code=204)


@router.get("/profile", response_model=PublishingProfileResponse)
@require_permission("publishing", "read")
async def get_publishing_profile(request: Request) -> PublishingProfileResponse:
    profile = await asyncio.to_thread(publishing_profile.get_profile, _user_id())
    return PublishingProfileResponse(**profile)


@router.put("/profile", response_model=PublishingProfileResponse)
@require_permission("publishing", "write")
async def update_publishing_profile(
    request: Request,
    payload: PublishingProfilePayload,
) -> PublishingProfileResponse:
    saved = await run_drained_write(
        "Save publishing profile",
        publishing_profile.save_profile,
        (),
        _user_id(),
        payload.model_dump(),
    )
    return PublishingProfileResponse(**saved)

