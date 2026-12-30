"""Publishing workbench API: drafts, platform account health and publication records.

This router owns the publishing domain only. Conversations, agent runs and
scheduled execution stay in their existing modules; the workbench reuses the
bundled CNBlogs skill and the saved browser session instead of implementing a
second scheduler or chat runtime.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.gateway.authz import require_permission
from app.gateway.persistent_writes import run_drained_write
from app.publishing import account_state, assist, assist_batches, assist_usage, automation_images, cnblogs, collab, daily, identity, operations, publish_queue, registry, structure_health, templates
from app.publishing import article as publish_article
from app.publishing import profile as publishing_profile
from app.publishing import results as publish_results
from app.publishing import revisit as publish_revisit
from app.publishing.adapters import browser_support
from app.publishing.adapters.base import PlatformError
from app.publishing.error_kinds import classify_publish_error, classify_record_error
from app.publishing.status_machine import append_error_history, publication_stage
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
    update_media,
    update_publication,
)
from harbor.runtime.user_context import get_effective_user_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/publishing", tags=["publishing"])
_PUBLISH_LOCKS: dict[str, asyncio.Lock] = {}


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
_PLATFORM_SETTING_BOOL_KEYS = {
    "cnblogs_draft",
    "csdn_source_authorized",
    "csdn_multi_platform",
    "csdn_gitcode_backup",
    "csdn_fast_draft",
}
_PLATFORM_SETTING_ENUM_VALUES = {
    "csdn_declaration": {"none", "ai_assisted", "network_curated", "personal_opinion"},
    "csdn_template": {"default", "simple", "mogrow"},
    "csdn_publish_mode": {"publish", "draft", "scheduled"},
    "metaweblog_post_status": {"publish", "draft"},
}
_PLATFORM_SETTING_TEXT_KEYS = {
    "account_alias": 40,
    "csdn_activity": 100,
    "csdn_topic": 100,
    "juejin_topic": 60,
}
_PLATFORM_SETTING_KEYS = (
    _PLATFORM_SETTING_BOOL_KEYS
    | set(_PLATFORM_SETTING_ENUM_VALUES)
    | set(_PLATFORM_SETTING_TEXT_KEYS)
)


def _clean_platform_settings(value: dict[str, Any]) -> dict[str, str | bool]:
    cleaned: dict[str, str | bool] = {}
    for raw_key, raw_value in value.items():
        key = str(raw_key).strip()
        if key not in _PLATFORM_SETTING_KEYS:
            raise ValueError(f"不支持的平台选项：{key}")
        if key in _PLATFORM_SETTING_BOOL_KEYS:
            if not isinstance(raw_value, bool):
                raise ValueError(f"平台选项 {key} 必须是开关值")
            cleaned[key] = raw_value
            continue
        if not isinstance(raw_value, str):
            raise ValueError(f"平台选项 {key} 必须是文本")
        text = raw_value.strip()
        if key in _PLATFORM_SETTING_ENUM_VALUES:
            if text not in _PLATFORM_SETTING_ENUM_VALUES[key]:
                raise ValueError(f"平台选项 {key} 的取值不受支持")
            cleaned[key] = text
            continue
        limit = _PLATFORM_SETTING_TEXT_KEYS[key]
        if len(text) > limit:
            raise ValueError(f"平台选项 {key} 不能超过 {limit} 个字符")
        if key == "account_alias" and text:
            try:
                browser_support.normalize_alias(text)
            except ValueError as exc:
                raise ValueError(str(exc)) from None
        if text:
            cleaned[key] = text
    return cleaned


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


class TemplateCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    platform: str = Field(default="cnblogs", max_length=32)
    type: Literal["article", "post"] = "article"
    title: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=1000)
    content_md: str = Field(default="", max_length=100_000)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("name")
    @classmethod
    def _require_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("模板名称不能为空")
        return cleaned

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: list[str]) -> list[str]:
        return _clean_string_list(value, field_name="tags", max_items=20)


class TemplateResponse(BaseModel):
    id: str
    name: str
    description: str = ""
    platform: str = "cnblogs"
    type: str = "article"
    title: str = ""
    summary: str = ""
    content_md: str = ""
    tags: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class TemplateListResponse(BaseModel):
    templates: list[TemplateResponse] = Field(default_factory=list)


class InboxUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["unread", "read", "handled"] | None = None
    reply_text: str | None = Field(default=None, max_length=1000)


class DistributionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platforms: list[str] = Field(min_length=1, max_length=4)


class DistributionPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool = False
    platforms: list[str] | None = Field(default=None, max_length=4)
    only_failed: bool = False


class DraftBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_ids: list[str] = Field(min_length=1, max_length=50)
    action: Literal["preflight", "publish", "delete"]
    strict: bool = True
    confirm: bool = False
    force: bool = False


class DraftBatchEntry(BaseModel):
    draft_id: str
    platform: str = ""
    title: str = ""
    action: str
    ok: bool
    status: str = ""
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    post_id: str | None = None
    url: str = ""
    publication_id: str | None = None


class DraftBatchResponse(BaseModel):
    action: str
    success: int = 0
    failed: int = 0
    entries: list[DraftBatchEntry] = Field(default_factory=list)


class DistributionPublishEntry(BaseModel):
    draft_id: str
    platform: str
    platform_label: str
    title: str
    action: Literal["published", "skipped", "failed", "cancelled"]
    status: str
    ok: bool
    publication_id: str | None = None
    url: str = ""
    error: str | None = None
    error_kind: str | None = None


class DistributionPublishResponse(BaseModel):
    ok: bool
    root_draft_id: str
    run_id: str = ""
    published: int = 0
    skipped: int = 0
    failed: int = 0
    entries: list[DistributionPublishEntry] = Field(default_factory=list)


class CalendarEventResponse(BaseModel):
    date: str
    kind: Literal["draft", "publication", "automation"]
    id: str
    title: str
    platform: str
    platform_label: str
    status: str
    url: str = ""
    error_kind: str | None = None


class CalendarResponse(BaseModel):
    month: str
    events: list[CalendarEventResponse] = Field(default_factory=list)


class TitleVariantCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=200)


class ReviewCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["submitted", "approved", "changes_requested"]
    note: str = Field(default="", max_length=500)


class WebhookUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    url: str = Field(default="", max_length=500)


class WebhookTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None


class InboxItemResponse(BaseModel):
    id: str
    platform: str
    platform_label: str
    kind: str
    title: str
    content: str
    url: str
    status: Literal["unread", "read", "handled"]
    reply_text: str
    replied_at: str | None
    received_at: str
    source: str
    created_at: str
    updated_at: str


class InboxListResponse(BaseModel):
    items: list[InboxItemResponse]


class InboxSyncResponse(BaseModel):
    created: int
    date: str | None
    items: list[InboxItemResponse]


class DistributionEntryResponse(BaseModel):
    draft_id: str
    platform: str
    platform_label: str
    title: str
    is_root: bool
    status: str
    publication_url: str
    publication_id: str | None
    error: str | None = None
    error_kind: str | None = None
    error_label: str | None = None
    error_hint: str | None = None
    review_status: str = "none"
    created_at: str | None


class DistributionResponse(BaseModel):
    root_draft_id: str
    entries: list[DistributionEntryResponse]


class TitleVariantResponse(BaseModel):
    id: str
    title: str
    note: str
    created_at: str


class TitleVariantsResponse(BaseModel):
    draft_id: str
    current_title: str
    variants: list[TitleVariantResponse]


class ReviewEntryResponse(BaseModel):
    id: str
    decision: Literal["submitted", "approved", "changes_requested"]
    note: str
    created_at: str


class ReviewResponse(BaseModel):
    draft_id: str
    status: Literal["none", "submitted", "approved", "changes_requested"]
    entries: list[ReviewEntryResponse]


class WebhookResponse(BaseModel):
    enabled: bool
    url: str


class WebhookTestResponse(BaseModel):
    ok: bool
    status_code: int | None = None
    error: str | None = None
    skipped: bool | None = None


class CoverGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    subtitle: str = Field(default="", max_length=200)
    platform: Literal["cnblogs", "csdn", "juejin"] = "cnblogs"

    @field_validator("title", "subtitle")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("title")
    @classmethod
    def _require_title(cls, value: str) -> str:
        if not value:
            raise ValueError("标题不能为空")
        return value


class AssistRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["draft", "polish", "metadata"]
    instructions: str = Field(default="", max_length=2000)
    platform: str = Field(default="cnblogs", max_length=32)
    title: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=1000)
    content_md: str = Field(default="", max_length=300_000)
    tags: list[str] = Field(default_factory=list)
    model: str | None = Field(default=None, max_length=100)


class AssistResponse(BaseModel):
    action: Literal["draft", "polish", "metadata"]
    model: str
    model_label: str
    title: str | None = None
    summary: str | None = None
    content_md: str | None = None
    tags: list[str] | None = None
    warnings: list[str] = Field(default_factory=list)
    attempts: int = 1


class AssistUsageCounters(BaseModel):
    requests: int = 0
    succeeded: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class AssistDailyUsage(AssistUsageCounters):
    date: str


class AssistModelUsage(AssistUsageCounters):
    model: str
    model_label: str


class AssistRecentUsage(BaseModel):
    id: str
    created_at: str
    date: str = ""
    action: str
    platform: str
    model: str
    model_label: str
    success: bool
    attempts: int = 1
    duration_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    failed_models: list[str] = Field(default_factory=list)
    error: str = ""


class AssistUsageResponse(BaseModel):
    today: AssistDailyUsage
    totals: AssistUsageCounters
    daily: list[AssistDailyUsage]
    models: list[AssistModelUsage]
    recent: list[AssistRecentUsage]


class AssistBatchCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(default="cnblogs", max_length=32)
    instructions: str = Field(default="", max_length=2000)
    topics: list[str] = Field(min_length=1, max_length=assist_batches.MAX_BATCH_TOPICS)

    @field_validator("topics")
    @classmethod
    def _validate_topics(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in values:
            item = " ".join(str(raw or "").split()).strip()
            if not item:
                continue
            if len(item) > 200:
                raise ValueError("单个选题不能超过 200 字")
            key = item.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(item)
        if not cleaned:
            raise ValueError("请至少填写一个选题")
        if len(cleaned) > assist_batches.MAX_BATCH_TOPICS:
            raise ValueError(f"最多支持 {assist_batches.MAX_BATCH_TOPICS} 个选题")
        return cleaned


class AssistBatchItemResponse(BaseModel):
    index: int
    topic: str
    status: str
    draft_id: str | None = None
    title: str = ""
    error: str = ""
    started_at: str | None = None
    finished_at: str | None = None


class AssistBatchResponse(BaseModel):
    id: str
    status: str
    platform: str
    instructions: str
    topics: list[str]
    items: list[AssistBatchItemResponse]
    generated_draft_ids: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str
    error: str = ""



class DraftFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(default="cnblogs", max_length=32)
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
    article_type: Literal["original", "repost", "translated"] = "original"
    source_url: str = Field(default="", max_length=1000)
    password: str = Field(default="", max_length=100)
    is_aigc: bool = True
    access: Literal["public", "login", "private", "vip"] = "public"
    display_on_home: bool = True
    allow_comments: bool = True
    rss: bool = True
    pinned: bool = False
    in_site_candidate: bool = False
    in_site_home: bool = False
    publish_at: str | None = Field(default=None, max_length=64)
    platform_settings: dict[str, str | bool] = Field(default_factory=dict)

    @field_validator("platform")
    @classmethod
    def _validate_platform(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if cleaned not in registry.platform_ids():
            raise ValueError("不支持的发布平台")
        return cleaned

    @field_validator("tags", "collections", "categories")
    @classmethod
    def _validate_refs(cls, value: list[str], info: Any) -> list[str]:
        return _clean_string_list(value, field_name=str(info.field_name))

    @field_validator("title", "summary", "slug", "site_category", "featured_image", "source_url", "password", "content_md")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        # Preserve Markdown indentation/newlines in content; trim only edges.
        return value.strip() if value else ""

    @field_validator("platform_settings")
    @classmethod
    def _validate_platform_settings(cls, value: dict[str, str | bool]) -> dict[str, str | bool]:
        return _clean_platform_settings(value)


class DraftCreateRequest(DraftFields):
    pass


class DraftUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str | None = Field(default=None, max_length=32)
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
    article_type: Literal["original", "repost", "translated"] | None = None
    source_url: str | None = Field(default=None, max_length=1000)
    password: str | None = Field(default=None, max_length=100)
    is_aigc: bool | None = None
    access: Literal["public", "login", "private", "vip"] | None = None
    display_on_home: bool | None = None
    allow_comments: bool | None = None
    rss: bool | None = None
    pinned: bool | None = None
    in_site_candidate: bool | None = None
    in_site_home: bool | None = None
    publish_at: str | None = Field(default=None, max_length=64)
    platform_settings: dict[str, str | bool] | None = None
    expected_revision: int | None = Field(default=None, ge=1)

    @field_validator("platform")
    @classmethod
    def _validate_platform(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if cleaned not in registry.platform_ids():
            raise ValueError("不支持的发布平台")
        return cleaned

    @field_validator("tags", "collections", "categories")
    @classmethod
    def _validate_refs(cls, value: list[str] | None, info: Any) -> list[str] | None:
        return None if value is None else _clean_string_list(value, field_name=str(info.field_name))

    @field_validator("source_url", "password")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("platform_settings")
    @classmethod
    def _validate_platform_settings(
        cls, value: dict[str, str | bool] | None
    ) -> dict[str, str | bool] | None:
        return None if value is None else _clean_platform_settings(value)


class DraftSummary(BaseModel):
    id: str
    platform: str = "cnblogs"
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
    capability_map: dict[str, bool] = Field(default_factory=dict)
    tool_groups: list[str] = Field(default_factory=list)
    default_post_type: str
    account_mode: str
    content_policy: dict[str, Any] = Field(default_factory=dict)


class AccountStatusResponse(BaseModel):
    platform: str
    name: str
    authenticated: bool
    configured: bool
    display_name: str
    alias: str
    blog_title: str
    blog_url: str
    endpoint: str = ""
    username: str = ""
    checked_at: str
    error: str | None = None
    paused: bool = False
    paused_until: str | None = None
    pause_reason: str = ""
    account_alias: str = ""
    identity_mismatch: bool = False
    structure_status: str = "unknown"
    structure_changed: bool = False
    structure_warning: str = ""
    health_status: str = "unknown"



class RemoteDraftResponse(BaseModel):
    id: str
    title: str
    status: str = "draft"
    url: str = ""
    updated_at: str = ""


class RemoteDraftUpdateRequest(BaseModel):
    draft_id: str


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
    extras: dict[str, list[PlatformOptionItem]] = Field(default_factory=dict)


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
    folder: str = ""
    favorite: bool = False
    created_at: str


class MediaListResponse(BaseModel):
    media: list[MediaResponse]


class PublishRequest(BaseModel):
    strict: bool = True
    force: bool = False


class PlatformCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(default="", max_length=500)
    username: str = Field(default="", max_length=120)
    password: str = Field(default="", max_length=500)


class PublishingProfilePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice: str = Field(default="", max_length=500)
    taboos: list[str] = Field(default_factory=list)
    signature_tags: list[str] = Field(default_factory=list)
    extra_rules: str = Field(default="", max_length=2000)

    @field_validator("taboos")
    @classmethod
    def _validate_taboos(cls, value: list[str]) -> list[str]:
        return _clean_string_list(value, field_name="禁区", max_items=30)

    @field_validator("signature_tags")
    @classmethod
    def _validate_signature_tags(cls, value: list[str]) -> list[str]:
        return _clean_string_list(value, field_name="建议标签", max_items=20)

    @field_validator("voice", "extra_rules")
    @classmethod
    def _strip_profile_text(cls, value: str) -> str:
        return value.strip() if value else ""


class PublishingProfileResponse(PublishingProfilePayload):
    updated_at: str | None = None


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
    error_kind: str | None = None
    error_label: str | None = None
    error_hint: str | None = None
    error_retryable: bool = False
    status_stage: str = "draft"
    error_history: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str
    published_at: str | None = None
    verified_at: str | None = None


class PublicationListResponse(BaseModel):
    publications: list[PublicationResponse]


class OperationsResponse(BaseModel):
    generated_at: str
    analytics: dict[str, Any] | None = None
    engagement: dict[str, Any] | None = None
    automation: dict[str, Any] = Field(default_factory=dict)
    resources: dict[str, Any] | None = None
    upcoming: list[dict[str, Any]] = Field(default_factory=list)
    scheduled_tasks: list[dict[str, Any]] = Field(default_factory=list)
    system_status: dict[str, Any] = Field(default_factory=dict)
    error_stats: dict[str, Any] = Field(default_factory=dict)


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


def _get_adapter_or_404(platform_id: str):
    try:
        return registry.get_adapter(platform_id)
    except PlatformError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/platforms", response_model=list[PlatformResponse])
@require_permission("publishing", "read")
async def list_platforms(request: Request) -> list[PlatformResponse]:
    return [PlatformResponse(**item) for item in registry.platform_catalog()]


@router.get("/platforms/{platform_id}/options", response_model=PlatformOptionsResponse)
@require_permission("publishing", "read")
async def get_platform_options(request: Request, platform_id: str) -> PlatformOptionsResponse:
    adapter = _get_adapter_or_404(platform_id)
    try:
        options = await asyncio.to_thread(adapter.get_options, _user_id())
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return PlatformOptionsResponse(**options)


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
    adapter = _get_adapter_or_404(platform_id)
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
    adapter = _get_adapter_or_404(platform_id)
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
    adapter = _get_adapter_or_404(platform_id)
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
    adapter = _get_adapter_or_404(platform_id)
    status = await asyncio.to_thread(adapter.check_account, _user_id())
    signature = status.get("structure_signature")
    if isinstance(signature, dict) and signature.get("keys"):
        structure_health.confirm_structure(_user_id(), platform_id, signature)
    return _account_status_response(status)


@router.put("/platforms/{platform_id}/credentials", response_model=AccountStatusResponse)
@require_permission("publishing", "write")
async def save_platform_credentials(
    request: Request,
    platform_id: str,
    payload: PlatformCredentialsRequest,
) -> AccountStatusResponse:
    adapter = _get_adapter_or_404(platform_id)
    if adapter.account_mode != "credentials" or not adapter.supports_credentials:
        raise HTTPException(status_code=404, detail="该平台不支持保存凭据")
    try:
        status = await asyncio.to_thread(adapter.save_credentials, _user_id(), payload.model_dump())
    except PlatformError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _account_status_response(status)


class PlatformSessionResponse(BaseModel):
    ok: bool
    platform: str
    account_alias: str = ""
    cookies: int = 0


@router.put("/platforms/{platform_id}/session", response_model=PlatformSessionResponse)
@require_permission("publishing", "write")
async def import_platform_session(
    request: Request,
    platform_id: str,
    payload: dict[str, Any],
    alias: str | None = Query(default=None),
) -> PlatformSessionResponse:
    adapter = _get_adapter_or_404(platform_id)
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
    adapter = _get_adapter_or_404(platform_id)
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
    adapter = _get_adapter_or_404(platform_id)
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


def _batch_public(batch: dict[str, Any]) -> dict[str, Any]:
    return {
        **batch,
        "generated_draft_ids": [
            str(item.get("draft_id"))
            for item in (batch.get("items") or [])
            if item.get("draft_id")
        ],
    }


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
        publications = await asyncio.to_thread(list_publications, user_id, limit=500)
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
            "paused_accounts": sum(
                1
                for adapter in registry.list_adapters()
                if account_state.get_account_state(user_id, adapter.id).get("paused")
            ),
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
        wait_seconds = publish_queue.retry_after_seconds(platform)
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
        adapter = _get_adapter_or_404(platform)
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
        async with _publish_lock(_user_id(), child_id), publish_queue.platform_publish_slot(platform):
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
            adapter = _get_adapter_or_404(platform_id)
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
        wait_seconds = publish_queue.retry_after_seconds(platform_id)
        if wait_seconds > 0 and not payload.force:
            entries.append(
                DraftBatchEntry(
                    draft_id=draft_id, platform=platform_id, title=title, action="publish",
                    ok=False, status="skipped", error=f"平台失败退避中，请约 {int(wait_seconds) + 1} 秒后再试",
                )
            )
            continue
        adapter = _get_adapter_or_404(platform_id)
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
        async with _publish_lock(_user_id(), draft_id), publish_queue.platform_publish_slot(platform_id):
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
        children = []
        for entry in matrix.get("entries") or []:
            child = await asyncio.to_thread(get_draft, _user_id(), str(entry.get("draft_id") or ""))
            if child is not None:
                children.append({**entry, **child})
        return publish_article.article_mapping(root, children)
    except KeyError:
        return publish_article.article_mapping(draft, [draft])


@router.post("/drafts", response_model=DraftResponse, status_code=201)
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
    adapter = _get_adapter_or_404(str(draft.get("platform") or "cnblogs"))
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
            wait_seconds = publish_queue.retry_after_seconds(str(draft.get("platform") or "cnblogs"))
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
        adapter = _get_adapter_or_404(platform_id)
        account_alias = _draft_account_alias(draft, strict=True)
        try:
            async with publish_queue.platform_publish_slot(platform_id):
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


class MediaUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folder: str | None = Field(default=None, max_length=60)
    favorite: bool | None = None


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
    content = await file.read(MAX_MEDIA_BYTES + 1)
    await file.close()
    if not content:
        raise HTTPException(status_code=400, detail="图片文件为空")
    if len(content) > MAX_MEDIA_BYTES:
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


@router.get("/publications", response_model=PublicationListResponse)
@require_permission("publishing", "read")
async def list_publication_records(
    request: Request,
    draft_id: str | None = Query(default=None),
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> PublicationListResponse:
    records = await asyncio.to_thread(list_publications, _user_id(), draft_id=draft_id, limit=limit)
    return PublicationListResponse(publications=[_publication_response(record) for record in records])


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
    adapter = _get_adapter_or_404(str(record.get("platform") or "cnblogs"))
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
