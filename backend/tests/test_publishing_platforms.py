"""Tests for multi-platform publishing adapters, credentials and content profile."""

from __future__ import annotations

import json
import stat
import threading
import xmlrpc.client
from pathlib import Path
from socketserver import ThreadingMixIn
from types import SimpleNamespace
from typing import Any
from xmlrpc.server import SimpleXMLRPCRequestHandler, SimpleXMLRPCServer

import httpx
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
        "media": {},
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

    def new_media(blogid: str, username: str, password: str, struct: dict[str, Any]):
        state["calls"].append(("newMediaObject", blogid, struct.get("name")))
        _check(username, password)
        name = str(struct.get("name") or "image.png")
        bits = struct.get("bits")
        state["media"][name] = bytes(bits.data) if isinstance(bits, xmlrpc.client.Binary) else bytes(bits or b"")
        return {"url": f"https://blog.example.com/wp-content/uploads/{name}"}

    server = _XmlRpcServer(("127.0.0.1", 0), requestHandler=_XmlRpcHandler, logRequests=False)
    server.register_function(get_users_blogs, "blogger.getUsersBlogs")
    server.register_function(new_post, "metaWeblog.newPost")
    server.register_function(get_post, "metaWeblog.getPost")
    server.register_function(get_categories, "metaWeblog.getCategories")
    server.register_function(new_media, "metaWeblog.newMediaObject")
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
    assert ids == ["cnblogs", "csdn", "juejin", "metaweblog"]
    assert {entry["id"] for entry in registry.platform_catalog()} == {"cnblogs", "csdn", "juejin", "metaweblog"}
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

    draft_with_options = _metaweblog_draft(
        title="自建博客状态与定时测试",
        publish_at="2026-12-26T01:00:00Z",
        access="public",
        platform_settings={"metaweblog_post_status": "draft"},
    )
    assert adapter.preflight(draft_with_options, user, strict=True)["ok"] is True
    draft_result = adapter.publish(draft_with_options, user, strict=True)
    assert draft_result["ok"] is True
    assert draft_result["status"] == "verified"
    assert draft_result["draft"] is True
    assert draft_result["published"] is False
    assert draft_result["fields"]["post_status"] == "draft"
    assert draft_result["fields"]["publish_at"] == "2026-12-26T01:00:00Z"
    stored_draft = fake_blog["state"]["posts"][draft_result["post_id"]]
    assert stored_draft["publish"] is False
    new_post_calls = [call for call in fake_blog["state"]["calls"] if call[0] == "newPost"]
    latest_struct = new_post_calls[-1][1]
    assert "dateCreated" in latest_struct
    assert str(latest_struct["dateCreated"]).startswith("20261226T01:00:00")

    bad_status = adapter.preflight(
        _metaweblog_draft(platform_settings={"metaweblog_post_status": "scheduled"}),
        user,
        strict=True,
    )
    assert bad_status["ok"] is False
    assert any("发布状态" in item for item in bad_status["errors"])
    bad_time = adapter.preflight(_metaweblog_draft(publish_at="not-a-time"), user, strict=True)
    assert bad_time["ok"] is False
    assert any("ISO 8601" in item for item in bad_time["errors"])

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
    assert [item["id"] for item in platform_list.json()] == ["cnblogs", "csdn", "juejin", "metaweblog"]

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
    assert (
        client.put(
            "/api/publishing/profile",
            json={"taboos": ["x"]},
            headers=_headers(permissions="publishing:read"),
        ).status_code
        == 403
    )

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


def test_csdn_and_juejin_preflight_validate_platform_rules(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from app.publishing.adapters import csdn as csdn_adapter
    from app.publishing.adapters import juejin as juejin_adapter

    cover = tmp_path / "cover.png"
    cover.write_bytes(b"fake-image")
    monkeypatch.setattr(csdn_adapter.publish, "session_configured", lambda _platform: True)
    monkeypatch.setattr(juejin_adapter.publish, "session_configured", lambda _platform: True)
    monkeypatch.setattr(
        juejin_adapter.publish,
        "_category_map",
        lambda: {"后端": "1", "AI 编程": "2", "人工智能": "3"},
    )

    csdn = registry.get_adapter("csdn")
    good_csdn = {
        "platform": "csdn",
        "title": "CSDN 发布前检查测试",
        "content_md": "# 小标题\n\n" + "这是一段可复现的正文内容，包含足够的说明与步骤。" * 80,
        "summary": "这是一段合格的 CSDN 摘要，用于校验发布前检查。",
        "tags": ["AI Agent 工程化", "Python", "自动化", "DevOps", "开源", "后端"],
        "categories": ["AI Agent 工程化"],
        "featured_image": str(cover),
        "access": "public",
        "type": "article",
    }
    assert csdn.preflight(good_csdn, "u", strict=True)["ok"] is True
    bad_csdn = csdn.preflight({**good_csdn, "tags": ["Python"], "categories": [], "summary": ""}, "u", strict=True)
    assert bad_csdn["ok"] is False
    assert any("标签数量" in item for item in bad_csdn["errors"])
    assert any("摘要" in item for item in bad_csdn["errors"])
    assert any("分类专栏" in item for item in bad_csdn["errors"])
    repo_link = csdn.preflight({**good_csdn, "content_md": "![x](https://raw.githubusercontent.com/a/b/main/x.png)"}, "u")
    assert repo_link["ok"] is False
    repost_missing = csdn.preflight({**good_csdn, "article_type": "repost", "source_url": ""}, "u")
    assert repost_missing["ok"] is False
    assert any("原文链接" in item for item in repost_missing["errors"])
    repost_unauthorized = csdn.preflight(
        {**good_csdn, "article_type": "repost", "source_url": "https://example.com/source"},
        "u",
    )
    assert repost_unauthorized["ok"] is False
    assert any("原文授权" in item for item in repost_unauthorized["errors"])
    repost_ok = csdn.preflight(
        {
            **good_csdn,
            "article_type": "repost",
            "source_url": "https://example.com/source",
            "platform_settings": {"csdn_source_authorized": True},
        },
        "u",
    )
    assert repost_ok["ok"] is True
    translated_without_url = csdn.preflight(
        {**good_csdn, "article_type": "translated", "platform_settings": {"csdn_source_authorized": True}},
        "u",
    )
    assert translated_without_url["ok"] is True
    assert any("翻译文章" in item for item in translated_without_url["warnings"])
    translated_unauthorized = csdn.preflight({**good_csdn, "article_type": "translated"}, "u")
    assert translated_unauthorized["ok"] is False
    bad_source = csdn.preflight(
        {**good_csdn, "article_type": "repost", "source_url": "not-a-url", "platform_settings": {"csdn_source_authorized": True}},
        "u",
    )
    assert bad_source["ok"] is False
    assert any("http" in item for item in bad_source["errors"])
    vip_original = csdn.preflight({**good_csdn, "access": "vip"}, "u")
    assert vip_original["ok"] is True
    vip_repost = csdn.preflight(
        {
            **good_csdn,
            "article_type": "repost",
            "source_url": "https://example.com/source",
            "access": "vip",
            "platform_settings": {"csdn_source_authorized": True},
        },
        "u",
    )
    assert vip_repost["ok"] is False
    assert any("VIP" in item for item in vip_repost["errors"])
    both_activity_topic = csdn.preflight(
        {
            **good_csdn,
            "platform_settings": {"csdn_activity": "某活动", "csdn_topic": "某话题"},
        },
        "u",
    )
    assert both_activity_topic["ok"] is False
    assert any("二选一" in item for item in both_activity_topic["errors"])
    private_activity = csdn.preflight(
        {
            **good_csdn,
            "access": "private",
            "platform_settings": {"csdn_activity": "某活动"},
        },
        "u",
    )
    assert private_activity["ok"] is True
    assert any("创作活动" in item for item in private_activity["warnings"])
    all_options = csdn.preflight(
        {
            **good_csdn,
            "platform_settings": {
                "csdn_declaration": "ai_assisted",
                "csdn_template": "default",
                "csdn_multi_platform": True,
                "csdn_gitcode_backup": True,
                "csdn_activity": "某活动",
            },
        },
        "u",
    )
    assert all_options["ok"] is True
    assert any("多平台发布" in item for item in all_options["warnings"])
    assert any("GitCode" in item for item in all_options["warnings"])

    juejin = registry.get_adapter("juejin")
    good_juejin = {
        "platform": "juejin",
        "title": "掘金发布前检查测试文章",
        "content_md": "# 小标题\n\n" + "这是一段可复现的正文内容，包含足够的说明与步骤。" * 80,
        "summary": "这是一段符合掘金五十到八十字建议区间的文章摘要，用于校验发布前检查并要求封面分类标签完整，确保发布面板能一次填好。"[:60],
        "tags": ["AI编程", "Agent"],
        "categories": ["AI 编程"],
        "collections": ["我的技术专栏"],
        "featured_image": str(cover),
        "access": "public",
        "type": "article",
    }
    assert juejin.preflight(good_juejin, "u", strict=True)["ok"] is True
    bad_juejin = juejin.preflight(
        {**good_juejin, "tags": ["AI编程"], "categories": ["不存在的分类"], "summary": "短"},
        "u",
        strict=True,
    )
    assert bad_juejin["ok"] is False
    assert any("标签数量" in item for item in bad_juejin["errors"])
    assert any("分类不在" in item for item in bad_juejin["errors"])
    assert any("摘要" in item for item in bad_juejin["errors"])
    too_many_columns = juejin.preflight(
        {**good_juejin, "collections": ["一", "二", "三", "四"]}, "u", strict=True
    )
    assert too_many_columns["ok"] is False
    assert any("最多 3 个" in item for item in too_many_columns["errors"])
    juejin_topic_ok = juejin.preflight(
        {**good_juejin, "platform_settings": {"juejin_topic": "AI 编程"}}, "u", strict=True
    )
    assert juejin_topic_ok["ok"] is True
    juejin_topic_long = juejin.preflight(
        {**good_juejin, "platform_settings": {"juejin_topic": "长" * 61}}, "u", strict=True
    )
    assert juejin_topic_long["ok"] is False
    assert any("创作话题" in item for item in juejin_topic_long["errors"])


def test_juejin_column_list_paginates_and_maps_fields(monkeypatch: pytest.MonkeyPatch):
    from app.publishing.adapters import juejin as juejin_adapter

    class FakeResponse:
        def __init__(self, payload: dict[str, Any]) -> None:
            self.status_code = 200
            self._payload = payload

        def json(self) -> dict[str, Any]:
            return self._payload

    class FakeClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def post(self, _url: str, *, json: dict[str, Any], headers: dict[str, str]) -> FakeResponse:
            assert headers["content-type"] == "application/json"
            self.calls.append(json)
            if json["cursor"] == "0":
                return FakeResponse(
                    {
                        "err_no": 0,
                        "data": [
                            {"column": {"column_id": "c1"}, "column_version": {"title": "Agent 落地实录"}},
                            {"column": {"column_id": "c2"}, "column_version": {"title": "自托管 AI 基建"}},
                        ],
                        "cursor": "2",
                        "has_more": True,
                    }
                )
            return FakeResponse(
                {
                    "err_no": 0,
                    "data": [
                        {"column": {"column_id": "c2"}, "column_version": {"title": "重复项"}},
                        {"column": {"column_id": "c3"}, "column_version": {"title": "第三专栏"}},
                    ],
                    "cursor": "4",
                    "has_more": False,
                }
            )

    fake = FakeClient()
    monkeypatch.setattr(juejin_adapter.options, "http_client", lambda *_args, **_kwargs: fake)
    adapter = registry.get_adapter("juejin")
    columns = adapter._list_columns("2350111542479753")
    assert [call["cursor"] for call in fake.calls] == ["0", "2"]
    assert columns == [
        {"id": "c1", "title": "Agent 落地实录", "path": "", "parent_id": None, "is_leaf": True},
        {"id": "c2", "title": "自托管 AI 基建", "path": "", "parent_id": None, "is_leaf": True},
        {"id": "c3", "title": "第三专栏", "path": "", "parent_id": None, "is_leaf": True},
    ]


def test_juejin_tag_resolver_handles_nested_tag_shape(monkeypatch: pytest.MonkeyPatch):
    import json

    from app.publishing.adapters.base import PlatformError

    class FakePage:
        def __init__(self, payload: dict):
            self.payload = payload

        def evaluate(self, _script: str, _args: list) -> dict:
            return {"status": 200, "text": json.dumps(self.payload, ensure_ascii=False)}

    adapter = registry.get_adapter("juejin")
    page = FakePage(
        {
            "err_no": 0,
            "data": [
                {"tag_id": "7467857238494019610", "tag": {"tag_name": "AI编程"}},
                {"tag_id": "7516396389476401162", "tag": {"tag_name": "Agent"}},
            ],
        }
    )
    resolved = adapter._resolve_tag_ids(page, ["AI编程", "Agent"])
    assert resolved == {
        "AI编程": "7467857238494019610",
        "Agent": "7516396389476401162",
    }

    with pytest.raises(PlatformError, match="掘金标签未匹配到"):
        adapter._resolve_tag_ids(FakePage({"err_no": 0, "data": []}), ["不存在"])


def test_cnblogs_draft_password_and_schedule_flow(monkeypatch: pytest.MonkeyPatch):
    from app.publishing import cnblogs

    captured: list[list[str]] = []

    def fake_run(args: list[str], timeout: int = 0):
        captured.append(list(args))
        return (
            True,
            {
                "ok": True,
                "post_id": "123",
                "url": "https://www.cnblogs.com/badhope/p/123.html",
                "draft": "--draft" in args,
                "published": "--draft" not in args,
                "fields": {"title": "草稿测试"},
            },
            "",
        )

    monkeypatch.setattr(cnblogs, "run_cnblogs_command", fake_run)
    draft = {
        "title": "草稿测试",
        "content_md": "正文内容",
        "summary": "摘要",
        "tags": ["测试"],
        "password": "secret-pass",
        "publish_at": "2026-12-26T01:00:00Z",
        "platform_settings": {"cnblogs_draft": True},
        "type": "article",
    }
    article = cnblogs.draft_to_article(draft)
    assert article["password"] == "secret-pass"
    assert article["publish_at"] == "2026-12-26T01:00:00Z"

    preflight = cnblogs.preflight_draft(draft, strict=True)
    assert preflight["ok"] is True
    assert "--draft" in captured[-1]
    assert "--dry-run" in captured[-1]

    published = cnblogs.publish_draft(draft, strict=True)
    assert published["draft"] is True
    assert published["published"] is False
    assert "--draft" in captured[-1]
    assert captured[-1][0:2] == ["publish", "--file"]

    invalid_time = cnblogs.preflight_draft({**draft, "publish_at": "not-a-time"}, strict=True)
    assert invalid_time["ok"] is False
    assert any("ISO 8601" in item for item in invalid_time["errors"])


def test_csdn_publish_modes_validate_preflight(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from datetime import UTC, datetime, timedelta

    from app.publishing.adapters import csdn as csdn_adapter

    monkeypatch.setattr(csdn_adapter.publish, "session_configured", lambda _platform: True)
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"fake-image")
    csdn = registry.get_adapter("csdn")
    base = {
        "platform": "csdn",
        "title": "CSDN 发布方式测试",
        "content_md": "# 小标题\n\n" + "这是一段可复现的正文内容，包含足够的说明与步骤。" * 80,
        "summary": "这是一段合格的 CSDN 摘要，用于校验发布前检查。",
        "tags": ["AI Agent 工程化", "Python", "自动化", "DevOps", "开源", "后端"],
        "categories": ["AI Agent 工程化"],
        "featured_image": str(cover),
        "access": "public",
        "type": "article",
    }

    ignored = csdn.preflight(
        {**base, "publish_at": "2026-12-26T01:00:00Z"},
        "u",
        strict=True,
    )
    assert ignored["ok"] is True
    assert any("立即发布模式" in item for item in ignored["warnings"])

    draft_base = {
        **base,
        "summary": "",
        "tags": [],
        "categories": [],
        "featured_image": "",
        "platform_settings": {"csdn_publish_mode": "draft"},
        "publish_at": "2026-12-26T01:00:00Z",
    }
    draft_ok = csdn.preflight(draft_base, "u", strict=True)
    assert draft_ok["ok"] is True
    assert any("保存为草稿模式会忽略" in item for item in draft_ok["warnings"])

    scheduled_base = {**base, "platform_settings": {"csdn_publish_mode": "scheduled"}}
    missing_time = csdn.preflight(scheduled_base, "u", strict=True)
    assert missing_time["ok"] is False
    assert any("定时发布时间" in item for item in missing_time["errors"])

    too_soon = csdn.preflight(
        {**scheduled_base, "publish_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
        "u",
        strict=True,
    )
    assert too_soon["ok"] is False
    assert any("4 小时" in item for item in too_soon["errors"])

    too_far = csdn.preflight(
        {**scheduled_base, "publish_at": (datetime.now(UTC) + timedelta(days=8)).isoformat()},
        "u",
        strict=True,
    )
    assert too_far["ok"] is False
    assert any("7 天" in item for item in too_far["errors"])

    naive = csdn.preflight(
        {**scheduled_base, "publish_at": "2026-12-26T10:00:00"},
        "u",
        strict=True,
    )
    assert naive["ok"] is False
    assert any("ISO 8601" in item for item in naive["errors"])

    off_grid = csdn.preflight(
        {
            **scheduled_base,
            "publish_at": (datetime.now(UTC) + timedelta(days=1)).replace(
                minute=7, second=0, microsecond=0
            ).isoformat(),
        },
        "u",
        strict=True,
    )
    assert off_grid["ok"] is False
    assert any("15 分钟" in item for item in off_grid["errors"])

    scheduled_ok = csdn.preflight(
        {
            **scheduled_base,
            "publish_at": (datetime.now(UTC) + timedelta(days=1)).replace(
                minute=0, second=0, microsecond=0
            ).isoformat(),
        },
        "u",
        strict=True,
    )
    assert scheduled_ok["ok"] is True

    bad_mode = csdn.preflight(
        {**base, "platform_settings": {"csdn_publish_mode": "now"}},
        "u",
        strict=True,
    )
    assert bad_mode["ok"] is False
    assert any("发布方式" in item for item in bad_mode["errors"])


def test_metaweblog_xmlrpc_parser_rejects_entity_expansion() -> None:
    from defusedxml.common import EntitiesForbidden
    from defusedxml.xmlrpc import DefusedExpatParser

    parser, _target = metaweblog_adapter._TimeoutTransport(5).getparser()
    assert isinstance(parser, DefusedExpatParser)
    payload = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE methodResponse [<!ENTITY x "boom">]>'
        b"<methodResponse><params><param><value><string>&x;</string>"
        b"</value></param></params></methodResponse>"
    )
    with pytest.raises(EntitiesForbidden):
        parser.feed(payload)


def test_publishing_http_client_retries_only_idempotent_reads() -> None:
    import httpx

    from app.publishing.adapters import browser_support

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(503) if calls.count("GET") == 1 else httpx.Response(200)
        return httpx.Response(503)

    transport = browser_support._http_retry_transport(httpx.MockTransport(handler))
    with httpx.Client(transport=transport) as client:
        assert client.get("https://example.invalid/read").status_code == 200
        assert calls == ["GET", "GET"]
        calls.clear()
        assert client.post("https://example.invalid/write").status_code == 503
        assert calls == ["POST"]



def test_metaweblog_content_image_upload_and_publish_pipeline(fake_blog, tmp_path: Path):
    user = "user-a"
    adapter = registry.get_adapter("metaweblog")
    adapter.save_credentials(
        user,
        {"endpoint": fake_blog["endpoint"], "username": "admin", "password": "app-password"},
    )
    image = tmp_path / "diagram.png"
    image.write_bytes(b"fake-png-bytes")
    uploaded = adapter.upload_content_image(user, str(image))
    assert uploaded["ok"] is True
    assert uploaded["url"].endswith("/diagram.png")
    assert fake_blog["state"]["media"]["diagram.png"] == b"fake-png-bytes"

    missing = tmp_path / "missing.png"
    draft = _metaweblog_draft(
        content_md=(
            f"正文\n\n![图]({image})\n\n"
            f"![失败图]({missing})\n\n"
            "![站内图](https://blog.example.com/wp-content/uploads/existing.png)"
        )
    )
    result = adapter.publish(draft, user, strict=True)
    assert result["status"] in {"verified", "published"}
    assert len(result["uploaded_images"]) == 1
    assert result["uploaded_images"][0]["url"].endswith("/diagram.png")
    assert any("正文图片上传失败" in item for item in result["warnings"])
    post = fake_blog["state"]["posts"]["1"]
    assert "https://blog.example.com/wp-content/uploads/diagram.png" in post["description"]
    assert str(missing) in post["description"]
    assert "https://blog.example.com/wp-content/uploads/existing.png" in post["description"]


def test_csdn_content_image_upload_uses_signed_api_and_hosted_skip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from app.publishing.adapters import csdn as csdn_adapter
    from app.publishing.adapters.csdn_api import _CSDN_API_KEY

    image = tmp_path / "diagram.PNG"
    image.write_bytes(b"fake-csdn-image")
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.url.path.endswith("/upload/signature"):
            assert request.headers.get("x-ca-key") == _CSDN_API_KEY
            assert request.headers.get("x-ca-signature")
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {
                        "filePath": "blog/images/diagram.png",
                        "host": "https://obs.example.com/upload",
                        "accessId": "ak",
                        "policy": "policy",
                        "signature": "sig",
                        "callbackUrl": "https://callback.example.com",
                        "callbackBody": "{}",
                        "callbackBodyType": "application/json",
                        "customParam": {
                            "rtype": "1",
                            "filePath": "blog/images/diagram.png",
                            "isAudit": 1,
                            "x-image-app": "app",
                            "type": "direct",
                            "x-image-suffix": "png",
                            "username": "tester",
                        },
                    },
                },
            )
        if str(request.url) == "https://obs.example.com/upload":
            body = request.read()
            assert b"diagram.png" in body or b"image.png" in body
            return httpx.Response(200, json={"code": 200, "data": {"imageUrl": "https://csdn.example.com/uploaded.png"}})
        raise AssertionError(f"unexpected request {request.url}")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    monkeypatch.setattr(csdn_adapter.session, "http_client", lambda *args, **kwargs: client)
    result = registry.get_adapter("csdn").upload_content_image("user-a", str(image))
    assert result["ok"] is True
    assert result["url"] == "https://csdn.example.com/uploaded.png"
    assert [method for method, _ in calls] == ["POST", "POST"]
    assert "capability_map" in registry.get_adapter("csdn").catalog_entry()
    assert registry.get_adapter("csdn").catalog_entry()["capability_map"]["upload_content_image"] is True


def test_juejin_content_image_upload_uses_imagex_flow(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from app.publishing.adapters import juejin as juejin_adapter

    image = tmp_path / "架构.png"
    image.write_bytes(b"fake-juejin-image")
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path or "/"))
        if request.url.host == "api.juejin.cn" and request.url.path.endswith("/gen_token"):
            return httpx.Response(
                200,
                json={
                    "err_no": 0,
                    "data": {
                        "token": {
                            "AccessKeyId": "ak",
                            "SecretAccessKey": "sk",
                            "SessionToken": "token",
                            "ExpiredTime": "2099-01-01T00:00:00Z",
                        }
                    },
                },
            )
        if request.url.host == "imagex.bytedanceapi.com" and request.url.params.get("Action") == "ApplyImageUpload":
            assert "AWS4-HMAC-SHA256" in request.headers.get("authorization", "")
            return httpx.Response(
                200,
                json={
                    "Result": {
                        "UploadAddress": {
                            "SessionKey": "session-1",
                            "StoreInfos": [{"StoreUri": "tos/store/arch.png", "Auth": "auth-token"}],
                            "UploadHosts": ["upload.example.com"],
                        }
                    }
                },
            )
        if request.url.host == "upload.example.com":
            assert request.headers.get("authorization") == "auth-token"
            assert request.headers.get("content-crc32")
            return httpx.Response(200, text="ok")
        if request.url.host == "imagex.bytedanceapi.com" and request.url.params.get("Action") == "CommitImageUpload":
            assert "AWS4-HMAC-SHA256" in request.headers.get("authorization", "")
            return httpx.Response(200, json={"Result": {"Results": [{"Uri": "tos/store/arch.png"}]}})
        if request.url.host == "api.juejin.cn" and request.url.path.endswith("/get_img_url"):
            return httpx.Response(200, json={"err_no": 0, "data": {"main_url": "https://p3-juejin.byteimg.com/arch.png"}})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(juejin_adapter.session, "http_client", lambda *args, **kwargs: client)
    adapter = registry.get_adapter("juejin")
    result = adapter.upload_content_image("user-a", str(image))
    assert result["ok"] is True
    assert result["url"] == "https://p3-juejin.byteimg.com/arch.png"
    assert [method for method, _ in calls] == ["GET", "GET", "PUT", "POST", "GET"]
    assert adapter.catalog_entry()["capability_map"]["upload_content_image"] is True


def test_csdn_fast_draft_uses_signed_api(monkeypatch: pytest.MonkeyPatch):
    from app.publishing.adapters import csdn as csdn_adapter

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        assert request.url.path.endswith("/mdeditor/saveArticle")
        assert request.headers.get("x-ca-signature")
        return httpx.Response(200, json={"code": 200, "data": {"id": "998877"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(csdn_adapter.publish, "http_client", lambda *args, **kwargs: client)
    adapter = registry.get_adapter("csdn")
    warnings: list[str] = []
    result = adapter._publish_fast_draft(
        "user-a",
        {
            "title": "快速草稿",
            "content_md": "正文",
            "summary": "摘要",
            "tags": ["Python"],
            "categories": ["后端"],
            "article_type": "original",
            "access": "public",
            "platform_settings": {"csdn_fast_draft": True},
        },
        title="快速草稿",
        content="正文 **加粗**",
        uploaded_images=[],
        warnings=warnings,
    )
    assert result is not None
    assert result["post_id"] == "998877"
    assert result["draft"] is True
    assert result["fields"]["fast_draft"] is True
    assert warnings == []
    assert len(calls) == 1
