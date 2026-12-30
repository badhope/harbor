# ruff: noqa: F401, F403, F405
"""Auto-split csdn content_editor mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class ContentEditorMixin:

        def _set_title(self, page: Any, title: str) -> bool:
            original = page.evaluate(
                """() => { const input = document.querySelector('.article-bar__title--input');
                    if (!input) return '';
                    const o = input.getAttribute('style') || '';
                    input.style.cssText += '; display:block !important; position:fixed; top:8px; left:8px;'
                        + ' z-index:99999; width:420px; height:32px; opacity:1; background:#fff; color:#000;';
                    return o; }"""
            )
            if page.locator(".article-bar__title--input").count() == 0:
                return False
            page.wait_for_timeout(250)
            try:
                title_input = page.locator(".article-bar__title--input").first
                title_input.click(timeout=5000)
                page.keyboard.press("Control+A")
                page.keyboard.press("Delete")
                page.keyboard.type(title, delay=22)
                page.wait_for_timeout(500)
            except Exception:  # noqa: BLE001
                pass
            page.evaluate(
                """(o) => { const input = document.querySelector('.article-bar__title--input');
                    if (input) input.setAttribute('style', o); }""",
                original or "",
            )
            try:
                shown = str(page.evaluate("() => (document.querySelector('.article-bar__title-display') || {}).innerText || ''") or "")
            except Exception:  # noqa: BLE001
                shown = ""
            return _norm(shown) == _norm(title)

        def _editor_text(self, page: Any) -> str:
            try:
                return str(
                    page.evaluate(
                        """() => { const el = document.querySelector('pre.editor__inner[contenteditable="true"]');
                            return el ? (el.innerText || el.textContent || '') : ''; }"""
                    )
                    or ""
                )
            except Exception:  # noqa: BLE001
                return ""

        def _set_editor_keyboard(self, page: Any, content: str) -> str:
            editor = page.locator('pre.editor__inner[contenteditable="true"]').first
            if editor.count() == 0:
                return "no_editor"
            try:
                editor.click()
                page.wait_for_timeout(400)
                page.keyboard.press("Control+A")
                page.keyboard.press("Delete")
                page.wait_for_timeout(700)
                page.keyboard.insert_text(content)
                page.wait_for_timeout(1200)
                return "keyboard"
            except Exception:  # noqa: BLE001
                return "failed"

        def _set_csdn_select_label(self, page: Any, root_selector: str, label: str) -> tuple[bool, str]:
            try:
                current = str(
                    page.evaluate(
                        """(sel) => { const root = document.querySelector(sel);
                            if (!root) return null;
                            const input = root.querySelector('input');
                            return input ? (input.value || '') : null; }""",
                        root_selector,
                    )
                    or ""
                )
                if current == label:
                    return True, ""
                clicked = page.evaluate(
                    """(sel) => { const root = document.querySelector(sel);
                        if (!root) return false;
                        const input = root.querySelector('input');
                        if (!input) return false;
                        input.scrollIntoView({block: 'center'});
                        input.click();
                        return true; }""",
                    root_selector,
                )
                if not clicked:
                    return False, "找不到创作声明下拉框"
                page.wait_for_timeout(700)
                picked = page.evaluate(
                    """(text) => {
                        const popups = [...document.querySelectorAll('.el-select-dropdown')]
                            .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                        for (const popup of popups) {
                            const items = [...popup.querySelectorAll('.el-select-dropdown__item')]
                                .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                            const hit = items.find(e => (e.innerText || '').trim() === text);
                            if (hit) { hit.click(); return true; }
                        }
                        return false;
                    }""",
                    label,
                )
                if not picked:
                    return False, "下拉项未找到：" + label
                page.wait_for_timeout(600)
                read_back = str(
                    page.evaluate(
                        """(sel) => { const root = document.querySelector(sel);
                            const input = root ? root.querySelector('input') : null;
                            return input ? (input.value || '') : ''; }""",
                        root_selector,
                    )
                    or ""
                )
                return (read_back == label), ("" if read_back == label else "回读不一致：" + read_back)
            except Exception as exc:  # noqa: BLE001
                return False, safe_error(exc, "下拉选择失败")

        def _upload_cover(self, page: Any, cover_path: Path | None) -> tuple[bool, str]:
            if cover_path is None:
                return False, "没有可用封面文件"
            try:
                upload = page.locator(".el-upload__input").first
                if upload.count() == 0:
                    return False, "找不到封面上传控件"
                upload.set_input_files(str(cover_path))
                page.wait_for_timeout(2800)
                confirmed = page.evaluate(
                    """() => { const el = document.querySelector('.vicp-operate-btn');
                        if (el && (el.innerText || '').includes('确认上传')) { el.click(); return true; }
                        for (const d of document.querySelectorAll('div,span')) {
                            if ((d.innerText || '').trim() === '确认上传') { d.click(); return true; }
                        }
                        return false; }"""
                )
                if confirmed:
                    page.wait_for_timeout(3500)
                for _ in range(10):
                    if not page.evaluate("() => !!document.querySelector('.vicp-operate-btn')"):
                        break
                    page.wait_for_timeout(1000)
                return True, ""
            except Exception as exc:  # noqa: BLE001
                return False, safe_error(exc, "封面上传失败")

        def _fill_form(self, page: Any, draft: dict[str, Any], cover_path: Path | None) -> dict[str, list[str]]:
            filled: list[str] = []
            skipped: list[str] = []
            failed: list[str] = []
            tags = _text_list(draft.get("tags"))
            columns = _text_list(draft.get("categories"))
            summary = str(draft.get("summary") or "").strip()
            settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
            mode = str(settings.get("csdn_publish_mode") or "publish").strip().lower()
            is_draft_mode = mode == "draft"

            if tags or not is_draft_mode:
                got_tags = self._select_tags(page, tags)
                got_set = {item.strip().lower() for item in got_tags}
                missing_tags = [item for item in tags[:8] if item.strip().lower() not in got_set]
                if got_tags and not missing_tags:
                    filled.append("文章标签=" + ",".join(got_tags))
                elif got_tags:
                    # CSDN may not have every suggested tag in its live tag library;
                    # publish with the tags it actually accepted instead of aborting.
                    filled.append("文章标签=" + ",".join(got_tags))
                    skipped.append("未匹配标签（已跳过）：" + ",".join(missing_tags))
                else:
                    failed.append("文章标签（实得：无）")
            else:
                skipped.append("文章标签（草稿可不填）")

            if cover_path is not None:
                cover_ok, cover_err = self._upload_cover(page, cover_path)
                (filled.append("添加封面") if cover_ok else failed.append("添加封面（" + cover_err + "）"))
            else:
                skipped.append("添加封面")

            if not summary and is_draft_mode:
                skipped.append("文章摘要（草稿可不填）")
            else:
                try:
                    set_summary = page.evaluate(
                        """(text) => {
                            const scope = document.querySelector('.modal__inner-2')
                                || document.querySelector('.modal__publish-article') || document;
                            const ta = scope.querySelector('textarea.el-textarea__inner');
                            if (!ta) return false;
                            const setter = Object.getOwnPropertyDescriptor(
                                window.HTMLTextAreaElement.prototype, 'value').set;
                            setter.call(ta, text);
                            ta.dispatchEvent(new Event('input', {bubbles: true}));
                            ta.dispatchEvent(new Event('change', {bubbles: true}));
                            return true;
                        }""",
                        summary,
                    )
                    page.wait_for_timeout(900)
                    read_summary = str(
                        page.evaluate(
                            """() => { const scope = document.querySelector('.modal__inner-2')
                                || document.querySelector('.modal__publish-article') || document;
                                const ta = scope.querySelector('textarea.el-textarea__inner');
                                return ta ? (ta.value || '') : ''; }"""
                        )
                        or ""
                    )
                    if set_summary and read_summary.strip() == summary.strip():
                        filled.append("文章摘要")
                    else:
                        failed.append("文章摘要（回读不一致）")
                except Exception as exc:  # noqa: BLE001
                    failed.append("文章摘要（" + safe_error(exc) + "）")

            column = columns[0] if columns else ""
            if column:
                try:
                    hit = page.evaluate(
                        """(val) => {
                            const checks = [...document.querySelectorAll('input.tag__option-chk')];
                            const clickBox = (c) => {
                                const box = c.closest('label') || c.parentElement;
                                if (box) box.click(); else c.click();
                            };
                            // The editor may restore an autosaved selection; clear any
                            // other checked column first and only toggle the target
                            // when it is not already selected (clicking a checked
                            // checkbox would uncheck it).
                            for (const c of checks) {
                                if ((c.value || '') !== val && c.checked) clickBox(c);
                            }
                            const target = checks.find(c => (c.value || '') === val);
                            if (!target) return false;
                            if (!target.checked) clickBox(target);
                            return true;
                        }""",
                        column,
                    )
                    page.wait_for_timeout(700)
                    picked = page.evaluate(
                        """(val) => {
                            const checks = [...document.querySelectorAll('input.tag__option-chk')];
                            const hit = checks.find(c => (c.value || '') === val);
                            return !!(hit && hit.checked);
                        }""",
                        column,
                    )
                    (filled.append("分类专栏=" + column) if (hit and picked) else failed.append("分类专栏（未选中 " + column + "）"))
                except Exception as exc:  # noqa: BLE001
                    failed.append("分类专栏（" + safe_error(exc) + "）")
            elif is_draft_mode:
                skipped.append("分类专栏（草稿可不填）")
            else:
                failed.append("分类专栏（未填写）")

            article_type = str(draft.get("article_type") or "original").strip().lower()
            if article_type not in _ARTICLE_TYPE_LABELS:
                article_type = "original"
            type_label = _ARTICLE_TYPE_LABELS[article_type]
            source_url = str(draft.get("source_url") or "").strip()
            try:
                picked_type = page.evaluate(
                    """([radioId, labelText]) => {
                        let input = document.getElementById(radioId);
                        let label = document.querySelector(`label[for="${radioId}"]`);
                        if (!input) {
                            for (const l of document.querySelectorAll('label[for]')) {
                                if ((l.innerText || '').trim().startsWith(labelText)) {
                                    label = l;
                                    input = document.getElementById(l.getAttribute('for'));
                                    break;
                                }
                            }
                        }
                        if (!input) return {ok: false, id: ''};
                        if (label) label.click(); else input.click();
                        if (!input.checked) input.click();
                        return {ok: !!input.checked, id: input.id || ''};
                    }""",
                    [article_type, type_label],
                )
                type_ok = bool(picked_type and picked_type.get("ok"))
                if not type_ok:
                    failed.append(f"文章类型（未选中{type_label}）")
                elif article_type == "original":
                    filled.append("文章类型=原创")
                else:
                    try:
                        page.wait_for_selector(".text-originallink", state="visible", timeout=6000)
                        if source_url:
                            origin_input = page.locator(".text-originallink").first
                            origin_input.fill(source_url)
                            page.wait_for_timeout(500)
                            read_origin = str(origin_input.input_value() or "").strip()
                            if read_origin == source_url:
                                filled.append(f"文章类型={type_label}")
                                filled.append("原文链接=" + source_url)
                            else:
                                failed.append("原文链接（回读不一致）")
                        elif article_type == "repost":
                            failed.append("原文链接（转载文章未填写）")
                        else:
                            filled.append("文章类型=翻译")
                            skipped.append("原文链接（翻译文章未填写）")
                    except Exception as exc:  # noqa: BLE001
                        failed.append("原文链接（" + safe_error(exc) + "）")
            except Exception as exc:  # noqa: BLE001
                failed.append("文章类型（" + safe_error(exc) + "）")

            if article_type != "original":
                try:
                    authorized = page.evaluate(
                        """() => {
                            const cb = document.getElementById('chkAuthorized');
                            if (!cb) return null;
                            const label = cb.closest('label') || document.querySelector('label[for="chkAuthorized"]');
                            if (!cb.checked) {
                                if (label) label.click(); else cb.click();
                            }
                            return cb.checked;
                        }"""
                    )
                    if authorized is True:
                        filled.append("原文授权=已确认")
                    elif authorized is None:
                        failed.append("原文授权（找不到授权确认复选框）")
                    else:
                        failed.append("原文授权（未勾选）")
                except Exception as exc:  # noqa: BLE001
                    failed.append("原文授权（" + safe_error(exc) + "）")

            declaration = str(settings.get("csdn_declaration") or "none").strip()
            declaration_label = _DECLARATION_LABELS.get(declaration, _DECLARATION_LABELS["none"])
            decl_ok, decl_err = self._set_csdn_select_label(
                page, ".creation-statement-select", declaration_label
            )
            if decl_ok:
                filled.append("创作声明=" + declaration_label)
            else:
                failed.append("创作声明（" + (decl_err or "未选中") + "）")

            template = str(settings.get("csdn_template") or "simple").strip()
            template_label = _TEMPLATE_LABELS.get(template, _TEMPLATE_LABELS["simple"])
            try:
                template_result = page.evaluate(
                    """(labelText) => {
                        const radios = [...document.querySelectorAll('input[type=radio][id^="article-template-"]')];
                        let target = null;
                        let targetLabel = null;
                        for (const r of radios) {
                            const l = document.querySelector(`label[for="${r.id}"]`);
                            const text = l ? (l.innerText || '').trim() : '';
                            if (text.startsWith(labelText)) { target = r; targetLabel = l; break; }
                        }
                        if (!target) return {ok: false, reason: 'not_found'};
                        if (target.disabled) return {ok: false, reason: 'disabled'};
                        if (targetLabel) targetLabel.click(); else target.click();
                        if (!target.checked) target.click();
                        return {ok: !!target.checked, reason: ''};
                    }""",
                    template_label,
                )
                if template_result and template_result.get("ok"):
                    filled.append("文章模板=" + template_label)
                elif template_result and template_result.get("reason") == "disabled":
                    failed.append("文章模板（" + template_label + "当前账号不可用）")
                else:
                    failed.append("文章模板（未选中 " + template_label + "）")
            except Exception as exc:  # noqa: BLE001
                failed.append("文章模板（" + safe_error(exc) + "）")

            multi_enabled = bool(settings.get("csdn_multi_platform", False))
            multi_id = "multiPlatformPublishYes" if multi_enabled else "multiPlatformPublishNo"
            multi_label = "是" if multi_enabled else "否"
            try:
                multi_result = page.evaluate(
                    """(id) => {
                        const inp = document.getElementById(id);
                        if (!inp) return false;
                        const label = document.querySelector(`label[for="${id}"]`);
                        if (label) label.click(); else if (!inp.checked) inp.click();
                        return !!inp.checked;
                    }""",
                    multi_id,
                )
                if multi_result:
                    filled.append("多平台发布=" + multi_label)
                else:
                    failed.append("多平台发布（未选中 " + multi_label + "）")
                page.wait_for_timeout(500)
            except Exception as exc:  # noqa: BLE001
                failed.append("多平台发布（" + safe_error(exc) + "）")

            gitcode_enabled = bool(settings.get("csdn_gitcode_backup", False))
            try:
                backup_state = page.evaluate(
                    """(wanted) => {
                        const labels = [...document.querySelectorAll('label.el-checkbox, label, span')]
                            .filter(l => (l.innerText || '').includes('同时备份到GitCode'));
                        for (const l of labels) {
                            const holder = l.closest('label.el-checkbox') || l;
                            const cb = holder.querySelector('input[type=checkbox]');
                            if (!cb) continue;
                            const clickable = cb.closest('label') || holder;
                            if (cb.checked !== wanted) clickable.click();
                            return cb.checked;
                        }
                        return null;
                    }""",
                    gitcode_enabled,
                )
                if backup_state is None:
                    if gitcode_enabled:
                        failed.append("文章备份（账号未开通 GitCode 备份）")
                    else:
                        skipped.append("文章备份（账号未开通 GitCode 备份）")
                elif backup_state is gitcode_enabled:
                    filled.append("文章备份=" + ("开启 GitCode 备份" if gitcode_enabled else "关闭"))
                else:
                    failed.append("文章备份（GitCode 备份状态未生效）")
            except Exception as exc:  # noqa: BLE001
                failed.append("文章备份（" + safe_error(exc) + "）")

            access = str(draft.get("access") or "public").strip().lower()
            activity = str(settings.get("csdn_activity") or "").strip()
            topic = str(settings.get("csdn_topic") or "").strip()
            if article_type == "original" and access == "public":
                if activity:
                    act_ok, act_err = self._select_csdn_activity_or_topic(
                        page, "活动", "请选择创作活动", activity
                    )
                    if act_ok:
                        filled.append("创作活动=" + activity)
                    else:
                        failed.append("创作活动（" + (act_err or "未选中") + "）")
                elif topic:
                    topic_ok, topic_err = self._select_csdn_activity_or_topic(
                        page, "话题", "请选择创作话题", topic
                    )
                    if topic_ok:
                        filled.append("创作话题=" + topic)
                    else:
                        failed.append("创作话题（" + (topic_err or "未选中") + "）")
            elif activity or topic:
                skipped.append("创作活动/话题（仅原创且全部可见时可用）")

            label = _ACCESS_LABELS.get(access, "全部可见")
            try:
                visibility_ok = page.evaluate(
                    """(text) => {
                        for (const l of document.querySelectorAll('label[for]')) {
                            if ((l.innerText || '').trim().startsWith(text)) {
                                l.click();
                                const input = document.getElementById(l.getAttribute('for'));
                                return !!(input && input.checked);
                            }
                        }
                        return false;
                    }""",
                    label,
                )
                (filled.append("可见范围=" + label) if visibility_ok else failed.append("可见范围（未选中 " + label + "）"))
            except Exception as exc:  # noqa: BLE001
                failed.append("可见范围（" + safe_error(exc) + "）")

            return {"filled": filled, "skipped": skipped, "failed": failed}

        def _import_markdown(self, page: Any, content: str) -> bool:
            with tempfile.TemporaryDirectory(prefix="harbor-csdn-") as temp_dir:
                md_path = Path(temp_dir) / "article.md"
                md_path.write_text(content, encoding="utf-8")
                try:
                    file_input = page.locator('input[type="file"][accept*=".md"]').first
                    if file_input.count() == 0:
                        return False
                    file_input.set_input_files(str(md_path))
                    page.wait_for_timeout(3500)
                    return True
                except Exception:  # noqa: BLE001
                    return False

        def _select_csdn_activity_or_topic(self, page: Any, tab: str, placeholder: str, value: str) -> tuple[bool, str]:
            try:
                page.evaluate(
                    """(tabName) => {
                        const tabs = [...document.querySelectorAll('.form-tag-box .el-select-container')];
                        const target = tabs.find(e => ((e.querySelector('span') || e).innerText || '').trim() === tabName);
                        if (target) {
                            const span = target.querySelector('span') || target;
                            span.scrollIntoView({block: 'center'});
                            span.click();
                            target.click();
                        }
                    }""",
                    tab,
                )
                page.wait_for_timeout(600)
                opened = page.evaluate(
                    """(ph) => {
                        const inp = [...document.querySelectorAll('input')].find(e => e.placeholder === ph);
                        if (!inp) return false;
                        inp.scrollIntoView({block: 'center'});
                        inp.click();
                        inp.focus();
                        return true;
                    }""",
                    placeholder,
                )
                if not opened:
                    return False, "找不到" + tab + "下拉框"
                page.wait_for_timeout(1200)
                picked = page.evaluate(
                    """(text) => {
                        const popups = [...document.querySelectorAll('.el-select-dropdown')]
                            .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                        for (const popup of popups) {
                            const items = [...popup.querySelectorAll('.el-select-dropdown__item')]
                                .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                            const hit = items.find(e => (e.innerText || '').trim() === text);
                            if (hit) { hit.click(); return true; }
                        }
                        return false;
                    }""",
                    value,
                )
                if not picked:
                    try:
                        page.keyboard.press("Escape")
                    except Exception:  # noqa: BLE001
                        pass
                    return False, "未找到可选的" + tab + "：" + value
                page.wait_for_timeout(700)
                read_back = str(
                    page.evaluate(
                        """(ph) => {
                            const inp = [...document.querySelectorAll('input')].find(e => e.placeholder === ph);
                            return inp ? (inp.value || '') : '';
                        }""",
                        placeholder,
                    )
                    or ""
                )
                return (read_back == value), ("" if read_back == value else "回读不一致：" + read_back)
            except Exception as exc:  # noqa: BLE001
                return False, safe_error(exc, "选择" + tab + "失败")

        def _verify_saved_draft(self, page: Any, edit_url: str, title: str) -> dict[str, Any]:
            result: dict[str, Any] = {"ok": False, "title": "", "detail": ""}
            try:
                page.goto(edit_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_selector('pre.editor__inner[contenteditable="true"]', timeout=30000)
                page.wait_for_timeout(1800)
                shown = ""
                try:
                    shown = str(
                        page.evaluate(
                            """() => {
                                const disp = document.querySelector('.article-bar__title-display');
                                if (disp && (disp.innerText || '').trim()) return disp.innerText.trim();
                                const inp = document.querySelector('.article-bar__title--input');
                                return inp ? (inp.value || '') : '';
                            }"""
                        )
                        or ""
                    ).strip()
                except Exception:  # noqa: BLE001
                    shown = ""
                result["title"] = shown
                if _norm(title) and _norm(shown) and _norm(title) not in _norm(shown) and _norm(shown) not in _norm(title):
                    result["detail"] = f"草稿标题回读不一致：{shown}"
                    return result
                result["ok"] = True
                result["detail"] = "CSDN 草稿已保存，并已回读编辑器确认"
                return result
            except Exception as exc:  # noqa: BLE001
                result["detail"] = safe_error(exc, "CSDN 草稿回读失败")
                return result

        def _fill_scheduled_time(self, page: Any, publish_at: str) -> tuple[bool, str]:
            try:
                local = page.evaluate(
                    """(iso) => {
                        const d = new Date(iso);
                        if (isNaN(d.getTime())) return null;
                        const p = (n) => String(n).padStart(2, '0');
                        return {
                            date: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`,
                            time: `${p(d.getHours())}:${p(d.getMinutes())}`,
                        };
                    }""",
                    publish_at,
                )
                if not local or not local.get("date") or not local.get("time"):
                    return False, "定时发布时间解析失败"
                page.evaluate(
                    """() => { const b = [...document.querySelectorAll('.modal__inner-2 button, .modal__publish-article button')]
                        .find(x => (x.innerText || '').trim() === '定时发布');
                        if (b) { b.scrollIntoView({block: 'center'}); b.click(); } }"""
                )
                page.wait_for_selector(".publish-timer-dialog", timeout=8000)
                page.wait_for_timeout(700)
                date_input = page.locator('.publish-timer-dialog input[placeholder="选择日期"]').first
                date_input.click()
                page.wait_for_timeout(400)
                date_input.fill(str(local["date"]))
                page.keyboard.press("Enter")
                page.wait_for_timeout(900)
                time_input = page.locator('.publish-timer-dialog input[placeholder="选择时间"]').first
                time_input.click()
                page.wait_for_timeout(700)
                picked = page.evaluate(
                    """(t) => {
                        const items = [...document.querySelectorAll('.time-select-item')]
                            .filter(e => e.offsetParent !== null && (e.innerText || '').trim() === t);
                        if (!items.length) return false;
                        items[0].scrollIntoView({block: 'center'});
                        items[0].click();
                        return true;
                    }""",
                    str(local["time"]),
                )
                if not picked:
                    return False, "找不到定时发布时间选项：" + str(local["time"])
                page.wait_for_timeout(700)
                values = page.evaluate(
                    """() => [...document.querySelectorAll('.publish-timer-dialog input')]
                        .map(i => ({placeholder: i.placeholder, value: i.value || '', disabled: !!i.disabled}))"""
                )
                date_value = next((v["value"] for v in values if v["placeholder"] == "选择日期"), "")
                time_value = next((v["value"] for v in values if v["placeholder"] == "选择时间"), "")
                if date_value != local["date"] or time_value != local["time"]:
                    return False, f"定时时间回读不一致：{date_value} {time_value}"
                return True, ""
            except Exception as exc:  # noqa: BLE001
                return False, safe_error(exc, "填写定时发布时间失败")

        def _select_tags(self, page: Any, wanted: list[str]) -> list[str]:
            try:
                buttons = page.locator(".modal__inner-2 button.tag__btn-tag")
                opened = False
                for index in range(buttons.count()):
                    if "添加文章标签" in buttons.nth(index).inner_text():
                        buttons.nth(index).click(timeout=5000)
                        opened = True
                        break
                if not opened:
                    return []
                page.wait_for_timeout(2500)
            except Exception:  # noqa: BLE001
                return []

            # Remove any preselected tags (CSDN restores an autosaved draft state).
            for _ in range(12):
                try:
                    remaining = page.locator(".mark_selection_title_el_tag .el-tag .el-tag__close")
                    if remaining.count() == 0:
                        break
                    remaining.first.click(timeout=2500)
                    page.wait_for_timeout(350)
                except Exception:  # noqa: BLE001
                    break
            page.wait_for_timeout(700)

            for name in wanted[:8]:
                try:
                    selected = {
                        str(item).strip()
                        for item in page.evaluate(
                            """() => [...document.querySelectorAll('.mark_selection_title_el_tag .el-tag')]
                                .map(e => (e.innerText || '').trim()).filter(Boolean)"""
                        )
                    }
                    if name in selected:
                        continue
                    search = page.locator(".mark_selection_box input").first
                    if search.count() == 0:
                        break
                    search.click()
                    try:
                        search.fill("")
                    except Exception:  # noqa: BLE001
                        page.keyboard.press("Control+A")
                        page.keyboard.press("Backspace")
                    page.wait_for_timeout(250)
                    search.fill(name)
                    page.wait_for_timeout(1400)
                    # Prefer an actual dropdown suggestion; fall back to Enter for
                    # platforms that create a tag directly from the query text.
                    picked = False
                    for selector in (
                        ".el-autocomplete-suggestion li",
                        ".el-select-dropdown__item",
                        ".mark_selection_box li",
                    ):
                        options = page.locator(selector)
                        for index in range(min(options.count(), 12)):
                            option = options.nth(index)
                            try:
                                if option.is_visible() and name.strip().lower() in (option.inner_text() or "").strip().lower():
                                    option.click(timeout=2500)
                                    picked = True
                                    break
                            except Exception:  # noqa: BLE001
                                continue
                        if picked:
                            break
                    if not picked:
                        page.keyboard.press("Enter")
                    page.wait_for_timeout(900)
                    if not picked:
                        try:
                            search.fill("")
                        except Exception:  # noqa: BLE001
                            pass
                except Exception:  # noqa: BLE001
                    continue
            try:
                close_button = page.locator(".mark_selection_box .modal__close-button").first
                if close_button.count() and close_button.is_visible():
                    close_button.click(timeout=3000)
                    page.wait_for_timeout(900)
            except Exception:  # noqa: BLE001
                pass
            got = page.evaluate(
                """() => [...document.querySelectorAll('.mark_selection_title_el_tag .el-tag')]
                    .map(e => (e.innerText || '').trim()).filter(Boolean)"""
            )
            return [str(item).strip() for item in (got or [])]
