"""Runtime identity helpers for publishing prompts, covers and engagement tasks.

The instance is operated for one author, but the account identifiers still
belong to configuration rather than scattered literals: override them with
``HARBOR_PUBLISHING_AUTHOR``, ``HARBOR_PUBLISHING_CNBLOGS_ALIAS`` and
``HARBOR_PUBLISHING_CSDN_USERNAME`` when the account changes.
"""

from __future__ import annotations

import os
from typing import Any


def author() -> str:
    return (os.getenv("HARBOR_PUBLISHING_AUTHOR") or "badhope").strip() or "badhope"


def cnblogs_alias() -> str:
    return (os.getenv("HARBOR_PUBLISHING_CNBLOGS_ALIAS") or author()).strip() or author()


def csdn_username(storage_state: dict[str, Any] | None = None) -> str:
    state = storage_state
    if state is None:
        from .adapters.browser_support import load_storage_state

        state = load_storage_state("csdn") or {}
    for cookie in state.get("cookies") or []:
        if cookie.get("name") == "UserName" and str(cookie.get("value") or "").strip():
            return str(cookie["value"]).strip()
    configured = (os.getenv("HARBOR_PUBLISHING_CSDN_USERNAME") or "").strip()
    if configured:
        return configured
    raise RuntimeError("无法从 CSDN 登录会话读取用户名，请重新保存 CSDN 登录会话或设置 HARBOR_PUBLISHING_CSDN_USERNAME")
