# ruff: noqa: F401, F403, F405
"""Auto-split csdn verify mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class VerifyMixin:

        def _verify_in_page(
            self,
            page: Any,
            post_id: str,
            url: str,
            draft: dict[str, Any],
            *,
            tags_expected: bool = False,
        ) -> dict[str, Any]:
            result: dict[str, Any] = {
                "ok": False,
                "url": url,
                "post_id": post_id,
                "title": "",
                "state": "",
                "tags": [],
                "failures": [],
                "detail": "",
            }
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2500)
                current = page.url or url
                result["url"] = current
                if any(marker in current.lower() for marker in ("passport.csdn.net", "/login", "404")):
                    result["detail"] = "回读被重定向到登录页或 404"
                    result["failures"].append(result["detail"])
                    return result
                body = str(page.locator("body").inner_text(timeout=10000) or "")
                if len(body.strip()) < 30:
                    result["detail"] = "文章页正文为空或尚未渲染"
                    result["failures"].append(result["detail"])
                    return result
                title = str(page.locator("h1").first.inner_text(timeout=5000) or "").strip() if page.locator("h1").count() else ""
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

                state = page.evaluate(
                    """() => {
                        const words = ['公开', '私密', '草稿', '审核中', '仅我可见', '粉丝可见', 'VIP可见', '待审核'];
                        for (const el of document.querySelectorAll('span,em,div,a')) {
                            const t = (el.innerText || '').trim();
                            if (words.includes(t) && el.getBoundingClientRect().width > 0) return t;
                        }
                        return '';
                    }"""
                )
                result["state"] = str(state or "")
                if result["state"] in {"草稿", "审核中", "待审核"}:
                    result["failures"].append(f"文章状态是「{result['state']}」，尚未公开")

                if tags_expected:
                    got_tags = page.evaluate(
                        """() => {
                            const seg = document.querySelector('.article-footer-category-segment');
                            if (!seg) return [];
                            for (const group of seg.querySelectorAll('.article-footer-category-group')) {
                                const label = (group.querySelector('.article-footer-label') || {}).innerText || '';
                                if (!label.trim().startsWith('标签')) continue;
                                return [...group.querySelectorAll('.article-footer-pill-list a, .article-footer-pill-list span')]
                                    .map(e => (e.innerText || '').trim().replace(/^#/, '')).filter(Boolean);
                            }
                            return [];
                        }"""
                    )
                    result["tags"] = [str(item) for item in (got_tags or [])]
                    wanted = _text_list(draft.get("tags"))
                    if result["tags"] and wanted:
                        got_low = {item.strip().lower() for item in result["tags"]}
                        wanted_low = {item.strip().lower() for item in wanted}
                        missing_tags = [item for item in wanted if item.strip().lower() not in got_low]
                        extra_tags = [item for item in result["tags"] if item.strip().lower() not in wanted_low]
                        if missing_tags:
                            result["missing_tags"] = missing_tags
                        if extra_tags:
                            result["extra_tags"] = extra_tags

                result["ok"] = not result["failures"]
                if result["ok"]:
                    extra = []
                    if result["state"]:
                        extra.append("状态=" + result["state"])
                    if result["tags"]:
                        extra.append("标签=" + ",".join(result["tags"]))
                    result["detail"] = "回读通过：标题、正文" + ("、" + "、".join(extra) if extra else "") + "都对得上"
                else:
                    result["detail"] = "；".join(result["failures"])
            except Exception as exc:  # noqa: BLE001
                result["detail"] = safe_error(exc, "CSDN 回读失败")
                result["failures"].append(result["detail"])
            return result

        def verify(self, publication: dict[str, Any], user_id: str) -> dict[str, Any]:
            post_id = str(publication.get("post_id") or "").strip()
            if not post_id:
                raise ValueError("这条发布记录没有 CSDN 文章 ID，无法复检")
            url = str(publication.get("url") or "").strip()
            if not url:
                account = self._api_account()
                username = account.get("username") or ""
                url = f"https://blog.csdn.net/{username}/article/details/{post_id}"
            draft = {
                "title": publication.get("title") or publication.get("draft_title") or "",
                "content_md": str((publication.get("fields") or {}).get("content_md") or ""),
                "tags": list((publication.get("fields") or {}).get("tags") or []),
            }
            # Stored publication records keep settings, not the full body. Reload the
            # draft when available so verification can check body fragments.
            if not draft["content_md"]:
                try:
                    from app.publishing.store import get_draft

                    stored = get_draft(user_id, str(publication.get("draft_id") or ""))
                    if stored:
                        draft = {
                            "title": stored.get("title") or draft["title"],
                            "content_md": stored.get("content_md") or "",
                            "tags": stored.get("tags") or draft["tags"],
                        }
                except Exception:  # noqa: BLE001
                    pass
            tags_expected = bool(draft.get("tags"))
            with open_page(self.id) as page:
                verification = self._verify_in_page(page, post_id, url, draft, tags_expected=tags_expected)
            return {
                "ok": bool(verification.get("ok")),
                "status": "verified" if verification.get("ok") else "verification_failed",
                "verification": verification,
                "error": None if verification.get("ok") else str(verification.get("detail") or "回读校验未通过"),
                "verified_at": _now(),
            }
