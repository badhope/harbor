# ruff: noqa: F401, F403, F405
"""Split juejin adapter package (session/options/content_editor/publish/verify)."""

from __future__ import annotations

from app.publishing.adapters.base import PlatformAdapter

from .common import *  # noqa: F403
from .content_editor import ContentEditorMixin
from .options import OptionsMixin
from .publish import PublishMixin
from .remote import RemoteMixin
from .session import SessionMixin
from .verify import VerifyMixin


class JuejinAdapter(SessionMixin, OptionsMixin, ContentEditorMixin, PublishMixin, VerifyMixin, RemoteMixin, PlatformAdapter):
        id = _PLATFORM_ID
        name = "稀土掘金"
        description = "通过掘金草稿 API 与真实发布面板发布文章，支持分类、标签、封面、专栏与回读。"
        capabilities = ["publish", "verify", "cover_upload", "columns", "upload_content_image", "get_drafts", "update_post", "delete_post"]
        default_post_type = "article"
        account_mode = "browser_session"
        supports_credentials = False
