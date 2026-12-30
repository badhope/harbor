# ruff: noqa: F401, F403, F405
"""Auto-split juejin options mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class OptionsMixin:

        def get_options(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
            if not session_configured(self.id):
                raise PlatformError("尚未保存掘金登录会话")
            categories = _category_map()
            items = [{"id": display, "title": display, "path": "", "parent_id": None, "is_leaf": True} for display in categories]
            account = self._api_user()
            if not account.get("authenticated"):
                raise PlatformError(str(account.get("error") or "掘金登录状态已失效，请重新登录"))
            columns = self._list_columns(str(account.get("user_id") or ""))
            return {"collections": columns, "article_categories": items, "post_categories": [], "site_categories": []}

        def _list_columns(self, juejin_user_id: str) -> list[dict[str, Any]]:
            collected: list[dict[str, Any]] = []
            seen: set[str] = set()
            cursor = "0"
            with http_client(self.id, referer=_HOME) as client:
                for _ in range(5):
                    response = client.post(
                        f"{_API}/content_api/v1/column/self_center_list?aid={_AID}&spider=0",
                        json={"user_id": juejin_user_id, "cursor": cursor, "keyword": "", "limit": 50},
                        headers={"content-type": "application/json"},
                    )
                    try:
                        payload = response.json() if response.status_code == 200 else {}
                    except Exception:  # noqa: BLE001
                        payload = {}
                    if payload.get("err_no") not in (0, None):
                        raise PlatformError(
                            f"掘金专栏列表读取失败：{str(payload.get('err_msg') or response.status_code)[:120]}"
                        )
                    rows = payload.get("data") or []
                    if not isinstance(rows, list):
                        break
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        column = row.get("column") if isinstance(row.get("column"), dict) else row
                        version = row.get("column_version") if isinstance(row.get("column_version"), dict) else {}
                        column_id = str(column.get("column_id") or column.get("id") or "").strip()
                        title = str(version.get("title") or column.get("title") or column.get("name") or "").strip()
                        if not column_id or not title or column_id in seen:
                            continue
                        seen.add(column_id)
                        collected.append(
                            {
                                "id": column_id,
                                "title": title,
                                "path": "",
                                "parent_id": None,
                                "is_leaf": True,
                            }
                        )
                    if not payload.get("has_more"):
                        break
                    next_cursor = str(payload.get("cursor") or "").strip()
                    if not next_cursor or next_cursor == cursor:
                        break
                    cursor = next_cursor
            return collected
