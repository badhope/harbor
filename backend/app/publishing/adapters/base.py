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

    def catalog_entry(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "capabilities": list(self.capabilities),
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

    def save_credentials(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise PlatformError("该平台不支持保存凭据")

    def delete_credentials(self, user_id: str) -> None:
        raise PlatformError("该平台不支持清除凭据")
