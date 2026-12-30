"""Platform adapter contract shared by the publishing workbench and registry.

Each platform is registered only after it implements account checking,
options/capability discovery, pre-publish validation, publishing and
post-publish verification. The workbench never lists placeholder platforms.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .content_policy import content_policy_summary


class PlatformError(RuntimeError):
    """A user-actionable platform error whose message is safe to display."""


class PlatformAdapter(ABC):
    id: str
    name: str
    description: str
    capabilities: list[str]
    default_post_type: str
    account_mode: str
    supports_credentials: bool = False

    def capability_map(self) -> dict[str, bool]:
        declared = {str(item) for item in self.capabilities}
        return {
            "publish": "publish" in declared,
            "verify": "verify" in declared,
            "cover_upload": "cover_upload" in declared,
            "columns": "columns" in declared,
            "get_drafts": "get_drafts" in declared,
            "update_post": "update_post" in declared,
            "delete_post": "delete_post" in declared,
            "upload_content_image": "upload_content_image" in declared,
        }

    def catalog_entry(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "capability_map": self.capability_map(),
            "default_post_type": self.default_post_type,
            "account_mode": self.account_mode,
            "content_policy": content_policy_summary(self.id),
        }

    def prepare_content(self, draft: dict[str, Any]) -> dict[str, Any]:
        """Return a draft copy with platform-safe preprocessed Markdown content."""
        from .content_policy import preprocess_markdown

        return {**draft, "content_md": preprocess_markdown(self.id, str(draft.get("content_md") or ""))}

    @abstractmethod
    def check_account(self, user_id: str) -> dict[str, Any]:
        """Return a safe account-status dict without raising for auth failures."""

    @abstractmethod
    def get_options(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        """Return normalized collections/categories for editor suggestions."""

    @abstractmethod
    def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        """Validate a draft without publishing anything.

        Returns ``{"ok": bool, "errors": list[str], "warnings": list[str], "error": str | None}``.
        """

    @abstractmethod
    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        """Publish a draft once; never retry automatically."""

    @abstractmethod
    def verify(self, publication: dict[str, Any], user_id: str) -> dict[str, Any]:
        """Re-read a published item and return a verification result."""

    # Optional remote-management capabilities. Adapters must declare the
    # matching flag in ``capabilities`` before callers use these methods.
    def get_drafts(self, user_id: str) -> list[dict[str, Any]]:
        raise PlatformError("该平台不支持读取远端草稿")

    def update_post(self, user_id: str, publication: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
        raise PlatformError("该平台不支持通过接口修改已发布内容")

    def delete_post(self, user_id: str, publication: dict[str, Any]) -> dict[str, Any]:
        raise PlatformError("该平台不支持通过接口删除已发布内容")

    def upload_content_image(self, user_id: str, image_path: str) -> dict[str, Any]:
        raise PlatformError("该平台不支持正文图片上传接口")

    def save_credentials(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise PlatformError("该平台不支持保存凭据")

    def delete_credentials(self, user_id: str) -> None:
        raise PlatformError("该平台不支持清除凭据")
