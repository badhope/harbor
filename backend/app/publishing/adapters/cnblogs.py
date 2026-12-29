"""CNBlogs adapter wrapping the bundled cnblogs-publish skill scripts."""

from __future__ import annotations

from typing import Any

from app.publishing import cnblogs
from app.publishing.adapters.base import PlatformAdapter


class CNBlogsAdapter(PlatformAdapter):
    id = cnblogs._PLATFORM_ID
    name = cnblogs._PLATFORM_NAME
    description = "通过博客园后台接口发布文章/随笔，支持完整字段、博客园图床与发布后复检。"
    capabilities = ["draft", "publish", "verify", "image_upload"]
    default_post_type = "article"
    account_mode = "browser_session"
    supports_credentials = False

    def check_account(self, user_id: str) -> dict[str, Any]:
        return cnblogs.check_account()

    def get_options(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        return cnblogs.get_options()

    def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        return cnblogs.preflight_draft(draft, strict=strict)

    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        return cnblogs.publish_draft(self.prepare_content(draft), strict=strict)

    def verify(self, publication: dict[str, Any], user_id: str) -> dict[str, Any]:
        return cnblogs.verify_publication(publication)
