# ruff: noqa: F401, F403, F405
"""Juejin remote draft management (list / update / delete)."""

from __future__ import annotations

from datetime import UTC, datetime, timezone
from typing import Any

from .common import *  # noqa: F403


class RemoteMixin:
    def _remote_api(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{_API}{path}?aid={_AID}&spider=0"
        try:
            with http_client("juejin", referer="https://juejin.cn/") as client:
                response = client.post(url, json=payload)
        except Exception as exc:  # noqa: BLE001
            raise PlatformError(f"掘金远端草稿接口请求失败：{safe_error(exc)}") from None
        try:
            data = response.json()
        except Exception:  # noqa: BLE001
            raise PlatformError(f"掘金远端草稿接口返回非 JSON（HTTP {response.status_code}）") from None
        if response.status_code >= 400 or data.get("err_no") not in (0, None):
            raise PlatformError(
                f"掘金远端草稿接口失败：{str(data.get('err_msg') or f'HTTP {response.status_code}')[:160]}"
            )
        return data

    def get_drafts(self, user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        data = self._remote_api(
            "/content_api/v1/article_draft/query_list",
            {
                "cursor": "0",
                "limit": max(1, min(int(limit), 50)),
                "type": "",
                "query": "",
            },
        )
        rows = data.get("data") or []
        if isinstance(rows, dict):
            rows = rows.get("data") or []
        items: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            draft_id = str(row.get("id") or "").strip()
            if not draft_id:
                continue
            updated_at = ""
            try:
                stamp = int(str(row.get("mtime") or row.get("ctime") or "0"))
                if stamp > 0:
                    updated_at = (
                        datetime.fromtimestamp(stamp, tz=UTC)
                        .isoformat(timespec="seconds")
                        .replace("+00:00", "Z")
                    )
            except (TypeError, ValueError, OSError):
                pass
            items.append(
                {
                    "id": draft_id,
                    "title": str(row.get("title") or "").strip(),
                    "status": "draft",
                    "url": f"https://juejin.cn/editor/drafts/{draft_id}",
                    "updated_at": updated_at,
                }
            )
        return items

    def update_post(self, user_id: str, publication: dict[str, Any] | str, draft: dict[str, Any]) -> dict[str, Any]:
        post_id = (
            str(publication.get("post_id") or publication.get("id") or "")
            if isinstance(publication, dict)
            else str(publication)
        ).strip()
        if not post_id:
            raise PlatformError("更新掘金草稿缺少草稿 ID")
        prepared = self.prepare_content(draft)
        title = str(prepared.get("title") or "").strip()
        content = str(prepared.get("content_md") or "")
        if not title:
            raise PlatformError("更新掘金草稿需要标题")
        detail = self._remote_api("/content_api/v1/article_draft/detail", {"draft_id": post_id})
        detail_data = detail.get("data") if isinstance(detail.get("data"), dict) else {}
        existing = detail_data.get("article_draft") if isinstance(detail_data.get("article_draft"), dict) else {}
        if not existing:
            raise PlatformError("掘金未找到该草稿，无法更新")
        summary = str(prepared.get("summary") or existing.get("brief_content") or "")[:100]
        cover = str(prepared.get("featured_image") or existing.get("cover_image") or "")
        payload = {
            "draft_id": post_id,
            "id": post_id,
            "category_id": str(existing.get("category_id") or "0"),
            "tag_ids": existing.get("tag_ids") if isinstance(existing.get("tag_ids"), list) else [],
            "link_url": str(existing.get("link_url") or ""),
            "cover_image": cover,
            "title": title,
            "brief_content": summary,
            "edit_type": existing.get("edit_type") or 10,
            "html_content": "deprecated",
            "mark_content": content,
            "theme_ids": existing.get("theme_ids") if isinstance(existing.get("theme_ids"), list) else [],
        }
        updated = self._remote_api("/content_api/v1/article_draft/update", payload)
        updated_data = updated.get("data") if isinstance(updated.get("data"), dict) else {}
        updated_id = str(updated_data.get("id") or updated_data.get("draft_id") or post_id).strip()
        if updated_id and updated_id != post_id:
            raise PlatformError(f"掘金更新返回了不同的草稿 ID（{updated_id}），已中止以避免重复稿件")
        return {
            "ok": True,
            "post_id": post_id,
            "status": "draft",
            "url": f"https://juejin.cn/editor/drafts/{post_id}",
            "error": None,
        }

    def delete_post(self, user_id: str, publication: dict[str, Any] | str) -> dict[str, Any]:
        post_id = (
            str(publication.get("post_id") or publication.get("id") or "")
            if isinstance(publication, dict)
            else str(publication)
        ).strip()
        if not post_id:
            raise PlatformError("删除掘金草稿缺少草稿 ID")
        self._remote_api("/content_api/v1/article_draft/delete", {"draft_id": post_id})
        return {"ok": True, "post_id": post_id, "error": None}
