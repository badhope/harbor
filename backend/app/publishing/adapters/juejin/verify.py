# ruff: noqa: F401, F403, F405
"""Auto-split juejin verify mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class VerifyMixin:

        def _verify_in_page(self, page: Any, post_id: str, url: str, draft: dict[str, Any]) -> dict[str, Any]:
            result: dict[str, Any] = {
                "ok": False,
                "url": url,
                "post_id": post_id,
                "title": "",
                "failures": [],
                "detail": "",
            }
            try:
                body = ""
                current = url
                # Newly published Juejin posts can briefly 404 on the CDN edge while
                # the article is being indexed; retry a few times before declaring
                # the page missing. Login redirects are final and not retried.
                for attempt in range(5):
                    page.goto(url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(2600)
                    current = page.url or url
                    result["url"] = current
                    body = str(page.locator("body").inner_text(timeout=10000) or "")
                    if any(marker in current.lower() for marker in ("/login", "/passport")):
                        result["detail"] = "文章页被重定向到登录页，回读失败"
                        result["failures"].append(result["detail"])
                        return result
                    not_found = "找不到页面" in body or "页面不存在" in body or "/404" in current.lower()
                    if not not_found:
                        break
                    if attempt < 4:
                        page.wait_for_timeout(3000 * (attempt + 1))
                if "找不到页面" in body or "页面不存在" in body or "/404" in current.lower():
                    result["detail"] = "文章页暂时找不到（可能仍在审核或 CDN 尚未刷新）"
                    result["failures"].append(result["detail"])
                    return result
                if len(body.strip()) < 30:
                    result["detail"] = "文章页正文为空或尚未渲染"
                    result["failures"].append(result["detail"])
                    return result
                title = ""
                if page.locator("h1").count():
                    title = str(page.locator("h1").first.inner_text(timeout=5000) or "").strip()
                if not title:
                    title = page.title()
                result["title"] = title
                expected_title = str(draft.get("title") or "").strip()
                if expected_title and _norm(expected_title) not in _norm(title) and _norm(title) not in _norm(expected_title):
                    result["failures"].append(f"标题不符：期望 {expected_title!r}，实际 {title!r}")
                actual = _norm(body)
                fragments = _key_fragments(str(draft.get("content_md") or ""))
                missing = [fragment for fragment in fragments if fragment not in actual]
                if missing:
                    result["failures"].append("正文关键片段缺失")
                # Do not scan body text for "审核中": the word often appears inside
                # the article itself. A missing/404 page is the only review signal.
                result["ok"] = not result["failures"]
                result["detail"] = "回读通过：标题与正文都对得上" if result["ok"] else "；".join(result["failures"])
            except Exception as exc:  # noqa: BLE001
                result["detail"] = safe_error(exc, "掘金回读失败")
                result["failures"].append(result["detail"])
            return result

        def verify(self, publication: dict[str, Any], user_id: str) -> dict[str, Any]:
            post_id = str(publication.get("post_id") or "").strip()
            if not post_id:
                raise ValueError("这条发布记录没有掘金文章 ID，无法复检")
            url = str(publication.get("url") or "").strip() or f"https://juejin.cn/post/{post_id}"
            draft = {
                "title": publication.get("title") or publication.get("draft_title") or "",
                "content_md": str((publication.get("fields") or {}).get("content_md") or ""),
            }
            if not draft["content_md"]:
                try:
                    from app.publishing.store import get_draft

                    stored = get_draft(user_id, str(publication.get("draft_id") or ""))
                    if stored:
                        draft = {
                            "title": stored.get("title") or draft["title"],
                            "content_md": stored.get("content_md") or "",
                        }
                except Exception:  # noqa: BLE001
                    pass
            with open_page(self.id) as page:
                verification = self._verify_in_page(page, post_id, url, draft)
            return {
                "ok": bool(verification.get("ok")),
                "status": "verified" if verification.get("ok") else "verification_failed",
                "verification": verification,
                "error": None if verification.get("ok") else str(verification.get("detail") or "回读校验未通过"),
                "verified_at": _now(),
            }
