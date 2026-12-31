"""Router and storage tests for the publishing workbench."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from app.gateway.authz import AuthContext, Permissions
from app.gateway.routers import publishing
from app.publishing import assist, assist_batches, assist_usage, cnblogs
from app.publishing.store import create_publication, publishing_user_root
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


_PNG_BYTES = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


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
    assert body["status_stage"] == "reviewing"
    assert body["error_history"][0]["error"] == "公开页 404"
    assert body["error_history"][0]["error_kind"] == "review"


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


def test_draft_versions_keep_history_and_restore_as_new_revision(client: TestClient):
    created = client.post(
        "/api/publishing/drafts",
        json={"title": "初始标题", "content_md": "第一版正文"},
        headers=_headers(),
    )
    draft = created.json()
    draft_id = draft["id"]

    updated = client.put(
        f"/api/publishing/drafts/{draft_id}",
        json={"title": "第二版标题", "content_md": "第二版正文", "expected_revision": 1},
        headers=_headers(),
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2

    versions = client.get(f"/api/publishing/drafts/{draft_id}/versions", headers=_headers())
    assert versions.status_code == 200
    items = versions.json()
    assert [item["revision"] for item in items] == [2, 1]
    assert items[0]["title"] == "第二版标题"
    assert items[1]["chars"] == len("第一版正文")

    first = client.get(f"/api/publishing/drafts/{draft_id}/versions/1", headers=_headers())
    assert first.status_code == 200
    assert first.json()["content_md"] == "第一版正文"
    assert first.json()["title"] == "初始标题"

    assert client.get(f"/api/publishing/drafts/{draft_id}/versions", headers=_headers("user-b")).status_code == 404
    assert client.get(f"/api/publishing/drafts/{draft_id}/versions/1", headers=_headers("user-b")).status_code == 404

    stale_restore = client.post(
        f"/api/publishing/drafts/{draft_id}/versions/1/restore",
        json={"expected_revision": 1},
        headers=_headers(),
    )
    assert stale_restore.status_code == 409

    restored = client.post(
        f"/api/publishing/drafts/{draft_id}/versions/1/restore",
        json={"expected_revision": 2},
        headers=_headers(),
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["revision"] == 3
    assert body["title"] == "初始标题"
    assert body["content_md"] == "第一版正文"

    versions_after = client.get(f"/api/publishing/drafts/{draft_id}/versions", headers=_headers()).json()
    assert [item["revision"] for item in versions_after] == [3, 2, 1]

    missing = client.get(f"/api/publishing/drafts/{draft_id}/versions/99", headers=_headers())
    assert missing.status_code == 404

    assert client.delete(f"/api/publishing/drafts/{draft_id}", headers=_headers()).status_code == 204
    assert client.get(f"/api/publishing/drafts/{draft_id}/versions/1", headers=_headers()).status_code == 404


def test_preflight_parses_sop_failures_without_creating_publication(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    created = client.post(
        "/api/publishing/drafts",
        json={"title": "质检测试", "content_md": "正文"},
        headers=_headers(),
    )
    draft = created.json()
    captured: list[list[str]] = []

    def fake_run(args: list[str], timeout: int = 120):
        captured.append(args)
        return (
            False,
            None,
            "error: SOP 严格校验未通过：摘要 summary；slug；标签 tags（SOP 要求 8 个左右，严格校验按 6-10 个）",
        )

    monkeypatch.setattr(cnblogs, "run_cnblogs_command", fake_run)
    response = client.post(
        f"/api/publishing/drafts/{draft['id']}/preflight",
        json={"strict": True},
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is False
    assert body["errors"] == ["摘要 summary", "slug", "标签 tags（SOP 要求 8 个左右，严格校验按 6-10 个）"]
    assert captured and "--dry-run" in captured[0]
    assert "--strict" in captured[0]
    assert "--no-upload-local-images" in captured[0]

    publications = client.get("/api/publishing/publications", headers=_headers()).json()["publications"]
    assert publications == []

    assert (
        client.post(
            f"/api/publishing/drafts/{draft['id']}/preflight",
            json={"strict": True},
            headers=_headers(permissions="publishing:read"),
        ).status_code
        == 403
    )
    assert client.post("/api/publishing/drafts/00000000000000000000000000000000/preflight", headers=_headers()).status_code == 404


def test_preflight_passes_with_warnings(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    created = client.post("/api/publishing/drafts", json={"title": "通过测试"}, headers=_headers())
    draft = created.json()
    monkeypatch.setattr(
        cnblogs,
        "preflight_draft",
        lambda saved_draft, *, strict=True: {"ok": True, "errors": [], "warnings": ["正文较短"], "error": None},
    )
    response = client.post(
        f"/api/publishing/drafts/{draft['id']}/preflight",
        json={"strict": False},
        headers=_headers(),
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "errors": [], "warnings": ["正文较短"], "error": None}
    assert client.get("/api/publishing/publications", headers=_headers()).json()["publications"] == []


def test_media_upload_list_delete_and_validation(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    uploaded_calls: list[tuple[str, str]] = []

    def fake_upload(file_path: Path, *, name: str) -> dict[str, Any]:
        uploaded_calls.append((Path(file_path).name, name))
        return {
            "ok": True,
            "url": "https://img2024.cnblogs.com/blog/3237984/202612/sample.png",
            "image_id": "img-1",
            "width": 800,
            "height": 600,
            "bytes": 5,
            "name": name,
            "mime": "image/png",
        }

    monkeypatch.setattr(cnblogs, "upload_image", fake_upload)
    response = client.post(
        "/api/publishing/media",
        files={"file": ("封面图.png", _PNG_BYTES, "image/png")},
        headers=_headers(),
    )
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["url"].startswith("https://img2024.cnblogs.com/")
    assert record["name"] == "封面图.png"
    assert record["width"] == 800
    assert record["height"] == 600
    assert record["bytes"] == 5
    assert uploaded_calls and uploaded_calls[0][1] == "封面图.png"

    listed = client.get("/api/publishing/media", headers=_headers())
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["media"]] == [record["id"]]
    assert client.get("/api/publishing/media", headers=_headers("user-b")).json()["media"] == []

    blocked = client.post(
        "/api/publishing/media",
        files={"file": ("readme.txt", b"hello", "text/plain")},
        headers=_headers(),
    )
    assert blocked.status_code == 400
    empty = client.post(
        "/api/publishing/media",
        files={"file": ("empty.png", b"", "image/png")},
        headers=_headers(),
    )
    assert empty.status_code == 400
    fake_image = client.post(
        "/api/publishing/media",
        files={"file": ("fake.png", b"not really a png", "image/png")},
        headers=_headers(),
    )
    assert fake_image.status_code == 400
    read_only = client.post(
        "/api/publishing/media",
        files={"file": ("cover.png", b"\x89PNG", "image/png")},
        headers=_headers(permissions="publishing:read"),
    )
    assert read_only.status_code == 403

    assert client.delete(f"/api/publishing/media/{record['id']}", headers=_headers("user-b")).status_code == 404
    assert client.delete(f"/api/publishing/media/{record['id']}", headers=_headers()).status_code == 204
    assert client.delete(f"/api/publishing/media/{record['id']}", headers=_headers()).status_code == 404


def test_media_upload_size_limit_and_platform_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(publishing, "MAX_MEDIA_BYTES", 8)
    too_large = client.post(
        "/api/publishing/media",
        files={"file": ("big.png", b"123456789", "image/png")},
        headers=_headers(),
    )
    assert too_large.status_code == 413

    monkeypatch.setattr(publishing, "MAX_MEDIA_BYTES", 1024)

    def failing_upload(file_path: Path, *, name: str) -> dict[str, Any]:
        raise RuntimeError("博客园图片上传失败")

    monkeypatch.setattr(cnblogs, "upload_image", failing_upload)
    failed = client.post(
        "/api/publishing/media",
        files={"file": ("cover.png", _PNG_BYTES, "image/png")},
        headers=_headers(),
    )
    assert failed.status_code == 502
    assert failed.json()["detail"] == "博客园图片上传失败"
    assert client.get("/api/publishing/media", headers=_headers()).json()["media"] == []


def test_draft_article_type_and_source_url_roundtrip_and_legacy_defaults(client: TestClient):
    created = client.post(
        "/api/publishing/drafts",
        json={"platform": "csdn", "title": "CSDN 转载稿", "content_md": "正文"},
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["article_type"] == "original"
    assert draft["source_url"] == ""

    updated = client.put(
        f"/api/publishing/drafts/{draft['id']}",
        json={
            "article_type": "repost",
            "source_url": "  https://example.com/original  ",
            "expected_revision": draft["revision"],
        },
        headers=_headers(),
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["article_type"] == "repost"
    assert body["source_url"] == "https://example.com/original"

    # Simulate a draft written before these fields existed.
    import json

    path = publishing_user_root("user-a") / "drafts" / f"{draft['id']}.json"
    legacy_data = json.loads(path.read_text(encoding="utf-8"))
    legacy_data.pop("article_type", None)
    legacy_data.pop("source_url", None)
    path.write_text(json.dumps(legacy_data, ensure_ascii=False), encoding="utf-8")

    legacy = client.get(f"/api/publishing/drafts/{draft['id']}", headers=_headers())
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["article_type"] == "original"
    assert legacy.json()["source_url"] == ""

    invalid = client.put(
        f"/api/publishing/drafts/{draft['id']}",
        json={"article_type": "copied", "expected_revision": body["revision"]},
        headers=_headers(),
    )
    assert invalid.status_code == 422


def test_draft_platform_settings_password_and_vip_roundtrip(client: TestClient):
    created = client.post(
        "/api/publishing/drafts",
        json={
            "platform": "csdn",
            "title": "CSDN 选项保存",
            "content_md": "正文",
            "article_type": "repost",
            "source_url": "https://example.com/source",
            "password": "cnblogs-pass",
            "access": "public",
            "publish_at": "2026-12-26T01:00:00Z",
            "platform_settings": {
                "csdn_declaration": "ai_assisted",
                "csdn_template": "default",
                "csdn_source_authorized": True,
                "csdn_multi_platform": False,
                "csdn_gitcode_backup": True,
                "csdn_publish_mode": "scheduled",
                "csdn_activity": " 某活动 ",
                "csdn_topic": "某话题",
                "juejin_topic": "AI 编程",
                "cnblogs_draft": True,
                "metaweblog_post_status": "draft",
            },
        },
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["password"] == "cnblogs-pass"
    assert draft["platform_settings"]["csdn_activity"] == "某活动"
    assert draft["platform_settings"]["csdn_source_authorized"] is True
    assert draft["platform_settings"]["csdn_publish_mode"] == "scheduled"
    assert draft["platform_settings"]["metaweblog_post_status"] == "draft"

    updated = client.put(
        f"/api/publishing/drafts/{draft['id']}",
        json={
            "access": "vip",
            "platform_settings": {"csdn_template": "simple", "csdn_gitcode_backup": False},
            "expected_revision": 1,
        },
        headers=_headers(),
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()
    assert data["access"] == "vip"
    assert data["platform_settings"] == {
        "csdn_template": "simple",
        "csdn_gitcode_backup": False,
    }

    restored = client.post(
        f"/api/publishing/drafts/{draft['id']}/versions/1/restore",
        json={"expected_revision": 2},
        headers=_headers(),
    )
    assert restored.status_code == 200, restored.text
    restored_data = restored.json()
    assert restored_data["password"] == "cnblogs-pass"
    assert restored_data["platform_settings"]["csdn_declaration"] == "ai_assisted"
    assert restored_data["access"] == "public"


def test_draft_rejects_unknown_platform_setting_and_defaults_for_legacy_drafts(client: TestClient):
    rejected = client.post(
        "/api/publishing/drafts",
        json={"title": "坏选项", "platform_settings": {"unknown_key": "x"}},
        headers=_headers(),
    )
    assert rejected.status_code == 422

    bad_enum = client.post(
        "/api/publishing/drafts",
        json={"title": "坏枚举", "platform_settings": {"csdn_template": "nope"}},
        headers=_headers(),
    )
    assert bad_enum.status_code == 422

    bad_type = client.post(
        "/api/publishing/drafts",
        json={"title": "坏类型", "platform_settings": {"csdn_multi_platform": "yes"}},
        headers=_headers(),
    )
    assert bad_type.status_code == 422

    created = client.post("/api/publishing/drafts", json={"title": "旧草稿"}, headers=_headers())
    draft_id = created.json()["id"]
    path = publishing_user_root("user-a") / "drafts" / f"{draft_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("platform_settings", None)
    data.pop("password", None)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    loaded = client.get(f"/api/publishing/drafts/{draft_id}", headers=_headers()).json()
    assert loaded["platform_settings"] == {}
    assert loaded["password"] == ""

def test_assist_endpoint_returns_suggestion_and_requires_write_permission(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert user_id == "user-a"
        assert payload["action"] == "draft"
        return {
            "action": "draft",
            "model": "orca-free-deepseek",
            "model_label": "Orca 免费 · DeepSeek V4.1 Flash",
            "title": "生成标题",
            "summary": "生成摘要",
            "content_md": "## 正文\n\n生成内容",
            "tags": ["Harbor", "写作"],
            "warnings": [],
            "attempts": 1,
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    response = client.post(
        "/api/publishing/assist",
        json={"action": "draft", "instructions": "写一篇教程", "platform": "csdn"},
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "生成标题"
    assert body["model_label"].startswith("Orca")
    assert body["tags"] == ["Harbor", "写作"]

    denied = client.post(
        "/api/publishing/assist",
        json={"action": "draft", "instructions": "写一篇教程"},
        headers=_headers(permissions="publishing:read"),
    )
    assert denied.status_code == 403


def test_assist_endpoint_maps_model_unavailable_to_503(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise assist.ModelUnavailableError("模型暂时不可用：503")

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    response = client.post(
        "/api/publishing/assist",
        json={"action": "metadata", "content_md": "一些足够长的正文内容。"},
        headers=_headers(),
    )
    assert response.status_code == 503
    assert "模型暂时不可用" in response.json()["detail"]


def test_assist_usage_endpoint_returns_summary_for_read_permission(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    sample = {
        "today": {
            "date": "2026-12-26",
            "requests": 2,
            "succeeded": 2,
            "failed": 0,
            "prompt_tokens": 100,
            "completion_tokens": 200,
            "total_tokens": 300,
        },
        "totals": {
            "requests": 5,
            "succeeded": 4,
            "failed": 1,
            "prompt_tokens": 500,
            "completion_tokens": 600,
            "total_tokens": 1100,
        },
        "daily": [
            {
                "date": "2026-12-26",
                "requests": 2,
                "succeeded": 2,
                "failed": 0,
                "prompt_tokens": 100,
                "completion_tokens": 200,
                "total_tokens": 300,
            }
        ],
        "models": [
            {
                "model": "orca-free-deepseek",
                "model_label": "Orca 免费 · DeepSeek",
                "requests": 5,
                "succeeded": 4,
                "failed": 1,
                "prompt_tokens": 500,
                "completion_tokens": 600,
                "total_tokens": 1100,
            }
        ],
        "recent": [
            {
                "id": "abc",
                "created_at": "2026-12-26T00:00:00Z",
                "date": "2026-12-26",
                "action": "metadata",
                "platform": "cnblogs",
                "model": "orca-free-deepseek",
                "model_label": "Orca 免费 · DeepSeek",
                "success": True,
                "attempts": 1,
                "duration_ms": 1200,
                "prompt_tokens": 100,
                "completion_tokens": 200,
                "total_tokens": 300,
                "failed_models": [],
                "error": "",
            }
        ],
    }

    monkeypatch.setattr(assist_usage, "get_usage_summary", lambda user_id: sample)
    response = client.get(
        "/api/publishing/assist/usage",
        headers=_headers(permissions="publishing:read"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["today"]["requests"] == 2
    assert body["totals"]["total_tokens"] == 1100
    assert body["models"][0]["model"] == "orca-free-deepseek"
    assert body["recent"][0]["action"] == "metadata"

    unauthenticated = client.get(
        "/api/publishing/assist/usage",
        headers={"x-test-permissions": "none"},
    )
    assert unauthenticated.status_code == 403


def test_assist_stream_endpoint_returns_ndjson_events_and_checks_permission(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    async def fake_stream(user_id: str, payload: dict[str, Any]):
        assert user_id == "user-a"
        assert payload["action"] == "polish"
        yield {"type": "attempt", "attempt": 1, "model": "m", "model_label": "模型 M"}
        yield {"type": "delta", "text": "第一段"}
        yield {"type": "delta", "text": "第二段"}
        yield {"type": "done", "result": {"action": "polish", "model": "m", "model_label": "模型 M",
                                          "content_md": "第一段第二段", "warnings": [], "attempts": 1}}

    monkeypatch.setattr(assist, "generate_assist_stream", fake_stream)
    with client.stream(
        "POST",
        "/api/publishing/assist/stream",
        json={"action": "polish", "content_md": "原始足够长的正文内容。"},
        headers=_headers(),
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        assert response.headers.get("x-accel-buffering") == "no"
        events = [json.loads(line) for line in response.iter_lines() if line.strip()]
    assert [event["type"] for event in events] == ["attempt", "delta", "delta", "done"]
    assert events[-1]["result"]["content_md"] == "第一段第二段"

    denied = client.post(
        "/api/publishing/assist/stream",
        json={"action": "polish", "content_md": "原始足够长的正文内容。"},
        headers=_headers(permissions="publishing:read"),
    )
    assert denied.status_code == 403


def test_assist_batch_routes_create_poll_and_validate(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    sample_batch = {
        "id": "a" * 32,
        "status": "running",
        "platform": "cnblogs",
        "instructions": "简短一点",
        "topics": ["选题一", "选题二"],
        "items": [
            {"index": 0, "topic": "选题一", "status": "pending", "draft_id": None,
             "title": "", "error": "", "started_at": None, "finished_at": None},
            {"index": 1, "topic": "选题二", "status": "pending", "draft_id": None,
             "title": "", "error": "", "started_at": None, "finished_at": None},
        ],
        "created_at": "2026-12-26T00:00:00Z",
        "updated_at": "2026-12-26T00:00:00Z",
        "error": "",
    }
    started: list[tuple[str, str]] = []

    def fake_create(user_id: str, *, platform: str, instructions: str, topics: list[str]) -> dict[str, Any]:
        assert user_id == "user-a"
        assert platform == "cnblogs"
        assert instructions == "简短一点"
        assert topics == ["选题一", "选题二"]
        return sample_batch

    monkeypatch.setattr(assist_batches, "create_batch", fake_create)
    monkeypatch.setattr(assist_batches, "start_batch_task", lambda user_id, batch_id: started.append((user_id, batch_id)))
    created = client.post(
        "/api/publishing/assist/batches",
        json={"platform": "cnblogs", "instructions": "简短一点", "topics": [" 选题一 ", "选题一", "选题二"]},
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "running"
    assert body["generated_draft_ids"] == []
    assert started == [("user-a", "a" * 32)]

    finished = {
        **sample_batch,
        "status": "completed",
        "items": [
            {**sample_batch["items"][0], "status": "completed", "draft_id": "b" * 32, "title": "生成标题一"},
            {**sample_batch["items"][1], "status": "completed", "draft_id": "c" * 32, "title": "生成标题二"},
        ],
    }
    monkeypatch.setattr(assist_batches, "get_batch", lambda user_id, batch_id: finished if batch_id == "a" * 32 else None)
    monkeypatch.setattr(assist_batches, "get_latest_batch", lambda user_id: finished)
    polled = client.get(f"/api/publishing/assist/batches/{'a' * 32}", headers=_headers(permissions="publishing:read"))
    assert polled.status_code == 200
    assert polled.json()["status"] == "completed"
    assert polled.json()["generated_draft_ids"] == ["b" * 32, "c" * 32]
    latest = client.get("/api/publishing/assist/batches/latest", headers=_headers(permissions="publishing:read"))
    assert latest.status_code == 200
    assert latest.json()["id"] == "a" * 32
    assert client.get("/api/publishing/assist/batches/latest", headers=_headers()).json()["id"] == "a" * 32
    missing = client.get(f"/api/publishing/assist/batches/{'d' * 32}", headers=_headers())
    assert missing.status_code == 404

    too_many = client.post(
        "/api/publishing/assist/batches",
        json={"topics": ["1", "2", "3", "4", "5"]},
        headers=_headers(),
    )
    assert too_many.status_code == 422
    blank = client.post(
        "/api/publishing/assist/batches",
        json={"topics": [" ", ""]},
        headers=_headers(),
    )
    assert blank.status_code == 422
    denied = client.post(
        "/api/publishing/assist/batches",
        json={"topics": ["选题一"]},
        headers=_headers(permissions="publishing:read"),
    )
    assert denied.status_code == 403



def test_operations_endpoint_returns_empty_overview_for_new_user_and_checks_permission(client: TestClient):
    response = client.get("/api/publishing/operations", headers=_headers())
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["analytics"] is None
    assert payload["engagement"] is None
    assert payload["resources"] is None
    assert payload["automation"]["recent_runs"] == []
    assert payload["upcoming"] == []

    denied = client.get("/api/publishing/operations", headers=_headers(permissions="none"))
    assert denied.status_code == 403


def test_topics_endpoint_exposes_curated_topic_library(client: TestClient):
    response = client.get("/api/publishing/topics", headers=_headers())
    assert response.status_code == 200, response.text
    data = response.json()
    assert "tutorial" in data["kinds"]
    topics = data["kinds"]["tutorial"]
    assert any(item["id"] == "mcp-python-tool" for item in topics)
    first = next(item for item in topics if item["id"] == "mcp-python-tool")
    assert first["title_hint"]
    assert first["keywords"]
    assert first["brief"]
    denied = client.get("/api/publishing/topics", headers=_headers(permissions="none"))
    assert denied.status_code == 403


def test_generate_cover_uploads_and_saves_media(client: TestClient, monkeypatch):
    from app.gateway.routers import publishing as publishing_router

    captured = {}

    def fake_generate(title, subtitle, out_path, **kwargs):
        captured.update({"title": title, "subtitle": subtitle, **kwargs})
        out_path.write_bytes(b"fake-png")
        return out_path

    uploaded_calls = []

    def fake_upload(path, *, name):
        uploaded_calls.append((path.name, name))
        return {"url": "https://img.example.com/cover.png", "width": 1200, "height": 675, "bytes": 8, "name": name, "mime": "image/png"}

    monkeypatch.setattr(publishing_router.automation_images, "generate_cover", fake_generate)
    monkeypatch.setattr(publishing_router.cnblogs, "upload_image", fake_upload)

    response = client.post(
        "/api/publishing/covers",
        json={"title": "MCP 工具开发教程", "subtitle": "从零跑通最小工具服务", "platform": "juejin"},
        headers=_headers(),
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["url"] == "https://img.example.com/cover.png"
    assert data["width"] == 1200
    assert data["original_name"] == "cover-juejin.png"
    assert captured["title"] == "MCP 工具开发教程"
    assert captured["theme"] == "juejin"
    assert captured["width"] == 1200 and captured["height"] == 675
    assert uploaded_calls and uploaded_calls[0][1] == "cover-juejin.png"

    media = client.get("/api/publishing/media", headers=_headers())
    assert media.status_code == 200
    assert any(item["url"] == "https://img.example.com/cover.png" for item in media.json()["media"])

    blank = client.post("/api/publishing/covers", json={"title": " ", "platform": "cnblogs"}, headers=_headers())
    assert blank.status_code == 422

    denied = client.post(
        "/api/publishing/covers",
        json={"title": "标题", "platform": "cnblogs"},
        headers=_headers(permissions="none"),
    )
    assert denied.status_code == 403


def test_publishing_templates_crud_and_user_isolation(client: TestClient):
    created = client.post(
        "/api/publishing/templates",
        json={
            "name": "实测教程模板",
            "description": "适合工具实测教程",
            "platform": "juejin",
            "type": "article",
            "title": "工具名实测：问题、步骤与结论",
            "summary": "一句话说明复现环境与结论",
            "content_md": "## 复现环境\n\n## 步骤\n\n## 结论",
            "tags": ["Agent", "工具实测", "Agent"],
        },
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    template = created.json()
    assert template["name"] == "实测教程模板"
    assert template["tags"] == ["Agent", "工具实测"]
    assert template["platform"] == "juejin"

    listed = client.get("/api/publishing/templates", headers=_headers())
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["templates"]] == [template["id"]]

    # Other users cannot see or delete another user's template.
    other = client.get("/api/publishing/templates", headers=_headers(user="user-b"))
    assert other.status_code == 200
    assert other.json()["templates"] == []
    assert client.delete(f"/api/publishing/templates/{template['id']}", headers=_headers(user="user-b")).status_code == 404

    denied = client.post("/api/publishing/templates", json={"name": "x"}, headers=_headers(permissions="none"))
    assert denied.status_code == 403
    assert client.delete(f"/api/publishing/templates/{template['id']}", headers=_headers(permissions="none")).status_code == 403

    deleted = client.delete(f"/api/publishing/templates/{template['id']}", headers=_headers())
    assert deleted.status_code == 204
    assert client.get("/api/publishing/templates", headers=_headers()).json()["templates"] == []


def test_operations_report_endpoint_returns_markdown(client: TestClient):
    response = client.get("/api/publishing/operations/report", headers=_headers())
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert 'filename="harbor-operations-' in response.headers["content-disposition"]
    assert "# Harbor 发布运营报告" in response.text
    denied = client.get("/api/publishing/operations/report", headers=_headers(permissions="none"))
    assert denied.status_code == 403


def test_publishing_inbox_syncs_engagement_reports_and_records_replies(client: TestClient):
    root = publishing_user_root("user-a")
    report_dir = root / "engagement" / "2026-12-27"
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "juejin.json").write_text(
        json.dumps(
            {
                "date": "2026-12-27",
                "platform": "juejin",
                "status": "completed",
                "finished_at": "2026-12-27T04:50:00Z",
                "actions": {
                    "feed_likes": {"status": "done", "items": [{"id": "a1", "title": "文章一", "url": "https://juejin.cn/post/1"}, {"id": "a2", "title": "文章二", "url": "https://juejin.cn/post/2"}]},
                    "notifications": {"status": "read", "preview": "有一条新私信需要人工看"},
                },
                "errors": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    synced = client.post("/api/publishing/inbox/sync", headers=_headers())
    assert synced.status_code == 200, synced.text
    assert synced.json()["created"] == 3
    items = client.get("/api/publishing/inbox", headers=_headers()).json()["items"]
    assert len(items) == 3
    assert any(item["title"] == "文章一" for item in items)
    assert all(item["status"] == "unread" for item in items)
    # Syncing again does not duplicate existing source keys.
    assert client.post("/api/publishing/inbox/sync", headers=_headers()).json()["created"] == 0

    target = next(item for item in items if item["title"] == "文章一")
    patched = client.patch(
        f"/api/publishing/inbox/{target['id']}",
        json={"reply_text": "谢谢喜欢，已经回访。"},
        headers=_headers(),
    )
    assert patched.status_code == 200, patched.text
    updated = patched.json()
    assert updated["status"] == "handled"
    assert updated["reply_text"] == "谢谢喜欢，已经回访。"
    assert updated["replied_at"]
    assert client.patch("/api/publishing/inbox/nope", json={"status": "read"}, headers=_headers()).status_code == 404
    denied = client.patch(f"/api/publishing/inbox/{target['id']}", json={"status": "read"}, headers=_headers(permissions="none"))
    assert denied.status_code == 403


def test_publishing_distribution_matrix_creates_linked_child_drafts(client: TestClient):
    root_draft = client.post(
        "/api/publishing/drafts",
        json={"platform": "cnblogs", "title": "多平台稿件", "summary": "摘要", "content_md": "正文", "tags": ["Agent"]},
        headers=_headers(),
    ).json()
    matrix = client.get(f"/api/publishing/drafts/{root_draft['id']}/distribution", headers=_headers())
    assert matrix.status_code == 200
    assert len(matrix.json()["entries"]) == 1
    assert matrix.json()["entries"][0]["is_root"] is True

    created = client.post(
        f"/api/publishing/drafts/{root_draft['id']}/distribution",
        json={"platforms": ["juejin", "csdn"]},
        headers=_headers(),
    )
    assert created.status_code == 200, created.text
    entries = created.json()["entries"]
    assert {entry["platform"] for entry in entries} == {"cnblogs", "juejin", "csdn"}
    assert all(entry["status"] == "draft" for entry in entries)
    child = next(entry for entry in entries if entry["platform"] == "juejin")
    assert child["draft_id"] != root_draft["id"]
    child_draft = client.get(f"/api/publishing/drafts/{child['draft_id']}", headers=_headers()).json()
    assert child_draft["title"] == "多平台稿件"
    assert child_draft["content_md"] == "正文"
    assert child_draft["platform"] == "juejin"
    assert child_draft["platform_settings"] == {}
    # Viewing from a child draft returns the same group; existing platforms are not duplicated.
    again = client.get(f"/api/publishing/drafts/{child['draft_id']}/distribution", headers=_headers()).json()
    assert again["root_draft_id"] == root_draft["id"]
    assert len(again["entries"]) == 3
    dup = client.post(
        f"/api/publishing/drafts/{child['draft_id']}/distribution",
        json={"platforms": ["juejin"]},
        headers=_headers(),
    ).json()
    assert len(dup["entries"]) == 3
    assert client.post(
        f"/api/publishing/drafts/{root_draft['id']}/distribution",
        json={"platforms": ["unknown"]},
        headers=_headers(),
    ).status_code == 400


def test_publishing_title_variants_and_review_workflow(client: TestClient):
    draft = client.post(
        "/api/publishing/drafts",
        json={"platform": "cnblogs", "title": "初始标题", "content_md": "正文"},
        headers=_headers(),
    ).json()
    added = client.post(
        f"/api/publishing/drafts/{draft['id']}/title-variants",
        json={"title": "备选标题 A", "note": "更具体"},
        headers=_headers(),
    )
    assert added.status_code == 201, added.text
    variants = added.json()["variants"]
    assert len(variants) == 1 and variants[0]["title"] == "备选标题 A"
    dup = client.post(
        f"/api/publishing/drafts/{draft['id']}/title-variants",
        json={"title": "备选标题 A"},
        headers=_headers(),
    )
    assert dup.status_code == 400
    listed = client.get(f"/api/publishing/drafts/{draft['id']}/title-variants", headers=_headers()).json()
    assert listed["current_title"] == "初始标题"
    assert client.delete(
        f"/api/publishing/drafts/{draft['id']}/title-variants/{variants[0]['id']}",
        headers=_headers(),
    ).status_code == 204

    review = client.get(f"/api/publishing/drafts/{draft['id']}/reviews", headers=_headers())
    assert review.status_code == 200 and review.json()["status"] == "none"
    submitted = client.post(
        f"/api/publishing/drafts/{draft['id']}/reviews",
        json={"decision": "submitted", "note": "请审核"},
        headers=_headers(),
    )
    assert submitted.status_code == 201 and submitted.json()["status"] == "submitted"
    approved = client.post(
        f"/api/publishing/drafts/{draft['id']}/reviews",
        json={"decision": "approved", "note": "可以发布"},
        headers=_headers(),
    )
    assert approved.status_code == 201
    assert approved.json()["status"] == "approved"
    assert [entry["decision"] for entry in approved.json()["entries"]] == ["submitted", "approved"]
    assert client.post(
        f"/api/publishing/drafts/{draft['id']}/reviews",
        json={"decision": "bad", "note": ""},
        headers=_headers(),
    ).status_code == 422


def test_publishing_webhook_settings_validation_and_test(client: TestClient, monkeypatch):
    from app.publishing import collab

    assert client.get("/api/publishing/webhook", headers=_headers()).json() == {"enabled": False, "url": ""}
    bad = client.put("/api/publishing/webhook", json={"enabled": True, "url": "ftp://example.com/hook"}, headers=_headers())
    assert bad.status_code == 400
    saved = client.put("/api/publishing/webhook", json={"enabled": True, "url": "https://example.com/hook"}, headers=_headers())
    assert saved.status_code == 200 and saved.json()["url"] == "https://example.com/hook"
    calls = []

    class FakeResponse:
        status_code = 204

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()

    monkeypatch.setattr(collab.httpx, "post", fake_post)
    tested = client.post("/api/publishing/webhook/test", json={}, headers=_headers())
    assert tested.status_code == 200
    assert tested.json()["ok"] is True and tested.json()["status_code"] == 204
    assert calls and calls[0][0] == "https://example.com/hook"
    assert calls[0][1]["json"]["event"] == "test"
    denied = client.put("/api/publishing/webhook", json={"enabled": True, "url": "https://example.com/hook"}, headers=_headers(permissions="none"))
    assert denied.status_code == 403



def test_publishing_webhook_test_works_before_enabling_and_does_not_mutate(client: TestClient, monkeypatch):
    from app.publishing import collab

    calls = []

    class FakeResponse:
        status_code = 200

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()

    monkeypatch.setattr(collab.httpx, "post", fake_post)
    saved = client.put(
        "/api/publishing/webhook",
        json={"enabled": False, "url": "https://example.com/disabled-hook"},
        headers=_headers(),
    )
    assert saved.status_code == 200 and saved.json() == {"enabled": False, "url": "https://example.com/disabled-hook"}
    tested = client.post("/api/publishing/webhook/test", json={"url": "https://example.com/disabled-hook", "enabled": False}, headers=_headers())
    assert tested.status_code == 200, tested.text
    assert tested.json()["ok"] is True
    assert calls and calls[0][0] == "https://example.com/disabled-hook"
    # Test request is not persisted as a side effect: settings stay exactly as saved.
    assert client.get("/api/publishing/webhook", headers=_headers()).json() == {
        "enabled": False,
        "url": "https://example.com/disabled-hook",
    }
    # Without an explicit URL it uses the saved URL even while disabled.
    calls.clear()
    tested_saved = client.post("/api/publishing/webhook/test", json={}, headers=_headers())
    assert tested_saved.status_code == 200 and tested_saved.json()["ok"] is True
    assert calls and calls[0][0] == "https://example.com/disabled-hook"
    # Test URL validation still applies.
    bad = client.post("/api/publishing/webhook/test", json={"url": "ftp://example.com/hook"}, headers=_headers())
    assert bad.status_code == 400


def test_publishing_duplicate_publish_guard_and_force(client: TestClient, monkeypatch):
    created = client.post(
        "/api/publishing/drafts",
        json={"platform": "cnblogs", "title": "幂等测试", "summary": "摘要", "content_md": "正文"},
        headers=_headers(),
    ).json()
    attempts = 0

    def fake_publish(draft, *, strict=True):
        nonlocal attempts
        attempts += 1
        return {
            "ok": True,
            "status": "verified",
            "post_id": "999",
            "post_type": "article",
            "url": "https://www.cnblogs.com/badhope/p/999.html",
            "edit_url": "",
            "draft": False,
            "published": True,
            "fields": {},
            "uploaded_images": [],
            "warnings": [],
            "verification": {"ok": True},
            "error": None,
        }

    monkeypatch.setattr(cnblogs, "publish_draft", fake_publish)
    first = client.post(f"/api/publishing/drafts/{created['id']}/publish", headers=_headers())
    assert first.status_code == 200 and attempts == 1
    duplicate = client.post(f"/api/publishing/drafts/{created['id']}/publish", headers=_headers())
    assert duplicate.status_code == 409
    assert attempts == 1
    forced = client.post(f"/api/publishing/drafts/{created['id']}/publish", json={"force": True}, headers=_headers())
    assert forced.status_code == 200
    assert attempts == 2


def test_deleting_draft_cleans_collaboration_records_and_promotes_distribution_root(client: TestClient):
    root = client.post("/api/publishing/drafts", json={"platform": "cnblogs", "title": "源稿", "content_md": "正文"}, headers=_headers()).json()
    matrix = client.post(
        f"/api/publishing/drafts/{root['id']}/distribution",
        json={"platforms": ["juejin"]},
        headers=_headers(),
    ).json()
    child = next(entry for entry in matrix["entries"] if entry["platform"] == "juejin")
    client.post(f"/api/publishing/drafts/{root['id']}/title-variants", json={"title": "备选"}, headers=_headers())
    client.post(f"/api/publishing/drafts/{root['id']}/reviews", json={"decision": "submitted"}, headers=_headers())
    user_root = publishing_user_root("user-a")
    assert (user_root / "title_variants" / f"{root['id']}.json").is_file()
    assert (user_root / "reviews" / f"{root['id']}.json").is_file()

    assert client.delete(f"/api/publishing/drafts/{root['id']}", headers=_headers()).status_code == 204
    assert not (user_root / "title_variants" / f"{root['id']}.json").exists()
    assert not (user_root / "reviews" / f"{root['id']}.json").exists()
    assert not (user_root / "distributions" / f"{root['id']}.json").exists()
    remaining = client.get(f"/api/publishing/drafts/{child['draft_id']}/distribution", headers=_headers()).json()
    assert remaining["root_draft_id"] == child["draft_id"]
    assert len(remaining["entries"]) == 1
    assert remaining["entries"][0]["is_root"] is True


def test_distribution_batch_publish_requires_confirm_and_is_idempotent(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = client.post(
        "/api/publishing/drafts",
        json={"title": "批量发布测试", "content_md": "正文内容", "summary": "摘要", "tags": ["测试"]},
        headers=_headers(),
    )
    draft = created.json()
    dist = client.post(
        f"/api/publishing/drafts/{draft['id']}/distribution",
        json={"platforms": ["metaweblog"]},
        headers=_headers(),
    )
    assert dist.status_code == 200, dist.text
    assert {entry["platform"] for entry in dist.json()["entries"]} == {"cnblogs", "metaweblog"}

    calls: list[str] = []

    class FakeAdapter:
        def __init__(self, platform: str, label: str) -> None:
            self.id = platform
            self.name = label

        def preflight(self, saved_draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            return {"ok": True, "errors": [], "warnings": [], "error": None}

        def publish(self, saved_draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            calls.append(saved_draft["platform"])
            return {
                "ok": True,
                "status": "verified",
                "post_id": f"post-{saved_draft['platform']}",
                "post_type": "article",
                "url": f"https://example.com/{saved_draft['platform']}",
                "edit_url": "",
                "draft": False,
                "published": True,
                "fields": {"title": saved_draft["title"]},
                "uploaded_images": [],
                "warnings": [],
                "verification": {"ok": True, "failures": []},
                "error": None,
            }

    adapters = {
        "cnblogs": FakeAdapter("cnblogs", "博客园"),
        "metaweblog": FakeAdapter("metaweblog", "MetaWeblog"),
    }
    monkeypatch.setattr(publishing, "_get_adapter_or_404", lambda platform: adapters[platform])

    blocked = client.post(
        f"/api/publishing/drafts/{draft['id']}/distribution/publish",
        json={"confirm": False},
        headers=_headers(),
    )
    assert blocked.status_code == 400
    assert calls == []

    first = client.post(
        f"/api/publishing/drafts/{draft['id']}/distribution/publish",
        json={"confirm": True},
        headers=_headers(),
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["ok"] is True
    assert body["published"] == 2 and body["skipped"] == 0 and body["failed"] == 0
    assert sorted(calls) == ["cnblogs", "metaweblog"]

    second = client.post(
        f"/api/publishing/drafts/{draft['id']}/distribution/publish",
        json={"confirm": True},
        headers=_headers(),
    )
    assert second.status_code == 200
    body2 = second.json()
    assert body2["published"] == 0 and body2["skipped"] == 2 and body2["failed"] == 0
    assert sorted(calls) == ["cnblogs", "metaweblog"]


def test_publishing_calendar_merges_scheduled_drafts_and_publications(client: TestClient) -> None:
    from app.publishing.store import create_publication

    created = client.post(
        "/api/publishing/drafts",
        json={
            "title": "排期日历测试",
            "content_md": "正文内容",
            "summary": "摘要",
            "publish_at": "2026-12-31T01:00:00Z",
        },
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    create_publication(
        "user-a",
        {
            "draft_id": draft["id"],
            "draft_title": draft["title"],
            "platform": "cnblogs",
            "platform_name": "博客园",
            "title": draft["title"],
            "status": "verified",
            "post_id": "123",
            "url": "https://www.cnblogs.com/badhope/p/123.html",
            "created_at": "2026-12-30T02:00:00Z",
            "published_at": "2026-12-30T02:00:00Z",
            "error": None,
        },
    )
    response = client.get("/api/publishing/calendar?month=2026-12", headers=_headers())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["month"] == "2026-12"
    kinds = {(item["kind"], item["status"]) for item in body["events"]}
    assert ("draft", "scheduled") in kinds or ("draft", "draft") in kinds
    assert ("publication", "verified") in kinds
    assert set(body["events"][0]) >= {"date", "kind", "title", "platform", "platform_label", "status"}
    filtered = client.get("/api/publishing/calendar?month=2026-12&platform=csdn", headers=_headers()).json()
    assert filtered["events"] == []


def test_uncertain_publish_requires_force_and_writes_result_snapshot(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.publishing.results import snapshot_path

    created = client.post(
        "/api/publishing/drafts",
        json={"title": "未知结果测试", "content_md": "正文内容", "summary": "摘要"},
        headers=_headers(),
    )
    draft = created.json()
    attempts = 0

    def fake_publish(saved_draft: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        return {
            "ok": False,
            "status": "failed",
            "post_id": "999001",
            "post_type": "article",
            "url": "",
            "edit_url": "",
            "draft": False,
            "published": False,
            "fields": {},
            "uploaded_images": [],
            "warnings": [],
            "verification": None,
            "error": "请求超时，结果未知",
        }

    monkeypatch.setattr(cnblogs, "publish_draft", fake_publish)
    first = client.post(f"/api/publishing/drafts/{draft['id']}/publish", headers=_headers())
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "failed"
    assert body["status_stage"] == "reviewing"
    assert body["error_history"][0]["error_kind"] == "transient"
    snapshot = snapshot_path("user-a", body["id"])
    assert snapshot.is_file()
    assert snapshot.stat().st_mode & 0o777 == 0o600
    assert '"readonly_recheck": true' in snapshot.read_text(encoding="utf-8")
    snapshot_api = client.get(f"/api/publishing/publications/{body['id']}/snapshot", headers=_headers())
    assert snapshot_api.status_code == 200
    assert snapshot_api.json()["title"] == "未知结果测试"

    second = client.post(f"/api/publishing/drafts/{draft['id']}/publish", headers=_headers())
    assert second.status_code == 409
    assert "复检" in second.json()["detail"]
    assert attempts == 1

    forced = client.post(f"/api/publishing/drafts/{draft['id']}/publish", json={"force": True}, headers=_headers())
    assert forced.status_code == 200
    assert attempts == 2


def test_platforms_catalog_exposes_capability_map(client: TestClient) -> None:
    response = client.get("/api/publishing/platforms", headers=_headers())
    assert response.status_code == 200, response.text
    platforms = {item["id"]: item for item in response.json()}
    assert platforms["cnblogs"]["capability_map"]["publish"] is True
    assert platforms["cnblogs"]["capability_map"]["get_drafts"] is True
    assert platforms["cnblogs"]["capability_map"]["update_post"] is True
    assert platforms["cnblogs"]["capability_map"]["delete_post"] is True
    assert set(platforms["cnblogs"]["capability_map"]) >= {
        "publish",
        "verify",
        "get_drafts",
        "update_post",
        "delete_post",
        "upload_content_image",
    }


def test_rate_limited_account_blocks_publish_and_can_force(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.publishing import account_state

    created = client.post(
        "/api/publishing/drafts",
        json={"title": "限流测试", "content_md": "正文内容", "summary": "摘要"},
        headers=_headers(),
    )
    draft = created.json()
    account_state.record_rate_limit("user-a", "cnblogs", reason="请求数限制", minutes=30)
    calls = 0

    def fake_publish(saved_draft: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {
            "ok": True,
            "status": "verified",
            "post_id": "778899",
            "post_type": "article",
            "url": "https://www.cnblogs.com/badhope/p/778899.html",
            "edit_url": "",
            "draft": False,
            "published": True,
            "fields": {},
            "uploaded_images": [],
            "warnings": [],
            "verification": {"ok": True, "failures": []},
            "error": None,
        }

    monkeypatch.setattr(cnblogs, "publish_draft", fake_publish)
    blocked = client.post(f"/api/publishing/drafts/{draft['id']}/publish", headers=_headers())
    assert blocked.status_code == 429
    assert "限流暂停" in blocked.json()["detail"]
    assert calls == 0
    forced = client.post(f"/api/publishing/drafts/{draft['id']}/publish", json={"force": True}, headers=_headers())
    assert forced.status_code == 200
    assert calls == 1
    assert account_state.get_account_state("user-a", "cnblogs")["paused"] is False


def test_draft_list_filters_by_tag_query_and_platform(client: TestClient) -> None:
    first = client.post(
        "/api/publishing/drafts",
        json={"title": "SQLite 查询实战", "content_md": "正文", "tags": ["SQLite", "Python"]},
        headers=_headers(),
    ).json()
    client.post(
        "/api/publishing/drafts",
        json={"title": "前端布局笔记", "content_md": "正文", "tags": ["CSS"], "platform": "juejin"},
        headers=_headers(),
    )
    by_tag = client.get("/api/publishing/drafts?tag=sqlite", headers=_headers())
    assert [item["id"] for item in by_tag.json()] == [first["id"]]
    by_query = client.get("/api/publishing/drafts?q=布局", headers=_headers())
    assert by_query.status_code == 200 and len(by_query.json()) == 1
    by_platform = client.get("/api/publishing/drafts?platform=juejin", headers=_headers())
    assert by_platform.status_code == 200 and len(by_platform.json()) == 1


def test_publish_uses_account_alias_and_exposes_snapshot(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.publishing.adapters import browser_support

    created = client.post(
        "/api/publishing/drafts",
        json={
            "title": "别名账号发布",
            "content_md": "正文内容",
            "summary": "摘要",
            "platform_settings": {"account_alias": "work"},
        },
        headers=_headers(),
    )
    draft = created.json()
    seen_aliases: list[str | None] = []

    class FakeAdapter:
        id = "cnblogs"
        name = "博客园"

        def publish(self, saved_draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            seen_aliases.append(browser_support.active_account_alias())
            return {
                "ok": True,
                "status": "verified",
                "post_id": "112233",
                "post_type": "article",
                "url": "https://www.cnblogs.com/badhope/p/112233.html",
                "edit_url": "",
                "draft": False,
                "published": True,
                "fields": {},
                "uploaded_images": [],
                "warnings": [],
                "verification": {"ok": True, "failures": []},
                "error": None,
            }

    monkeypatch.setattr(publishing, "_get_adapter_or_404", lambda platform: FakeAdapter())
    published = client.post(
        f"/api/publishing/drafts/{draft['id']}/publish",
        json={"force": True},
        headers=_headers(),
    )
    assert published.status_code == 200, published.text
    record = published.json()
    assert seen_aliases == ["work"]
    assert record["status"] == "verified"
    snapshot = client.get(f"/api/publishing/publications/{record['id']}/snapshot", headers=_headers())
    assert snapshot.status_code == 200, snapshot.text
    assert snapshot.json()["readonly_recheck"] is True
    assert snapshot.json()["id"] == record["id"]
    assert client.get(
        f"/api/publishing/publications/{record['id']}/snapshot", headers=_headers("user-b")
    ).status_code == 404


def test_platform_session_import_and_delete_api(client: TestClient) -> None:
    from app.publishing.adapters import browser_support

    state = {"cookies": [{"name": "session", "value": "abc", "domain": "csdn.net", "path": "/"}], "origins": []}
    saved = client.put(
        "/api/publishing/platforms/csdn/session?alias=work",
        json=state,
        headers=_headers(),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["cookies"] == 1
    assert saved.json()["account_alias"] == "work"
    assert browser_support.session_file("csdn", "work").is_file()
    assert browser_support.load_storage_state("csdn", "work") == state

    invalid = client.put(
        "/api/publishing/platforms/csdn/session",
        json={"cookies": []},
        headers=_headers(),
    )
    assert invalid.status_code == 400
    wrong_platform = client.put(
        "/api/publishing/platforms/metaweblog/session",
        json=state,
        headers=_headers(),
    )
    assert wrong_platform.status_code == 400

    removed = client.delete("/api/publishing/platforms/csdn/session?alias=work", headers=_headers())
    assert removed.status_code == 204
    assert browser_support.session_file("csdn", "work").exists() is False


def test_article_projection_compare_batch_drafts_and_media_favorites(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.publishing.store import create_media, publishing_user_root

    root = client.post(
        "/api/publishing/drafts",
        json={"title": "根稿", "content_md": "正文", "summary": "摘要", "tags": ["Python"]},
        headers=_headers(),
    ).json()
    dist = client.post(
        f"/api/publishing/drafts/{root['id']}/distribution",
        json={"platforms": ["csdn"]},
        headers=_headers(),
    ).json()
    child_id = next(item["draft_id"] for item in dist["entries"] if item["platform"] == "csdn")
    client.put(
        f"/api/publishing/drafts/{child_id}",
        json={"title": "CSDN 改标题", "expected_revision": 1},
        headers=_headers(),
    )
    projection = client.get(f"/api/publishing/drafts/{root['id']}/article", headers=_headers())
    assert projection.status_code == 200
    assert projection.json()["article"]["title"] == "根稿"
    compare = client.get(f"/api/publishing/drafts/{root['id']}/distribution/compare", headers=_headers())
    assert compare.status_code == 200
    csdn_entry = next(item for item in compare.json()["entries"] if item["draft_id"] == child_id)
    assert "title" in csdn_entry["diff_fields"]

    # review submitted blocks batch publish for that child
    client.post(
        f"/api/publishing/drafts/{child_id}/reviews",
        json={"decision": "submitted", "note": "待审"},
        headers=_headers(),
    )
    fake_calls: list[str] = []

    class FakeAdapter:
        id = "cnblogs"
        name = "博客园"

        def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            return {"ok": True, "errors": [], "warnings": [], "error": None}

        def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            fake_calls.append(draft["id"])
            return {
                "ok": True, "status": "verified", "post_id": "5566", "post_type": "article",
                "url": "https://example.com/5566", "edit_url": "", "draft": False, "published": True,
                "fields": {}, "uploaded_images": [], "warnings": [], "verification": {"ok": True, "failures": []}, "error": None,
            }

    monkeypatch.setattr(publishing, "_get_adapter_or_404", lambda platform: FakeAdapter())
    batch_publish = client.post(
        f"/api/publishing/drafts/{root['id']}/distribution/publish",
        json={"confirm": True},
        headers=_headers(),
    )
    assert batch_publish.status_code == 200, batch_publish.text
    body = batch_publish.json()
    assert body["published"] == 1 and body["skipped"] == 1
    assert fake_calls == [root["id"]]

    # batch drafts preflight / publish / delete
    preflight = client.post(
        "/api/publishing/drafts/batch",
        json={"draft_ids": [child_id], "action": "preflight"},
        headers=_headers(),
    )
    assert preflight.status_code == 200 and preflight.json()["success"] == 1
    no_confirm = client.post(
        "/api/publishing/drafts/batch",
        json={"draft_ids": [root["id"]], "action": "delete"},
        headers=_headers(),
    )
    assert no_confirm.status_code == 400
    deleted = client.post(
        "/api/publishing/drafts/batch",
        json={"draft_ids": [child_id], "action": "delete", "confirm": True},
        headers=_headers(),
    )
    assert deleted.status_code == 200 and deleted.json()["entries"][0]["status"] == "deleted"

    media = create_media(
        "user-a",
        {"platform": "cnblogs", "platform_name": "博客园", "url": "https://example.com/a.png", "name": "a.png", "mime": "image/png"},
    )
    updated = client.patch(
        f"/api/publishing/media/{media['id']}",
        json={"folder": "封面", "favorite": True},
        headers=_headers(),
    )
    assert updated.status_code == 200 and updated.json()["favorite"] is True
    listed = client.get("/api/publishing/media?folder=%E5%B0%81%E9%9D%A2&favorite_only=true", headers=_headers())
    assert [item["id"] for item in listed.json()["media"]] == [media["id"]]
    assert publishing_user_root("user-a").is_dir()


def test_cancel_marker_and_accounts_health_and_tool_groups(client: TestClient) -> None:
    from app.publishing import collab

    root = client.post(
        "/api/publishing/drafts",
        json={"title": "取消测试", "content_md": "正文"},
        headers=_headers(),
    ).json()
    assert collab.is_batch_cancelled("user-a", root["id"]) is False
    cancelled = client.post(f"/api/publishing/drafts/{root['id']}/distribution/cancel", headers=_headers())
    assert cancelled.status_code == 200 and cancelled.json()["cancel_requested"] is True
    assert collab.is_batch_cancelled("user-a", root["id"]) is True
    collab.clear_batch_cancel("user-a", root["id"])
    assert collab.is_batch_cancelled("user-a", root["id"]) is False

    platforms = client.get("/api/publishing/platforms", headers=_headers()).json()
    assert all(item["tool_groups"] for item in platforms)
    health = client.get("/api/publishing/accounts/health", headers=_headers())
    assert health.status_code == 200
    body = health.json()
    assert len(body["accounts"]) == 4 and isinstance(body["summary"], dict)


def test_publication_list_paginates_with_total_and_user_isolation(client: TestClient) -> None:
    for index in range(35):
        create_publication(
            "user-a",
            {
                "draft_id": "a" * 32,
                "draft_title": f"稿件 {index}",
                "platform": "cnblogs",
                "platform_name": "博客园",
                "title": f"发布记录 {index}",
                "status": "verified",
                "post_id": f"post-{index}",
                "created_at": f"2026-12-31T00:00:{index:02d}Z",
            },
        )

    first = client.get("/api/publishing/publications?limit=10&offset=0", headers=_headers())
    assert first.status_code == 200
    body = first.json()
    assert body["total"] == 35 and body["limit"] == 10 and body["offset"] == 0
    assert len(body["publications"]) == 10
    assert body["publications"][0]["title"] == "发布记录 34"

    last = client.get("/api/publishing/publications?limit=10&offset=30", headers=_headers())
    assert last.status_code == 200
    assert last.json()["total"] == 35 and len(last.json()["publications"]) == 5

    beyond = client.get("/api/publishing/publications?limit=10&offset=40", headers=_headers())
    assert beyond.status_code == 200
    assert beyond.json()["total"] == 35 and beyond.json()["publications"] == []

    assert client.get("/api/publishing/publications?limit=10", headers=_headers("user-b")).json()["total"] == 0
    assert client.get("/api/publishing/publications?limit=101", headers=_headers()).status_code == 422
    assert client.get("/api/publishing/publications?offset=-1", headers=_headers()).status_code == 422


def test_publish_lock_is_released_and_not_retained() -> None:
    import gc

    from app.gateway.routers.publishing import common as publishing_common

    lock = publishing_common._publish_lock("lock-user", "lock-draft")
    assert publishing_common._publish_lock("lock-user", "lock-draft") is lock
    assert "lock-user:lock-draft" in publishing_common._PUBLISH_LOCKS
    del lock
    gc.collect()
    assert "lock-user:lock-draft" not in publishing_common._PUBLISH_LOCKS
