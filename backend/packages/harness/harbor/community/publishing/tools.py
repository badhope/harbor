"""Agent tool to read the user's saved publishing preferences."""

from __future__ import annotations

import json
from pathlib import Path

from langchain.tools import tool

from harbor.community.publishing.store import read_profile_file
from harbor.config.paths import get_paths, make_safe_user_id
from harbor.runtime.user_context import resolve_runtime_user_id
from harbor.tools.types import Runtime


def _profile_path(user_id: str) -> Path:
    return get_paths().user_dir(make_safe_user_id(user_id)) / "publishing" / "profile.json"


@tool("publishing_profile", parse_docstring=True)
def publishing_profile_tool(runtime: Runtime) -> str:
    """Read the user's saved publishing content profile before writing or publishing.

    Returns voice/persona preferences, taboo topics or wording, preferred tags,
    extra platform rules, and when the profile was last updated. Use it together
    with the platform skill (for example cnblogs-publish) so drafts follow the
    writer's own habits without hard-coding them in a shared skill.
    """
    user_id = resolve_runtime_user_id(runtime)
    if not user_id:
        return json.dumps({"ok": False, "error": "user context is unavailable"}, ensure_ascii=False)
    return json.dumps({"ok": True, **read_profile_file(_profile_path(str(user_id)))}, ensure_ascii=False)
