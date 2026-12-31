"""Pydantic request/response models and validators for the publishing API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.publishing import assist_batches, registry
from app.publishing.adapters import browser_support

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
    total: int = 0
    limit: int = 30
    offset: int = 0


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


class PlatformSessionResponse(BaseModel):
    ok: bool
    platform: str
    account_alias: str = ""
    cookies: int = 0


class MediaUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folder: str | None = Field(default=None, max_length=60)
    favorite: bool | None = None

