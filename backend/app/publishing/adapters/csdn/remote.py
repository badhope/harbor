# ruff: noqa: F401, F403, F405
"""CSDN remote draft management (list / update / delete)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from .common import *  # noqa: F403


class RemoteMixin:
    def _remote_signed(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        query = f"?{urlencode(params)}" if params else ""
        api_path = f"{path}{query}"
        try:
            with http_client(self.id, referer="https://mp.csdn.net/mp_blog/manage/article") as client:
                if method == "GET":
                    response = client.get(
                        f"{_CSDN_BIZAPI}{api_path}",
                        headers=_csdn_signed_headers(api_path, "GET"),
                    )
                else:
                    response = client.post(
                        f"{_CSDN_BIZAPI}{api_path}",
                        headers=_csdn_signed_headers(api_path, "POST"),
                        json=payload or {},
                    )
        except Exception as exc:  # noqa: BLE001
            raise PlatformError(f"CSDN 远端管理接口请求失败：{safe_error(exc)}") from None
        try:
            data = response.json()
        except Exception:  # noqa: BLE001
            raise PlatformError(f"CSDN 远端管理接口返回非 JSON（HTTP {response.status_code}）") from None
        if response.status_code >= 400 or data.get("code") != 200:
            message = str(data.get("message") or data.get("msg") or f"HTTP {response.status_code}")
            raise PlatformError(f"CSDN 远端管理接口失败：{message[:160]}")
        return data

    def get_drafts(self, user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        cap = max(1, min(int(limit), 50))
        found: list[dict[str, Any]] = []
        page = 1
        while len(found) < cap and page <= 5:
            data = self._remote_signed(
                "GET",
                "/blog/phoenix/console/v1/article/list",
                params={"page": page, "pageSize": 100},
            )
            rows = ((data.get("data") or {}).get("list")) or []
            if not rows:
                break
            for item in rows:
                if not isinstance(item, dict):
                    continue
                if str(item.get("status") or "") != "2":
                    continue
                post_id = str(item.get("articleId") or "").strip()
                if not post_id:
                    continue
                raw_time = str(item.get("postTime") or "").strip()
                updated_at = raw_time
                try:
                    parsed = datetime.strptime(raw_time, "%Y-%m-%d %H:%M:%S").replace(
                        tzinfo=timezone(timedelta(hours=8))
                    )
                    updated_at = parsed.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
                except ValueError:
                    pass
                found.append(
                    {
                        "id": post_id,
                        "title": str(item.get("title") or "").strip(),
                        "status": "draft",
                        "url": f"https://editor.csdn.net/md?articleId={post_id}",
                        "updated_at": updated_at,
                    }
                )
                if len(found) >= cap:
                    break
            if len(rows) < 100:
                break
            page += 1
        return found

    def update_post(self, user_id: str, publication: dict[str, Any] | str, draft: dict[str, Any]) -> dict[str, Any]:
        post_id = (
            str(publication.get("post_id") or publication.get("id") or "")
            if isinstance(publication, dict)
            else str(publication)
        ).strip()
        if not post_id:
            raise PlatformError("更新 CSDN 草稿缺少文章 ID")
        prepared = self.prepare_content(draft)
        title = str(prepared.get("title") or "").strip()
        content = str(prepared.get("content_md") or "")
        if not title:
            raise PlatformError("更新 CSDN 草稿需要标题")
        detail = self._remote_signed(
            "GET",
            "/blog-console-api/v3/editor/getArticle",
            params={"id": post_id},
        )
        existing = detail.get("data") if isinstance(detail.get("data"), dict) else {}
        tags = _text_list(prepared.get("tags")) or [
            part.strip() for part in str(existing.get("tags") or "").split(",") if part.strip()
        ]
        categories = _text_list(prepared.get("categories")) or [
            part.strip() for part in str(existing.get("categories") or "").split(",") if part.strip()
        ]
        settings = prepared.get("platform_settings") if isinstance(prepared.get("platform_settings"), dict) else {}
        html_content = MarkdownIt("commonmark", {"html": False}).enable("table").render(content or "")
        payload = {
            "id": post_id,
            "title": title,
            "markdowncontent": content,
            "content": html_content,
            "description": str(prepared.get("summary") or existing.get("description") or ""),
            "readType": str(prepared.get("access") or existing.get("read_type") or "public").strip().lower(),
            "level": existing.get("level") or 0,
            "tags": ",".join(tags),
            "status": 2,
            "categories": ",".join(categories),
            "type": str(prepared.get("article_type") or existing.get("type") or "original").strip().lower(),
            "original_link": str(prepared.get("source_url") or existing.get("original_link") or ""),
            "authorized_status": bool(
                settings.get("csdn_source_authorized", existing.get("authorized_status", False))
            ),
            "not_auto_saved": "1",
            "source": "pc_mdeditor",
            "cover_images": existing.get("cover_images") or [],
            "cover_type": existing.get("cover_type") or 1,
            "is_new": 0,
            "vote_id": existing.get("vote_id") or 0,
            "resource_id": existing.get("resource_id") or "",
            "pubStatus": "draft",
            "creator_activity_id": "",
        }
        saved = self._remote_signed("POST", "/blog-console-api/v3/mdeditor/saveArticle", payload=payload)
        saved_data = saved.get("data") if isinstance(saved.get("data"), dict) else {}
        saved_id = str(saved_data.get("id") or "").strip()
        if saved_id and saved_id != post_id:
            raise PlatformError(f"CSDN 更新返回了不同的文章 ID（{saved_id}），已中止以避免重复稿件")
        return {
            "ok": True,
            "post_id": post_id,
            "status": "draft",
            "url": f"https://editor.csdn.net/md?articleId={post_id}",
            "error": None,
        }

    def delete_post(self, user_id: str, publication: dict[str, Any] | str) -> dict[str, Any]:
        post_id = (
            str(publication.get("post_id") or publication.get("id") or "")
            if isinstance(publication, dict)
            else str(publication)
        ).strip()
        if not post_id:
            raise PlatformError("删除 CSDN 草稿缺少文章 ID")
        self._remote_signed(
            "POST",
            "/blog/phoenix/console/v1/article/del",
            payload={"articleId": post_id, "deep": "true"},
        )
        return {"ok": True, "post_id": post_id, "error": None}
