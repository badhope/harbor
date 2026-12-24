"""Tests for multi-platform publishing adapters, credentials and content profile."""

from __future__ import annotations

import json
import stat
import threading
from pathlib import Path
from socketserver import ThreadingMixIn
from types import SimpleNamespace
from typing import Any
from xmlrpc.server import SimpleXMLRPCRequestHandler, SimpleXMLRPCServer

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from app.gateway.authz import AuthContext, Permissions
from app.gateway.routers import publishing
from app.publishing import cnblogs, credentials, registry
from app.publishing.adapters import metaweblog as metaweblog_adapter
from app.publishing.adapters.base import PlatformError
from app.publishing.store import publishing_user_root
from harbor.community.publishing.tools import publishing_profile_tool
from harbor.config import paths as paths_module
from harbor.config.paths import Paths
from harbor.runtime.user_context import reset_current_user, set_current_user

_ALL_PERMISSIONS = [Permissions.PUBLISHING_READ, Permissions.PUBLISHING_WRITE]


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


class _XmlRpcHandler(SimpleXMLRPCRequestHandler):
    rpc_paths = ("/RPC2",)


class _XmlRpcServer(ThreadingMixIn, SimpleXMLRPCServer):
    daemon_threads = True
    allow_reuse_address = True


@pytest.fixture
def fake_blog(monkeypatch: pytest.MonkeyPatch):
    state: dict[str, Any] = {
        "username": "admin",
        "password": "app-password",
        "posts": {},
        "next_id": 1,
        "calls": [],
    }

    def _check(username: str, password: str) -> None:
        if username != state["username"] or password != state["password"]:
            raise ValueError("用户名或应用密码错误")

    def get_users_blogs(appkey: str, username: str, password: str):
        state["calls"].append(("getUsersBlogs", username))
        try:
            _check(username, password)
        except ValueError as exc:
            raise ConnectionError(str(exc)) from None
        return [{"blogid": "blog-1", "blogName": "我的自建博客", "url": "https://blog.example.com"}]

    def new_post(blogid: str, username: str, password: str, struct: dict[str, Any], publish: bool):
        state["calls"].append(("newPost", dict(struct), publish))
        _check(username, password)
        post_id = str(state["next_id"])
        state["next_id"] += 1
        state["posts"][post_id] = {
            "postid": post_id,
            "title": struct.get("title", ""),
            "description": struct.get("description", ""),
            "mt_keywords": struct.get("mt_keywords", ""),
            "categories": struct.get("categories", []),
            "publish": publish,
            "link": f"https://blog.example.com/archives/{post_id}",
        }
        return post_id

    def get_post(postid: str, username: str, password: str):
        state["calls"].append(("getPost", str(postid)))
        _check(username, password)
        post = state["posts"].get(str(postid))
        if post is None:
            raise LookupError("文章不存在")
        return post

    def get_categories(blogid: str, username: str, password: str):
        _check(username, password)
        return [{"categoryId": "tech", "categoryName": "技术"}, {"categoryId": "life", "categoryName": "生活"}]

    server = _XmlRpcServer(("127.0.0.1", 0), requestHandler=_XmlRpcHandler, logRequests=False)
    server.register_function(get_users_blogs, "blogger.getUsersBlogs")
    server.register_function(new_post, "metaWeblog.newPost")
    server.register_function(get_post, "metaWeblog.getPost")
    server.register_function(get_categories, "metaWeblog.getCategories")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.socket.getsockname()[1]
    monkeypatch.setenv("HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS", "1")
    try:
        yield {"endpoint": f"http://127.0.0.1:{port}/RPC2", "state": state}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _metaweblog_draft(**overrides: Any) -> dict[str, Any]:
    draft = {
        "platform": "metaweblog",
        "title": "自建博客测试文章",
        "content_md": "# 小标题\n\n正文 **加粗** 内容。",
        "summary": "这是一段摘要",
        "slug": "selfhosted-test",
        "tags": ["Python", "自动化"],
        "categories": ["技术"],
        "collections": [],
        "access": "public",
        "type": "article",
        "publish_at": None,
    }
    draft.update(overrides)
    return draft


def test_registry_lists_only_implemented_adapters_and_validates_endpoint(monkeypatch: pytest.MonkeyPatch):
    ids = registry.platform_ids()
    assert ids == ["cnblogs", "metaweblog"]
    assert {entry["id"] for entry in registry.platform_catalog()} == {"cnblogs", "metaweblog"}
    with pytest.raises(PlatformError):
        registry.get_adapter("unknown")

    monkeypatch.delenv("HARBOR_PUBLISHING_ALLOW_PRIVATE_ENDPOINTS", raising=False)
    for bad in (
        "",
        "ftp://blog.example.com/xmlrpc.php",
        "https://user:pass@blog.example.com/xmlrpc.php",
        "http://127.0.0.1:8080/xmlrpc.php",
        "http://localhost:8080/xmlrpc.php",
    ):
        with pytest.raises(PlatformError):
            metaweblog_adapter.validate_endpoint(bad)


def test_metaweblog_credentials_are_encrypted_and_removable(fake_blog):
    user = "user-a"
    adapter = registry.get_adapter("metaweblog")
    status = adapter.save_credentials(
        user,
        {"endpoint": fake_blog["endpoint"], "username": "admin", "password": "app-password"},
    )
    assert status["authenticated"] is True
    assert status["configured"] is True
    assert status["blog_title"] == "我的自建博客"
    assert status["display_name"] == "admin"
    assert "app-password" not in json.dumps(status, ensure_ascii=False)

    path = publishing_user_root(user) / "credentials" / "metaweblog.json"
    raw = path.read_text(encoding="utf-8")
    assert "app-password" not in raw
    assert "fernet:v2:" in raw
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert credentials.load_metaweblog_credentials(user)["password"] == "app-password"
    assert registry.get_adapter("metaweblog").check_account("user-b")["configured"] is False

    adapter.delete_credentials(user)
    assert credentials.metaweblog_credentials_meta(user) is None
    assert adapter.check_account(user)["configured"] is False


def test_metaweblog_publish_verify_options_and_strict_preflight(fake_blog):
    user = "user-a"
    adapter = registry.get_adapter("metaweblog")
    adapter.save_credentials(
        user,
        {"endpoint": fake_blog["endpoint"], "username": "admin", "password": "app-password"},
    )
    options = adapter.get_options(user)
    assert [item["title"] for item in options["article_categories"]] == ["技术", "生活"]

    draft = _metaweblog_draft()
    preflight = adapter.preflight(draft, user, strict=True)
    assert preflight["ok"] is True

    result = adapter.publish(draft, user, strict=True)
    assert result["ok"] is True
    assert result["status"] == "verified"
    assert result["post_id"] == "1"
    assert result["url"] == "https://blog.example.com/archives/1"
    assert result["verification"]["ok"] is True
    stored = fake_blog["state"]["posts"]["1"]
    assert "<h1>小标题</h1>" in stored["description"]
    assert "<strong>加粗</strong>" in stored["description"]
    assert stored["mt_keywords"] == "Python, 自动化"
    assert stored["categories"] == ["技术"]
    assert stored["publish"] is True

    publication = {
        "platform": "metaweblog",
        "post_id": "1",
        "title": "自建博客测试文章",
    }
    verified = adapter.verify(publication, user)
    assert verified["status"] == "verified"
    assert verified["verification"]["ok"] is True

    fake_blog["state"]["posts"]["1"]["title"] = "被篡改的标题"
    failed = adapter.verify(publication, user)
    assert failed["status"] == "verification_failed"
    assert failed["error"] == "标题与发布时不一致"

    bad = adapter.preflight(_metaweblog_draft(summary="", tags=[]), user, strict=True)
    assert bad["ok"] is False
    assert "摘要 summary" in bad["errors"]
    assert "标签 tags" in bad["errors"]
    calls_before = len(fake_blog["state"]["calls"])
    refused = adapter.publish(_metaweblog_draft(content_md=""), user, strict=True)
    assert refused["status"] == "failed"
    assert "正文 content_md" in refused["error"]
    assert len(fake_blog["state"]["calls"]) == calls_before


def test_metaweblog_router_credentials_publish_and_verify(fake_blog, client: TestClient):
    platform_list = client.get("/api/publishing/platforms", headers=_headers())
    assert [item["id"] for item in platform_list.json()] == ["cnblogs", "metaweblog"]

    bad = client.put(
        "/api/publishing/platforms/cnblogs/credentials",
        json={"endpoint": fake_blog["endpoint"], "username": "admin", "password": "app-password"},
        headers=_headers(),
    )
    assert bad.status_code == 404

    saved = client.put(
        "/api/publishing/platforms/metaweblog/credentials",
        json={"endpoint": fake_blog["endpoint"], "username": "admin", "password": "app-password"},
        headers=_headers(),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["authenticated"] is True

    wrong = client.put(
        "/api/publishing/platforms/metaweblog/credentials",
        json={"endpoint": fake_blog["endpoint"], "username": "admin", "password": "wrong-password"},
        headers=_headers(),
    )
    assert wrong.status_code == 200
    assert wrong.json()["configured"] is True
    assert wrong.json()["authenticated"] is False
    # restore the right password
    client.put(
        "/api/publishing/platforms/metaweblog/credentials",
        json={"endpoint": fake_blog["endpoint"], "username": "admin", "password": "app-password"},
        headers=_headers(),
    )

    accounts = client.get("/api/publishing/accounts", headers=_headers())
    assert accounts.status_code == 200
    by_id = {item["platform"]: item for item in accounts.json()}
    assert by_id["metaweblog"]["authenticated"] is True
    assert by_id["metaweblog"]["endpoint"] == fake_blog["endpoint"]
    assert "password" not in json.dumps(by_id["metaweblog"])

    options = client.get("/api/publishing/platforms/metaweblog/options", headers=_headers())
    assert options.status_code == 200
    assert [item["title"] for item in options.json()["article_categories"]] == ["技术", "生活"]

    created = client.post(
        "/api/publishing/drafts",
        json={**_metaweblog_draft(), "title": "通过工作台发布", "content_md": "正文内容", "tags": ["Python"], "summary": "摘要"},
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["platform"] == "metaweblog"

    preflight = client.post(
        f"/api/publishing/drafts/{draft['id']}/preflight",
        json={"strict": True},
        headers=_headers(),
    )
    assert preflight.status_code == 200
    assert preflight.json()["ok"] is True

    published = client.post(
        f"/api/publishing/drafts/{draft['id']}/publish",
        json={"strict": True},
        headers=_headers(),
    )
    assert published.status_code == 200, published.text
    record = published.json()
    assert record["platform"] == "metaweblog"
    assert record["platform_name"] == "自建博客"
    assert record["status"] == "verified"
    assert record["post_id"] == "1"

    verified = client.post(
        f"/api/publishing/publications/{record['id']}/verify",
        headers=_headers(),
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "verified"

    assert (
        client.put(
            "/api/publishing/platforms/metaweblog/credentials",
            json={"endpoint": "http://127.0.0.1:1/RPC2", "username": "admin", "password": "x"},
            headers=_headers(permissions="publishing:read"),
        ).status_code
        == 403
    )
    assert client.delete("/api/publishing/platforms/metaweblog/credentials", headers=_headers()).status_code == 204
    after_delete = {item["platform"]: item for item in client.get("/api/publishing/accounts", headers=_headers()).json()}
    assert after_delete["metaweblog"]["configured"] is False


def test_profile_api_preflight_and_agent_tool(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    initial = client.get("/api/publishing/profile", headers=_headers())
    assert initial.status_code == 200
    assert initial.json()["taboos"] == []
    assert initial.json()["updated_at"] is None

    saved = client.put(
        "/api/publishing/profile",
        json={
            "voice": "第一人称，克制，不喊口号",
            "taboos": ["免费模型池", "自推"],
            "signature_tags": ["Harbor", "工程实践"],
            "extra_rules": "标题不要用问句。",
        },
        headers=_headers(),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["taboos"] == ["免费模型池", "自推"]
    assert saved.json()["updated_at"]

    isolated = client.get("/api/publishing/profile", headers=_headers("user-b"))
    assert isolated.json()["voice"] == ""
    assert client.put(
        "/api/publishing/profile",
        json={"taboos": ["x"]},
        headers=_headers(permissions="publishing:read"),
    ).status_code == 403

    invalid = client.put(
        "/api/publishing/profile",
        json={"taboos": ["x" * 81]},
        headers=_headers(),
    )
    assert invalid.status_code == 422

    # The agent tool reads the exact same per-user file.
    runtime = SimpleNamespace(context={"user_id": "user-a"}, config={}, server_info=None)
    payload = json.loads(publishing_profile_tool.func(runtime))
    assert payload["ok"] is True
    assert payload["voice"] == "第一人称，克制，不喊口号"
    assert payload["taboos"] == ["免费模型池", "自推"]

    monkeypatch.setattr(
        cnblogs,
        "preflight_draft",
        lambda saved_draft, *, strict=True: {"ok": True, "errors": [], "warnings": [], "error": None},
    )
    created = client.post(
        "/api/publishing/drafts",
        json={
            "title": "一次免费模型池体验",
            "content_md": "正文讲免费模型池，内容合规。",
            "summary": "摘要",
            "slug": "profile-check",
            "tags": ["Python"],
        },
        headers=_headers(),
    )
    draft = created.json()
    checked = client.post(
        f"/api/publishing/drafts/{draft['id']}/preflight",
        json={"strict": True},
        headers=_headers(),
    )
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert body["ok"] is False
    assert "内容画像禁区「免费模型池」出现在稿件中" in body["errors"]
    assert any("内容画像建议标签" in warning for warning in body["warnings"])
    assert body["error"] and "内容画像禁区" in body["error"]
    assert client.get("/api/publishing/publications", headers=_headers()).json()["publications"] == []


def test_legacy_drafts_without_platform_default_to_cnblogs(client: TestClient):
    created = client.post("/api/publishing/drafts", json={"title": "旧草稿"}, headers=_headers())
    draft_id = created.json()["id"]
    path = publishing_user_root("user-a") / "drafts" / f"{draft_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("platform", None)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    loaded = client.get(f"/api/publishing/drafts/{draft_id}", headers=_headers())
    assert loaded.status_code == 200
    assert loaded.json()["platform"] == "cnblogs"
    listed = client.get("/api/publishing/drafts", headers=_headers()).json()
    assert listed[0]["platform"] == "cnblogs"
