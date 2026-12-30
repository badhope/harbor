# ruff: noqa: F401, F403, F405
"""Auto-split juejin publish mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class PublishMixin:

        def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            errors: list[str] = []
            warnings: list[str] = []
            title = str(draft.get("title") or "").strip()
            content = str(draft.get("content_md") or "").strip()
            summary = str(draft.get("summary") or "").strip()
            tags = _text_list(draft.get("tags"))
            raw_category = (_text_list(draft.get("categories")) or [""])[0]
            cover = str(draft.get("featured_image") or "").strip()
            if not session_configured(self.id):
                errors.append("尚未保存掘金登录会话")
            if not title or title == "未命名稿件":
                errors.append("标题 title")
            elif len(title) < 5:
                warnings.append("标题少于 5 字，掘金标题通常 5–100 字")
            elif len(title) > 100:
                errors.append("标题不能超过 100 字")
            if not content:
                errors.append("正文 content_md")
            elif len(content) < 800:
                warnings.append("正文少于 800 字，掘金教程建议 3000–6000 字")
            if not summary:
                errors.append("摘要 summary")
            elif len(summary) > 100:
                errors.append("摘要不能超过 100 字")
            elif strict and len(summary) < 10:
                errors.append("摘要至少需要 10 字")
            elif len(summary) < 50:
                warnings.append("摘要少于 50 字，建议 50–80 字")
            if not tags:
                errors.append("标签 tags（至少 2 个）")
            elif len(tags) > 3:
                errors.append("标签最多 3 个")
            elif strict and len(tags) < 2:
                errors.append("标签数量：严格模式要求至少 2 个")
            categories = _category_map()
            columns = _text_list(draft.get("collections"))
            if not raw_category:
                errors.append("分类 categories（例如 后端 / 前端 / AI 编程）")
            elif not _canonical_category(raw_category, categories):
                errors.append("分类不在掘金当前可选分类中：" + "、".join(categories))
            if len(columns) > 3:
                errors.append("专栏 collections 最多 3 个")
            settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
            topic = str(settings.get("juejin_topic") or "").strip()
            if len(topic) > 60:
                errors.append("创作话题 juejin_topic 不能超过 60 字")
            if str(draft.get("publish_at") or "").strip():
                warnings.append("掘金暂不通过本工作台设置定时发布，publish_at 会被忽略")
            if not cover:
                errors.append("封面 featured_image")
            elif not cover.startswith(("http://", "https://")) and not Path(cover).is_file():
                errors.append("封面图片文件不存在")
            elif cover.startswith(("http://", "https://")) and not _public_host(cover):
                errors.append("封面地址不可访问或指向内网")
            blocked = has_repo_image_links(content)
            if blocked:
                errors.append("正文含代码仓库图床链接：" + "、".join(sorted(set(blocked))))
            message = "；".join(errors) if errors else None
            return {"ok": not errors, "errors": errors, "warnings": warnings, "error": message}

        def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            preflight = self.preflight(draft, user_id, strict=strict)
            if not preflight["ok"]:
                return _failure(draft, preflight["error"] or "发布前检查未通过")
            draft = self.prepare_content(draft)
            title = str(draft.get("title") or "").strip()
            content = str(draft.get("content_md") or "")
            summary = str(draft.get("summary") or "").strip()
            tags = _text_list(draft.get("tags"))
            raw_category = (_text_list(draft.get("categories")) or [""])[0]
            columns = _text_list(draft.get("collections"))
            cover = str(draft.get("featured_image") or "").strip()
            categories = _category_map()
            category = _canonical_category(raw_category, categories)
            if not category:
                return _failure(draft, "分类不在掘金当前可选分类中：" + raw_category)
            warnings: list[str] = []
            uploaded_images: list[dict[str, Any]] = []
            content, image_results, image_warnings = process_content_images(
                content,
                skip_domains=("juejin.cn", "byteimg.com", "bytedanceapi.com"),
                uploader=lambda image: self._upload_local_content_source(user_id, image.src),
            )
            uploaded_images = [item for item in image_results if item.get("ok") and not item.get("skipped")]
            warnings.extend(image_warnings)
            try:
                with tempfile.TemporaryDirectory(prefix="harbor-juejin-cover-") as cover_dir:
                    cover_path: Path | None = None
                    if cover.startswith(("http://", "https://")):
                        cover_path = _download_cover(cover, Path(cover_dir))
                        if cover_path is None:
                            return _failure(draft, "封面远程地址下载失败，请改用可直接访问的图片 URL")
                    else:
                        cover_path = Path(cover)
                        if not cover_path.is_file():
                            return _failure(draft, "封面图片文件不存在")
                    with open_page(self.id) as page:
                        self._ensure_home(page)
                        tag_map = self._resolve_tag_ids(page, tags)
                        tag_ids = [tag_map[name] for name in tags if name in tag_map]
                        payload = {
                            "category_id": categories[category],
                            "tag_ids": tag_ids,
                            "link_url": "",
                            "cover_image": "",
                            "title": title,
                            "brief_content": summary[:100],
                            "edit_type": 10,
                            "html_content": "deprecated",
                            "mark_content": content,
                            "theme_ids": [],
                        }
                        created = self._api_post_in_page(
                            page,
                            f"{_API}/content_api/v1/article_draft/create?aid={_AID}&spider=0",
                            payload,
                        )
                        draft_id = str((created.get("data") or {}).get("id") or "")
                        if not draft_id:
                            return _failure(draft, "创建掘金草稿失败：接口未返回草稿 ID")

                        def abort(message: str) -> dict[str, Any]:
                            self._delete_draft(page, draft_id)
                            return _failure(draft, message)

                        editor_url = f"https://juejin.cn/editor/drafts/{draft_id}"
                        page.goto(editor_url, wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_timeout(6000)
                        editor_body = _norm(self._panel_text(page))
                        fragments = _key_fragments(content)
                        if fragments and not any(fragment in editor_body for fragment in fragments):
                            page.wait_for_timeout(3000)
                            editor_body = _norm(self._panel_text(page))
                        if fragments and not any(fragment in editor_body for fragment in fragments):
                            return abort("掘金草稿正文未同步，已删除临时草稿")

                        # The header trigger reads "发布" on a new draft and "更新"
                        # once Juejin autosaves it; both open the same .panel.
                        trigger = page.locator(".publish-popup > button").first
                        if trigger.count() == 0:
                            return abort("找不到掘金发布按钮，已删除临时草稿")
                        trigger.click(timeout=8000)
                        try:
                            page.wait_for_function(
                                """() => { const p = document.querySelector('.publish-popup .panel');
                                    if (!p) return false;
                                    const r = p.getBoundingClientRect();
                                    return getComputedStyle(p).display !== 'none' && r.height > 20; }""",
                                timeout=12000,
                            )
                        except Exception:  # noqa: BLE001
                            return abort("掘金发布面板未打开，已删除临时草稿")
                        page.wait_for_timeout(1500)

                        panel = self._fill_panel(page, draft, category, cover_path)
                        if panel["failed"]:
                            return abort("发布设置未填好，已删除临时草稿：" + "；".join(panel["failed"]))
                        warnings.extend("跳过设置：" + item for item in panel["skipped"])

                        confirm = page.locator(".publish-popup .panel button.ui-btn.primary").filter(has_text=re.compile("确定并")).first
                        if confirm.count() == 0:
                            return abort("找不到掘金发布面板的确认按钮，已删除临时草稿")

                        # Clicking confirm fires POST .../article/publish, whose JSON
                        # carries the published article_id, then the editor lands on
                        # /published ("发布成功"). Watching the response is the most
                        # reliable signal; older builds redirected to /post/<id>.
                        article_id = ""
                        publish_error = ""
                        publish_payload: dict[str, Any] = {}
                        try:
                            with page.expect_response(
                                lambda r: "/content_api/v1/article/publish" in r.url and r.request.method == "POST",
                                timeout=45000,
                            ) as response_info:
                                confirm.click(timeout=8000)
                            response = response_info.value
                            try:
                                publish_payload = response.json()
                            except Exception:  # noqa: BLE001
                                publish_payload = {}
                            if publish_payload.get("err_no") == 0:
                                article_id = str((publish_payload.get("data") or {}).get("article_id") or "")
                            else:
                                publish_error = str(publish_payload.get("err_msg") or "")
                        except Exception:  # noqa: BLE001
                            # Fall back to URL / toast inspection when the response
                            # was not observed (e.g. network replay or UI error).
                            pass

                        captcha = False
                        error_hint = ""
                        deadline = time.time() + 25
                        while not article_id and time.time() < deadline:
                            page.wait_for_timeout(800)
                            current_url = page.url or ""
                            if "/post/" in current_url:
                                candidate = current_url.split("/post/")[-1].split("?")[0].split("/")[0]
                                if candidate:
                                    article_id = candidate
                                    break
                            body_text = self._panel_text(page)
                            # 2026-12 builds return an empty 200 body for
                            # /article/publish and redirect to /published instead
                            # of /post/<id>; the draft detail endpoint still holds
                            # the real article_id created alongside the draft.
                            if "/published" in current_url or "发布成功" in body_text:
                                try:
                                    detail = self._api_post_in_page(
                                        page,
                                        f"{_API}/content_api/v1/article_draft/detail?aid={_AID}&spider=0",
                                        {"draft_id": draft_id},
                                    )
                                    article_draft = ((detail.get("data") or {}).get("article_draft") or {})
                                    candidate = str(article_draft.get("article_id") or "")
                                    if candidate and candidate != "0":
                                        article_id = candidate
                                        break
                                except Exception:  # noqa: BLE001 - retry on next poll
                                    pass
                            if any(hint in body_text for hint in _CAPTCHA_HINTS):
                                captcha = True
                                break
                            if publish_error:
                                break
                            if not error_hint:
                                error_hint = str(
                                    page.evaluate(
                                        """() => [...document.querySelectorAll('[class*=message], [class*=toast], [class*=error-tip]')]
                                            .filter(e => e.getBoundingClientRect().height > 0)
                                            .map(e => (e.innerText || '').trim()).filter(Boolean).slice(-2).join('；')"""
                                    )
                                    or ""
                                )
                        if not article_id and publish_error:
                            return _failure(
                                draft,
                                f"掘金接口拒绝发布：{publish_error[:120]}；草稿保留在 {editor_url}",
                            )
                        if not article_id:
                            if captcha:
                                return _failure(draft, f"发布被掘金验证码拦截；草稿保留在 {editor_url}")
                            hint = f"（页面提示：{error_hint[:120]}）" if error_hint else ""
                            return _failure(draft, f"掘金发布未取得文章 ID{hint}；草稿保留在 {editor_url}")

                        url = f"https://juejin.cn/post/{article_id}"
                        verification = self._verify_in_page(page, article_id, url, draft)
                        status = "verified" if verification.get("ok") else "verification_failed"
                        if not verification.get("ok"):
                            warnings.append("发布已提交但回读未通过：" + str(verification.get("detail") or ""))
                        return {
                            "ok": status in {"verified", "published"},
                            "status": status,
                            "post_id": article_id,
                            "post_type": "article",
                            "url": url,
                            "edit_url": editor_url,
                            "draft": False,
                            "published": True,
                            "fields": {
                                "title": title,
                                "category": category,
                                "tags": tags,
                                "collections": columns,
                                "summary": summary,
                                "featured_image": cover,
                                "platform_settings": draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {},
                                "settings_filled": panel["filled"],
                            },
                            "uploaded_images": uploaded_images,
                            "warnings": warnings,
                            "verification": verification,
                            "error": None if verification.get("ok") else "发布成功但回读校验未通过",
                        }
            except PlatformError as exc:
                return _failure(draft, str(exc))
            except Exception as exc:  # noqa: BLE001
                return _failure(draft, safe_error(exc, "掘金发布失败"))
