"""Publishing collaboration: inbox, distribution matrix, title variants, reviews and webhooks."""

from __future__ import annotations

import copy
import hashlib
import re
import threading
import uuid
from pathlib import Path
from typing import Any

import httpx

from .article import article_from_draft, article_to_draft_fields
from .error_kinds import classify_record_error
from .jsonio import now_iso, read_json, write_json
from .net_guard import validate_outbound_url
from .registry import PLATFORM_LABELS, platform_ids
from .store import DRAFT_FIELD_KEYS, create_draft, get_draft, list_publications, publishing_user_root

_LOCK = threading.RLock()
_ID_RE = re.compile(r"^[0-9a-f]{32}$")
ACTION_LABELS = {
    "signin": "签到",
    "follow_back": "回关",
    "feed_likes": "推荐流点赞",
    "publish_pin": "发布沸点",
    "notifications": "消息巡检",
    "dm_reply": "私信回复",
    "comments": "评论巡检",
    "messages": "消息巡检",
    "comment_reply": "评论回复",
    "traffic_coupon": "流量券",
    "comment_inbox": "评论收件箱",
    "proactive_comment": "主动评论",
}


def _now() -> str:
    return now_iso()


def _write_json(path: Path, data: dict[str, Any]) -> None:
    write_json(path, data)


def _read(path: Path) -> dict[str, Any] | None:
    value = read_json(path)
    return value if isinstance(value, dict) else None


def _root(user_id: str) -> Path:
    return publishing_user_root(user_id)


# ── Inbox ──────────────────────────────────────────────────────────────────


def _inbox_dir(user_id: str) -> Path:
    return _root(user_id) / "inbox"


def list_inbox(user_id: str, *, platform: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    directory = _inbox_dir(user_id)
    if not directory.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in directory.glob("*.json"):
        if not _ID_RE.fullmatch(path.stem):
            continue
        record = _read(path)
        if record is None:
            continue
        if platform and record.get("platform") != platform:
            continue
        if status and record.get("status") != status:
            continue
        items.append(record)
    items.sort(key=lambda item: str(item.get("received_at") or item.get("created_at") or ""), reverse=True)
    return items


def _existing_inbox_keys(user_id: str) -> set[str]:
    return {str(item.get("source_key") or "") for item in list_inbox(user_id) if item.get("source_key")}


def sync_inbox(user_id: str) -> dict[str, Any]:
    """Create inbox entries from the latest stored engagement reports without duplicating sources."""
    engagement_dir = _root(user_id) / "engagement"
    if not engagement_dir.is_dir():
        return {"created": 0, "date": None, "items": list_inbox(user_id)}
    dates = sorted((path.name for path in engagement_dir.iterdir() if path.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.name)), reverse=True)
    if not dates:
        return {"created": 0, "date": None, "items": list_inbox(user_id)}
    day = dates[0]
    created = 0
    with _LOCK:
        existing = _existing_inbox_keys(user_id)
        for platform in ("cnblogs", "csdn", "juejin", "metaweblog"):
            report = _read(engagement_dir / day / f"{platform}.json")
            if report is None:
                continue
            actions = report.get("actions") if isinstance(report.get("actions"), dict) else {}
            for action_name, value in actions.items():
                if not isinstance(value, dict):
                    continue
                label = ACTION_LABELS.get(str(action_name), str(action_name))
                items = value.get("items") if isinstance(value.get("items"), list) else []
                if items:
                    for index, raw in enumerate(items[:20]):
                        if not isinstance(raw, dict):
                            continue
                        raw_id = str(raw.get("id") or raw.get("url") or raw.get("title") or index)
                        source_key = f"{day}:{platform}:{action_name}:{hashlib.sha1(raw_id.encode(), usedforsecurity=False).hexdigest()[:12]}"
                        if source_key in existing:
                            continue
                        title = str(raw.get("title") or raw.get("url") or f"{label} 互动")
                        item = _make_inbox_item(
                            user_id,
                            platform=platform,
                            kind="interaction",
                            title=title,
                            content=str(raw.get("status") or label),
                            url=str(raw.get("url") or ""),
                            source_key=source_key,
                            received_at=str(report.get("finished_at") or report.get("started_at") or day),
                        )
                        _write_json(_inbox_dir(user_id) / f"{item['id']}.json", item)
                        existing.add(source_key)
                        created += 1
                    continue
                status = str(value.get("status") or "")
                needs_attention = any(token in status for token in ("failed", "unverified", "error")) or action_name in {"notifications", "messages", "comment_inbox", "comment_reply", "dm_reply"}
                if not needs_attention:
                    continue
                preview = str(value.get("preview") or "").strip()
                content = " ".join(preview.split())[:320] if preview else f"巡检状态：{status or '已记录'}"
                source_key = f"{day}:{platform}:{action_name}:summary"
                if source_key in existing:
                    continue
                item = _make_inbox_item(
                    user_id,
                    platform=platform,
                    kind="notice" if any(token in status for token in ("failed", "unverified", "error")) else "digest",
                    title=f"{label} · {status or '记录'}",
                    content=content,
                    url="" if platform == "cnblogs" else "https://" + ("blog.csdn.net" if platform == "csdn" else "juejin.cn"),
                    source_key=source_key,
                    received_at=str(report.get("finished_at") or report.get("started_at") or day),
                )
                _write_json(_inbox_dir(user_id) / f"{item['id']}.json", item)
                existing.add(source_key)
                created += 1
    return {"created": created, "date": day, "items": list_inbox(user_id)}


def _make_inbox_item(
    user_id: str,
    *,
    platform: str,
    kind: str,
    title: str,
    content: str,
    url: str,
    source_key: str,
    received_at: str,
) -> dict[str, Any]:
    now = _now()
    return {
        "id": uuid.uuid4().hex,
        "platform": platform,
        "platform_label": PLATFORM_LABELS.get(platform, platform),
        "kind": kind,
        "title": title[:200],
        "content": content[:1000],
        "url": url[:500],
        "status": "unread",
        "reply_text": "",
        "replied_at": None,
        "received_at": received_at,
        "source": "engagement",
        "source_key": source_key,
        "created_at": now,
        "updated_at": now,
    }


def update_inbox_item(
    user_id: str,
    item_id: str,
    *,
    status: str | None = None,
    reply_text: str | None = None,
) -> dict[str, Any] | None:
    if not _ID_RE.fullmatch(item_id):
        return None
    path = _inbox_dir(user_id) / f"{item_id}.json"
    with _LOCK:
        item = _read(path)
        if item is None:
            return None
        if status is not None:
            if status not in {"unread", "read", "handled"}:
                raise ValueError("不支持的收件箱状态")
            item["status"] = status
        if reply_text is not None:
            cleaned = reply_text.strip()[:1000]
            item["reply_text"] = cleaned
            if cleaned:
                item["replied_at"] = _now()
                item["status"] = "handled"
        item["updated_at"] = _now()
        _write_json(path, item)
        return item


# ── Distribution matrix ────────────────────────────────────────────────────


def _distribution_dir(user_id: str) -> Path:
    return _root(user_id) / "distributions"


def _matrix_entries(user_id: str, draft_id: str) -> tuple[str, dict[str, Any]]:
    draft = get_draft(user_id, draft_id)
    if draft is None:
        raise KeyError("稿件不存在")
    directory = _distribution_dir(user_id)
    if directory.is_dir():
        direct = _read(directory / f"{draft_id}.json")
        if direct is not None:
            return draft_id, direct
        for path in directory.glob("*.json"):
            data = _read(path)
            if data and any(isinstance(entry, dict) and entry.get("draft_id") == draft_id for entry in data.get("entries", [])):
                return str(data.get("root_draft_id") or path.stem), data
    return draft_id, {
        "root_draft_id": draft_id,
        "entries": [{"draft_id": draft_id, "platform": str(draft.get("platform") or "cnblogs"), "created_at": draft.get("created_at")}],
    }


def get_distribution(user_id: str, draft_id: str) -> dict[str, Any]:
    root_id, group = _matrix_entries(user_id, draft_id)
    entries: list[dict[str, Any]] = []
    for entry in group.get("entries", []):
        if not isinstance(entry, dict):
            continue
        child_id = str(entry.get("draft_id") or "")
        child = get_draft(user_id, child_id) if _ID_RE.fullmatch(child_id) else None
        if child is None:
            continue
        publications = list_publications(user_id, draft_id=child_id, limit=1)
        latest = publications[0] if publications else None
        latest_error = classify_record_error(latest) if latest and latest.get("error") else None
        entries.append(
            {
                "draft_id": child_id,
                "platform": str(entry.get("platform") or child.get("platform") or "cnblogs"),
                "platform_label": PLATFORM_LABELS.get(str(entry.get("platform") or child.get("platform") or "cnblogs"), str(entry.get("platform") or child.get("platform") or "")),
                "title": str(child.get("title") or ""),
                "is_root": child_id == root_id,
                "status": str(latest.get("status") or "draft") if latest else "draft",
                "publication_url": str(latest.get("url") or "") if latest else "",
                "publication_id": str(latest.get("id") or "") if latest else None,
                "error": str(latest.get("error") or "") if latest and latest.get("error") else None,
                "error_kind": (latest_error or {}).get("code"),
                "error_label": (latest_error or {}).get("label"),
                "error_hint": (latest_error or {}).get("hint"),
                "review_status": _latest_review_status(user_id, child_id),
                "created_at": entry.get("created_at") or child.get("created_at"),
            }
        )
    return {"root_draft_id": root_id, "entries": entries}


def create_distribution(user_id: str, draft_id: str, platforms: list[str]) -> dict[str, Any]:
    supported = set(platform_ids())
    wanted = []
    for platform in platforms:
        cleaned = str(platform or "").strip()
        if cleaned not in supported:
            raise ValueError(f"不支持的发布平台：{cleaned}")
        if cleaned not in wanted:
            wanted.append(cleaned)
    with _LOCK:
        root_id, group = _matrix_entries(user_id, draft_id)
        root = get_draft(user_id, root_id)
        if root is None:
            raise KeyError("稿件不存在")
        existing_platforms = {
            str(entry.get("platform") or "")
            for entry in group.get("entries", [])
            if isinstance(entry, dict)
        }
        entries = list(group.get("entries", []))
        for platform in wanted:
            if platform in existing_platforms:
                continue
            fields = article_to_draft_fields(article_from_draft(root), platform=platform)
            for key in DRAFT_FIELD_KEYS:
                if key not in fields and key in root:
                    fields[key] = copy.deepcopy(root.get(key))
            fields.update(
                {
                    "publish_at": None,
                    "platform_settings": {},
                    "collections": [],
                    "categories": [],
                    "site_category": "",
                }
            )
            child = create_draft(user_id, fields)
            entries.append({"draft_id": child["id"], "platform": platform, "created_at": child.get("created_at") or _now()})
            existing_platforms.add(platform)
        group = {"root_draft_id": root_id, "entries": entries, "updated_at": _now()}
        _write_json(_distribution_dir(user_id) / f"{root_id}.json", group)
    return get_distribution(user_id, root_id)


_COMPARE_FIELDS = ("title", "summary", "tags", "featured_image", "categories", "collections", "content_md")


def _field_digest(value: Any) -> Any:
    if isinstance(value, list):
        return [str(item) for item in value]
    text = str(value or "")
    if len(text) > 80:
        return {"length": len(text), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]}
    return text


def compare_distribution(user_id: str, draft_id: str) -> dict[str, Any]:
    root_id, group = _matrix_entries(user_id, draft_id)
    root = get_draft(user_id, root_id)
    if root is None:
        raise KeyError("稿件不存在")
    entries: list[dict[str, Any]] = []
    for entry in group.get("entries", []):
        if not isinstance(entry, dict):
            continue
        child_id = str(entry.get("draft_id") or "")
        child = get_draft(user_id, child_id) if _ID_RE.fullmatch(child_id) else None
        if child is None:
            continue
        diffs: list[str] = []
        fields: dict[str, Any] = {}
        for key in _COMPARE_FIELDS:
            base_value = root.get(key)
            value = child.get(key)
            same = base_value == value
            if not same:
                diffs.append(key)
            fields[key] = {"same": same, "base": _field_digest(base_value), "value": _field_digest(value)}
        entries.append(
            {
                "draft_id": child_id,
                "platform": str(child.get("platform") or entry.get("platform") or "cnblogs"),
                "platform_label": PLATFORM_LABELS.get(str(child.get("platform") or entry.get("platform") or "cnblogs"), str(child.get("platform") or "")),
                "is_root": child_id == root_id,
                "diff_fields": diffs,
                "fields": fields,
            }
        )
    return {"root_draft_id": root_id, "entries": entries}


def _batch_cancel_path(user_id: str, root_draft_id: str) -> Path:
    return _distribution_dir(user_id) / f"{root_draft_id}.cancel"


def _batch_run_path(user_id: str, root_draft_id: str) -> Path:
    return _distribution_dir(user_id) / f"{root_draft_id}.run.json"


def start_batch_run(user_id: str, root_draft_id: str, total: int) -> dict[str, Any]:
    record = {
        "run_id": uuid.uuid4().hex,
        "root_draft_id": root_draft_id,
        "status": "running",
        "total": int(total),
        "published": 0,
        "failed": 0,
        "skipped": 0,
        "cancel_requested": False,
        "started_at": _now(),
        "updated_at": _now(),
        "finished_at": None,
    }
    with _LOCK:
        write_json(_batch_run_path(user_id, root_draft_id), record, mode=0o600, dir_mode=0o700)
    return record


def update_batch_run(user_id: str, root_draft_id: str, **changes: Any) -> dict[str, Any] | None:
    path = _batch_run_path(user_id, root_draft_id)
    with _LOCK:
        record = read_json(path, default=None)
        if not isinstance(record, dict):
            return None
        record.update(changes)
        record["updated_at"] = _now()
        write_json(path, record, mode=0o600, dir_mode=0o700)
        return record


def finish_batch_run(
    user_id: str, root_draft_id: str, *, status: str, published: int, failed: int, skipped: int
) -> dict[str, Any] | None:
    return update_batch_run(
        user_id,
        root_draft_id,
        status=status,
        published=published,
        failed=failed,
        skipped=skipped,
        finished_at=_now(),
    )


def get_batch_run(user_id: str, root_draft_id: str) -> dict[str, Any] | None:
    record = read_json(_batch_run_path(user_id, root_draft_id), default=None)
    return record if isinstance(record, dict) else None


def mark_batch_cancel(user_id: str, root_draft_id: str) -> None:
    path = _batch_cancel_path(user_id, root_draft_id)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_now(), encoding="utf-8")
        run = read_json(_batch_run_path(user_id, root_draft_id), default=None)
        if isinstance(run, dict) and run.get("status") == "running":
            run["cancel_requested"] = True
            run["updated_at"] = _now()
            write_json(_batch_run_path(user_id, root_draft_id), run, mode=0o600, dir_mode=0o700)


def clear_batch_cancel(user_id: str, root_draft_id: str) -> None:
    with _LOCK:
        _batch_cancel_path(user_id, root_draft_id).unlink(missing_ok=True)


def is_batch_cancelled(user_id: str, root_draft_id: str) -> bool:
    return _batch_cancel_path(user_id, root_draft_id).is_file()


# ── Title variants ─────────────────────────────────────────────────────────


def _variant_path(user_id: str, draft_id: str) -> Path:
    return _root(user_id) / "title_variants" / f"{draft_id}.json"


def list_title_variants(user_id: str, draft_id: str) -> dict[str, Any]:
    draft = get_draft(user_id, draft_id)
    if draft is None:
        raise KeyError("稿件不存在")
    data = _read(_variant_path(user_id, draft_id)) or {}
    variants = data.get("variants") if isinstance(data.get("variants"), list) else []
    return {"draft_id": draft_id, "current_title": str(draft.get("title") or ""), "variants": variants}


def add_title_variant(user_id: str, draft_id: str, title: str, note: str = "") -> dict[str, Any]:
    if get_draft(user_id, draft_id) is None:
        raise KeyError("稿件不存在")
    cleaned = title.strip()[:200]
    if not cleaned:
        raise ValueError("候选标题不能为空")
    path = _variant_path(user_id, draft_id)
    with _LOCK:
        data = _read(path) or {"draft_id": draft_id, "variants": []}
        variants = data.get("variants") if isinstance(data.get("variants"), list) else []
        if len(variants) >= 12:
            raise ValueError("候选标题最多 12 个")
        if any(str(item.get("title") or "") == cleaned for item in variants if isinstance(item, dict)):
            raise ValueError("候选标题已存在")
        variants.append({"id": uuid.uuid4().hex, "title": cleaned, "note": note.strip()[:200], "created_at": _now()})
        data["variants"] = variants
        _write_json(path, data)
        return {"draft_id": draft_id, "current_title": str((get_draft(user_id, draft_id) or {}).get("title") or ""), "variants": variants}


def delete_title_variant(user_id: str, draft_id: str, variant_id: str) -> bool:
    if not _ID_RE.fullmatch(variant_id):
        return False
    path = _variant_path(user_id, draft_id)
    with _LOCK:
        data = _read(path)
        if data is None:
            return False
        variants = data.get("variants") if isinstance(data.get("variants"), list) else []
        new_variants = [item for item in variants if not (isinstance(item, dict) and item.get("id") == variant_id)]
        if len(new_variants) == len(variants):
            return False
        data["variants"] = new_variants
        _write_json(path, data)
        return True


# ── Reviews ────────────────────────────────────────────────────────────────


def _latest_review_status(user_id: str, draft_id: str) -> str:
    data = _read(_review_path(user_id, draft_id)) or {}
    entries = data.get("entries") if isinstance(data.get("entries"), list) else []
    latest = entries[-1] if entries and isinstance(entries[-1], dict) else None
    return str(latest.get("decision") or "none") if latest else "none"


def _review_path(user_id: str, draft_id: str) -> Path:
    return _root(user_id) / "reviews" / f"{draft_id}.json"


def get_review(user_id: str, draft_id: str) -> dict[str, Any]:
    draft = get_draft(user_id, draft_id)
    if draft is None:
        raise KeyError("稿件不存在")
    data = _read(_review_path(user_id, draft_id)) or {}
    entries = data.get("entries") if isinstance(data.get("entries"), list) else []
    latest = entries[-1] if entries else None
    return {"draft_id": draft_id, "status": str(latest.get("decision") or "none") if isinstance(latest, dict) else "none", "entries": entries}


def add_review(user_id: str, draft_id: str, decision: str, note: str = "") -> dict[str, Any]:
    if get_draft(user_id, draft_id) is None:
        raise KeyError("稿件不存在")
    if decision not in {"submitted", "approved", "changes_requested"}:
        raise ValueError("不支持的审核状态")
    path = _review_path(user_id, draft_id)
    with _LOCK:
        data = _read(path) or {"draft_id": draft_id, "entries": []}
        entries = data.get("entries") if isinstance(data.get("entries"), list) else []
        entries.append({"id": uuid.uuid4().hex, "decision": decision, "note": note.strip()[:500], "created_at": _now()})
        data["entries"] = entries[-50:]
        _write_json(path, data)
    return get_review(user_id, draft_id)


# ── Webhook ────────────────────────────────────────────────────────────────


def _webhook_path(user_id: str) -> Path:
    return _root(user_id) / "settings" / "webhook.json"


def get_webhook(user_id: str) -> dict[str, Any]:
    data = _read(_webhook_path(user_id)) or {}
    return {"enabled": bool(data.get("enabled", False)), "url": str(data.get("url") or "")}


def _validate_webhook_url(url: str, *, required: bool) -> str:
    cleaned = str(url or "").strip()
    if not cleaned:
        if required:
            raise ValueError("请填写 Webhook 地址")
        return ""
    try:
        return validate_outbound_url(cleaned, label="Webhook 地址")
    except ValueError as exc:
        # Keep the historical message for malformed URLs in Chinese UI/tests.
        if "http/https" in str(exc):
            raise ValueError("Webhook 地址只支持 http/https") from None
        raise


def save_webhook(user_id: str, *, enabled: bool, url: str) -> dict[str, Any]:
    cleaned = _validate_webhook_url(url, required=enabled)
    record = {"enabled": bool(enabled), "url": cleaned, "updated_at": _now()}
    with _LOCK:
        _write_json(_webhook_path(user_id), record)
    return get_webhook(user_id)


def _post_webhook(url: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = {"event": event, "generated_at": _now(), "data": payload}
    try:
        response = httpx.post(url, json=body, timeout=5.0, follow_redirects=False)
        ok = 200 <= response.status_code < 300
        return {"ok": ok, "status_code": response.status_code, "error": None if ok else f"HTTP {response.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status_code": None, "error": str(exc)[:200]}


def send_webhook(user_id: str, event: str, payload: dict[str, Any]) -> dict[str, Any]:
    config = get_webhook(user_id)
    if not config["enabled"] or not config["url"]:
        return {"ok": False, "skipped": True, "error": None}
    return _post_webhook(config["url"], event, payload)


def test_webhook(user_id: str, *, url: str | None = None, enabled: bool | None = None) -> dict[str, Any]:
    """Send a real test request without mutating saved settings.

    Testing a URL should work before enabling notifications (and while the
    saved switch is still off); ``enabled`` is accepted for API compatibility
    but does not gate the test request.
    """
    del enabled
    target = _validate_webhook_url(url, required=True) if url is not None else get_webhook(user_id)["url"]
    if not target:
        return {"ok": False, "skipped": True, "error": "请先填写 Webhook 地址"}
    return _post_webhook(target, "test", {"message": "Harbor 发布模块 Webhook 测试"})


def delete_draft_links(user_id: str, draft_id: str) -> None:
    """Remove per-draft collaboration records and detach it from a distribution group."""
    if not _ID_RE.fullmatch(draft_id):
        return
    with _LOCK:
        _variant_path(user_id, draft_id).unlink(missing_ok=True)
        _review_path(user_id, draft_id).unlink(missing_ok=True)
        directory = _distribution_dir(user_id)
        if not directory.is_dir():
            return
        for path in list(directory.glob("*.json")):
            group = _read(path)
            if group is None:
                continue
            entries = [entry for entry in group.get("entries", []) if isinstance(entry, dict)]
            remaining = [entry for entry in entries if entry.get("draft_id") != draft_id]
            if len(remaining) == len(entries):
                continue
            if not remaining:
                path.unlink(missing_ok=True)
                continue
            root_id = str(group.get("root_draft_id") or path.stem)
            if root_id == draft_id:
                root_id = str(remaining[0].get("draft_id") or root_id)
                group["root_draft_id"] = root_id
            group["entries"] = remaining
            group["updated_at"] = _now()
            new_path = directory / f"{root_id}.json"
            _write_json(new_path, group)
            if new_path != path:
                path.unlink(missing_ok=True)
