"""Read-only operations overview for the publishing workbench.

Aggregates the files already produced by the publishing jobs (traffic snapshots,
weekly reviews, rewrites, engagement reports, daily automation runs, resource
packs) into one safe response for the web UI. Raw browser previews and local
filesystem paths are never returned.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .store import list_drafts, list_publications, publishing_user_root

PLATFORM_LABELS = {
    "cnblogs": "博客园",
    "csdn": "CSDN",
    "juejin": "稀土掘金",
    "metaweblog": "MetaWeblog",
}
KIND_LABELS = {
    "tutorial": "教程",
    "practice": "实战",
    "story": "故事",
    "opinion": "观点",
}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _read_json(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _text(value: Any, limit: int = 500) -> str:
    return str(value or "").strip()[:limit]


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _article(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    return {
        "id": _text(item.get("id"), 64),
        "title": _text(item.get("title"), 200),
        "url": _text(item.get("url"), 500),
        "published_at": _text(item.get("published_at"), 64) or None,
        "views": _int(item.get("views")) or 0,
        "likes": _int(item.get("likes")) or 0,
        "comments": _int(item.get("comments")) or 0,
        "collects": _int(item.get("collects")) or 0,
        "displays": _int(item.get("displays")),
    }


def _articles(value: Any, limit: int = 3) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    items: list[dict[str, Any]] = []
    for raw in value:
        item = _article(raw)
        if item is not None and item["title"]:
            items.append(item)
        if len(items) >= limit:
            break
    return items


def _concepts(value: Any, limit: int = 4) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    items: list[dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        keyword = _text(raw.get("keyword"), 40)
        if not keyword:
            continue
        items.append(
            {
                "keyword": keyword,
                "count": _int(raw.get("count")) or 0,
                "median_views": _number(raw.get("median_views")),
            }
        )
        if len(items) >= limit:
            break
    return items


def _window(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    return {
        "count": _int(value.get("count")) or 0,
        "views": _int(value.get("views")) or 0,
        "median_views": _number(value.get("median_views")),
        "mature_median_views": _number(value.get("mature_median_views")),
    }


def _load_analytics(root: Path) -> dict[str, Any] | None:
    latest = _read_json(root / "analytics" / "latest.json")
    if not isinstance(latest, dict):
        return None
    platforms: list[dict[str, Any]] = []
    raw_platforms = latest.get("platforms")
    if isinstance(raw_platforms, dict):
        for platform_id in ("cnblogs", "csdn", "juejin", "metaweblog"):
            raw = raw_platforms.get(platform_id)
            if not isinstance(raw, dict):
                continue
            platforms.append(
                {
                    "platform": platform_id,
                    "label": PLATFORM_LABELS.get(platform_id, platform_id),
                    "total_articles": _int(raw.get("total_articles")) or 0,
                    "last_7d": _window(raw.get("last_7d")),
                    "previous_7d": _window(raw.get("previous_7d")),
                    "last_30d_mature_median": _number(raw.get("last_30d_mature_median")),
                    "recent_vs_baseline_pct": _number(raw.get("recent_vs_baseline_pct")),
                    "suggested_daily": _int(raw.get("suggested_daily")),
                    "frequency_reason": _text(raw.get("frequency_reason"), 300),
                    "top_concepts": _concepts(raw.get("top_concepts")),
                    "bottom_concepts": _concepts(raw.get("bottom_concepts"), 3),
                    "top_articles": _articles(raw.get("top_30d")),
                    "low_articles": _articles(raw.get("bottom_30d")),
                    "error": _text(raw.get("error"), 300) or None,
                }
            )
    rewrites_raw = _read_json(root / "analytics" / "rewrites.json")
    rewrites: list[dict[str, Any]] = []
    if isinstance(rewrites_raw, dict) and isinstance(rewrites_raw.get("items"), list):
        for item in rewrites_raw["items"]:
            if not isinstance(item, dict):
                continue
            platform = _text(item.get("platform"), 32)
            rewrites.append(
                {
                    "platform": platform,
                    "platform_label": PLATFORM_LABELS.get(platform, platform),
                    "id": _text(item.get("id"), 64),
                    "old_title": _text(item.get("old_title"), 200),
                    "new_title": _text(item.get("new_title"), 200),
                    "fields": [_text(field, 40) for field in (item.get("fields") or []) if _text(field, 40)],
                    "verified": bool(item.get("verified")),
                }
            )
    return {
        "date": _text(latest.get("date"), 32) or None,
        "generated_at": _text(latest.get("generated_at"), 64) or None,
        "guidance": _text(latest.get("guidance"), 2000),
        "platforms": platforms,
        "rewrites": rewrites[:8],
    }


def _action_count(value: dict[str, Any]) -> int | None:
    for key in ("clicked", "count", "total_quick_reply_buttons"):
        parsed = _int(value.get(key))
        if parsed is not None:
            return parsed
    items = value.get("items")
    if isinstance(items, list):
        return len(items)
    return None


def _load_engagement(root: Path) -> dict[str, Any] | None:
    directory = root / "engagement"
    if not directory.is_dir():
        return None
    dates = sorted((path.name for path in directory.iterdir() if path.is_dir() and _DATE_RE.fullmatch(path.name)), reverse=True)
    if not dates:
        return None
    latest = dates[0]
    platforms: list[dict[str, Any]] = []
    for platform_id in ("cnblogs", "csdn", "juejin", "metaweblog"):
        raw = _read_json(directory / latest / f"{platform_id}.json")
        if not isinstance(raw, dict):
            continue
        actions: list[dict[str, Any]] = []
        raw_actions = raw.get("actions")
        if isinstance(raw_actions, dict):
            for name, value in raw_actions.items():
                if isinstance(value, dict):
                    actions.append(
                        {
                            "name": _text(name, 64),
                            "status": _text(value.get("status"), 64) or "done",
                            "count": _action_count(value),
                        }
                    )
                else:
                    actions.append({"name": _text(name, 64), "status": _text(value, 64) or "done", "count": None})
        errors = raw.get("errors")
        platforms.append(
            {
                "platform": platform_id,
                "label": PLATFORM_LABELS.get(platform_id, platform_id),
                "status": _text(raw.get("status"), 64) or "unknown",
                "started_at": _text(raw.get("started_at"), 64) or None,
                "finished_at": _text(raw.get("finished_at"), 64) or None,
                "actions": actions,
                "errors": [_text(item, 300) for item in (errors if isinstance(errors, list) else [])][:5],
            }
        )
    return {"date": latest, "platforms": platforms}


def _load_automation(root: Path) -> dict[str, Any]:
    runs_dir = root / "automation" / "runs"
    runs: list[dict[str, Any]] = []
    if runs_dir.is_dir():
        date_dirs = sorted((path for path in runs_dir.iterdir() if path.is_dir() and _DATE_RE.fullmatch(path.name)), key=lambda item: item.name, reverse=True)
        for day_dir in date_dirs[:4]:
            for path in sorted(day_dir.glob("*.json")):
                raw = _read_json(path)
                if not isinstance(raw, dict):
                    continue
                platform = _text(raw.get("platform"), 32)
                kind = _text(raw.get("kind"), 32)
                runs.append(
                    {
                        "date": _text(raw.get("date"), 32) or day_dir.name,
                        "platform": platform,
                        "platform_label": PLATFORM_LABELS.get(platform, platform),
                        "kind": kind,
                        "kind_label": KIND_LABELS.get(kind, kind),
                        "status": _text(raw.get("status"), 64) or "unknown",
                        "title": _text(raw.get("title"), 200),
                        "url": _text(raw.get("url"), 500),
                        "draft_id": _text(raw.get("draft_id"), 64) or None,
                        "publication_id": _text(raw.get("publication_id"), 64) or None,
                        "post_id": _text(raw.get("post_id"), 64) or None,
                        "warnings": [_text(item, 300) for item in (raw.get("warnings") or [])][:4] if isinstance(raw.get("warnings"), list) else [],
                        "error": _text(raw.get("error"), 300) or None,
                        "updated_at": _text(raw.get("updated_at"), 64) or None,
                    }
                )
    runs.sort(key=lambda item: str(item.get("updated_at") or item.get("date") or ""), reverse=True)
    latest_date = runs[0]["date"] if runs else None
    return {"latest_date": latest_date, "recent_runs": runs[:12]}


def _load_resource(root: Path) -> dict[str, Any] | None:
    directory = root / "resources"
    if not directory.is_dir():
        return None
    dates = sorted((path.name for path in directory.iterdir() if path.is_dir() and _DATE_RE.fullmatch(path.name)), reverse=True)
    for date in dates:
        raw = _read_json(directory / date / "state.json")
        if not isinstance(raw, dict):
            continue
        pack = raw.get("pack") if isinstance(raw.get("pack"), dict) else {}
        upload = raw.get("upload") if isinstance(raw.get("upload"), dict) else {}
        tags = pack.get("tags")
        return {
            "date": _text(raw.get("date"), 32) or date,
            "title": _text(pack.get("title"), 200),
            "description": _text(pack.get("description"), 500),
            "tags": [_text(item, 40) for item in tags][:8] if isinstance(tags, list) else [],
            "category": _text(pack.get("category"), 80),
            "zip_bytes": _int(pack.get("zip_bytes")),
            "status": _text(upload.get("status") or ("packed" if pack.get("ok") else "unknown"), 64),
            "verified": _text(upload.get("verified"), 300) or None,
            "manage_url": _text(upload.get("manage_url"), 500) or None,
        }
    return None


def _load_upcoming(user_id: str, *, now: datetime | None = None) -> list[dict[str, Any]]:
    current = now or datetime.now(UTC)
    items: list[dict[str, Any]] = []
    published_draft_ids = {str(record.get("draft_id") or "") for record in list_publications(user_id, limit=100) if record.get("publish_at") or (record.get("fields") or {}).get("publish_mode") == "scheduled"}
    for draft in list_drafts(user_id):
        publish_at = _text(draft.get("publish_at"), 64)
        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        if not publish_at and settings.get("csdn_publish_mode") == "scheduled":
            publish_at = _text(draft.get("publish_at"), 64)
        parsed = _datetime(publish_at)
        if parsed is None or parsed < current:
            continue
        platform = _text(draft.get("platform"), 32) or "cnblogs"
        items.append(
            {
                "kind": "draft",
                "id": _text(draft.get("id"), 64),
                "draft_id": _text(draft.get("id"), 64),
                "title": _text(draft.get("title"), 200) or "未命名稿件",
                "platform": platform,
                "platform_label": PLATFORM_LABELS.get(platform, platform),
                "publish_at": publish_at,
                "status": "scheduled" if str(draft.get("id")) not in published_draft_ids else "scheduled_published",
                "url": "",
            }
        )
    for record in list_publications(user_id, limit=100):
        fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
        if fields.get("publish_mode") != "scheduled":
            continue
        publish_at = _text(record.get("publish_at") or fields.get("publish_at"), 64)
        parsed = _datetime(publish_at)
        if parsed is None or parsed < current:
            continue
        platform = _text(record.get("platform"), 32) or "cnblogs"
        items.append(
            {
                "kind": "publication",
                "id": _text(record.get("id"), 64),
                "draft_id": _text(record.get("draft_id"), 64),
                "title": _text(record.get("title"), 200) or "未命名稿件",
                "platform": platform,
                "platform_label": PLATFORM_LABELS.get(platform, platform),
                "publish_at": publish_at,
                "status": "scheduled",
                "url": _text(record.get("url"), 500),
            }
        )
    items.sort(key=lambda item: str(item.get("publish_at") or ""))
    return items[:12]



ROLE_LABELS = {
    "daily": "自动发稿",
    "engage": "互动巡检",
    "weekly": "流量复盘",
    "resource": "资源包",
    "other": "定时任务",
}


def summarize_scheduled_tasks(tasks: list[dict[str, Any]], *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Keep publishing-related scheduled tasks and expose only UI-safe schedule fields."""
    current = now or datetime.now(UTC)
    results: list[dict[str, Any]] = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        prompt = _text(task.get("prompt"), 4000)
        title = _text(task.get("title"), 200)
        haystack = f"{title} {prompt}"
        if "publishing_" not in haystack and not any(word in title for word in ("发布", "发稿", "互动", "流量复盘", "资源包")):
            continue
        role = "other"
        if "publishing_daily_run" in prompt:
            role = "daily"
        elif "publishing_engage_run" in prompt:
            role = "engage"
        elif "publishing_weekly_review" in prompt:
            role = "weekly"
        elif "publishing_resource_pack" in prompt:
            role = "resource"
        platform = None
        import re
        match = re.search(r'platform="([a-z]+)"', prompt) or re.search(r'platform=([a-z]+)', prompt)
        if match:
            platform = match.group(1)
        elif title.startswith("CSDN"):
            platform = "csdn"
        elif title.startswith("掘金"):
            platform = "juejin"
        elif title.startswith("博客园"):
            platform = "cnblogs"
        schedule_spec = task.get("schedule_spec") if isinstance(task.get("schedule_spec"), dict) else {}
        cron = _text(schedule_spec.get("cron"), 100) or None
        status = _text(task.get("status"), 32) or "unknown"
        next_run = _text(task.get("next_run_at"), 64) or None
        parsed_next = _datetime(next_run)
        if next_run and parsed_next is not None and parsed_next < current:
            next_run = None
        results.append(
            {
                "id": _text(task.get("id"), 64),
                "title": title,
                "role": role,
                "role_label": ROLE_LABELS.get(role, title or "定时任务"),
                "platform": platform,
                "platform_label": PLATFORM_LABELS.get(platform, platform or ""),
                "cron": cron,
                "timezone": _text(task.get("timezone"), 64) or "Asia/Shanghai",
                "status": status,
                "next_run_at": next_run,
                "last_run_at": _text(task.get("last_run_at"), 64) or None,
                "last_error": _text(task.get("last_error"), 500) or None,
                "active_run_status": _text(task.get("active_run_status"), 32) or None,
            }
        )
    results.sort(key=lambda item: (item["next_run_at"] is None, str(item["next_run_at"] or ""), str(item["title"] or "")))
    return results[:30]


def load_operations(user_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Return the safe operations overview for one user. Never raises on missing/corrupt files."""
    root = publishing_user_root(user_id)
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "analytics": _load_analytics(root),
        "engagement": _load_engagement(root),
        "automation": _load_automation(root),
        "resources": _load_resource(root),
        "upcoming": _load_upcoming(user_id, now=now),
    }
