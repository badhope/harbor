"""Publishing API routes: media."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import automation_images, cnblogs, identity
from app.publishing.store import (
    create_media,
    delete_media,
    list_media,
    update_media,
)

from .common import (
    _ALLOWED_IMAGE_SUFFIXES,
    _MIME_SUFFIXES,
    _media_response,
    _user_id,
    _validate_image_content,
    max_media_bytes,
)
from .schemas import (
    CoverGenerateRequest,
    MediaListResponse,
    MediaResponse,
    MediaUpdateRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/covers", response_model=MediaResponse, status_code=201)
@require_permission("publishing", "write")
async def generate_cover_media(request: Request, payload: CoverGenerateRequest) -> MediaResponse:
    platform = payload.platform
    theme = platform
    width, height = (1200, 800) if platform == "csdn" else (1200, 675)
    badge = {
        "cnblogs": "Agent 上线实战",
        "csdn": "AI Agent 工程化",
        "juejin": "AGENT 落地实录",
    }[platform]
    brand = {
        "cnblogs": f"{identity.author()} · 博客园",
        "csdn": f"{identity.author()} · CSDN",
        "juejin": f"{identity.author()} · 掘金技术社区",
    }[platform]
    fd, temp_name = tempfile.mkstemp(prefix="harbor-cover-", suffix=".png")
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        try:
            await asyncio.to_thread(
                automation_images.generate_cover,
                payload.title.strip(),
                payload.subtitle.strip(),
                temp_path,
                width=width,
                height=height,
                theme=theme,
                badge=badge,
                brand=brand,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cover generation failed: %s", exc)
            raise HTTPException(status_code=500, detail="封面生成失败，请检查中文字体与图片环境") from exc
        upload_name = f"cover-{platform}.png"
        try:
            uploaded = await asyncio.to_thread(cnblogs.upload_image, temp_path, name=upload_name)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        content = temp_path.read_bytes()
    finally:
        try:
            temp_path.unlink()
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
        "mime": uploaded.get("mime") or "image/png",
        "original_name": f"cover-{platform}.png",
    }
    saved = await run_drained_write("Save generated cover", create_media, (), _user_id(), record)
    return _media_response(saved)


@router.get("/media", response_model=MediaListResponse)
@require_permission("publishing", "read")
async def list_media_records(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    folder: str | None = Query(default=None, max_length=60),
    favorite_only: bool = False,
) -> MediaListResponse:
    records = await asyncio.to_thread(
        list_media, _user_id(), limit=limit, folder=folder, favorite_only=favorite_only
    )
    return MediaListResponse(media=[_media_response(record) for record in records])


@router.patch("/media/{media_id}", response_model=MediaResponse)
@require_permission("publishing", "write")
async def update_media_record(request: Request, media_id: str, payload: MediaUpdateRequest) -> MediaResponse:
    fields: dict[str, Any] = {}
    if payload.folder is not None:
        fields["folder"] = payload.folder.strip()
    if payload.favorite is not None:
        fields["favorite"] = bool(payload.favorite)
    if not fields:
        raise HTTPException(status_code=400, detail="没有可更新的字段")
    updated = await run_drained_write("Update media", update_media, (), _user_id(), media_id, fields)
    if updated is None:
        raise HTTPException(status_code=404, detail="图片不存在")
    return _media_response(updated)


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
    content = await file.read(max_media_bytes() + 1)
    await file.close()
    if not content:
        raise HTTPException(status_code=400, detail="图片文件为空")
    if len(content) > max_media_bytes():
        raise HTTPException(status_code=413, detail="图片不能超过 10MB")
    await asyncio.to_thread(_validate_image_content, content)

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

