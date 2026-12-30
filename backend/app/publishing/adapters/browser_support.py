"""Shared browser-session support for browser-driven publishing adapters.

The CNBlogs adapter talks to an HTTP API with a saved cookie session. CSDN and
Juejin drive the real editor UI, so they open Chromium with a Playwright storage
state stored under ``$HARBOR_HOME/<platform>/session.json`` (mode 600). A
session is exported from a logged-in browser once; every adapter call loads it,
and successful calls write refreshed cookies back to the same file.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import httpx
from httpx_retries import Retry, RetryTransport

from app.publishing.adapters.base import PlatformError
from app.publishing.jsonio import write_json
from harbor.config.paths import get_paths

DEFAULT_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
_BROWSER_ARGS = ["--disable-blink-features=AutomationControlled", "--no-sandbox"]
_HIDDEN_SCRIPT = "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"


_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
_ACCOUNT_ALIAS: ContextVar[str | None] = ContextVar("harbor_publishing_account_alias", default=None)


def normalize_alias(alias: str | None) -> str | None:
    value = str(alias or "").strip()
    if not value:
        return None
    if not _ALIAS_RE.fullmatch(value):
        raise ValueError("account_alias 只能包含字母、数字、下划线和短横线，且不超过 40 个字符")
    return value


@contextmanager
def use_account_alias(alias: str | None) -> Iterator[None]:
    token = _ACCOUNT_ALIAS.set(normalize_alias(alias))
    try:
        yield
    finally:
        _ACCOUNT_ALIAS.reset(token)


def active_account_alias() -> str | None:
    return _ACCOUNT_ALIAS.get()


def session_file(platform: str, alias: str | None = None) -> Path:
    resolved = normalize_alias(alias if alias is not None else _ACCOUNT_ALIAS.get())
    base = get_paths().base_dir / platform
    if resolved:
        return base / "accounts" / f"{resolved}.json"
    return base / "session.json"


def save_storage_state(platform: str, state: dict[str, Any], alias: str | None = None) -> dict[str, Any]:
    """Persist a validated Playwright storage state and clear stale identity binding."""
    if not isinstance(state, dict):
        raise ValueError("会话文件必须是 JSON 对象")
    cookies = state.get("cookies")
    if not isinstance(cookies, list) or not cookies or not all(isinstance(item, dict) for item in cookies):
        raise ValueError("会话文件缺少 cookies 列表")
    if len(cookies) > 500:
        raise ValueError("会话 cookies 数量过多")
    origins = state.get("origins")
    if origins is not None and (not isinstance(origins, list) or not all(isinstance(item, dict) for item in origins)):
        raise ValueError("会话 origins 必须是数组")
    cleaned = {"cookies": cookies, "origins": origins or []}
    path = session_file(platform, alias)
    write_json(path, cleaned, mode=0o600, dir_mode=0o700)
    try:
        identity_file(platform, alias).unlink()
    except FileNotFoundError:
        pass
    return cleaned


def delete_storage_state(platform: str, alias: str | None = None) -> bool:
    removed = False
    for path in (session_file(platform, alias), identity_file(platform, alias)):
        try:
            path.unlink()
            removed = True
        except FileNotFoundError:
            pass
    return removed


def load_storage_state(platform: str, alias: str | None = None) -> dict[str, Any] | None:
    path = session_file(platform, alias)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("cookies"), list):
        return None
    if not data["cookies"]:
        return None
    return data


def session_configured(platform: str, alias: str | None = None) -> bool:
    return load_storage_state(platform, alias) is not None
def identity_file(platform: str, alias: str | None = None) -> Path:
    """Sidecar file binding a saved browser session to one platform account."""
    return session_file(platform, alias).with_suffix(".identity.json")


def load_session_identity(platform: str, alias: str | None = None) -> dict[str, str] | None:
    path = identity_file(platform, alias)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data:
        return None
    return {str(key): str(value).strip() for key, value in data.items() if str(value or "").strip()}


def bind_session_identity(platform: str, identity: dict[str, Any], *, alias: str | None = None) -> dict[str, Any]:
    """Bind the first observed account identity, then reject a different account.

    Inspired by social-auto-upload's storage_state + identity sidecar pattern
    (ideas only; reimplemented for Harbor's per-platform session files).
    A missing sidecar is created silently for existing sessions; once bound,
    a changed account id/username is returned as a mismatch without overwriting
    the original binding.
    """
    observed = {str(key): str(value).strip() for key, value in identity.items() if str(value or "").strip()}
    if not observed:
        return {"ok": True, "mismatch": False, "identity": None}
    current = load_session_identity(platform, alias)
    if current is None:
        write_json(identity_file(platform, alias), observed, mode=0o600)
        return {"ok": True, "mismatch": False, "identity": observed, "created": True}
    changed = [key for key, value in observed.items() if key in current and current[key] != value]
    if changed:
        return {
            "ok": False,
            "mismatch": True,
            "identity": current,
            "actual": observed,
            "changed_keys": changed,
        }
    merged = {**current, **{key: value for key, value in observed.items() if key not in current}}
    if merged != current:
        write_json(identity_file(platform, alias), merged, mode=0o600)
    return {"ok": True, "mismatch": False, "identity": merged}


def _playwright_chromium_revisions() -> list[str]:
    """Return chromium revisions bundled with the installed Playwright driver."""
    revisions: list[str] = []
    try:
        import playwright

        manifest = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for browser in data.get("browsers", []):
            if browser.get("name") in {"chromium", "chromium-headless-shell"}:
                revision = str(browser.get("revision") or "").strip()
                if revision and revision not in revisions:
                    revisions.append(revision)
    except Exception:  # noqa: BLE001
        pass
    return revisions


def find_chromium_executable() -> str | None:
    """Locate an installed Chromium binary for Playwright on servers/dev boxes."""
    override = (os.getenv("HARBOR_PUBLISHING_BROWSER_EXECUTABLE") or "").strip()
    if override and Path(override).exists():
        return override
    roots = [
        Path.home() / ".cache" / "ms-playwright",
        Path("/root/.cache/ms-playwright"),
        Path("/opt/vm/preinstall/ms-playwright"),
    ]
    existing_roots: list[Path] = []
    for root in roots:
        try:
            if root.is_dir():
                existing_roots.append(root)
        except PermissionError:
            continue

    def search(revisions: list[str]) -> str | None:
        for revision in revisions:
            for root in existing_roots:
                for pattern in (
                    f"chromium_headless_shell-{revision}/chrome-headless-shell-linux64/chrome-headless-shell",
                    f"chromium-{revision}/chrome-linux*/chrome",
                ):
                    for candidate in root.glob(pattern):
                        try:
                            if candidate.exists():
                                return str(candidate)
                        except PermissionError:
                            continue
        return None

    exact = _playwright_chromium_revisions()
    found = search(exact) if exact else None
    if found:
        return found
    candidates: list[Path] = []
    for root in existing_roots:
        try:
            candidates.extend(root.glob("chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
            candidates.extend(root.glob("chromium-*/chrome-linux*/chrome"))
        except PermissionError:
            continue
    existing = sorted((p for p in candidates if p.exists()), reverse=True)
    if existing:
        return str(existing[0])
    for fixed in ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"):
        if Path(fixed).exists():
            return fixed
    return None


_HTTP_RETRY_STATUSES = frozenset({429, 502, 503, 504})


def _http_retry_transport(transport: httpx.BaseTransport | None = None) -> RetryTransport:
    """Retry only idempotent reads; publishing writes stay single-shot."""
    return RetryTransport(
        transport=transport,
        retry=Retry(
            total=2,
            allowed_methods={"GET", "HEAD"},
            status_forcelist=_HTTP_RETRY_STATUSES,
            backoff_factor=0.25,
            respect_retry_after_header=True,
            max_backoff_wait=2.0,
        )
    )


def http_client(platform: str, *, referer: str, timeout: float = 25.0) -> httpx.Client:
    state = load_storage_state(platform)
    if state is None:
        raise PlatformError(f"{platform} 尚未保存登录会话")
    cookies = {str(cookie.get("name")): str(cookie.get("value") or "") for cookie in state["cookies"] if cookie.get("name")}
    return httpx.Client(
        cookies=cookies,
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": referer,
            "Accept": "application/json, text/plain, */*",
        },
        timeout=timeout,
        follow_redirects=True,
        transport=_http_retry_transport(),
    )


@contextmanager
def open_page(
    platform: str,
    *,
    viewport: dict[str, int] | None = None,
    timeout_ms: int = 60000,
) -> Iterator[Any]:
    """Yield a Playwright page backed by the platform's saved session."""
    state = load_storage_state(platform)
    if state is None:
        raise PlatformError(f"未找到 {platform} 登录会话，请先从已登录浏览器导出会话")
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        raise PlatformError("服务器尚未安装 Playwright，无法驱动浏览器发布") from exc

    executable = find_chromium_executable()
    launch_kwargs: dict[str, Any] = {"headless": True, "args": _BROWSER_ARGS}
    if executable:
        launch_kwargs["executable_path"] = executable
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            storage_state=state,
            ignore_https_errors=True,
            user_agent=DEFAULT_USER_AGENT,
            locale="zh-CN",
            viewport=viewport or {"width": 1440, "height": 1000},
        )
        context.add_init_script(_HIDDEN_SCRIPT)
        page = context.new_page()
        page.set_default_timeout(timeout_ms)
        try:
            yield page
        finally:
            try:
                fresh = context.storage_state()
                write_json(session_file(platform), fresh)
            except Exception:  # noqa: BLE001 - persisting refreshed cookies must not fail a publish
                pass
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass


def safe_error(exc: BaseException, fallback: str = "浏览器操作失败") -> str:
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else fallback
    if len(message) > 240:
        message = message[:240] + "…"
    return message or fallback


def has_repo_image_links(text: str) -> list[str]:
    """Return forbidden repository-hosted image links found in Markdown/HTML."""
    import re

    lower = (text or "").lower()
    hits: list[str] = []
    for host in ("raw.githubusercontent.com", "gist.githubusercontent.com", "raw.gitcode.com"):
        if host in lower:
            hits.append(host)
    if re.search(r"(?:gitee\.com|gitcode\.com)/[^\s)\"']+/(?:raw|blob)/", lower):
        hits.append("gitee/gitcode raw")
    return hits
