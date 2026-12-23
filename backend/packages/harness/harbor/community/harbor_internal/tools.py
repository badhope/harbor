"""Read-only platform status tool for the Harbor agent.

Lets the agent answer capability questions and debug its own tool/browser setup
from the live deployment config without exposing credentials.
"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from harbor.config import get_app_config


def _model_summary(model) -> dict:
    return {
        "name": model.name,
        "display_name": model.display_name,
        "model": model.model,
        "fallbacks": list(getattr(model, "fallbacks", None) or []),
        "supports_vision": bool(getattr(model, "supports_vision", False)),
    }


@tool("harbor_status")
def harbor_status_tool() -> str:
    """Return a read-only snapshot of this Harbor deployment's enabled capabilities.

    Use this when the user asks what models, tools, browser automation or
    scheduler features are available, or when diagnosing why a capability is
    missing. Returned JSON contains model names and fallback chains, enabled
    tool names/groups, browser preview availability, and service feature flags.
    It never includes API keys or secrets.
    """
    config = get_app_config()
    tools = []
    for entry in config.tools:
        tools.append({"name": entry.name, "group": entry.group})
    models = [_model_summary(model) for model in config.models]
    browser_tools = sorted(item["name"] for item in tools if item["group"] == "browser")
    skills_container = getattr(getattr(config, "skills", None), "container_path", None)
    payload = {
        "ok": True,
        "models": models,
        "tools": tools,
        "browser": {
            "enabled": bool(browser_tools),
            "tools": browser_tools,
            "live_preview": bool(browser_tools),
            "human_like_click": "browser_human_click" in browser_tools,
        },
        "internal": {
            "cnblogs_publish": any(item["name"] == "cnblogs_publish" for item in tools),
            "tool_search_enabled": bool(getattr(getattr(config, "tool_search", None), "enabled", False)),
            "scheduler_enabled": bool(getattr(getattr(config, "scheduler", None), "enabled", False)),
            "agents_api_enabled": bool(getattr(getattr(config, "agents_api", None), "enabled", False)),
            "computer_use_enabled": bool(getattr(getattr(config, "computer_use", None), "enabled", False)),
        },
        "skills_container_path": skills_container,
        "tool_groups": [group.name for group in getattr(config, "tool_groups", [])],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
