"""Canonical Article domain model mapped from/to platform drafts.

Inspired by Wechatsync's shared Article model (ideas only; no code copied).
Harbor keeps its existing draft files as the source of truth; Article is a
read/write projection that makes cross-platform distribution and comparison
explicit without changing stored schemas.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .store import DRAFT_FIELD_KEYS

_CORE_FIELDS = ("title", "content_md", "summary", "tags", "featured_image", "type", "article_type", "source_url")


@dataclass
class Article:
    source_draft_id: str
    title: str = ""
    content_md: str = ""
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    featured_image: str = ""
    post_type: str = "article"
    article_type: str = "original"
    source_url: str = ""
    platform_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def article_from_draft(draft: dict[str, Any]) -> Article:
    return Article(
        source_draft_id=str(draft.get("id") or ""),
        title=str(draft.get("title") or ""),
        content_md=str(draft.get("content_md") or ""),
        summary=str(draft.get("summary") or ""),
        tags=[str(item).strip() for item in (draft.get("tags") or []) if str(item).strip()],
        featured_image=str(draft.get("featured_image") or ""),
        post_type=str(draft.get("type") or "article"),
        article_type=str(draft.get("article_type") or "original"),
        source_url=str(draft.get("source_url") or ""),
    )


def article_to_draft_fields(article: Article, *, platform: str) -> dict[str, Any]:
    fields = {
        "platform": platform,
        "title": article.title,
        "content_md": article.content_md,
        "summary": article.summary,
        "tags": list(article.tags),
        "featured_image": article.featured_image,
        "type": article.post_type,
        "article_type": article.article_type,
        "source_url": article.source_url,
    }
    overrides = article.platform_overrides.get(platform) or {}
    for key, value in overrides.items():
        if key in DRAFT_FIELD_KEYS:
            fields[key] = value
    return fields


def _article_content_signature(article: Article) -> tuple[Any, ...]:
    return (
        article.title,
        article.content_md,
        article.summary,
        tuple(article.tags),
        article.featured_image,
        article.post_type,
        article.article_type,
        article.source_url,
    )


def article_mapping(draft: dict[str, Any], children: list[dict[str, Any]]) -> dict[str, Any]:
    root = article_from_draft(draft)
    root_signature = _article_content_signature(root)
    return {
        "article": root.to_dict(),
        "mappings": [
            {
                "draft_id": str(child.get("draft_id") or ""),
                "platform": str(child.get("platform") or ""),
                "title": str(child.get("title") or ""),
                "differs_from_article": _article_content_signature(article_from_draft(child)) != root_signature,
            }
            for child in children
        ],
    }
