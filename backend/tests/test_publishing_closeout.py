"""Regression tests for the closeout list: batch preflight profile merging and
account structure-drift alerts."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from app.gateway.authz import AuthContext, Permissions
from app.gateway.routers import publishing
from app.publishing import assist, daily, publish_queue, registry, revisit, structure_health
from app.publishing import cnblogs as cnblogs_module
from app.publishing import profile as publishing_profile
from app.publishing.adapters.base import PlatformError
from app.publishing.adapters.cnblogs import CNBlogsAdapter
from app.publishing.adapters.csdn import CSDNAdapter
from app.publishing.adapters.juejin import JuejinAdapter
from app.publishing.store import list_publications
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


def _client() -> TestClient:
    app = FastAPI()
    app.add_middleware(_AuthMiddleware)
    app.include_router(publishing.router)
    return TestClient(app)


def test_batch_preflight_merges_profile_errors_and_warnings(monkeypatch: pytest.MonkeyPatch):
    class _FakeAdapter:
        id = "cnblogs"

        def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            return {"ok": True, "errors": [], "warnings": ["适配器提示"]}

    monkeypatch.setattr(registry, "get_adapter", lambda platform_id: _FakeAdapter())
    client = _client()
    publishing_profile.save_profile(
        "user-a",
        {"taboos": ["违禁词"], "signature_tags": ["AI"], "niche": "", "tone": "", "audience": "", "structures": []},
    )
    draft = client.post("/api/publishing/drafts", json={"title": "测试", "content_md": "包含违禁词"}).json()
    response = client.post(
        "/api/publishing/drafts/batch",
        json={"draft_ids": [draft["id"]], "action": "preflight", "strict": True},
    )
    assert response.status_code == 200
    entry = response.json()["entries"][0]
    assert entry["ok"] is False
    assert "内容画像禁区" in entry["error"]
    assert "内容画像建议标签" in "；".join(entry["warnings"])
    assert "适配器提示" in entry["warnings"]


def test_structure_baseline_detects_and_rebaselines():
    first = structure_health.build_signature(["code", "data"], {"data": ["articles", "total"]})
    status = structure_health.evaluate_structure("user-a", "csdn", first)
    assert status["structure_changed"] is False
    again = structure_health.evaluate_structure("user-a", "csdn", first)
    assert again["structure_changed"] is False

    drifted = structure_health.build_signature(["code", "data", "message"], {"data": ["total"]})
    alert = structure_health.evaluate_structure("user-a", "csdn", drifted)
    assert alert["structure_changed"] is True
    assert alert["structure_added"] == ["message"]
    assert any("data -articles" in item for item in alert["structure_nested_changes"])
    assert "结构可能变化" in alert["structure_warning"]

    structure_health.confirm_structure("user-a", "csdn", drifted)
    assert structure_health.evaluate_structure("user-a", "csdn", drifted)["structure_changed"] is False


def test_account_health_flags_structure_changed_and_confirm_route(monkeypatch: pytest.MonkeyPatch):
    state = {"signature": structure_health.build_signature(["code", "data"], {"data": ["articles"]})}

    class _FakeAdapter:
        id = "csdn"
        name = "CSDN"

        def check_account(self, user_id: str) -> dict[str, Any]:
            return {
                "platform": "csdn",
                "name": "CSDN",
                "authenticated": True,
                "configured": True,
                "display_name": "Tester",
                "alias": "tester",
                "blog_title": "CSDN",
                "blog_url": "https://blog.csdn.net/tester",
                "checked_at": "2026-12-31T00:00:00Z",
                "error": None,
                "structure_signature": state["signature"],
            }

    monkeypatch.setattr(registry, "list_adapters", lambda: [_FakeAdapter()])
    monkeypatch.setattr(registry, "get_adapter", lambda platform_id: _FakeAdapter())
    client = _client()

    first = client.get("/api/publishing/accounts/health").json()
    assert first["ok"] is True
    assert first["accounts"][0]["health_status"] == "ok"

    state["signature"] = structure_health.build_signature(["code", "data"], {"data": ["articles", "total"]})
    drift = client.get("/api/publishing/accounts/health").json()
    assert drift["ok"] is False
    assert drift["accounts"][0]["health_status"] == "structure_changed"
    assert drift["accounts"][0]["structure_changed"] is True
    assert "结构可能变化" in drift["accounts"][0]["structure_warning"]

    confirmed = client.post("/api/publishing/accounts/csdn/structure/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["health_status"] == "ok"
    assert confirmed.json()["structure_changed"] is False


def test_publish_queue_slots_and_backoff_are_shared_across_processes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("HARBOR_PUBLISH_CONCURRENCY_DEMO", "1")
    base_dir = tmp_path / "harbor-home"
    base_dir.mkdir()
    monkeypatch.setenv("HARBOR_HOME", str(base_dir))
    marker = tmp_path / "child-acquired.txt"
    backend_root = Path(__file__).resolve().parents[1]
    env = {
        **os.environ,
        "HARBOR_HOME": str(base_dir),
        "HARBOR_PUBLISH_CONCURRENCY_DEMO": "1",
        "MARKER": str(marker),
        "PYTHONPATH": f"{backend_root}:{backend_root / 'packages' / 'harness'}",
    }
    child_code = (
        "import asyncio, os\n"
        "from pathlib import Path\n"
        "from app.publishing import publish_queue\n"
        "async def main():\n"
        "    async with publish_queue.platform_publish_slot('demo'):\n"
        "        Path(os.environ['MARKER']).write_text('ok', encoding='utf-8')\n"
        "asyncio.run(main())\n"
    )

    async def scenario() -> None:
        async with publish_queue.platform_publish_slot("demo"):
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-c", child_code, cwd=str(backend_root), env=env
            )
            await asyncio.sleep(0.6)
            assert marker.exists() is False
        returncode = await asyncio.wait_for(proc.wait(), timeout=10)
        assert returncode == 0
        assert marker.exists() is True

    asyncio.run(scenario())

    publish_queue.reset_failures()
    first = publish_queue.record_failure("csdn", base_seconds=30, now=1000.0)
    assert first == 30
    publish_queue._FAILURE_UNTIL.clear()
    publish_queue._FAILURE_COUNT.clear()
    assert publish_queue.retry_after_seconds("csdn", now=1010.0) == 20


def test_traffic_matching_scans_top30_latest_and_history_title_scoring():
    insights = {
        "platforms": [
            {
                "platform": "csdn",
                "last_7d": {"median_views": 100},
                "top_concepts": [{"keyword": "SQLite", "median_views": 300}],
                "bottom_concepts": [{"keyword": "部署", "median_views": 20}],
                "top_30d": [
                    {"title": "SQLite 查询实战：一次慢查询的排查记录", "url": "https://blog.csdn.net/a/1", "views": 900}
                ],
                "bottom_30d": [{"title": "模型部署踩坑记录", "url": "https://blog.csdn.net/a/2", "views": 20}],
                "latest": [{"title": "最新普通文章", "url": "https://blog.csdn.net/a/3", "views": 80}],
            }
        ]
    }
    traffic = revisit._traffic_for_publication(
        insights, {"platform": "csdn", "url": "https://blog.csdn.net/a/3", "title": "最新普通文章"}
    )
    assert traffic["matched"] is True and traffic["views"] == 80

    scored = revisit.score_title_candidates(
        [
            {"id": "similar", "title": "SQLite 慢查询排查实战"},
            {"id": "random", "title": "今天记录一段随笔"},
        ],
        insights,
        "csdn",
    )
    assert scored[0]["id"] == "similar"
    assert scored[0]["similar_article"]["views"] == 900
    assert scored[0]["history_score"] > 0
    assert scored[0]["structure_score"] != 0


@pytest.mark.asyncio
async def test_daily_publish_blocks_when_draft_review_is_changes_requested(
    monkeypatch: pytest.MonkeyPatch,
):
    class _FakeAdapter:
        id = "cnblogs"

        def __init__(self) -> None:
            self.publish_calls: list[dict[str, Any]] = []

        def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            return {"ok": True, "errors": [], "warnings": [], "error": None}

        def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            self.publish_calls.append(draft)
            return {"ok": True, "status": "verified", "post_id": "1"}

    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "title": "模型降级实测：503 后自动切换的完整步骤",
            "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制。",
            "content_md": "## 现场与问题\n\n" + ("可复现步骤与验证结果说明。" * 260),
            "tags": ["模型降级", "AI 写作"],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    monkeypatch.setattr(daily.automation_images, "generate_cover", lambda *a, **k: Path(k.get("out_path") or a[2]))
    monkeypatch.setattr(daily.automation_images, "generate_explainer_image", lambda *a, **k: Path(k.get("out_path") or a[2]))
    monkeypatch.setattr(daily.automation_images, "generate_cover", lambda *a, **k: _write_fake_png(*a, **k))
    monkeypatch.setattr(daily.automation_images, "generate_explainer_image", lambda *a, **k: _write_fake_png(*a, **k))
    monkeypatch.setattr(
        daily.collab, "get_review", lambda user_id, draft_id: {"status": "changes_requested", "entries": []}
    )
    result = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-31", dry_run=False
    )
    row = result["results"][0]
    assert row["status"] == "blocked"
    assert row["stage"] == "review"
    assert adapter.publish_calls == []
    assert list_publications("user-a") == []


def _write_fake_png(*args: Any, **kwargs: Any) -> Path:
    out = kwargs.get("out_path") or (args[2] if len(args) > 2 else args[0])
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    return path


def test_remote_draft_routes_list_update_delete(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple[str, Any]] = []

    class _RemoteAdapter:
        id = "metaweblog"
        capabilities = ["get_drafts", "update_post", "delete_post"]

        def get_drafts(self, user_id: str) -> list[dict[str, Any]]:
            return [{"id": "r1", "title": "远端稿", "status": "draft", "url": "https://blog.example/1", "updated_at": "2026-12-31T00:00:00Z"}]

        def update_post(self, user_id: str, publication: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
            calls.append(("update", publication.get("post_id"), draft.get("title")))
            return {"ok": True, "post_id": publication.get("post_id")}

        def delete_post(self, user_id: str, publication: dict[str, Any]) -> dict[str, Any]:
            calls.append(("delete", publication.get("post_id")))
            return {"ok": True, "post_id": publication.get("post_id")}

    monkeypatch.setattr(registry, "get_adapter", lambda platform_id: _RemoteAdapter())
    client = _client()
    draft = client.post("/api/publishing/drafts", json={"title": "本地稿", "content_md": "正文"}).json()

    listed = client.get("/api/publishing/accounts/metaweblog/remote-drafts")
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == "r1" and listed.json()[0]["status"] == "draft"

    updated = client.post(
        "/api/publishing/accounts/metaweblog/remote-drafts/r1/update",
        json={"draft_id": draft["id"]},
    )
    assert updated.status_code == 200 and updated.json()["ok"] is True
    assert ("update", "r1", "本地稿") in calls

    deleted = client.delete("/api/publishing/accounts/metaweblog/remote-drafts/r1")
    assert deleted.status_code == 200 and deleted.json()["ok"] is True
    assert ("delete", "r1") in calls


def test_csdn_and_juejin_remote_update_payloads_keep_same_id():
    csdn = CSDNAdapter()
    captured: dict[str, Any] = {}

    def fake_csdn_remote(method: str, path: str, *, params=None, payload=None):
        captured[path] = (method, params, payload)
        if path.endswith("/getArticle"):
            return {"data": {"title": "旧标题", "tags": "旧标签", "categories": "旧专栏", "level": 0}}
        return {"data": {"id": captured["/blog/phoenix/console/v1/article/list"] if False else "88"}}

    # Use the real post id in the save response so the id-consistency check passes.
    def fake_csdn_remote2(method: str, path: str, *, params=None, payload=None):
        captured[path] = (method, params, payload)
        if path.endswith("/getArticle"):
            return {"data": {"title": "旧标题", "tags": "旧标签", "categories": "旧专栏", "level": 0}}
        return {"data": {"id": "88"}}

    csdn._remote_signed = fake_csdn_remote2  # type: ignore[method-assign]
    result = csdn.update_post(
        "user-a",
        {"post_id": "88"},
        {"title": "新标题", "content_md": "正文", "tags": ["A"], "categories": ["专栏"]},
    )
    assert result["ok"] is True and result["post_id"] == "88"
    payload = captured["/blog-console-api/v3/mdeditor/saveArticle"][2]
    assert payload["id"] == "88" and payload["title"] == "新标题" and payload["status"] == 2

    csdn._remote_signed = lambda *a, **k: {"data": {"id": "99"}}  # type: ignore[method-assign]
    try:
        csdn.update_post("user-a", {"post_id": "88"}, {"title": "新标题", "content_md": "正文"})
    except PlatformError as exc:
        assert "不同的文章 ID" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected PlatformError on id mismatch")

    juejin = JuejinAdapter()
    seen: dict[str, Any] = {}

    def fake_juejin_api(path: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen[path] = payload
        if path.endswith("/detail"):
            return {
                "data": {
                    "article_draft": {
                        "id": "77",
                        "category_id": "6809637773935378440",
                        "tag_ids": ["1"],
                        "brief_content": "旧摘要",
                        "cover_image": "",
                        "edit_type": 10,
                        "theme_ids": [],
                    }
                }
            }
        return {"data": {"id": "77"}}

    juejin._remote_api = fake_juejin_api  # type: ignore[method-assign]
    result = juejin.update_post("user-a", {"post_id": "77"}, {"title": "掘金新标题", "content_md": "掘金正文"})
    assert result["ok"] is True and result["post_id"] == "77"
    update_payload = seen["/content_api/v1/article_draft/update"]
    assert update_payload["id"] == "77" and update_payload["draft_id"] == "77"
    assert update_payload["title"] == "掘金新标题" and update_payload["mark_content"] == "掘金正文"


def test_cnblogs_remote_draft_adapter_wraps_cli_commands(monkeypatch: pytest.MonkeyPatch):
    commands: list[list[str]] = []

    def fake_run(args: list[str], timeout: int = 60):
        commands.append(list(args))
        if args[0] == "list":
            return True, {"ok": True, "posts": [{"post_id": 9, "title": "远端草稿", "is_draft": True, "url": "https://www.cnblogs.com/p/9"}, {"post_id": 10, "title": "已发布", "is_draft": False}]}, None
        if args[0] == "update":
            return True, {"ok": True, "post_id": 9, "url": "https://www.cnblogs.com/p/9"}, None
        if args[0] == "delete":
            return True, {"ok": True, "deleted_post_id": 9}, None
        return False, None, "unexpected"

    monkeypatch.setattr(cnblogs_module, "run_cnblogs_command", fake_run)
    adapter = CNBlogsAdapter()
    drafts = adapter.get_drafts("user-a")
    assert len(drafts) == 1 and drafts[0]["id"] == "9"
    updated = adapter.update_post("user-a", {"post_id": "9"}, {"title": "更新", "content_md": "正文"})
    assert updated["ok"] is True
    deleted = adapter.delete_post("user-a", {"post_id": "9"})
    assert deleted["ok"] is True
    assert [cmd[0] for cmd in commands] == ["list", "update", "delete"]


def test_platform_cli_command_groups_are_executable(monkeypatch: pytest.MonkeyPatch, capsys):
    groups = registry.tool_groups()
    assert "harbor-publish platform csdn publish" in groups["csdn"]
    assert "harbor-publish platform juejin remote-update" in groups["juejin"]
    assert "harbor-publish platform metaweblog remote-delete" in groups["metaweblog"]

    from app.publishing import cli

    class _FakeCliAdapter:
        id = "csdn"

        def get_options(self, user_id: str) -> dict[str, Any]:
            return {"collections": [{"id": 1, "title": "专栏"}], "user": user_id}

    monkeypatch.setattr(registry, "get_adapter", lambda platform_id: _FakeCliAdapter())
    assert cli.run(["platform", "csdn", "options", "--user", "user-a"]) == 0
    assert "专栏" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.run(["platform", "csdn", "remote-delete", "--user", "user-a", "--post-id", "1"])
