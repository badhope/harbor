"""CNBlogs adapter wrapping the bundled cnblogs-publish skill scripts."""

from __future__ import annotations

from typing import Any

from app.publishing import cnblogs
from app.publishing.adapters.base import PlatformAdapter, PlatformError


class CNBlogsAdapter(PlatformAdapter):
    id = cnblogs._PLATFORM_ID
    name = cnblogs._PLATFORM_NAME
    description = "通过博客园后台接口发布文章/随笔，支持完整字段、博客园图床与发布后复检。"
    capabilities = ["draft", "publish", "verify", "image_upload", "get_drafts", "update_post", "delete_post"]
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

    def get_drafts(self, user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        return cnblogs.list_remote_drafts(limit=limit)

    def update_post(self, user_id: str, publication: dict[str, Any] | str, draft: dict[str, Any]) -> dict[str, Any]:
        post_id = (
            str(publication.get("post_id") or publication.get("id") or "")
            if isinstance(publication, dict)
            else str(publication)
        ).strip()
        if not post_id:
            raise PlatformError("更新博客园草稿缺少文章 ID")
        try:
            return cnblogs.update_post(post_id, self.prepare_content(draft))
        except RuntimeError as exc:
            raise PlatformError(str(exc)) from None

    def delete_post(self, user_id: str, publication: dict[str, Any] | str) -> dict[str, Any]:
        post_id = (
            str(publication.get("post_id") or publication.get("id") or "")
            if isinstance(publication, dict)
            else str(publication)
        ).strip()
        if not post_id:
            raise PlatformError("删除博客园草稿缺少文章 ID")
        try:
            return cnblogs.delete_post(post_id)
        except RuntimeError as exc:
            raise PlatformError(str(exc)) from None
