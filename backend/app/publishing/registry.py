"""Registry of implemented publishing platform adapters."""

from __future__ import annotations

from .adapters.base import PlatformAdapter, PlatformError
from .adapters.cnblogs import CNBlogsAdapter
from .adapters.csdn import CSDNAdapter
from .adapters.juejin import JuejinAdapter
from .adapters.metaweblog import MetaWeblogAdapter

_ADAPTERS: dict[str, PlatformAdapter] = {
    adapter.id: adapter
    for adapter in (CNBlogsAdapter(), CSDNAdapter(), JuejinAdapter(), MetaWeblogAdapter())
}


PLATFORM_LABELS: dict[str, str] = {adapter.id: adapter.name for adapter in _ADAPTERS.values()}


def list_adapters() -> list[PlatformAdapter]:
    return list(_ADAPTERS.values())


def platform_ids() -> list[str]:
    return list(_ADAPTERS)


def get_adapter(platform_id: str) -> PlatformAdapter:
    adapter = _ADAPTERS.get((platform_id or "").strip())
    if adapter is None:
        raise PlatformError(f"不支持的发布平台：{platform_id}")
    return adapter


def tool_groups(platform_id: str | None = None) -> dict[str, list[str]]:
    """Return registered tool groups per platform for capability inspection."""
    groups: dict[str, list[str]] = {}
    for adapter in list_adapters():
        if platform_id and adapter.id != platform_id:
            continue
        base = [f"publishing.{adapter.id}.account", f"publishing.{adapter.id}.options", f"publishing.{adapter.id}.preflight"]
        if "publish" in adapter.capabilities:
            base.append(f"publishing.{adapter.id}.publish")
        if "verify" in adapter.capabilities:
            base.append(f"publishing.{adapter.id}.verify")
        for capability in ("cover_upload", "columns", "upload_content_image", "get_drafts", "update_post", "delete_post"):
            if capability in adapter.capabilities:
                base.append(f"publishing.{adapter.id}.{capability}")
        groups[adapter.id] = base
    return groups


def platform_catalog() -> list[dict[str, object]]:
    groups = tool_groups()
    return [{**adapter.catalog_entry(), "tool_groups": groups.get(adapter.id, [])} for adapter in list_adapters()]
