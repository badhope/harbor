"""24h/72h publication revisit windows and title-candidate scoring.

Inspired by Postiz's post-publish traffic revisit and title scoring ideas (no
code copied). Uses Harbor's latest traffic insights when available and always
returns due windows so a publication can be revisited even with no traffic data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import collab
from .analytics import load_latest_insights
from .jsonio import now_iso, read_json, write_json
from .store import get_draft, get_publication, list_publications, publishing_user_root

_WINDOWS = (24, 72)


def _parse_dt(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def revisit_dir(user_id: str) -> Path:
    return publishing_user_root(user_id) / "revisits"


def _platform_items(insights: dict[str, Any] | None) -> list[dict[str, Any]]:
    platforms = (insights or {}).get("platforms")
    if isinstance(platforms, dict):
        items: list[dict[str, Any]] = []
        for key, value in platforms.items():
            if isinstance(value, dict):
                items.append({"platform": str(value.get("platform") or key), **value})
        return items
    if isinstance(platforms, list):
        return [item for item in platforms if isinstance(item, dict)]
    return []


def _traffic_for_publication(insights: dict[str, Any] | None, publication: dict[str, Any]) -> dict[str, Any]:
    if not insights:
        return {"matched": False, "views": None, "platform_median": None}
    platform = str(publication.get("platform") or "")
    url = str(publication.get("url") or "")
    title = str(publication.get("title") or "")
    for item in _platform_items(insights):
        if str(item.get("platform") or "") != platform:
            continue
        articles = [*(item.get("top_articles") or []), *(item.get("low_articles") or [])]
        matched = next(
            (
                article
                for article in articles
                if (url and str(article.get("url") or "") == url)
                or (title and str(article.get("title") or "") == title)
            ),
            None,
        )
        median = (item.get("last_7d") or {}).get("median_views") or item.get("last_30d_mature_median")
        if matched:
            return {"matched": True, "views": matched.get("views"), "platform_median": median}
        return {"matched": False, "views": None, "platform_median": median}
    return {"matched": False, "views": None, "platform_median": None}


def score_title_candidates(variants: list[dict[str, Any]], insights: dict[str, Any] | None, platform: str) -> list[dict[str, Any]]:
    top_terms: dict[str, float] = {}
    low_terms: dict[str, float] = {}
    for item in _platform_items(insights):
        if str(item.get("platform") or "") != platform:
            continue
        for concept in item.get("top_concepts") or []:
            keyword = str(concept.get("keyword") or "").strip()
            if keyword:
                top_terms[keyword] = float(concept.get("median_views") or 0)
        for concept in item.get("bottom_concepts") or []:
            keyword = str(concept.get("keyword") or "").strip()
            if keyword:
                low_terms[keyword] = float(concept.get("median_views") or 0)
    scored: list[dict[str, Any]] = []
    for variant in variants:
        title = str(variant.get("title") or "")
        matched_top = [term for term in top_terms if term.lower() in title.lower()]
        matched_low = [term for term in low_terms if term.lower() in title.lower() and term not in matched_top]
        score = sum(top_terms[term] for term in matched_top) - sum(low_terms[term] for term in matched_low)
        reason = []
        if matched_top:
            reason.append("命中高流量词：" + "、".join(matched_top))
        if matched_low:
            reason.append("命中低流量词：" + "、".join(matched_low))
        scored.append(
            {
                "id": variant.get("id"),
                "title": title,
                "score": round(score, 1),
                "matched_top": matched_top,
                "matched_bottom": matched_low,
                "reason": "；".join(reason) or "未命中已知流量词",
            }
        )
    scored.sort(key=lambda item: (-item["score"], str(item.get("title") or "")))
    return scored


def publication_revisit(
    user_id: str,
    publication_id: str,
    *,
    now: datetime | None = None,
    insights: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    publication = get_publication(user_id, publication_id)
    if publication is None:
        return None
    current = now or datetime.now(UTC)
    anchor = _parse_dt(publication.get("published_at") or publication.get("created_at"))
    age_hours = round(max(0.0, (current - anchor).total_seconds() / 3600), 1) if anchor else 0.0
    windows = [
        {"hours": hours, "due": age_hours >= hours, "checked_at": now_iso() if age_hours >= hours else None}
        for hours in _WINDOWS
    ]
    latest_insights = insights if insights is not None else load_latest_insights(user_id)
    traffic = _traffic_for_publication(latest_insights, publication)
    draft_id = str(publication.get("draft_id") or "")
    variants: list[dict[str, Any]] = []
    if draft_id and get_draft(user_id, draft_id) is not None:
        try:
            variants = list(collab.list_title_variants(user_id, draft_id).get("variants") or [])
        except Exception:  # noqa: BLE001
            variants = []
    payload = {
        "publication_id": publication_id,
        "draft_id": draft_id,
        "platform": publication.get("platform"),
        "age_hours": age_hours,
        "windows": windows,
        "traffic": traffic,
        "title_scores": score_title_candidates(variants, latest_insights, str(publication.get("platform") or "")),
        "checked_at": now_iso(),
    }
    try:
        latest = read_json(revisit_dir(user_id) / f"{publication_id}.json", default=[]) or []
        if not isinstance(latest, list):
            latest = []
        recorded_windows = {
            int(item.get("window_hours"))
            for item in latest
            if isinstance(item, dict) and item.get("window_hours") is not None
        }
        new_entries: list[dict[str, Any]] = []
        for window in windows:
            hours = int(window["hours"])
            if not window.get("due") or hours in recorded_windows:
                continue
            new_entries.append(
                {
                    "window_hours": hours,
                    "age_hours": age_hours,
                    "windows": windows,
                    "traffic": traffic,
                    "checked_at": payload["checked_at"],
                }
            )
        latest.extend(new_entries)
        write_json(revisit_dir(user_id) / f"{publication_id}.json", latest[-20:], mode=0o600, dir_mode=0o700)
        payload["recorded_windows"] = [entry["window_hours"] for entry in new_entries]
    except Exception:  # noqa: BLE001 - revisit persistence is auxiliary
        payload["recorded_windows"] = []
    return payload


def run_due_revisits(
    user_id: str,
    *,
    platform: str | None = None,
    now: datetime | None = None,
    limit: int = 80,
) -> list[dict[str, Any]]:
    """Create 24h/72h revisit snapshots for recent published items once per window."""
    current = now or datetime.now(UTC)
    done: list[dict[str, Any]] = []
    for publication in list_publications(user_id, limit=limit):
        if platform and str(publication.get("platform") or "") != platform:
            continue
        if not publication.get("published_at"):
            continue
        try:
            payload = publication_revisit(user_id, str(publication["id"]), now=current)
        except Exception:  # noqa: BLE001 - revisit must not block publishing
            continue
        if payload and payload.get("recorded_windows"):
            done.append(
                {
                    "publication_id": payload.get("publication_id"),
                    "windows": payload.get("recorded_windows"),
                    "age_hours": payload.get("age_hours"),
                }
            )
    return done
