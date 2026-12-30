"""24h/72h publication revisit windows and title-candidate scoring.

Inspired by Postiz's post-publish traffic revisit and title scoring ideas (no
code copied). Uses Harbor's latest traffic insights when available and always
returns due windows so a publication can be revisited even with no traffic data.
"""

from __future__ import annotations

import re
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


def _article_lists(item: dict[str, Any]) -> list[dict[str, Any]]:
    """Return every article list present in one platform insight entry.

    Weekly insights store ``top_30d``/``bottom_30d``/``latest`` while older or
    test fixtures may use ``top_articles``/``low_articles``.  Scan all of them
    so traffic matching is not limited to only one pair of buckets.
    """
    articles: list[dict[str, Any]] = []
    for key in ("top_articles", "low_articles", "top_30d", "bottom_30d", "latest", "articles"):
        for article in item.get(key) or []:
            if isinstance(article, dict):
                articles.append(article)
    return articles


def _match_article(articles: list[dict[str, Any]], publication: dict[str, Any]) -> dict[str, Any] | None:
    url = str(publication.get("url") or "").strip().rstrip("/")
    title = str(publication.get("title") or "").strip()
    for article in articles:
        article_url = str(article.get("url") or "").strip().rstrip("/")
        article_title = str(article.get("title") or "").strip()
        if (url and article_url and article_url == url) or (title and article_title and article_title == title):
            return article
    return None


def _traffic_for_publication(insights: dict[str, Any] | None, publication: dict[str, Any]) -> dict[str, Any]:
    if not insights:
        return {"matched": False, "views": None, "platform_median": None}
    platform = str(publication.get("platform") or "")
    for item in _platform_items(insights):
        if str(item.get("platform") or "") != platform:
            continue
        matched = _match_article(_article_lists(item), publication)
        median = (item.get("last_7d") or {}).get("median_views") or item.get("last_30d_mature_median")
        if matched:
            return {
                "matched": True,
                "views": matched.get("views"),
                "platform_median": median,
                "source_title": str(matched.get("title") or ""),
            }
        return {"matched": False, "views": None, "platform_median": median}
    return {"matched": False, "views": None, "platform_median": None}


def _title_bigrams(text: str) -> set[str]:
    normalized = re.sub(r"[\s\W_]+", "", text.casefold())
    if len(normalized) < 2:
        return {normalized} if normalized else set()
    return {normalized[i : i + 2] for i in range(len(normalized) - 1)}


def _title_similarity(left: str, right: str) -> float:
    a, b = _title_bigrams(left), _title_bigrams(right)
    if not a or not b:
        return 0.0
    jaccard = len(a & b) / len(a | b)
    # Word-level overlap keeps English/Latin technical terms meaningful even
    # when surrounding Chinese wording differs.
    words_a = set(re.findall(r"[A-Za-z0-9]{2,}", left.casefold()))
    words_b = set(re.findall(r"[A-Za-z0-9]{2,}", right.casefold()))
    word_overlap = len(words_a & words_b) / len(words_a | words_b) if words_a and words_b else 0.0
    return round(0.65 * jaccard + 0.35 * word_overlap, 4)


def _structural_score(title: str) -> tuple[int, list[str]]:
    notes: list[str] = []
    score = 0
    length = len(title.strip())
    if 12 <= length <= 32:
        score += 10
        notes.append("长度适中")
    elif length < 8 or length > 40:
        score -= 8
        notes.append("长度偏短或偏长")
    if re.search(r"\d", title):
        score += 4
        notes.append("含具体数字")
    if any(mark in title for mark in ("：", ":", "？", "?", "！", "!")):
        score += 3
        notes.append("有信息钩子标点")
    if title.count("，") + title.count(",") >= 3:
        score -= 4
        notes.append("逗号过多")
    return score, notes


def score_title_candidates(variants: list[dict[str, Any]], insights: dict[str, Any] | None, platform: str) -> list[dict[str, Any]]:
    top_terms: dict[str, float] = {}
    low_terms: dict[str, float] = {}
    history: list[dict[str, Any]] = []
    platform_median = 0.0
    for item in _platform_items(insights):
        if str(item.get("platform") or "") != platform:
            continue
        median = (item.get("last_7d") or {}).get("median_views") or item.get("last_30d_mature_median") or 0
        try:
            platform_median = float(median or 0)
        except (TypeError, ValueError):
            platform_median = 0.0
        for concept in item.get("top_concepts") or []:
            keyword = str(concept.get("keyword") or "").strip()
            if keyword:
                top_terms[keyword] = float(concept.get("median_views") or 0)
        for concept in item.get("bottom_concepts") or []:
            keyword = str(concept.get("keyword") or "").strip()
            if keyword:
                low_terms[keyword] = float(concept.get("median_views") or 0)
        for article in _article_lists(item):
            article_title = str(article.get("title") or "").strip()
            try:
                views = float(article.get("views") or 0)
            except (TypeError, ValueError):
                views = 0.0
            if article_title and views > 0:
                history.append({"title": article_title, "views": views})
    base_median = platform_median if platform_median > 0 else (
        sorted(entry["views"] for entry in history)[len(history) // 2] if history else 0.0
    )
    scored: list[dict[str, Any]] = []
    for variant in variants:
        title = str(variant.get("title") or "")
        reason: list[str] = []
        matched_top = [term for term in top_terms if term.lower() in title.lower()]
        matched_low = [term for term in low_terms if term.lower() in title.lower() and term not in matched_top]
        concept_score = sum(top_terms[term] for term in matched_top) - sum(low_terms[term] for term in matched_low)
        if matched_top:
            reason.append("命中高流量词：" + "、".join(matched_top))
        if matched_low:
            reason.append("命中低流量词：" + "、".join(matched_low))

        # Historical title-similarity model: compare the candidate with every
        # article available in the insight buckets, using character bigram +
        # technical-word overlap against real view performance vs median.
        history_score = 0.0
        best_match: dict[str, Any] | None = None
        for entry in history:
            similarity = _title_similarity(title, entry["title"])
            if similarity < 0.16:
                continue
            delta_ratio = (entry["views"] - base_median) / max(base_median, 1.0)
            impact = (80.0 if delta_ratio > 0 else 60.0) * min(abs(delta_ratio), 1.0) * similarity
            if delta_ratio < 0:
                impact = -impact
            if best_match is None or abs(impact) > abs(best_match["impact"]):
                best_match = {"title": entry["title"], "views": entry["views"], "similarity": similarity, "impact": impact}
        if best_match is not None:
            history_score = best_match["impact"]
            reason.append(
                f"相似历史文章《{best_match['title'][:24]}》（浏览 {int(best_match['views'])}，相似度 {best_match['similarity']:.2f}）"
            )
        structure_score, structure_notes = _structural_score(title)
        if structure_notes:
            reason.append("标题结构：" + "、".join(structure_notes))
        score = concept_score + history_score + structure_score
        scored.append(
            {
                "id": variant.get("id"),
                "title": title,
                "score": round(score, 1),
                "concept_score": round(concept_score, 1),
                "history_score": round(history_score, 1),
                "structure_score": structure_score,
                "matched_top": matched_top,
                "matched_bottom": matched_low,
                "similar_article": (
                    {
                        "title": best_match["title"],
                        "views": int(best_match["views"]),
                        "similarity": best_match["similarity"],
                    }
                    if best_match
                    else None
                ),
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
