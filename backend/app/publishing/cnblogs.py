"""CNBlogs platform operations used by the publishing workbench and API."""

from __future__ import annotations

import json
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from harbor.community.cnblogs.runner import run_cnblogs_command

from .jsonio import now_iso as _now

_PLATFORM_ID = "cnblogs"
_PLATFORM_NAME = "博客园"
_HOST_PATH_RE = re.compile(r"(?:/(?:home|opt|root|tmp|var|srv|Users)/[^\s:：\"']+)")
_SESSION_MISSING_MARKERS = ("未找到", "不存在", "No such file", "没有找到", "not found")


def _redact(message: str) -> str:
    cleaned = (message or "").strip()
    if cleaned.startswith("error: "):
        cleaned = cleaned[7:].strip()
    return _HOST_PATH_RE.sub("<服务器路径>", cleaned)



def _cnblogs_signature(payload: dict[str, Any]) -> dict[str, Any]:
    from .structure_health import build_signature

    return build_signature(list(payload.keys()))

def check_account() -> dict[str, Any]:
    """Check the saved CNBlogs browser session without exposing host paths."""
    ok, payload, error = run_cnblogs_command(["check"], timeout=30)
    if ok and payload:
        alias = str(payload.get("alias") or "").strip()
        return {
            "platform": _PLATFORM_ID,
            "name": _PLATFORM_NAME,
            "authenticated": True,
            "configured": True,
            "display_name": str(payload.get("display_name") or "").strip(),
            "alias": alias,
            "blog_title": str(payload.get("blog_title") or "").strip(),
            "blog_url": f"https://www.cnblogs.com/{alias}" if alias else "",
            "checked_at": _now(),
            "error": None,
            "structure_signature": _cnblogs_signature(payload),
        }
    message = _redact(error or "博客园登录会话不可用")
    missing = any(marker in message for marker in _SESSION_MISSING_MARKERS)
    return {
        "platform": _PLATFORM_ID,
        "name": _PLATFORM_NAME,
        "authenticated": False,
        "configured": not missing,
        "display_name": "",
        "alias": "",
        "blog_title": "",
        "blog_url": "",
        "checked_at": _now(),
        "error": message,
    }


def draft_to_article(draft: dict[str, Any]) -> dict[str, Any]:
    """Project a stored draft into the article JSON contract understood by the skill."""
    article: dict[str, Any] = {
        "title": draft.get("title") or "",
        "content_md": draft.get("content_md") or "",
        "summary": draft.get("summary") or "",
        "slug": draft.get("slug") or "",
        "tags": list(draft.get("tags") or []),
        "collections": list(draft.get("collections") or []),
        "categories": list(draft.get("categories") or []),
        "site_category": draft.get("site_category") or "",
        "featured_image": draft.get("featured_image") or "",
        "password": draft.get("password") or "",
        "type": draft.get("type") or "article",
        "is_aigc": bool(draft.get("is_aigc", True)),
        "access": draft.get("access") or "public",
        "display_on_home": bool(draft.get("display_on_home", True)),
        "allow_comments": bool(draft.get("allow_comments", True)),
        "rss": bool(draft.get("rss", True)),
        "pinned": bool(draft.get("pinned", False)),
        "in_site_candidate": bool(draft.get("in_site_candidate", False)),
        "in_site_home": bool(draft.get("in_site_home", False)),
    }
    publish_at = (draft.get("publish_at") or "").strip()
    if publish_at:
        article["publish_at"] = publish_at
    return article


def publish_draft(draft: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
    """Publish a stored draft to CNBlogs and return the raw skill result.

    The caller persists the returned result as a publication record. This
    function never retries publication on its own: a timeout or failed
    verification must remain visible instead of risking duplicate posts.
    """
    article = draft_to_article(draft)
    with tempfile.TemporaryDirectory(prefix="harbor-publish-") as temp_dir:
        article_path = Path(temp_dir) / "article.json"
        article_path.write_text(json.dumps(article, ensure_ascii=False), encoding="utf-8")
        try:
            article_path.chmod(0o600)
        except OSError:
            pass
        settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
        args = ["publish", "--file", str(article_path)]
        if str(draft.get("type") or "article") == "post":
            args += ["--type", "post"]
        if bool(settings.get("cnblogs_draft", False)):
            args.append("--draft")
        if strict:
            args.append("--strict")
        ok, payload, error = run_cnblogs_command(args, timeout=240)

    post_type = str((payload or {}).get("post_type") or draft.get("type") or "article")
    post_id = (payload or {}).get("post_id")
    verification = (payload or {}).get("verification")
    if post_id is not None and isinstance(verification, dict):
        status = "verified" if verification.get("ok") else "verification_failed"
    elif post_id is not None:
        status = "published"
    else:
        status = "failed"

    warnings = list((payload or {}).get("warnings") or [])
    safe_error = _redact(error) if error else ""
    if status == "failed" and not safe_error:
        safe_error = "发布失败，博客园未返回文章 ID"
    return {
        "ok": bool(ok and status in {"verified", "published"}),
        "status": status,
        "post_id": str(post_id) if post_id is not None else None,
        "post_type": post_type,
        "url": str((payload or {}).get("url") or ""),
        "edit_url": str((payload or {}).get("edit_url") or ""),
        "draft": bool((payload or {}).get("draft", False)),
        "published": bool((payload or {}).get("published", post_id is not None)),
        "fields": (payload or {}).get("fields") or {},
        "uploaded_images": (payload or {}).get("uploaded_images") or [],
        "warnings": warnings,
        "verification": verification if isinstance(verification, dict) else None,
        "error": safe_error or None,
    }


def verify_publication(publication: dict[str, Any]) -> dict[str, Any]:
    """Re-run the post-publish verification for a stored publication."""
    post_id = str(publication.get("post_id") or "").strip()
    if not post_id:
        raise ValueError("这条发布记录没有博客园文章 ID，无法复检")
    args = ["verify", "--post-id", post_id, "--strict"]
    if str(publication.get("post_type") or "article") == "post":
        args += ["--type", "post"]
    ok, payload, error = run_cnblogs_command(args, timeout=180)
    verification = payload if isinstance(payload, dict) else None
    if verification is not None and "ok" not in verification:
        verification["ok"] = ok
    return {
        "ok": bool(ok and (verification or {}).get("ok", True)),
        "status": "verified" if ok and (verification or {}).get("ok", True) else "verification_failed",
        "verification": verification,
        "error": _redact(error) if error else None,
        "verified_at": _now(),
    }

def get_options() -> dict[str, list[dict[str, Any]]]:
    """Fetch the CNBlogs collections and category choices for editor hints."""
    ok, payload, error = run_cnblogs_command(["options"], timeout=60)
    if not ok or not isinstance(payload, dict):
        raise RuntimeError(_redact(error or "加载博客园选项失败"))

    def project(items: Any) -> list[dict[str, Any]]:
        if not isinstance(items, list):
            return []
        result: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            row = {
                "id": item.get("id"),
                "title": str(item.get("title") or ""),
                "path": str(item.get("path") or ""),
                "parent_id": item.get("parent_id"),
                "is_leaf": bool(item.get("is_leaf", True)),
            }
            if row["title"]:
                result.append(row)
        return result

    return {
        "collections": project(payload.get("collections")),
        "article_categories": project(payload.get("article_categories")),
        "post_categories": project(payload.get("post_categories")),
        "site_categories": project(payload.get("site_categories")),
    }

def preflight_draft(draft: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
    """Validate a draft with the publishing script's dry-run without side effects."""
    publish_at = str(draft.get("publish_at") or "").strip()
    if publish_at:
        try:
            datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        except ValueError:
            return {
                "ok": False,
                "errors": ["定时发布时间 publish_at 需为 ISO 8601 时间格式"],
                "warnings": [],
                "error": "定时发布时间 publish_at 需为 ISO 8601 时间格式",
            }
    article = draft_to_article(draft)
    settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
    with tempfile.TemporaryDirectory(prefix="harbor-preflight-") as temp_dir:
        article_path = Path(temp_dir) / "article.json"
        article_path.write_text(json.dumps(article, ensure_ascii=False), encoding="utf-8")
        args = ["publish", "--file", str(article_path), "--dry-run", "--no-upload-local-images"]
        if str(draft.get("type") or "article") == "post":
            args += ["--type", "post"]
        if bool(settings.get("cnblogs_draft", False)):
            args.append("--draft")
        if strict:
            args.append("--strict")
        ok, payload, error = run_cnblogs_command(args, timeout=120)

    message = _redact(error) if error else ""
    errors: list[str] = []
    if not ok:
        prefix = "SOP 严格校验未通过："
        if message.startswith(prefix):
            errors = [part.strip() for part in message[len(prefix) :].split("；") if part.strip()]
        elif message:
            errors = [message]
        else:
            errors = ["发布前检查未通过"]
    return {
        "ok": bool(ok),
        "errors": errors,
        "warnings": list((payload or {}).get("warnings") or []),
        "error": message or None,
    }


def upload_image(file_path: Path, *, name: str) -> dict[str, Any]:
    """Upload one local image to the CNBlogs image host and return safe metadata."""
    ok, payload, error = run_cnblogs_command(
        ["upload-image", "--file", str(file_path), "--name", name],
        timeout=90,
    )
    if not ok or not isinstance(payload, dict) or not payload.get("url"):
        raise RuntimeError(_redact(error or (payload or {}).get("error") or "博客园图床上传失败"))
    return {
        "url": str(payload.get("url") or ""),
        "image_id": payload.get("image_id"),
        "width": payload.get("width"),
        "height": payload.get("height"),
        "bytes": int(payload.get("bytes") or 0),
        "name": str(payload.get("name") or name),
        "mime": str(payload.get("mime") or ""),
    }

def list_remote_drafts(*, limit: int = 20) -> list[dict[str, Any]]:
    """List recent CNBlogs drafts via the bundled skill's ``list`` command."""
    ok, payload, error = run_cnblogs_command(
        ["list", "--type", "article", "--limit", str(max(1, min(limit, 50)))],
        timeout=60,
    )
    if not ok or not isinstance(payload, dict):
        raise RuntimeError(_redact(error or "读取博客园远端草稿失败"))
    items: list[dict[str, Any]] = []
    for post in payload.get("posts") or []:
        if not isinstance(post, dict) or not post.get("is_draft"):
            continue
        post_id = str(post.get("post_id") or "").strip()
        if not post_id:
            continue
        items.append(
            {
                "id": post_id,
                "title": str(post.get("title") or "").strip(),
                "status": "draft",
                "url": str(post.get("url") or "").strip(),
                "updated_at": str(post.get("date_published") or ""),
            }
        )
    return items


def update_post(post_id: str, draft: dict[str, Any], *, strict: bool = False) -> dict[str, Any]:
    """Update an existing CNBlogs draft in place (keeps it as a draft)."""
    article = draft_to_article(draft)
    with tempfile.TemporaryDirectory(prefix="harbor-remote-update-") as temp_dir:
        article_path = Path(temp_dir) / "article.json"
        article_path.write_text(json.dumps(article, ensure_ascii=False), encoding="utf-8")
        try:
            article_path.chmod(0o600)
        except OSError:
            pass
        args = ["update", "--post-id", str(post_id), "--file", str(article_path), "--type", "article", "--draft"]
        if strict:
            args.append("--strict")
        ok, payload, error = run_cnblogs_command(args, timeout=180)
    if not ok or not isinstance(payload, dict):
        raise RuntimeError(_redact(error or "更新博客园远端草稿失败"))
    updated_id = str(payload.get("post_id") or payload.get("id") or post_id)
    return {
        "ok": True,
        "post_id": updated_id,
        "status": "draft",
        "url": str(payload.get("url") or payload.get("edit_url") or ""),
        "error": None,
    }


def delete_post(post_id: str) -> dict[str, Any]:
    ok, payload, error = run_cnblogs_command(["delete", "--post-id", str(post_id)], timeout=60)
    if not ok or not isinstance(payload, dict):
        raise RuntimeError(_redact(error or "删除博客园远端草稿失败"))
    return {"ok": bool(payload.get("ok", True)), "post_id": str(post_id), "error": None}

