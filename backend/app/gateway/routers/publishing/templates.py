"""Publishing API routes: templates."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import daily, templates

from .common import (
    _user_id,
)
from .schemas import (
    TemplateCreateRequest,
    TemplateListResponse,
    TemplateResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/topics")
@require_permission("publishing", "read")
async def list_publishing_topics(request: Request) -> dict[str, Any]:
    return daily.list_topics()


@router.get("/templates", response_model=TemplateListResponse)
@require_permission("publishing", "read")
async def list_publishing_templates(request: Request) -> TemplateListResponse:
    records = await asyncio.to_thread(templates.list_templates, _user_id())
    return TemplateListResponse(templates=[TemplateResponse(**record) for record in records])


@router.post("/templates", response_model=TemplateResponse, status_code=201)
@require_permission("publishing", "write")
async def create_publishing_template(request: Request, payload: TemplateCreateRequest) -> TemplateResponse:
    try:
        saved = await run_drained_write("Save publishing template", templates.create_template, (), _user_id(), payload.model_dump())
    except templates.TemplateLimitExceeded as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TemplateResponse(**saved)


@router.delete("/templates/{template_id}", status_code=204)
@require_permission("publishing", "write")
async def delete_publishing_template(request: Request, template_id: str) -> Response:
    deleted = await run_drained_write("Delete publishing template", templates.delete_template, (), _user_id(), template_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="模板不存在")
    return Response(status_code=204)

