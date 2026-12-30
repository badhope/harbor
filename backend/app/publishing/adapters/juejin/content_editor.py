# ruff: noqa: F401, F403, F405
"""Auto-split juejin content_editor mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class ContentEditorMixin:

        def _pick_byte_select(self, page: Any, label_text: str, value: str) -> bool:
            try:
                opened = page.evaluate(
                    """(label) => {
                        const rows = [...document.querySelectorAll('.form-item')];
                        for (const r of rows) {
                            const t = (r.innerText || '').trim();
                            if (!t.startsWith(label)) continue;
                            const inp = r.querySelector('input.byte-select__input');
                            if (inp) { inp.click(); return true; }
                        }
                        return false;
                    }""",
                    label_text,
                )
                if not opened:
                    return False
                page.wait_for_timeout(900)
                page.keyboard.type(value, delay=70)
                page.wait_for_timeout(1800)
                picked = page.evaluate(
                    """(val) => {
                        const opts = [...document.querySelectorAll('.byte-select-option')]
                            .filter(e => e.getBoundingClientRect().height > 8);
                        if (!opts.length) return false;
                        const target = opts.find(e => (e.innerText || '').trim().includes(val));
                        if (!target) return false;
                        target.click();
                        return true;
                    }""",
                    value,
                )
                page.wait_for_timeout(1100)
                return bool(picked)
            except Exception:  # noqa: BLE001
                return False

        def _pick_tag(self, page: Any, name: str) -> bool:
            for _ in range(3):
                try:
                    opened = page.evaluate(
                        """() => {
                            const rows = [...document.querySelectorAll('.form-item')];
                            for (const r of rows) {
                                const t = (r.innerText || '').trim();
                                if (!t.startsWith('添加标签')) continue;
                                const inp = r.querySelector('input.byte-select__input');
                                if (!inp) continue;
                                if (inp.getBoundingClientRect().width < 5) continue;
                                inp.click();
                                return true;
                            }
                            return false;
                        }"""
                    )
                    if not opened:
                        page.wait_for_timeout(1500)
                        continue
                    page.wait_for_timeout(1000)
                    page.keyboard.type(name, delay=85)
                    found = False
                    for _ in range(14):
                        page.wait_for_timeout(450)
                        found = bool(
                            page.evaluate(
                                """(val) => [...document.querySelectorAll('.byte-select-option')]
                                    .filter(e => e.getBoundingClientRect().height > 8)
                                    .some(e => (e.innerText || '').trim().includes(val))""",
                                name,
                            )
                        )
                        if found:
                            break
                    if not found:
                        continue
                    picked = page.evaluate(
                        """(val) => {
                            const opts = [...document.querySelectorAll('.byte-select-option')]
                                .filter(e => e.getBoundingClientRect().height > 8);
                            const target = opts.find(e => (e.innerText || '').trim() === val)
                                || opts.find(e => (e.innerText || '').trim().includes(val));
                            if (!target) return false;
                            target.click();
                            return true;
                        }""",
                        name,
                    )
                    page.wait_for_timeout(1100)
                    if picked:
                        return True
                except Exception:  # noqa: BLE001
                    page.wait_for_timeout(1000)
            return False

        def _resolve_tag_ids(self, page: Any, names: list[str]) -> dict[str, str]:
            resolved: dict[str, str] = {}
            for name in names[:5]:
                payload = self._api_post_in_page(
                    page,
                    f"{_API}/tag_api/v1/query_tag_list?aid={_AID}&spider=0",
                    {"key_word": name, "cursor": "0", "limit": 10},
                )
                rows = payload.get("data") or []
                exact = ""
                fuzzy = ""
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    tag = row.get("tag") if isinstance(row.get("tag"), dict) else row
                    tag_name = str(tag.get("tag_name") or tag.get("name") or "").strip()
                    tag_id = str(row.get("tag_id") or tag.get("tag_id") or tag.get("id") or "").strip()
                    if not tag_id or not tag_id.isdigit():
                        continue
                    if tag_name.casefold() == name.casefold():
                        exact = tag_id
                        break
                    if not fuzzy and tag_name:
                        fuzzy = tag_id
                hit = exact or fuzzy
                if hit:
                    resolved[name] = hit
            missing = [name for name in names[:5] if name not in resolved]
            if missing:
                raise PlatformError("掘金标签未匹配到：" + "、".join(missing))
            return resolved

        def _api_post_in_page(self, page: Any, url: str, payload: dict[str, Any]) -> dict[str, Any]:
            result = page.evaluate(
                """async ([u, body]) => {
                    const r = await fetch(u, {
                        method: 'POST', credentials: 'include',
                        headers: {'content-type': 'application/json'},
                        body: JSON.stringify(body)
                    });
                    return {status: r.status, text: await r.text()};
                }""",
                [url, payload],
            )
            try:
                import json

                data = json.loads(result.get("text") or "{}")
            except Exception as exc:  # noqa: BLE001
                raise PlatformError("掘金接口返回非 JSON") from exc
            status = int(result.get("status") or 0)
            if status < 200 or status >= 300 or data.get("err_no") not in (0, None):
                raise PlatformError(f"掘金接口调用失败（{status}）：{str(data.get('err_msg') or '')[:120]}")
            return data

        def _panel_text(self, page: Any) -> str:
            try:
                return str(page.locator("body").inner_text(timeout=3000) or "")
            except Exception:  # noqa: BLE001
                return ""

        def _delete_draft(self, page: Any, draft_id: str) -> None:
            try:
                self._api_post_in_page(
                    page,
                    f"{_API}/content_api/v1/article_draft/delete?aid={_AID}&spider=0",
                    {"draft_id": draft_id},
                )
            except Exception:  # noqa: BLE001
                pass

        def _ensure_home(self, page: Any) -> None:
            if "juejin.cn" not in (page.url or ""):
                page.goto(_HOME, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(1500)

        def _fill_panel(
            self,
            page: Any,
            draft: dict[str, Any],
            category: str,
            cover_path: Path | None,
        ) -> dict[str, list[str]]:
            filled: list[str] = []
            skipped: list[str] = []
            failed: list[str] = []
            tags = _text_list(draft.get("tags"))
            summary = str(draft.get("summary") or "").strip()
            columns = _text_list(draft.get("collections"))

            # 1) category: explicitly click the requested one, not just trust active.
            try:
                clicked = page.evaluate(
                    """(name) => {
                        const items = [...document.querySelectorAll('.category-list .item')];
                        const target = items.find(e => (e.innerText || '').trim() === name);
                        if (!target) return false;
                        target.click();
                        return true;
                    }""",
                    category,
                )
                page.wait_for_timeout(500)
                active = page.evaluate("() => { const e = document.querySelector('.category-list .item.active'); return e ? (e.innerText||'').trim() : ''; }")
                (filled.append("分类=" + category) if clicked and active == category else failed.append("分类（期望 " + category + "，实际 " + str(active) + "）"))
            except Exception as exc:  # noqa: BLE001
                failed.append("分类（" + safe_error(exc) + "）")

            # 2) tags: API may or may not render chips; verify and fill missing in UI.
            try:
                current = page.evaluate(
                    """() => [...document.querySelectorAll('.tag-input .byte-select__tag')]
                        .map(e => (e.innerText || '').trim()).filter(Boolean)"""
                )
                current_set = {str(item).strip().casefold() for item in (current or [])}
                for name in tags[:5]:
                    if name.casefold() in current_set:
                        continue
                    if self._pick_tag(page, name):
                        filled.append("标签=" + name)
                        current_set.add(name.casefold())
                    else:
                        failed.append("标签（没选上 " + name + "）")
                if all(name.casefold() in current_set for name in tags[:5]):
                    if not any(item.startswith("标签=") for item in filled):
                        filled.append("标签=" + ",".join(tags[:5]))
            except Exception as exc:  # noqa: BLE001
                failed.append("标签（" + safe_error(exc) + "）")

            # 3) cover: always uploaded through the panel so it lives on Juejin's own host.
            if cover_path is not None:
                try:
                    # The cover input is the hidden file input next to the cover
                    # preview, not the body image uploader (.file-input multiple).
                    file_input = page.locator(".coverselector_container input[type=file]").first
                    if file_input.count() == 0:
                        failed.append("文章封面（找不到上传控件）")
                    else:
                        file_input.set_input_files(str(cover_path))
                        page.wait_for_timeout(2200)
                        ok = False
                        for _ in range(12):
                            page.wait_for_timeout(700)
                            ok = bool(
                                page.evaluate(
                                    r"""() => [...document.querySelectorAll('.publish-popup .coverselector_container img')]
                                        .some(i => i.naturalWidth > 20
                                            && i.getBoundingClientRect().width > 40
                                            && !/add\.[a-f0-9]+\.svg/i.test(i.src)
                                            && !/add_cover/i.test(i.alt || ''))"""
                                )
                            )
                            if ok:
                                break
                        (filled.append("文章封面") if ok else failed.append("文章封面（上传后无预览）"))
                except Exception as exc:  # noqa: BLE001
                    failed.append("文章封面（" + safe_error(exc) + "）")
            else:
                failed.append("文章封面（封面文件不可用）")

            # 4) columns (optional, up to 3 in Juejin)
            if columns:
                for column in columns[:3]:
                    ok = self._pick_byte_select(page, "收录至专栏", column)
                    (filled.append("收录至专栏=" + column) if ok else failed.append("收录至专栏（没选上 " + column + "）"))
            else:
                skipped.append("收录至专栏（未指定）")

            settings = draft.get("platform_settings") if isinstance(draft.get("platform_settings"), dict) else {}
            topic = str(settings.get("juejin_topic") or "").strip()
            if topic:
                (filled.append("创作话题=" + topic) if self._select_topic(page, topic) else failed.append("创作话题（没选上 " + topic + "）"))

            # 5) summary: verify value, set via native setter if missing.
            try:
                shown = str(page.evaluate("() => { const ta = document.querySelector('textarea.byte-input__textarea'); return ta ? (ta.value||'').trim() : ''; }") or "")
                if shown != summary:
                    page.evaluate(
                        """(text) => { const ta = document.querySelector('textarea.byte-input__textarea');
                            if (!ta) return;
                            const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                            setter.call(ta, text);
                            ta.dispatchEvent(new Event('input', {bubbles: true}));
                            ta.dispatchEvent(new Event('change', {bubbles: true}));
                        }""",
                        summary,
                    )
                    page.wait_for_timeout(700)
                    shown = str(page.evaluate("() => { const ta = document.querySelector('textarea.byte-input__textarea'); return ta ? (ta.value||'').trim() : ''; }") or "")
                (filled.append("摘要=" + str(len(summary)) + "字") if shown == summary else failed.append("摘要（回读不一致）"))
            except Exception as exc:  # noqa: BLE001
                failed.append("摘要（" + safe_error(exc) + "）")

            return {"filled": filled, "skipped": skipped, "failed": failed}

        def _select_topic(self, page: Any, topic: str) -> bool:
            try:
                state = page.evaluate(
                    """() => {
                        const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                        const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                        if (!row) return {found: false, tags: []};
                        const tags = [...row.querySelectorAll('.byte-select__tag')]
                            .map(e => (e.innerText || '').trim()).filter(Boolean);
                        return {found: true, tags};
                    }"""
                )
                if not state or not state.get("found"):
                    return False
                existing = [str(item).strip() for item in (state.get("tags") or [])]
                if topic in existing:
                    return True
                if existing:
                    page.evaluate(
                        """() => {
                            const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                            const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                            if (!row) return;
                            for (const close of row.querySelectorAll('.byte-tag__close')) close.click();
                        }"""
                    )
                    page.wait_for_timeout(500)
                opened = page.evaluate(
                    """() => {
                        const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                        const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                        if (!row) return false;
                        const inp = row.querySelector('input.byte-select__input');
                        if (!inp) return false;
                        inp.scrollIntoView({block: 'center'});
                        inp.click();
                        return true;
                    }"""
                )
                if not opened:
                    return False
                page.wait_for_timeout(600)
                page.keyboard.type(topic, delay=60)
                found = False
                for _ in range(16):
                    page.wait_for_timeout(450)
                    found = bool(
                        page.evaluate(
                            """(val) => [...document.querySelectorAll('.byte-select-option')]
                                .filter(e => e.getBoundingClientRect().height > 8)
                                .some(e => (e.innerText || '').trim() === val)""",
                            topic,
                        )
                    )
                    if found:
                        break
                if not found:
                    # Fall back to a containing match only when it is a single
                    # unambiguous suggestion; never silently pick a different topic.
                    options = page.evaluate(
                        """() => [...document.querySelectorAll('.byte-select-option')]
                            .filter(e => e.getBoundingClientRect().height > 8)
                            .map(e => (e.innerText || '').trim()).filter(Boolean)"""
                    )
                    matches = [item for item in (options or []) if topic in str(item)]
                    if len(matches) != 1:
                        try:
                            page.keyboard.press("Escape")
                        except Exception:  # noqa: BLE001
                            pass
                        return False
                picked = page.evaluate(
                    """(val) => {
                        const opts = [...document.querySelectorAll('.byte-select-option')]
                            .filter(e => e.getBoundingClientRect().height > 8);
                        const target = opts.find(e => (e.innerText || '').trim() === val)
                            || opts.find(e => (e.innerText || '').trim().includes(val));
                        if (!target) return false;
                        target.click();
                        return true;
                    }""",
                    topic,
                )
                if not picked:
                    return False
                page.wait_for_timeout(1000)
                tags = page.evaluate(
                    """() => {
                        const rows = [...document.querySelectorAll('.publish-popup .form-item')];
                        const row = rows.find(r => (r.innerText || '').trim().startsWith('创作话题'));
                        return row ? [...row.querySelectorAll('.byte-select__tag')]
                            .map(e => (e.innerText || '').trim()).filter(Boolean) : [];
                    }"""
                )
                return topic in [str(item).strip() for item in (tags or [])]
            except Exception:  # noqa: BLE001
                return False
