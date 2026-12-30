# ruff: noqa: F401
"""Juejin (稀土掘金) adapter for Harbor's publishing workbench.

Account discovery and draft creation use Juejin's own web APIs with the saved
browser session. Final publication goes through the real draft editor publish
panel, because the publish endpoint is not usable from the outside. Every
critical panel setting (category, tags, cover, summary) is read back before
submitting; a failed setup deletes the temporary draft instead of leaving junk.
"""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx

from app.publishing.adapters.base import PlatformAdapter, PlatformError
from app.publishing.adapters.browser_support import (
    DEFAULT_USER_AGENT,
    bind_session_identity,
    has_repo_image_links,
    http_client,
    open_page,
    safe_error,
    session_configured,
)
from app.publishing.adapters.juejin_api import _juejin_upload_image_bytes
from app.publishing.adapters.utils import (
    CAPTCHA_HINTS as _CAPTCHA_HINTS,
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

_PLATFORM_ID = "juejin"

_API = "https://api.juejin.cn"

_AID = "2608"

_HOME = "https://juejin.cn/"

_CATEGORY_ALIASES = {
    "ai编程": "AI 编程",
    "ai 编程": "AI 编程",
    "android": "Android",
    "安卓": "Android",
    "ios": "iOS",
    "ai": "人工智能",
    "大模型": "人工智能",
    "后端": "后端",
    "前端": "前端",
    "客户端": "客户端",
    "人工智能": "人工智能",
    "开发工具": "开发工具",
    "代码人生": "代码人生",
    "阅读": "阅读",
}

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

def _category_map() -> dict[str, str]:
    """Return {canonical display name: category_id} from Juejin's live API."""
    try:
        response = http_client(_PLATFORM_ID, referer=_HOME).get(f"{_API}/tag_api/v1/query_category_briefs?aid={_AID}")
        payload = response.json() if response.status_code == 200 else {}
        rows = payload.get("data") or []
        if isinstance(rows, list):
            mapping = {str(row.get("category_name") or "").strip(): str(row.get("category_id") or "") for row in rows if row.get("category_name") and row.get("category_id")}
            if mapping:
                return mapping
    except Exception:  # noqa: BLE001
        pass
    # Fallback pinned to the 2026-12 live API; get_options refreshes dynamically.
    return {
        "AI 编程": "7717586684593831946",
        "后端": "6809637769959178254",
        "前端": "6809637767543259144",
        "Android": "6809635626879549454",
        "客户端": "7717904997152718898",
        "iOS": "6809635626661445640",
        "人工智能": "6809637773935378440",
        "开发工具": "6809637771511070734",
        "代码人生": "6809637776263217160",
        "阅读": "6809637772874219534",
    }

def _canonical_category(name: str, categories: dict[str, str]) -> str:
    raw = (name or "").strip()
    if raw in categories:
        return raw
    alias = _CATEGORY_ALIASES.get(raw.casefold()) or _CATEGORY_ALIASES.get(raw.casefold().replace(" ", ""))
    if alias and alias in categories:
        return alias
    for display in categories:
        if display.casefold() == raw.casefold():
            return display
    return ""

__all__ = [
    'annotations',
    're',
    'tempfile',
    'time',
    'Path',
    'Any',
    'unquote',
    'urlparse',
    'httpx',
    'PlatformAdapter',
    'PlatformError',
    'DEFAULT_USER_AGENT',
    'bind_session_identity',
    'has_repo_image_links',
    'http_client',
    'open_page',
    'safe_error',
    'session_configured',
    '_juejin_upload_image_bytes',
    '_CAPTCHA_HINTS',
    '_failure',
    '_key_fragments',
    '_norm',
    '_now',
    '_public_host',
    '_text_list',
    'process_content_images',
    'validate_outbound_url',
    '_PLATFORM_ID',
    '_API',
    '_AID',
    '_HOME',
    '_CATEGORY_ALIASES',
    '_download_cover',
    '_category_map',
    '_canonical_category',
]
