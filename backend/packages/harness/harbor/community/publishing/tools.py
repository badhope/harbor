"""Agent tool to read the user's saved publishing preferences."""

from __future__ import annotations

import asyncio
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


@tool("publishing_netease_daily", parse_docstring=True)
async def publishing_netease_daily_tool(runtime: Runtime, dry_run: bool = False, force: bool = False) -> str:
    """Run NetEase Cloud Music daily sign-in and claim completed cloud-shell task rewards.

    Uses the saved music.163.com browser session; checks today's sign-in
    progress, signs in when needed, and claims only already-completed cloud
    shell (云贝) task rewards. It never shares songs, follows users or spends
    cloud shells. Use from a Harbor scheduled task.

    Args:
        dry_run: When true, only confirm that a session is configured; do not sign in or claim rewards.
        force: Re-run even if today's NetEase state is already recorded as completed.
    """
    user_id = resolve_runtime_user_id(runtime)
    if not user_id:
        return json.dumps({"ok": False, "error": "user context is unavailable"}, ensure_ascii=False)
    try:
        from app.publishing.netease_music import run_netease_daily
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"netease music backend unavailable: {exc}"}, ensure_ascii=False)
    try:
        result = await asyncio.to_thread(run_netease_daily, str(user_id), dry_run=bool(dry_run), force=bool(force))
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": str(exc)[:240]}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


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


@tool("publishing_weekly_review", parse_docstring=True)
async def publishing_weekly_review_tool(
    runtime: Runtime,
    dry_run: bool = False,
) -> str:
    """Collect CNBlogs/CSDN/Juejin article metrics and produce the weekly traffic review.

    The review stores a private snapshot and Markdown report under the user's
    publishing/analytics directory, computes high/low-performing topic words
    and updates the guidance block used by subsequent daily publishing runs.
    Use this from a Harbor weekly scheduled task; it only reads the platforms'
    own dashboards and never publishes or edits articles.

    Args:
        dry_run: When true, collect and compute the review without overwriting the saved report or daily guidance.
    """
    user_id = resolve_runtime_user_id(runtime)
    if not user_id:
        return json.dumps({"ok": False, "error": "user context is unavailable"}, ensure_ascii=False)
    try:
        from app.publishing.analytics import weekly_review
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"analytics backend unavailable: {exc}"}, ensure_ascii=False)
    try:
        result = await asyncio.to_thread(weekly_review, str(user_id), dry_run=bool(dry_run))
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": str(exc)[:240]}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


@tool("publishing_engage_run", parse_docstring=True)
async def publishing_engage_run_tool(
    runtime: Runtime,
    platform: Literal["cnblogs", "csdn", "juejin"],
    dry_run: bool = False,
    force: bool = False,
) -> str:
    """Run the migrated daily interaction workflow for one platform.

    Covers Juejin sign-in, follow-back, feed likes, one varied 沸点 and DM
    digest; CSDN traffic-coupon use, comment quick-reply when a real question
    exists, follow-back and message digest; CNBlogs comment and message digest.
    Every action is bounded and writes a per-day state so a second trigger
    skips. Use from Harbor scheduled tasks; article publishing is handled by
    publishing_daily_run instead.

    Args:
        platform: Target platform: cnblogs, csdn or juejin.
        dry_run: Inspect pages and report what would happen without clicking action buttons or saving completion state.
        force: Re-run even if today's interaction state is already completed.
    """
    user_id = resolve_runtime_user_id(runtime)
    if not user_id:
        return json.dumps({"ok": False, "error": "user context is unavailable"}, ensure_ascii=False)
    try:
        from app.publishing.engagement import run_engagement
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"engagement backend unavailable: {exc}"}, ensure_ascii=False)
    try:
        result = await asyncio.to_thread(run_engagement, str(user_id), platform, dry_run=bool(dry_run), force=bool(force))
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": str(exc)[:240]}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


@tool("publishing_resource_pack", parse_docstring=True)
async def publishing_resource_pack_tool(
    runtime: Runtime,
    dry_run: bool = False,
) -> str:
    """Build, validate and upload today's CSDN starter resource pack.

    Generates a small runnable Python pack (README, demo.py, LICENSE, captured
    sample output), zips it under the user's publishing/resources directory and
    submits it on CSDN's resource upload page with the saved session. Per-day
    state skips a second successful run.

    Args:
        dry_run: Build and validate the pack but do not upload it to CSDN.
    """
    user_id = resolve_runtime_user_id(runtime)
    if not user_id:
        return json.dumps({"ok": False, "error": "user context is unavailable"}, ensure_ascii=False)
    try:
        from app.publishing.resource_pack import run_resource_pack
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"resource pack backend unavailable: {exc}"}, ensure_ascii=False)
    try:
        result = await asyncio.to_thread(run_resource_pack, str(user_id), dry_run=bool(dry_run))
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": str(exc)[:240]}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)
