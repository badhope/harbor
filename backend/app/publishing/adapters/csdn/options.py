# ruff: noqa: F401, F403, F405
"""Auto-split csdn options mixin."""

from __future__ import annotations

from typing import Any

from .common import *  # noqa: F403


class OptionsMixin:

        @staticmethod
        def _option_items(values: list[str]) -> list[dict[str, Any]]:
            return [
                {"id": value, "title": value, "path": "", "parent_id": None, "is_leaf": True}
                for value in dict.fromkeys(str(item).strip() for item in values)
                if value
            ]

        def get_options(self, user_id: str) -> dict[str, Any]:
            if not session_configured(self.id):
                raise PlatformError("尚未保存 CSDN 登录会话")
            columns: list[str] = []
            activities: list[str] = []
            topics: list[str] = []
            templates: list[str] = []
            try:
                with open_page(self.id) as page:
                    page.goto(_EDITOR_URL, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_selector('pre.editor__inner[contenteditable="true"]', timeout=30000)
                    page.wait_for_timeout(2500)
                    # A non-empty title lets the editor open the publish dialog where
                    # the account's real publishing options live. Nothing is submitted.
                    self._set_title(page, "Harbor 读取发布选项")
                    page.wait_for_timeout(600)
                    page.evaluate(
                        """() => { const b = document.querySelector('button.btn-publish');
                            if (b) { b.scrollIntoView({block:'center'}); b.click(); } }"""
                    )
                    page.wait_for_timeout(5000)
                    columns = page.evaluate(
                        """() => [...document.querySelectorAll('input.tag__option-chk')]
                            .map(i => (i.value || '').trim()).filter(Boolean)"""
                    )
                    templates = page.evaluate(
                        """() => [...document.querySelectorAll('input[type=radio][id^="article-template-"]')]
                            .filter(i => !i.disabled)
                            .map(i => {
                                const id = i.id || '';
                                if (id.startsWith('article-template-default')) return 'default';
                                if (id.startsWith('article-template-simple')) return 'simple';
                                if (id.startsWith('article-template-mogrow')) return 'mogrow';
                                return '';
                            }).filter(Boolean)"""
                    )
                    activities = self._read_dialog_text_options(
                        page, tab="活动", placeholder="请选择创作活动", wait_ms=1200
                    )
                    topics = self._read_dialog_text_options(
                        page, tab="话题", placeholder="请选择创作话题", wait_ms=1500
                    )
            except Exception:  # noqa: BLE001
                columns = []
            if not columns:
                columns = list(_CORE_COLUMNS)
            if not templates:
                templates = ["default", "simple"]
            extras = {
                "csdn_declarations": self._option_items(list(_DECLARATION_LABELS.values())),
                "csdn_templates": [
                    {"id": key, "title": _TEMPLATE_LABELS[key], "path": "", "parent_id": None, "is_leaf": True}
                    for key in dict.fromkeys(str(item) for item in templates)
                    if key in _TEMPLATE_LABELS
                ],
                "csdn_activities": self._option_items(activities),
                "csdn_topics": self._option_items(topics),
            }
            return {
                "collections": [],
                "article_categories": self._option_items(columns),
                "post_categories": [],
                "site_categories": [],
                "extras": extras,
            }

        def _read_dialog_text_options(self, page: Any, *, tab: str, placeholder: str, wait_ms: int) -> list[str]:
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
                page.wait_for_timeout(700)
                page.evaluate(
                    """(ph) => {
                        const inp = [...document.querySelectorAll('input')].find(e => e.placeholder === ph);
                        if (inp) { inp.scrollIntoView({block: 'center'}); inp.click(); inp.focus(); }
                    }""",
                    placeholder,
                )
                page.wait_for_timeout(wait_ms)
                values = page.evaluate(
                    """() => {
                        const popups = [...document.querySelectorAll('.el-select-dropdown')]
                            .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4);
                        if (!popups.length) return [];
                        popups.sort((a, b) => (b.getBoundingClientRect().bottom) - (a.getBoundingClientRect().bottom));
                        const popup = popups[0];
                        return [...popup.querySelectorAll('.el-select-dropdown__item')]
                            .filter(e => e.offsetParent !== null && e.getBoundingClientRect().height > 4)
                            .map(e => (e.innerText || '').trim()).filter(Boolean);
                    }"""
                )
                try:
                    page.keyboard.press("Escape")
                except Exception:  # noqa: BLE001
                    pass
                page.wait_for_timeout(400)
                return [str(item).strip() for item in (values or []) if str(item).strip()]
            except Exception:  # noqa: BLE001
                return []
