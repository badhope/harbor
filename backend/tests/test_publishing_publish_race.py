"""Regression tests for duplicate-publish races in the publishing routes."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.gateway.authz import AuthContext, Permissions
from app.gateway.routers import publishing
from app.gateway.routers.publishing import drafts as drafts_routes
from app.publishing import cnblogs
from harbor.config import paths as paths_module
from harbor.config.paths import Paths
from harbor.runtime.user_context import reset_current_user, set_current_user


class _AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Any) -> Response:
        user = SimpleNamespace(id="user-a", system_role="user")
        request.state.user = user
        request.state.auth = AuthContext(
            user=user,
            permissions=[Permissions.PUBLISHING_READ, Permissions.PUBLISHING_WRITE],
        )
        token = set_current_user(user)
        try:
            return await call_next(request)
        finally:
            reset_current_user(token)


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    yield


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(_AuthMiddleware)
    app.include_router(publishing.router)
    return app


def _verified_result(draft: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": True,
        "status": "verified",
        "post_id": f"post-{draft['id']}",
        "post_type": "article",
        "url": f"https://www.cnblogs.com/badhope/p/{draft['id']}.html",
        "edit_url": "",
        "draft": False,
        "published": True,
        "fields": {"title": draft.get("title", "")},
        "uploaded_images": [],
        "warnings": [],
        "verification": {"ok": True, "failures": []},
        "error": None,
    }


def _install_slow_first_persist(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[asyncio.Event, asyncio.Event, dict[str, int]]:
    """Block the first result-persistence call until the test releases it."""
    original_persist = drafts_routes._persist_publish_result
    persist_started = asyncio.Event()
    release_persist = asyncio.Event()
    counters = {"persist_calls": 0}

    async def slow_persist(*args: Any, **kwargs: Any) -> dict[str, Any]:
        counters["persist_calls"] += 1
        if counters["persist_calls"] == 1:
            persist_started.set()
            await release_persist.wait()
        return await original_persist(*args, **kwargs)

    monkeypatch.setattr(drafts_routes, "_persist_publish_result", slow_persist)
    return persist_started, release_persist, counters


def _install_fake_publisher(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    counters = {"attempts": 0}
    attempts_lock = threading.Lock()

    def fake_publish(draft: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
        del strict
        with attempts_lock:
            counters["attempts"] += 1
        return _verified_result(draft)

    monkeypatch.setattr(cnblogs, "publish_draft", fake_publish)
    return counters


async def _create_draft(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/api/publishing/drafts",
        json={"platform": "cnblogs", "title": "并发幂等测试", "summary": "摘要", "content_md": "正文"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_concurrent_single_publish_persists_under_the_same_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish_counters = _install_fake_publisher(monkeypatch)
    persist_started, release_persist, persist_counters = _install_slow_first_persist(monkeypatch)

    async def scenario() -> tuple[int, int, int, dict[str, Any]]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app()), base_url="http://test") as client:
            draft_id = await _create_draft(client)
            first_task = asyncio.create_task(client.post(f"/api/publishing/drafts/{draft_id}/publish"))
            await asyncio.wait_for(persist_started.wait(), timeout=5)
            second_task = asyncio.create_task(client.post(f"/api/publishing/drafts/{draft_id}/publish"))
            await asyncio.sleep(0.05)
            release_persist.set()
            first, second = await asyncio.gather(first_task, second_task)
        return first.status_code, second.status_code, publish_counters["attempts"], second.json()

    first_status, second_status, attempts, second_body = asyncio.run(scenario())
    assert attempts == 1
    assert persist_counters["persist_calls"] == 1
    assert first_status == 200
    assert second_status == 409
    assert "已经发布过" in str(second_body.get("detail"))


def test_batch_publish_rechecks_after_waiting_for_the_draft_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish_counters = _install_fake_publisher(monkeypatch)
    persist_started, release_persist, persist_counters = _install_slow_first_persist(monkeypatch)

    async def scenario() -> tuple[int, dict[str, Any], int]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app()), base_url="http://test") as client:
            draft_id = await _create_draft(client)
            first_task = asyncio.create_task(client.post(f"/api/publishing/drafts/{draft_id}/publish"))
            await asyncio.wait_for(persist_started.wait(), timeout=5)
            batch_task = asyncio.create_task(
                client.post(
                    "/api/publishing/drafts/batch",
                    json={"draft_ids": [draft_id], "action": "publish", "confirm": True},
                )
            )
            await asyncio.sleep(0.05)
            release_persist.set()
            first, batch = await asyncio.gather(first_task, batch_task)
            assert first.status_code == 200
            return batch.status_code, batch.json(), publish_counters["attempts"]

    batch_status, batch_body, attempts = asyncio.run(scenario())
    assert attempts == 1
    assert persist_counters["persist_calls"] == 1
    assert batch_status == 200
    assert batch_body["success"] == 0
    assert batch_body["failed"] == 1
    entry = batch_body["entries"][0]
    assert entry["status"] == "skipped"
    assert "已经发布过" in str(entry.get("error"))
