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


def platform_catalog() -> list[dict[str, object]]:
    return [adapter.catalog_entry() for adapter in list_adapters()]
