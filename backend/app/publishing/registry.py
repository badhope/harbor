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
    """Return the real CLI command groups available for each platform.

    Each entry maps to an executable subcommand of ``python -m
    app.publishing.cli platform <id> <command>`` backed by the same adapter
    registry as the HTTP API.
    """
    groups: dict[str, list[str]] = {}
    for adapter in list_adapters():
        if platform_id and adapter.id != platform_id:
            continue
        commands = ["account", "options", "preflight"]
        if "publish" in adapter.capabilities:
            commands.append("publish")
        if "verify" in adapter.capabilities:
            commands.append("verify")
        if "get_drafts" in adapter.capabilities:
            commands.append("remote-list")
        if "update_post" in adapter.capabilities:
            commands.append("remote-update")
        if "delete_post" in adapter.capabilities:
            commands.append("remote-delete")
        groups[adapter.id] = [f"harbor-publish platform {adapter.id} {command}" for command in commands]
    return groups


def platform_catalog() -> list[dict[str, object]]:
    groups = tool_groups()
    return [{**adapter.catalog_entry(), "tool_groups": groups.get(adapter.id, [])} for adapter in list_adapters()]
