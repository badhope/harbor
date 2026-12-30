# ruff: noqa: F401
"""CSDN adapter: browser-session account check, editor publish and read-back.

CSDN's write API needs a rotating Alibaba Cloud gateway signature, so publishing
goes through the real Markdown editor UI with the saved browser session: import
Markdown, type the title with real key events, fill every publish-dialog field,
leave "backup to GitCode" off, submit only when critical settings were read back
as applied, then open the public page and verify title/body/state.
"""

from __future__ import annotations

import mimetypes
import re
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx
from markdown_it import MarkdownIt

from app.publishing.adapters.base import PlatformAdapter, PlatformError
from app.publishing.adapters.browser_support import (
    DEFAULT_USER_AGENT,
    bind_session_identity,
    has_repo_image_links,
    http_client,
    load_storage_state,
    open_page,
    safe_error,
    session_configured,
)
from app.publishing.adapters.csdn_api import (
    _CSDN_BIZAPI,
    _csdn_signed_headers,
    _csdn_upload_image_bytes,
)
from app.publishing.adapters.utils import (
    CAPTCHA_HINTS as _CAPTCHA_HINTS,
)
from app.publishing.adapters.utils import (
    cookie_value as _cookie_value,
)
from app.publishing.adapters.utils import (
    failure_result as _failure,
)
from app.publishing.adapters.utils import (
    key_fragments as _key_fragments,
)
from app.publishing.adapters.utils import (
    norm as _norm,
)
from app.publishing.adapters.utils import (
    now_utc as _now,
)
from app.publishing.adapters.utils import (
    public_host as _public_host,
)
from app.publishing.adapters.utils import (
    text_list as _text_list,
)
from app.publishing.content_images import process_content_images
from app.publishing.net_guard import validate_outbound_url

_PLATFORM_ID = "csdn"

_API_LIST = "https://blog.csdn.net/community/home-api/v1/get-business-list"

_EDITOR_URL = "https://editor.csdn.net/md/"

_EDITOR_URL_WITH_ID = "https://editor.csdn.net/md/?articleId={post_id}"

_CORE_COLUMNS = [
    "AI Agent 工程化",
    "AI行业观察",
    "科技前沿洞察",
    "牛马程序员小故事",
    "DevOps与工程实践",
    "开源与自动化",
    "Python 与全栈",
    "数据库与存储",
]

_ACCESS_LABELS = {
    "public": "全部可见",
    "private": "仅我可见",
    "login": "粉丝可见",
    "vip": "VIP可见",
}

_ARTICLE_TYPE_LABELS = {"original": "原创", "repost": "转载", "translated": "翻译"}

_DECLARATION_LABELS = {
    "none": "无声明",
    "ai_assisted": "部分内容由AI辅助生成",
    "network_curated": "内容来源网络，进行整合/再创作",
    "personal_opinion": "个人观点，仅供参考",
}

_TEMPLATE_LABELS = {
    "default": "默认模板",
    "simple": "简洁模板",
    "mogrow": "墨衍模板",
}

_PUBLISH_MODES = {"publish": "立即发布", "draft": "保存为草稿", "scheduled": "定时发布"}

def _download_cover(url: str, directory: Path) -> Path | None:
    if not _public_host(url):
        return None
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            with client.stream("GET", url, headers={"User-Agent": DEFAULT_USER_AGENT}) as response:
                if response.status_code != 200:
                    return None
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > 10 * 1024 * 1024:
                        return None
                    chunks.append(chunk)
        suffix = Path(httpx.URL(url).path).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}:
            suffix = ".png"
        path = directory / f"cover{suffix}"
        path.write_bytes(b"".join(chunks))
        return path
    except Exception:  # noqa: BLE001
        return None

def _parse_publish_at(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)

__all__ = [
    'annotations',
    'mimetypes',
    're',
    'tempfile',
    'time',
    'UTC',
    'datetime',
    'timedelta',
    'Path',
    'Any',
    'unquote',
    'urlparse',
    'httpx',
    'MarkdownIt',
    'PlatformAdapter',
    'PlatformError',
    'DEFAULT_USER_AGENT',
    'bind_session_identity',
    'has_repo_image_links',
    'http_client',
    'load_storage_state',
    'open_page',
    'safe_error',
    'session_configured',
    '_CSDN_BIZAPI',
    '_csdn_signed_headers',
    '_csdn_upload_image_bytes',
    '_CAPTCHA_HINTS',
    '_cookie_value',
    '_failure',
    '_key_fragments',
    '_norm',
    '_now',
    '_public_host',
    '_text_list',
    'process_content_images',
    'validate_outbound_url',
    '_PLATFORM_ID',
    '_API_LIST',
    '_EDITOR_URL',
    '_EDITOR_URL_WITH_ID',
    '_CORE_COLUMNS',
    '_ACCESS_LABELS',
    '_ARTICLE_TYPE_LABELS',
    '_DECLARATION_LABELS',
    '_TEMPLATE_LABELS',
    '_PUBLISH_MODES',
    '_download_cover',
    '_parse_publish_at',
]
