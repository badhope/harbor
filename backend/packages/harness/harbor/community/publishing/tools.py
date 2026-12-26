"""Agent tool to read the user's saved publishing preferences."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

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


@tool("publishing_daily_run", parse_docstring=True)
async def publishing_daily_run_tool(
    runtime: Runtime,
    platform: Literal["cnblogs", "csdn", "juejin"],
    kind: str = "",
    dry_run: bool = False,
    force: bool = False,
) -> str:
    """Run the scheduled daily article generation and publishing pipeline.

    Use this tool from Harbor scheduled publishing tasks instead of writing or
    publishing articles by hand. It rotates curated AI/Agent topics, generates
    an article through the configured fallback model chain, applies a de-AI-tone
    quality gate, creates local covers/diagrams, validates through the platform
    adapter preflight, publishes once and records the result.

    Args:
        platform: Target platform: cnblogs, csdn or juejin.
        kind: Optional slot kind. cnblogs supports tutorial/practice; csdn supports tutorial/practice/story; juejin supports tutorial/opinion. Leave empty to run every slot for that platform.
        dry_run: When true, generate drafts and run preflight only; do not publish and do not record the daily completion state.
        force: When true, ignore an existing completed daily state for the same date/slot.
    """
    user_id = resolve_runtime_user_id(runtime)
    if not user_id:
        return json.dumps({"ok": False, "error": "user context is unavailable"}, ensure_ascii=False)
    try:
        from app.publishing.daily import run_daily_publishing
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"daily publishing backend unavailable: {exc}"}, ensure_ascii=False)
    try:
        result = await run_daily_publishing(
            str(user_id),
            platform,
            kind=(kind or "").strip() or None,
            dry_run=bool(dry_run),
            force=bool(force),
        )
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": str(exc)[:240]}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)
