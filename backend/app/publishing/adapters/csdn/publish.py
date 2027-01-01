# ruff: noqa: F401, F403, F405
"""Auto-split csdn publish mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class PublishMixin:

        def _publish_fast_draft(
            self,
            user_id: str,
            draft: dict[str, Any],
            *,
            title: str,
            content: str,
            uploaded_images: list[dict[str, Any]],
            warnings: list[str],
        ) -> dict[str, Any] | None:
            tags = _text_list(draft.get("tags"))
            categories = _text_list(draft.get("categories"))
            html_content = MarkdownIt("commonmark", {"html": False}).enable("table").render(content or "")
            payload = {
                "title": title,
                "markdowncontent": content,
                "content": html_content,
                "readType": str(draft.get("access") or "public").strip().lower() or "public",
                "level": 0,
                "tags": ",".join(tags),
                "status": 2,
                "categories": ",".join(categories),
                "type": str(draft.get("article_type") or "original").strip().lower() or "original",
                "original_link": str(draft.get("source_url") or "").strip(),
                "authorized_status": bool((draft.get("platform_settings") or {}).get("csdn_source_authorized")),
                "not_auto_saved": "1",
                "source": "pc_mdeditor",
                "cover_images": [],
                "cover_type": 1,
                "is_new": 1,
                "vote_id": 0,
                "resource_id": "",
                "pubStatus": "draft",
                "creator_activity_id": "",
            }
            api_path = "/blog-console-api/v3/mdeditor/saveArticle"
            try:
                with http_client(self.id, referer="https://editor.csdn.net/") as client:
                    response = client.post(
                        f"{_CSDN_BIZAPI}{api_path}",
                        headers=_csdn_signed_headers(api_path, "POST"),
                        json=payload,
                    )
                    response.raise_for_status()
                    data = response.json()
            except Exception as exc:  # noqa: BLE001
                warnings.append("CSDN 快速草稿保存失败，已回退编辑器保存：" + safe_error(exc))
                return None
            if data.get("code") != 200 or not isinstance(data.get("data"), dict) or not data["data"].get("id"):
                message = str(data.get("msg") or data.get("message") or "未返回草稿 ID")
                warnings.append(f"CSDN 快速草稿未成功，已回退编辑器保存：{message[:160]}")
                return None
            post_id = str(data["data"]["id"])
            edit_url = f"https://editor.csdn.net/md?articleId={post_id}"
            return {
                "ok": True,
                "status": "published",
                "post_id": post_id,
                "post_type": "article",
                "url": edit_url,
                "edit_url": edit_url,
                "draft": True,
                "published": False,
                "fields": {
                    "title": title,
                    "tags": tags,
                    "categories": categories,
                    "summary": str(draft.get("summary") or ""),
                    "publish_mode": "draft",
                    "fast_draft": True,
                },
                "uploaded_images": uploaded_images,
                "warnings": warnings,
                "verification": None,
                "error": None,
            }

        def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            errors: list[str] = []
            warnings: list[str] = []
            title = str(draft.get("title") or "").strip()
            content = str(draft.get("content_md") or "").strip()
            summary = str(draft.get("summary") or "").strip()
            tags = _text_list(draft.get("tags"))
            columns = _text_list(draft.get("categories"))
            cover = str(draft.get("featured_image") or "").strip()
            article_type = str(draft.get("article_type") or "original").strip().lower()
            source_url = str(draft.get("source_url") or "").strip()
            settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
            access = str(draft.get("access") or "public").strip().lower()
            declaration = str(settings.get("csdn_declaration") or "none").strip()
            template = str(settings.get("csdn_template") or "simple").strip()
            activity = str(settings.get("csdn_activity") or "").strip()
            topic = str(settings.get("csdn_topic") or "").strip()
            authorized = bool(settings.get("csdn_source_authorized", False))
            mode = str(settings.get("csdn_publish_mode") or "publish").strip().lower()
            publish_at = str(draft.get("publish_at") or "").strip()
            is_draft_mode = mode == "draft"
            if not session_configured(self.id):
                errors.append("尚未保存 CSDN 登录会话")
            if not title or title == "未命名稿件":
                errors.append("标题 title")
            elif len(title) > 100:
                errors.append("标题不能超过 100 字")
            if not content:
                errors.append("正文 content_md")
            elif len(content) < 800:
                warnings.append("正文少于 800 字，CSDN 长文建议 2000–4000 字")
            if not summary and not is_draft_mode:
                errors.append("摘要 summary")
            elif summary and len(summary) > 256:
                errors.append("摘要不能超过 256 字")
            elif summary and len(summary) < 10:
                errors.append("摘要至少需要 10 字")
            if not tags and not is_draft_mode:
                errors.append("标签 tags（至少 1 个）")
            elif len(tags) > 8:
                errors.append("标签最多 8 个")
            elif strict and not is_draft_mode and len(tags) < 6:
                errors.append("标签数量：严格模式要求 6–8 个")
            if not columns and not is_draft_mode:
                errors.append("分类专栏 categories（填写一个 CSDN 专栏名）")
            if not cover and not is_draft_mode:
                errors.append("封面 featured_image")
            elif cover and not cover.startswith(("http://", "https://")) and not Path(cover).is_file():
                errors.append("封面图片文件不存在")
            elif cover.startswith(("http://", "https://")) and not _public_host(cover):
                errors.append("封面地址不可访问或指向内网")
            if mode not in _PUBLISH_MODES:
                errors.append("发布方式 csdn_publish_mode 只能是立即发布、保存为草稿或定时发布")
            if mode == "scheduled":
                parsed_at = _parse_publish_at(publish_at)
                now = datetime.now(UTC)
                if not publish_at:
                    errors.append("定时发布时间 publish_at（CSDN 定时发布必填）")
                elif parsed_at is None:
                    errors.append("定时发布时间 publish_at 需为带时区的 ISO 8601 时间")
                elif parsed_at < now + timedelta(hours=4):
                    errors.append("定时发布时间需晚于当前时间 4 小时（CSDN 仅支持当前时间后 4 小时至 7 天）")
                elif parsed_at > now + timedelta(days=7):
                    errors.append("定时发布时间不能晚于当前时间 7 天（CSDN 仅支持当前时间后 4 小时至 7 天）")
                elif parsed_at.minute % 15 != 0 or parsed_at.second != 0:
                    errors.append("定时发布时间需为 15 分钟整数倍（CSDN 定时弹窗以 15 分钟为步长）")
            elif mode == "publish" and publish_at:
                warnings.append("CSDN 当前为立即发布模式，publish_at 会被忽略；如需定时请切换发布方式为「定时发布」")
            elif mode == "draft" and publish_at:
                warnings.append("保存为草稿模式会忽略 publish_at；草稿不会按该时间自动发布")
            if article_type not in _ARTICLE_TYPE_LABELS:
                errors.append("文章类型 article_type 只能是原创、转载或翻译")
            if article_type == "repost" and not source_url:
                errors.append("原文链接 source_url（转载文章必填）")
            if article_type == "translated" and not source_url:
                warnings.append("翻译文章建议填写原文链接 source_url")
            if source_url and not source_url.startswith(("http://", "https://")):
                errors.append("原文链接 source_url 需以 http:// 或 https:// 开头")
            if article_type in {"repost", "translated"} and not authorized:
                errors.append("原文授权确认 csdn_source_authorized（转载/翻译需确认原文允许转载或已获授权）")
            if access not in _ACCESS_LABELS:
                errors.append("可见范围 access 不在 CSDN 可选范围内")
            if access == "vip" and article_type != "original":
                errors.append("转载/翻译文章不能设置为 VIP 可见")
            if declaration not in _DECLARATION_LABELS:
                errors.append("创作声明 csdn_declaration 取值不受支持")
            if template not in _TEMPLATE_LABELS:
                errors.append("文章模板 csdn_template 取值不受支持")
            if activity and len(activity) > 100:
                errors.append("创作活动 csdn_activity 不能超过 100 字")
            if topic and len(topic) > 100:
                errors.append("创作话题 csdn_topic 不能超过 100 字")
            if activity and topic:
                errors.append("创作活动与创作话题只能二选一（CSDN 发布弹窗互斥）")
            if (activity or topic) and (article_type != "original" or access != "public"):
                warnings.append("只有原创且全部可见的文章才能参与创作活动或话题；当前设置下这两项会被忽略")
            if bool(settings.get("csdn_multi_platform", False)):
                warnings.append("已开启多平台发布：只会同步到 CSDN 中已安装并登录同步插件的平台，发布后请核对同步结果")
            if bool(settings.get("csdn_gitcode_backup", False)):
                warnings.append("已开启同时备份到 GitCode；运营规范默认关闭，请确认确实需要备份")
            blocked = has_repo_image_links(content)
            if blocked:
                errors.append("正文含代码仓库图床链接：" + "、".join(sorted(set(blocked))))
            if len(content) >= 800 and "```" not in content and "`" not in content:
                warnings.append("正文没有可复制代码块，CSDN 教程建议至少 1 段代码")
            message = "；".join(errors) if errors else None
            return {"ok": not errors, "errors": errors, "warnings": warnings, "error": message}

        def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            preflight = self.preflight(draft, user_id, strict=strict)
            if not preflight["ok"]:
                return _failure(draft, preflight["error"] or "发布前检查未通过")
            draft = self.prepare_content(draft)
            title = str(draft.get("title") or "").strip()
            content = str(draft.get("content_md") or "")
            cover = str(draft.get("featured_image") or "").strip()
            settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
            mode = str(settings.get("csdn_publish_mode") or "publish").strip().lower()
            publish_at = str(draft.get("publish_at") or "").strip()
            warnings: list[str] = []
            uploaded_images: list[dict[str, Any]] = []
            content, image_results, image_warnings = process_content_images(
                content,
                skip_domains=("csdnimg.cn", "csdn.net"),
                uploader=lambda image: self._upload_local_content_source(user_id, image.src),
            )
            uploaded_images = [item for item in image_results if item.get("ok") and not item.get("skipped")]
            warnings.extend(image_warnings)
            if mode == "draft" and settings.get("csdn_fast_draft") is True and content:
                fast = self._publish_fast_draft(
                    user_id, draft, title=title, content=content, uploaded_images=uploaded_images, warnings=warnings
                )
                if fast is not None:
                    return fast
            try:
                with tempfile.TemporaryDirectory(prefix="harbor-csdn-cover-") as cover_dir:
                    cover_path: Path | None = None
                    if cover.startswith(("http://", "https://")):
                        cover_path = _download_cover(cover, Path(cover_dir))
                        if cover_path is None:
                            return _failure(draft, "封面远程地址下载失败，请改用本地图片")
                    elif cover:
                        cover_path = Path(cover)
                        if not cover_path.is_file():
                            return _failure(draft, "封面图片文件不存在")
                    elif mode != "draft":
                        return _failure(draft, "缺少封面图片")
                    with open_page(self.id) as page:
                        page.goto(_EDITOR_URL, wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_selector('pre.editor__inner[contenteditable="true"]', timeout=30000)
                        page.wait_for_timeout(2500)

                        imported = self._import_markdown(page, content)
                        if not imported or not _key_fragments(content):
                            self._set_editor_keyboard(page, content)
                        page.wait_for_timeout(800)
                        editor_text = _norm(self._editor_text(page))
                        fragments = _key_fragments(content)
                        if fragments and not any(fragment in editor_text for fragment in fragments):
                            self._set_editor_keyboard(page, content)
                            page.wait_for_timeout(1000)
                            editor_text = _norm(self._editor_text(page))
                        if fragments and not any(fragment in editor_text for fragment in fragments):
                            return _failure(draft, "正文导入未生效，已中止发布以避免发出空文或旧稿")

                        if not self._set_title(page, title):
                            return _failure(draft, "标题未同步到编辑器，已中止发布以避免标题为空或错乱")

                        page.evaluate(
                            """() => { const b = document.querySelector('button.btn-publish');
                                if (b) { b.scrollIntoView({block:'center'}); b.click(); } }"""
                        )
                        try:
                            page.wait_for_selector(".modal__inner-2, .modal__publish-article", timeout=20000)
                        except Exception:  # noqa: BLE001
                            page.evaluate("() => document.querySelector('button.btn-publish')?.click()")
                            page.wait_for_selector(".modal__inner-2, .modal__publish-article", timeout=15000)
                        page.wait_for_timeout(3500)

                        quota = str(page.evaluate("() => (document.querySelector('.publish-quota-tip__count') || {}).innerText || ''") or "").strip()
                        if quota == "0":
                            return _failure(draft, "CSDN 今日发文额度已用完（0 篇），请明天再发")

                        form = self._fill_form(page, draft, cover_path)
                        if form["failed"]:
                            return _failure(draft, "发布设置未填好，已中止：" + "；".join(form["failed"]))
                        warnings.extend("跳过设置：" + item for item in form["skipped"])
                        common_fields = {
                            "title": title,
                            "tags": _text_list(draft.get("tags")),
                            "categories": _text_list(draft.get("categories")),
                            "summary": str(draft.get("summary") or ""),
                            "featured_image": cover,
                            "article_type": str(draft.get("article_type") or "original").strip().lower(),
                            "source_url": str(draft.get("source_url") or "").strip(),
                            "access": str(draft.get("access") or "public").strip().lower(),
                            "platform_settings": dict(settings),
                            "publish_mode": mode,
                            "settings_filled": form["filled"],
                        }
                        cookies = page.context.cookies()
                        username = next((c.get("value") for c in cookies if c.get("name") == "UserName" and c.get("value")), "")

                        if mode == "draft":
                            saved_clicked = page.evaluate(
                                """() => {
                                    const b = [...document.querySelectorAll('.modal__inner-2 button, .modal__publish-article button')]
                                        .find(x => (x.innerText || '').trim() === '保存为草稿');
                                    if (b) { b.click(); return true; }
                                    return false;
                                }"""
                            )
                            if not saved_clicked:
                                return _failure(draft, "找不到保存为草稿按钮")
                            article_id = ""
                            deadline = time.time() + 35
                            while time.time() < deadline:
                                page.wait_for_timeout(1000)
                                match = re.search(r"[?&]articleId=(\d+)", page.url or "")
                                if match:
                                    article_id = match.group(1)
                                    break
                            if not article_id:
                                return _failure(draft, "保存草稿未完成：未返回文章 ID，请到 CSDN 创作中心核对是否已生成草稿")
                            edit_url = _EDITOR_URL_WITH_ID.format(post_id=article_id)
                            verification = self._verify_saved_draft(page, edit_url, title)
                            status = "published" if verification.get("ok") else "verification_failed"
                            if not verification.get("ok"):
                                warnings.append("草稿已保存但回读未通过：" + str(verification.get("detail") or ""))
                            return {
                                "ok": verification.get("ok", False),
                                "status": status,
                                "post_id": article_id,
                                "post_type": "article",
                                "url": edit_url,
                                "edit_url": edit_url,
                                "draft": True,
                                "published": False,
                                "fields": {**common_fields, "draft": True},
                                "uploaded_images": uploaded_images,
                                "warnings": warnings,
                                "verification": verification,
                                "error": None if verification.get("ok") else "草稿保存后回读未通过",
                            }

                        if mode == "scheduled":
                            time_ok, time_err = self._fill_scheduled_time(page, publish_at)
                            if not time_ok:
                                return _failure(draft, time_err or "填写定时发布时间失败")
                            confirm_clicked = page.evaluate(
                                """() => {
                                    const b = document.querySelector('.publish-timer-dialog .dialog-footer button.btn-b-red');
                                    if (b) { b.click(); return true; }
                                    return false;
                                }"""
                            )
                            if not confirm_clicked:
                                return _failure(draft, "找不到定时发布确认按钮")
                        else:
                            clicked = page.evaluate("() => { const b = document.querySelector('button.btn-b-red.ml16'); if (b) { b.click(); return true; } return false; }")
                            if not clicked:
                                return _failure(draft, "找不到发布弹窗的确认发布按钮")

                        article_id = ""
                        captcha = False
                        deadline = time.time() + 45
                        while time.time() < deadline:
                            page.wait_for_timeout(1200)
                            url = page.url
                            if "creation/success/" in url:
                                article_id = url.rstrip("/").split("/")[-1].split("?")[0]
                                break
                            body_text = ""
                            try:
                                body_text = page.locator("body").inner_text(timeout=1500)
                            except Exception:  # noqa: BLE001
                                pass
                            if any(hint in body_text for hint in _CAPTCHA_HINTS):
                                captcha = True
                                break
                        if not article_id:
                            if captcha:
                                return _failure(draft, "发布被 CSDN 验证码拦截，请人工完成验证后重试")
                            return _failure(draft, "发布未完成：未跳转到成功页，请到 CSDN 创作中心核对是否生成草稿")

                        url = f"https://blog.csdn.net/{username}/article/details/{article_id}" if username else f"https://blog.csdn.net/article/details/{article_id}"
                        edit_url = _EDITOR_URL_WITH_ID.format(post_id=article_id)
                        if mode == "scheduled":
                            verification = {
                                "ok": True,
                                "url": url,
                                "post_id": article_id,
                                "detail": "CSDN 已接受定时发布，计划发布时间：" + publish_at,
                            }
                            warnings.append("文章已提交定时发布，将于 " + publish_at + " 自动公开；到点前勿重复发布")
                            return {
                                "ok": True,
                                "status": "published",
                                "post_id": article_id,
                                "post_type": "article",
                                "url": url,
                                "edit_url": edit_url,
                                "draft": False,
                                "published": True,
                                "fields": {**common_fields, "publish_at": publish_at, "scheduled": True},
                                "uploaded_images": uploaded_images,
                                "warnings": warnings,
                                "verification": verification,
                                "error": None,
                            }
                        verification = self._verify_in_page(page, article_id, url, draft, tags_expected=True)
                        status = "verified" if verification.get("ok") else "verification_failed"
                        if not verification.get("ok"):
                            warnings.append("发布已提交但回读未通过：" + str(verification.get("detail") or ""))
                        if verification.get("extra_tags"):
                            warnings.append("CSDN 自动追加了标签：" + "、".join(verification["extra_tags"]))
                        return {
                            "ok": status in {"verified", "published"},
                            "status": status,
                            "post_id": article_id,
                            "post_type": "article",
                            "url": url,
                            "edit_url": edit_url,
                            "draft": False,
                            "published": True,
                            "fields": common_fields,
                            "uploaded_images": uploaded_images,
                            "warnings": warnings,
                            "verification": verification,
                            "error": None if verification.get("ok") else "发布成功但回读校验未通过",
                        }
            except PlatformError as exc:
                return _failure(draft, str(exc))
            except Exception as exc:  # noqa: BLE001
                return _failure(draft, safe_error(exc, "CSDN 发布失败"))
