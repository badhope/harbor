"""Router and storage tests for the publishing workbench."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from app.gateway.authz import AuthContext, Permissions
from app.gateway.routers import publishing
from app.publishing import cnblogs
from harbor.config import paths as paths_module
from harbor.config.paths import Paths
from harbor.runtime.user_context import reset_current_user, set_current_user

_ALL_PERMISSIONS = [
    Permissions.PUBLISHING_READ,
    Permissions.PUBLISHING_WRITE,
]


class _StubAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Any) -> Response:
        user_id = request.headers.get("x-test-user", "user-a")
        user = SimpleNamespace(id=user_id, system_role="user")
        request.state.user = user
        permissions_header = request.headers.get("x-test-permissions")
        permissions = permissions_header.split(",") if permissions_header else list(_ALL_PERMISSIONS)
        request.state.auth = AuthContext(user=user, permissions=permissions)
        token = set_current_user(user)
        try:
            return await call_next(request)
        finally:
            reset_current_user(token)


def _build_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(_StubAuthMiddleware)
    app.include_router(publishing.router)
    return app


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    yield


@pytest.fixture
def client() -> TestClient:
    return TestClient(_build_app())


def _headers(user: str = "user-a", permissions: str | None = None) -> dict[str, str]:
    headers = {"x-test-user": user}
    if permissions is not None:
        headers["x-test-permissions"] = permissions
    return headers


def test_account_check_projects_safe_fields_and_redacts_host_paths(monkeypatch):
    monkeypatch.setattr(
        cnblogs,
        "run_cnblogs_command",
        lambda *args, **kwargs: (
            True,
            {
                "ok": True,
                "session_file": "/opt/harbor/backend/.harbor/cnblogs/session.json",
                "display_name": "badhope33834",
                "alias": "badhope",
                "blog_title": "badhope",
            },
            "",
        ),
    )
    status = cnblogs.check_account()
    assert status["authenticated"] is True
    assert status["blog_url"] == "https://www.cnblogs.com/badhope"
    assert "session_file" not in status

    monkeypatch.setattr(
        cnblogs,
        "run_cnblogs_command",
        lambda *args, **kwargs: (False, None, "error: /opt/harbor/backend/.harbor/cnblogs/session.json 不存在"),
    )
    failed = cnblogs.check_account()
    assert failed["authenticated"] is False
    assert failed["configured"] is False
    assert "/opt/harbor" not in (failed["error"] or "")


def test_draft_crud_revision_conflict_and_user_isolation(client: TestClient):
    created = client.post(
        "/api/publishing/drafts",
        json={"title": "第一篇稿件", "content_md": "正文", "tags": ["测试", "测试"]},
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["title"] == "第一篇稿件"
    assert draft["tags"] == ["测试"]
    assert draft["revision"] == 1

    listed = client.get("/api/publishing/drafts", headers=_headers())
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [draft["id"]]

    updated = client.put(
        f"/api/publishing/drafts/{draft['id']}",
        json={"title": "更新后的标题", "expected_revision": 1},
        headers=_headers(),
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2
    assert updated.json()["title"] == "更新后的标题"

    stale = client.put(
        f"/api/publishing/drafts/{draft['id']}",
        json={"title": "旧页面覆盖", "expected_revision": 1},
        headers=_headers(),
    )
    assert stale.status_code == 409

    assert client.get(f"/api/publishing/drafts/{draft['id']}", headers=_headers("user-b")).status_code == 404
    assert client.get("/api/publishing/drafts", headers=_headers("user-b")).json() == []

    assert client.delete(f"/api/publishing/drafts/{draft['id']}", headers=_headers()).status_code == 204
    assert client.get(f"/api/publishing/drafts/{draft['id']}", headers=_headers()).status_code == 404


def test_permission_boundary_blocks_read_only_writer(client: TestClient):
    response = client.post(
        "/api/publishing/drafts",
        json={"title": "无权限"},
        headers=_headers(permissions="publishing:read"),
    )
    assert response.status_code == 403


def test_publish_persists_record_and_verify_updates_it(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    created = client.post(
        "/api/publishing/drafts",
        json={"title": "发布测试", "content_md": "正文内容", "summary": "摘要", "slug": "publish-test"},
        headers=_headers(),
    )
    draft = created.json()
    calls: list[tuple[str, bool]] = []

    def fake_publish(saved_draft: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
        calls.append((saved_draft["id"], strict))
        return {
            "ok": True,
            "status": "verified",
            "post_id": "12345678",
            "post_type": "article",
            "url": "https://www.cnblogs.com/badhope/p/12345678.html",
            "edit_url": "https://i.cnblogs.com/articles/edit;postId=12345678",
            "draft": False,
            "published": True,
            "fields": {"title": "发布测试"},
            "uploaded_images": [],
            "warnings": [],
            "verification": {"ok": True, "failures": []},
            "error": None,
        }

    monkeypatch.setattr(cnblogs, "publish_draft", fake_publish)
    published = client.post(
        f"/api/publishing/drafts/{draft['id']}/publish",
        json={"strict": True},
        headers=_headers(),
    )
    assert published.status_code == 200, published.text
    record = published.json()
    assert record["status"] == "verified"
    assert record["post_id"] == "12345678"
    assert calls == [(draft["id"], True)]

    listed = client.get("/api/publishing/publications", headers=_headers())
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["publications"]] == [record["id"]]

    monkeypatch.setattr(
        cnblogs,
        "verify_publication",
        lambda saved: {
            "ok": False,
            "status": "verification_failed",
            "verification": {"ok": False, "failures": ["公开页 404"]},
            "error": "公开页 404",
            "verified_at": "2026-12-24T12:00:00Z",
        },
    )
    verified = client.post(
        f"/api/publishing/publications/{record['id']}/verify",
        headers=_headers(),
    )
    assert verified.status_code == 200
    body = verified.json()
    assert body["status"] == "verification_failed"
    assert body["verified_at"] == "2026-12-24T12:00:00Z"


def test_failed_publish_is_recorded_without_retry(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    created = client.post("/api/publishing/drafts", json={"title": "失败测试", "content_md": "正文"}, headers=_headers())
    draft = created.json()
    attempts = 0

    def failing_publish(saved_draft: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        return {
            "ok": False,
            "status": "failed",
            "post_id": None,
            "post_type": "article",
            "url": "",
            "edit_url": "",
            "draft": False,
            "published": False,
            "fields": {},
            "uploaded_images": [],
            "warnings": [],
            "verification": None,
            "error": "文章缺少 summary",
        }

    monkeypatch.setattr(cnblogs, "publish_draft", failing_publish)
    response = client.post(f"/api/publishing/drafts/{draft['id']}/publish", headers=_headers())
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["error"] == "文章缺少 summary"
    assert attempts == 1


def test_platform_options_projects_fields_and_rejects_unknown_platform(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        cnblogs,
        "get_options",
        lambda: {
            "collections": [{"id": 1, "title": "Agent", "path": "", "parent_id": None, "is_leaf": True}],
            "article_categories": [],
            "post_categories": [{"id": 2, "title": "AI", "path": "AI", "parent_id": None, "is_leaf": True}],
            "site_categories": [{"id": 3, "title": "人工智能", "path": "人工智能", "parent_id": 0, "is_leaf": True}],
        },
    )
    response = client.get("/api/publishing/platforms/cnblogs/options", headers=_headers())
    assert response.status_code == 200
    assert response.json()["collections"][0]["title"] == "Agent"
    assert response.json()["site_categories"][0]["id"] == 3
    assert client.get("/api/publishing/platforms/unknown/options", headers=_headers()).status_code == 404
