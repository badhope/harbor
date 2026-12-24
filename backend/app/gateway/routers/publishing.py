"""Publishing workbench API: drafts, platform account health and publication records.

This router owns the publishing domain only. Conversations, agent runs and
scheduled execution stay in their existing modules; the workbench reuses the
bundled CNBlogs skill and the saved browser session instead of implementing a
second scheduler or chat runtime.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import cnblogs
from app.publishing.store import (
    DraftRevisionConflict,
    create_draft,
    create_media,
    create_publication,
    delete_draft,
    delete_media,
    get_draft,
    get_draft_version,
    get_publication,
    list_draft_versions,
    list_drafts,
    list_media,
    list_publications,
    restore_draft_version,
    update_draft,
    update_publication,
)
from harbor.runtime.user_context import get_effective_user_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/publishing", tags=["publishing"])

MAX_MEDIA_BYTES = 10 * 1024 * 1024
_ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
_MIME_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _user_id() -> str:
    return get_effective_user_id()


def _clean_string_list(values: list[str], *, field_name: str, max_items: int = 20) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        item = raw.strip()
        if not item or item in seen:
            continue
        if len(item) > 80:
            raise ValueError(f"{field_name} 单项不能超过 80 个字符")
        seen.add(item)
        cleaned.append(item)
    if len(cleaned) > max_items:
        raise ValueError(f"{field_name} 最多 {max_items} 项")
    return cleaned


class DraftFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="", max_length=200)
    content_md: str = Field(default="", max_length=300_000)
    summary: str = Field(default="", max_length=2_000)
    slug: str = Field(default="", max_length=150)
    tags: list[str] = Field(default_factory=list)
    collections: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    site_category: str = Field(default="", max_length=200)
    featured_image: str = Field(default="", max_length=2_000)
    type: Literal["article", "post"] = "article"
    is_aigc: bool = True
    access: Literal["public", "login", "private"] = "public"
    display_on_home: bool = True
    allow_comments: bool = True
    rss: bool = True
    pinned: bool = False
    in_site_candidate: bool = False
    in_site_home: bool = False
    publish_at: str | None = Field(default=None, max_length=64)

    @field_validator("tags", "collections", "categories")
    @classmethod
    def _validate_refs(cls, value: list[str], info: Any) -> list[str]:
        return _clean_string_list(value, field_name=str(info.field_name))

    @field_validator("title", "summary", "slug", "site_category", "featured_image", "content_md")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        # Preserve Markdown indentation/newlines in content; trim only edges.
        return value.strip() if value else ""


class DraftCreateRequest(DraftFields):
    pass


class DraftUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    content_md: str | None = Field(default=None, max_length=300_000)
    summary: str | None = Field(default=None, max_length=2_000)
    slug: str | None = Field(default=None, max_length=150)
    tags: list[str] | None = None
    collections: list[str] | None = None
    categories: list[str] | None = None
    site_category: str | None = Field(default=None, max_length=200)
    featured_image: str | None = Field(default=None, max_length=2_000)
    type: Literal["article", "post"] | None = None
    is_aigc: bool | None = None
    access: Literal["public", "login", "private"] | None = None
    display_on_home: bool | None = None
    allow_comments: bool | None = None
    rss: bool | None = None
    pinned: bool | None = None
    in_site_candidate: bool | None = None
    in_site_home: bool | None = None
    publish_at: str | None = Field(default=None, max_length=64)
    expected_revision: int | None = Field(default=None, ge=1)

    @field_validator("tags", "collections", "categories")
    @classmethod
    def _validate_refs(cls, value: list[str] | None, info: Any) -> list[str] | None:
        return None if value is None else _clean_string_list(value, field_name=str(info.field_name))


class DraftSummary(BaseModel):
    id: str
    title: str
    summary: str
    type: str
    tags: list[str]
    revision: int
    created_at: str
    updated_at: str


class DraftResponse(DraftFields):
    id: str
    revision: int
    created_at: str
    updated_at: str


class PlatformResponse(BaseModel):
    id: str
    name: str
    description: str
    capabilities: list[str]
    default_post_type: str
    account_mode: str


class AccountStatusResponse(BaseModel):
    platform: str
    name: str
    authenticated: bool
    configured: bool
    display_name: str
    alias: str
    blog_title: str
    blog_url: str
    checked_at: str
    error: str | None = None



class PlatformOptionItem(BaseModel):
    id: Any = None
    title: str
    path: str = ""
    parent_id: Any = None
    is_leaf: bool = True


class PlatformOptionsResponse(BaseModel):
    collections: list[PlatformOptionItem] = Field(default_factory=list)
    article_categories: list[PlatformOptionItem] = Field(default_factory=list)
    post_categories: list[PlatformOptionItem] = Field(default_factory=list)
    site_categories: list[PlatformOptionItem] = Field(default_factory=list)


class DraftVersionSummary(BaseModel):
    revision: int
    title: str
    type: str
    chars: int
    updated_at: str


class RestoreVersionRequest(BaseModel):
    expected_revision: int | None = Field(default=None, ge=1)


class PreflightRequest(BaseModel):
    strict: bool = True


class PreflightResponse(BaseModel):
    ok: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class MediaResponse(BaseModel):
    id: str
    platform: str
    platform_name: str
    url: str
    image_id: Any = None
    width: int | None = None
    height: int | None = None
    bytes: int = 0
    name: str
    mime: str
    original_name: str = ""
    created_at: str


class MediaListResponse(BaseModel):
    media: list[MediaResponse]


class PublishRequest(BaseModel):
    strict: bool = True


class PublicationResponse(BaseModel):
    id: str
    draft_id: str
    draft_title: str
    platform: str
    platform_name: str
    title: str
    post_id: str | None
    post_type: str
    url: str
    edit_url: str
    status: Literal["verified", "published", "verification_failed", "failed"]
    draft: bool = False
    published: bool = False
    fields: dict[str, Any] = Field(default_factory=dict)
    uploaded_images: list[Any] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    verification: dict[str, Any] | None = None
    error: str | None = None
    created_at: str
    published_at: str | None = None
    verified_at: str | None = None


class PublicationListResponse(BaseModel):
    publications: list[PublicationResponse]


def _summary(draft: dict[str, Any]) -> DraftSummary:
    return DraftSummary(
        id=draft["id"],
        title=str(draft.get("title") or ""),
        summary=str(draft.get("summary") or ""),
        type=str(draft.get("type") or "article"),
        tags=list(draft.get("tags") or []),
        revision=int(draft.get("revision") or 1),
        created_at=str(draft.get("created_at") or ""),
        updated_at=str(draft.get("updated_at") or ""),
    )


def _draft_response(draft: dict[str, Any]) -> DraftResponse:
    return DraftResponse(
        **{key: draft.get(key) for key in DraftFields.model_fields},
        id=draft["id"],
        revision=int(draft.get("revision") or 1),
        created_at=str(draft.get("created_at") or ""),
        updated_at=str(draft.get("updated_at") or ""),
    )


def _publication_response(record: dict[str, Any]) -> PublicationResponse:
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
        created_at=str(record.get("created_at") or ""),
    )


@router.get("/platforms", response_model=list[PlatformResponse])
@require_permission("publishing", "read")
async def list_platforms(request: Request) -> list[PlatformResponse]:
    return [PlatformResponse(**item) for item in cnblogs.platform_catalog()]


@router.get("/platforms/{platform_id}/options", response_model=PlatformOptionsResponse)
@require_permission("publishing", "read")
async def get_platform_options(request: Request, platform_id: str) -> PlatformOptionsResponse:
    if platform_id != "cnblogs":
        raise HTTPException(status_code=404, detail="不支持的发布平台")
    try:
        options = await asyncio.to_thread(cnblogs.get_options)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return PlatformOptionsResponse(**options)


@router.get("/accounts", response_model=list[AccountStatusResponse])
@require_permission("publishing", "read")
async def list_accounts(request: Request) -> list[AccountStatusResponse]:
    status = await asyncio.to_thread(cnblogs.check_account)
    return [AccountStatusResponse(**status)]


@router.get("/drafts", response_model=list[DraftSummary])
@require_permission("publishing", "read")
async def list_draft_records(request: Request) -> list[DraftSummary]:
    drafts = await asyncio.to_thread(list_drafts, _user_id())
    return [_summary(draft) for draft in drafts]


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
    for key in ("title", "summary", "slug", "site_category", "featured_image", "content_md"):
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
    result = await asyncio.to_thread(cnblogs.preflight_draft, draft, strict=strict)
    return PreflightResponse(**result)


@router.post("/drafts/{draft_id}/publish", response_model=PublicationResponse)
@require_permission("publishing", "write")
async def publish_draft_record(
    request: Request,
    draft_id: str,
    payload: PublishRequest | None = None,
) -> PublicationResponse:
    try:
        draft = await asyncio.to_thread(get_draft, _user_id(), draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="稿件不存在") from exc
    if draft is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    strict = True if payload is None else payload.strict
    result = await asyncio.to_thread(cnblogs.publish_draft, draft, strict=strict)
    now = _now()
    record = {
        "draft_id": draft["id"],
        "draft_title": str(draft.get("title") or ""),
        "platform": "cnblogs",
        "platform_name": "博客园",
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
        "strict": strict,
        "draft_revision": int(draft.get("revision") or 1),
        "published_at": now if result.get("post_id") else None,
        "verified_at": now if result.get("status") == "verified" else None,
    }
    saved = await run_drained_write("Save publication record", create_publication, (), _user_id(), record)
    return _publication_response(saved)


@router.get("/media", response_model=MediaListResponse)
@require_permission("publishing", "read")
async def list_media_records(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> MediaListResponse:
    records = await asyncio.to_thread(list_media, _user_id(), limit=limit)
    return MediaListResponse(media=[_media_response(record) for record in records])


@router.post("/media", response_model=MediaResponse, status_code=201)
@require_permission("publishing", "write")
async def upload_media_record(request: Request, file: UploadFile = File(...)) -> MediaResponse:
    raw_filename = Path(file.filename or "image").name
    filename = re.sub(r'[\x00-\x1f\x7f"\\]', "_", raw_filename)[:160] or "image"
    suffix = Path(filename).suffix.lower()
    content_type = (file.content_type or "").lower()
    if suffix not in _ALLOWED_IMAGE_SUFFIXES and not content_type.startswith("image/"):
        await file.close()
        raise HTTPException(status_code=400, detail="只支持上传 png/jpg/jpeg/gif/webp/bmp 图片")
    if suffix not in _ALLOWED_IMAGE_SUFFIXES:
        suffix = _MIME_SUFFIXES.get(content_type, ".png")
    content = await file.read(MAX_MEDIA_BYTES + 1)
    await file.close()
    if not content:
        raise HTTPException(status_code=400, detail="图片文件为空")
    if len(content) > MAX_MEDIA_BYTES:
        raise HTTPException(status_code=413, detail="图片不能超过 10MB")

    fd, temp_name = tempfile.mkstemp(prefix="harbor-media-", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        upload_name = filename if Path(filename).suffix else f"image{suffix}"
        try:
            uploaded = await asyncio.to_thread(cnblogs.upload_image, Path(temp_name), name=upload_name)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        try:
            Path(temp_name).unlink()
        except FileNotFoundError:
            pass

    record = {
        "platform": "cnblogs",
        "platform_name": "博客园",
        "url": uploaded["url"],
        "image_id": uploaded.get("image_id"),
        "width": uploaded.get("width"),
        "height": uploaded.get("height"),
        "bytes": uploaded.get("bytes", len(content)),
        "name": uploaded.get("name") or upload_name,
        "mime": uploaded.get("mime") or content_type or "image/png",
        "original_name": filename,
    }
    saved = await run_drained_write("Save publishing media", create_media, (), _user_id(), record)
    return _media_response(saved)


@router.delete("/media/{media_id}", status_code=204)
@require_permission("publishing", "write")
async def delete_media_record(request: Request, media_id: str) -> Response:
    deleted = await run_drained_write("Delete publishing media", delete_media, (), _user_id(), media_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="媒体记录不存在")
    return Response(status_code=204)


@router.get("/publications", response_model=PublicationListResponse)
@require_permission("publishing", "read")
async def list_publication_records(
    request: Request,
    draft_id: str | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> PublicationListResponse:
    records = await asyncio.to_thread(list_publications, _user_id(), draft_id=draft_id, limit=limit)
    return PublicationListResponse(publications=[_publication_response(record) for record in records])


@router.post("/publications/{publication_id}/verify", response_model=PublicationResponse)
@require_permission("publishing", "write")
async def verify_publication_record(request: Request, publication_id: str) -> PublicationResponse:
    try:
        record = await asyncio.to_thread(get_publication, _user_id(), publication_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="发布记录不存在") from exc
    if record is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    try:
        result = await asyncio.to_thread(cnblogs.verify_publication, record)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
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
            "verified_at": result.get("verified_at"),
        },
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    return _publication_response(updated)
