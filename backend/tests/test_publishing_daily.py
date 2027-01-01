"""Tests for the scheduled daily publishing pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.publishing import assist, automation_style, daily
from app.publishing.store import get_draft, list_drafts, list_publications
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    yield


def _stub_images(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_cover(title, subtitle, out_path, **kwargs):
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return path

    def fake_steps(title, items, out_path, **kwargs):
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return path

    monkeypatch.setattr(daily.automation_images, "generate_cover", fake_cover)
    monkeypatch.setattr(daily.automation_images, "generate_explainer_image", fake_steps)


def _long_content(extra: str = "") -> str:
    body = (
        "## 现场与问题\n\n"
        "在自托管写作工作台里，一次模型调用返回 503 后，前端只留下一个干巴巴的报错。我们先记录请求时间和失败模型，再检查配置里的 fallback 顺序，"
        "确认备用渠道的模型名是否仍然有效。这个步骤没有玄学，关键是每次尝试都留下可对照的输入、输出和错误信息。\n\n"
        "## 实现步骤\n\n"
        "先读取配置里的模型列表，再按 fallback 顺序构造候选链。单次尝试设置独立超时，失败、空输出和 JSON 解析错误都视为本次失败，然后继续下一个候选。\n\n"
        "```python\n"
        "def pick_candidates(models):\n"
        "    return [item['name'] for item in models]\n"
        "```\n\n"
        "## 验证与限制\n\n"
        "验证时分别模拟 503、空响应和格式错误，确认每次回退都会写入用量记录，并且失败模型名留在最近记录里。限制是免费模型有频率上限，串行生成比并发更稳。\n\n"
        "## 检查项\n\n"
        "发布前确认代码块可复制、步骤可复现、错误信息不包含密钥。复查时把记录和实际输出对照，避免把模型暂时不可用误判为代码错误。\n\n"
        "## 还留下的问题\n\n"
        "如果多个免费渠道同时限流，是继续等待下一分钟，还是直接提示用户稍后重试？目前我们选择记录失败并给出明确提示，下一次调度再继续尝试。\n\n"
    )
    if extra:
        body += extra
    # Make sure the visible text is comfortably above the hard minimum.
    body += ("这一段补充具体的触发条件、输入、输出与限制说明，避免文章停留在抽象概念层面。" * 45)
    return body


class _FakeAdapter:
    id = "cnblogs"
    name = "博客园"

    def __init__(self) -> None:
        self.preflight_calls: list[dict[str, Any]] = []
        self.publish_calls: list[dict[str, Any]] = []
        self.preflight_result: dict[str, Any] = {
            "ok": True,
            "errors": [],
            "warnings": ["测试预检提示"],
            "error": None,
        }

    def preflight(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        self.preflight_calls.append(draft)
        return dict(self.preflight_result)

    def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
        self.publish_calls.append(draft)
        return {
            "ok": True,
            "status": "verified",
            "post_id": "123456",
            "post_type": draft.get("type") or "post",
            "url": "https://www.cnblogs.com/badhope/p/123456",
            "edit_url": "https://i.cnblogs.com/posts/edit/123456",
            "draft": False,
            "published": True,
            "fields": {"title": draft.get("title")},
            "uploaded_images": [],
            "warnings": [],
            "verification": {"ok": True},
            "error": None,
        }


@pytest.mark.asyncio
async def test_cnblogs_dry_run_generates_draft_with_images_and_valid_fields(monkeypatch: pytest.MonkeyPatch):
    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)
    prompts: list[dict[str, Any]] = []

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        prompts.append(payload)
        return {
            "title": "模型降级实测：503 后自动切换的完整步骤",
            "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制，给出可复用检查项。",
            "content_md": _long_content(),
            "tags": ["模型降级", "AI 写作"],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    result = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-26", dry_run=True
    )
    assert result["ok"] is True
    row = result["results"][0]
    assert row["status"] == "draft_ready"
    assert row["preflight"]["ok"] is True
    assert row["content_chars"] >= daily._LENGTH_RULES[("cnblogs", "tutorial")][0]
    assert len(adapter.preflight_calls) == 1
    assert adapter.publish_calls == []
    draft = get_draft("user-a", row["draft_id"])
    assert draft is not None
    assert draft["type"] == "post"
    assert draft["in_site_candidate"] is True
    assert draft["site_category"] == "AI综合"
    assert draft["collections"] == ["Agent 上线实战"]
    assert len(draft["tags"]) == 8
    assert Path(draft["featured_image"]).is_file()
    assert draft["content_md"].count("![") >= 2
    assert "去 AI 腔" in prompts[0]["instructions"]
    assert "禁止编造素材之外的具体数量" in prompts[0]["instructions"]
    # Dry-run must not write a daily completion state.
    assert daily._state_read("user-a", "2026-12-26", "cnblogs", "tutorial") is None


@pytest.mark.asyncio
async def test_daily_publish_records_state_and_skips_second_run(monkeypatch: pytest.MonkeyPatch):
    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "title": "模型降级实测：503 后自动切换的完整步骤",
            "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制，给出可复用检查项。",
            "content_md": _long_content(),
            "tags": ["模型降级", "AI 写作"],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    first = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-26", dry_run=False
    )
    assert first["ok"] is True
    row = first["results"][0]
    assert row["status"] == "verified"
    assert row["url"].endswith("/p/123456")
    assert len(adapter.publish_calls) == 1
    assert len(list_publications("user-a")) == 1
    state = daily._state_read("user-a", "2026-12-26", "cnblogs", "tutorial")
    assert state is not None
    assert state["status"] == "verified"
    assert state["publication_id"] == row["publication_id"]

    second = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-26", dry_run=False
    )
    assert second["ok"] is True
    assert second["results"][0]["status"] == "skipped"
    assert len(adapter.publish_calls) == 1
    assert len(list_drafts("user-a")) == 1


@pytest.mark.asyncio
async def test_preflight_failure_stops_before_publish(monkeypatch: pytest.MonkeyPatch):
    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    adapter.preflight_result = {
        "ok": False,
        "errors": ["缺少题图 featured_image"],
        "warnings": [],
        "error": "缺少题图 featured_image",
    }
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "title": "模型降级实测：503 后自动切换的完整步骤",
            "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制，给出可复用检查项。",
            "content_md": _long_content(),
            "tags": [],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    result = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-26", dry_run=False
    )
    assert result["ok"] is False
    row = result["results"][0]
    assert row["status"] == "failed"
    assert row["stage"] == "preflight"
    assert "题图" in row["error"]
    assert adapter.publish_calls == []
    assert daily._state_read("user-a", "2026-12-26", "cnblogs", "tutorial")["status"] == "failed"


@pytest.mark.asyncio
async def test_ai_style_polish_pass_and_short_content_retry(monkeypatch: pytest.MonkeyPatch):
    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)
    calls: list[str] = []
    state = {"draft_calls": 0}

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(payload["action"])
        if payload["action"] == "polish":
            return {"content_md": _long_content(extra="\n\n润色后补上具体的验证过程与代码检查结果。")}
        state["draft_calls"] += 1
        if state["draft_calls"] == 1:
            return {
                "title": "模型降级实测：503 后自动切换的完整步骤",
                "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制，给出可复用检查项。",
                "content_md": "## 很短\n\n首先，这是一段不够长的初稿，只有几十个字。",
                "tags": [],
            }
        return {
            "title": "模型降级实测：503 后自动切换的完整步骤",
            "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制，给出可复用检查项。",
            "content_md": _long_content(extra="\n\n首先，这里还有一段模板化表达，综上所述需要润色。"),
            "tags": ["模型降级"],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    result = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-26", dry_run=True
    )
    assert result["ok"] is True
    assert calls == ["draft", "draft", "polish"]
    row = result["results"][0]
    assert any("篇幅不足" in item for item in row["warnings"])
    assert any("去 AI 腔润色" in item for item in row["warnings"])
    draft = get_draft("user-a", row["draft_id"])
    assert draft is not None
    assert "综上所述" not in draft["content_md"]


def test_unsupported_numeric_claims_flag_invented_quantities():
    brief = "验证记录：31 条相关测试通过，单次超时 75 秒，一次生成 1304 tokens。"
    text = "跑完 31 条测试，单次超时 75 秒；顺手把 43 篇任务停掉，节省了 2 个步骤。"
    claims = automation_style.unsupported_numeric_claims(text, brief)
    assert claims == ["43 篇"]
    assert automation_style.unsupported_numeric_claims("代码示例共 3 步，耗时 75 秒。", brief) == []


def test_style_hits_ignore_fenced_code_blocks():
    text = "```bash\n# 首先，这只是注释\n```\n\n综上所述，这不是真正的文章，而是模板。"
    hits = automation_style.find_ai_style_hits(text)
    assert any("综上所述" in item for item in hits)
    assert not any("首先" in item for item in hits)
    assert "综上所述" not in automation_style.find_ai_style_hits("正文只有一段具体的技术说明。")
    topics = daily.select_topic("cnblogs", "tutorial", "2026-12-26")
    assert topics["id"]
    assert daily.select_topic("cnblogs", "tutorial", "2026-12-26")["id"] == topics["id"]


def test_content_completeness_catches_truncated_and_external_images():
    issues = automation_style.content_completeness_issues(
        "## 实现\n\n正文写到一半\n\n```python\nclass Handler:\n    protocol"
    )
    assert any("代码块未闭合" in item for item in issues)
    issues = automation_style.content_completeness_issues(
        "## 复现\n\n原因就这样，最后 Python 下看 isolation_level，只有 None 才能"
    )
    assert any("结尾不完整" in item for item in issues)
    issues = automation_style.content_completeness_issues(
        "## 流程\n\n![审批流程](http://image.example.com/2023/a.png)\n\n结束。"
    )
    assert any("外部图片" in item for item in issues)
    assert automation_style.content_completeness_issues(
        "## 验证\n\n```python\nprint('ok')\n```\n\n后续再按环境核对。"
    ) == []


def test_unsupported_numeric_claims_include_units_and_benchmark_ranges():
    claims = automation_style.unsupported_numeric_claims(
        "显存约 2.4 GB，吞吐 28.5 ± 1.2，延迟 358 ± 42。", "只提到 A100 40GB 和显存估算公式。"
    )
    assert "2.4 GB" in claims
    assert "28.5 ± 1.2" in claims
    assert "358 ± 42" in claims


@pytest.mark.asyncio
async def test_truncated_article_is_retried_and_never_published(monkeypatch: pytest.MonkeyPatch):
    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)
    calls = {"draft": 0}

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if payload["action"] == "polish":
            return {"content_md": payload["content_md"]}
        calls["draft"] += 1
        return {
            "title": "SSE 断线重连丢事件：Python 256 条环形缓冲补发实现",
            "summary": "用环形缓冲保存最近事件并在重连时补发，超出边界后要求客户端重新拉取全量。",
            "content_md": _long_content() + "\n\n```python\nclass Handler(BaseHTTPRequestHandler):\n    protocol",
            "tags": ["SSE"],
        }

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    result = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-28", dry_run=True
    )
    assert result["ok"] is False
    row = result["results"][0]
    assert row["status"] == "failed"
    assert "正文不完整" in row["error"]
    assert calls["draft"] == 2
    assert adapter.publish_calls == []


def test_select_topic_skips_recent_topic_and_juejin_tags_stay_valid():
    base = daily.select_topic("csdn", "tutorial", "2026-12-28")
    skipped = daily.select_topic("csdn", "tutorial", "2026-12-28", recent_topic_ids={base["id"]})
    assert skipped["id"] != base["id"]
    tags = daily._normalize_tags(["vLLM", "GLM", "显存"], "juejin", {"keywords": ["vLLM", "显存"]})
    assert len(tags) == 3
    assert all(tag in daily._PLATFORM_TAGS["juejin"] for tag in tags)


@pytest.mark.asyncio
async def test_recheck_promotes_publication_once_per_day(monkeypatch: pytest.MonkeyPatch):
    from datetime import UTC, datetime

    from app.publishing.store import create_publication, get_publication

    record = create_publication(
        "user-a",
        {
            "draft_id": "d1",
            "platform": "cnblogs",
            "title": "文章标题",
            "post_id": "24101218",
            "url": "https://www.cnblogs.com/badhope/p/24101218",
            "status": "verification_failed",
            "error": "公开页暂时 404",
            "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        },
    )
    adapter = _FakeAdapter()

    def fake_verify(publication: dict[str, Any], user_id: str) -> dict[str, Any]:
        return {"ok": True, "status": "verified", "verification": {"ok": True}, "verified_at": "2026-12-28T00:00:00Z", "error": None}

    adapter.verify = fake_verify  # type: ignore[attr-defined]
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)
    updated = await daily.recheck_recent_publications("user-a", "cnblogs")
    assert updated == [{"id": record["id"], "status": "verified", "ok": True}]
    stored = get_publication("user-a", record["id"])
    assert stored and stored["status"] == "verified" and stored["error"] is None
    assert await daily.recheck_recent_publications("user-a", "cnblogs") == []


def test_numeric_claims_allow_numbers_present_in_code_examples():
    text = (
        "```python\ntime.sleep(0.5)\ntime.sleep(1.2)\n```\n\n"
        "正文：等待 0.5 秒、写锁持有时长 1.2 秒；后来把 9.9 秒的等待也写进了正文。"
    )
    claims = automation_style.unsupported_numeric_claims(text, "")
    assert "9.9 秒" in claims
    assert "0.5 秒" not in claims
    assert "1.2 秒" not in claims


def test_topic_quality_gate_rejects_known_mcp_api_mistakes():
    topic = next(item for item in daily._TOPICS["tutorial"] if item["id"] == "mcp-python-tool")
    assert daily._topic_quality_issues("示例里写了 from mcp_server import server, tool", topic)
    assert daily._topic_quality_issues("pipeline 使用 mcp-sqlite 作为库", topic)
    assert not daily._topic_quality_issues(
        "from mcp.server import MCPServer\nmcp = MCPServer('Demo')\n@mcp.tool()\ndef add(a: int, b: int) -> int: return a + b",
        topic,
    )
    instructions = daily._build_instructions("juejin", "tutorial", topic, "2026-12-30")
    for pattern in topic["forbidden_patterns"]:
        assert pattern not in instructions


def test_small_unit_count_is_not_treated_as_unsupported_numeric_claim():
    from app.publishing import automation_style

    assert automation_style.unsupported_numeric_claims("正文只写 1 字也不算跑题。", "素材") == []
    assert automation_style.unsupported_numeric_claims("把参数从 1 改到 500 个并发。", "素材") == ["500 个"]


def test_local_date_rejects_path_traversal_and_invalid_dates():
    assert daily._local_date("2026-12-26") == "2026-12-26"
    for bad in ("../../etc/passwd", "2026-2-3", "2026-02-30", "2026-12-26/../x"):
        with pytest.raises(ValueError):
            daily._local_date(bad)


@pytest.mark.asyncio
async def test_run_daily_rejects_invalid_date_before_any_io(monkeypatch: pytest.MonkeyPatch):
    _stub_images(monkeypatch)
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        await daily.run_daily_publishing(
            "user-a", "cnblogs", kind="tutorial", date="../../outside", dry_run=False
        )


@pytest.mark.asyncio
async def test_daily_slot_respects_account_rate_limit_pause(monkeypatch: pytest.MonkeyPatch):
    from app.publishing import account_state

    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)

    async def fail_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError("暂停期间不应生成文章")

    monkeypatch.setattr(assist, "generate_assist", fail_generate)
    account_state.record_rate_limit("user-a", "cnblogs", reason="请求数限制", minutes=30)
    result = await daily.run_daily_publishing(
        "user-a", "cnblogs", kind="tutorial", date="2026-12-26", dry_run=False
    )
    row = result["results"][0]
    assert row["status"] == "skipped"
    assert "限流暂停中" in row["reason"]
    assert adapter.publish_calls == []


@pytest.mark.asyncio
async def test_daily_slot_respects_failure_backoff(monkeypatch: pytest.MonkeyPatch):
    from app.publishing import publish_queue

    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)
    publish_queue.record_failure("cnblogs", base_seconds=120)
    try:
        result = await daily.run_daily_publishing(
            "user-a", "cnblogs", kind="tutorial", date="2026-12-27", dry_run=False
        )
    finally:
        publish_queue.clear_failures("cnblogs")
    row = result["results"][0]
    assert row["status"] == "skipped"
    assert "退避中" in row["reason"]
    assert adapter.publish_calls == []


@pytest.mark.asyncio
async def test_daily_slot_serializes_concurrent_runs(monkeypatch: pytest.MonkeyPatch):
    import asyncio

    _stub_images(monkeypatch)
    adapter = _FakeAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)
    draft_started = asyncio.Event()
    release_draft = asyncio.Event()

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if payload["action"] == "draft":
            draft_started.set()
            await release_draft.wait()
            return {
                "title": "模型降级实测：503 后自动切换的完整步骤",
                "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制，给出可复用检查项。",
                "content_md": _long_content(),
                "tags": ["模型降级", "AI 写作"],
            }
        return {"content_md": payload["content_md"]}

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    first_task = asyncio.create_task(
        daily.run_daily_publishing("user-a", "cnblogs", kind="tutorial", date="2026-12-29", dry_run=False)
    )
    await asyncio.wait_for(draft_started.wait(), timeout=5)
    second_task = asyncio.create_task(
        daily.run_daily_publishing("user-a", "cnblogs", kind="tutorial", date="2026-12-29", dry_run=False)
    )
    await asyncio.sleep(0.05)
    release_draft.set()
    first, second = await asyncio.gather(first_task, second_task)
    assert len(adapter.publish_calls) == 1
    assert len(list_drafts("user-a")) == 1
    assert sorted([first["results"][0]["status"], second["results"][0]["status"]]) == ["skipped", "verified"]


@pytest.mark.asyncio
async def test_daily_rate_limit_failure_updates_account_state(monkeypatch: pytest.MonkeyPatch):
    from app.publishing import account_state, publish_queue

    class _RateLimitAdapter(_FakeAdapter):
        def publish(self, draft: dict[str, Any], user_id: str, *, strict: bool = True) -> dict[str, Any]:
            self.publish_calls.append(draft)
            return {
                "ok": False,
                "status": "failed",
                "post_id": None,
                "post_type": draft.get("type") or "article",
                "url": "",
                "edit_url": "",
                "draft": False,
                "published": False,
                "fields": {},
                "uploaded_images": [],
                "warnings": [],
                "verification": None,
                "error": "请求数限制，请稍后再试",
            }

    _stub_images(monkeypatch)
    adapter = _RateLimitAdapter()
    monkeypatch.setattr(daily, "get_adapter", lambda platform: adapter)

    async def fake_generate(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if payload["action"] == "draft":
            return {
                "title": "模型降级实测：503 后自动切换的完整步骤",
                "summary": "从一次模型 503 出发，记录三级降级链的实现、验证与限制，给出可复用检查项。",
                "content_md": _long_content(),
                "tags": ["模型降级", "AI 写作"],
            }
        return {"content_md": payload["content_md"]}

    monkeypatch.setattr(assist, "generate_assist", fake_generate)
    try:
        result = await daily.run_daily_publishing(
            "user-a", "cnblogs", kind="tutorial", date="2026-12-30", dry_run=False
        )
        assert result["results"][0]["status"] == "failed"
        assert account_state.get_account_state("user-a", "cnblogs")["paused"] is True
        assert publish_queue.retry_after_seconds("cnblogs") > 0
    finally:
        publish_queue.clear_failures("cnblogs")
