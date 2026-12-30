# ruff: noqa: F401, F403, F405
"""Split csdn adapter package (session/options/content_editor/publish/verify)."""

from __future__ import annotations

from app.publishing.adapters.base import PlatformAdapter

from .common import *  # noqa: F403
from .content_editor import ContentEditorMixin
from .options import OptionsMixin
from .publish import PublishMixin
from .remote import RemoteMixin
from .session import SessionMixin
from .verify import VerifyMixin


class CSDNAdapter(SessionMixin, OptionsMixin, ContentEditorMixin, PublishMixin, VerifyMixin, RemoteMixin, PlatformAdapter):
        id = _PLATFORM_ID
        name = "CSDN"
        description = "通过 CSDN Markdown 编辑器发布文章，支持专栏、6–8 个标签、封面与发布后回读。"
        capabilities = ["publish", "verify", "cover_upload", "columns", "upload_content_image", "get_drafts", "update_post", "delete_post"]
        default_post_type = "article"
        account_mode = "browser_session"
        supports_credentials = False
