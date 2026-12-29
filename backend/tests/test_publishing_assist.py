"""Tests for model-backed publishing writing assistance."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.publishing import assist, assist_usage
from app.publishing import profile as publishing_profile
from harbor.config import paths as paths_module
from harbor.config.paths import Paths


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(paths_module, "_paths", Paths(base_dir=tmp_path))
    yield

def _config(*models: Any) -> Any:
    return SimpleNamespace(models=list(models))


def _model(name: str, fallbacks: list[str] | None = None, label: str = "") -> Any:
    return SimpleNamespace(name=name, display_name=label or name, fallbacks=fallbacks or [])


def test_model_candidates_respects_requested_order_and_fallbacks():
    config = _config(
        _model("primary", ["backup-a"]),
        _model("backup-a"),
        _model("backup-b"),
    )
    assert [name for name, _ in assist._model_candidates(config, None)] == [
        "primary",
        "backup-a",
        "backup-b",
    ]
    assert [name for name, _ in assist._model_candidates(config, "backup-b")] == [
        "backup-b",
        "primary",
        "backup-a",
    ]
    with pytest.raises(ValueError):
        assist._model_candidates(config, "missing")
    with pytest.raises(assist.ModelUnavailableError):
        assist._model_candidates(_config(), None)


@pytest.mark.asyncio
async def test_generate_assist_falls_back_and_parses_fenced_draft(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary", ["backup"], "主模型"), _model("backup", label="备用模型"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(
        publishing_profile,
        "get_profile",
        lambda user_id: {"taboos": ["韭菜"], "signature_tags": ["Rubbish"]},
    )
    calls: list[str] = []

    async def fake_invoke(name: str, messages: list[Any], cfg: Any, model_cfg: Any) -> str:
        calls.append(name)
        if name == "primary":
            raise RuntimeError("503 upstream unavailable")
        return (
            "```json\n"
            '{"title": "Harbor 发布工作台实测", "summary": "记录一次真实发布流程。",'
            ' "content_md": "## 准备\\n\\n先检查正文与标签，再运行发布前检查，最后核对回读结果，不要割韭菜。",'
            ' "tags": ["Harbor", "#Harbor", "发布"]}\n'
            "```"
        )

    monkeypatch.setattr(assist, "_invoke_candidate", fake_invoke)
    result = await assist.generate_assist(
        "user-a",
        {
            "action": "draft",
            "instructions": "写一篇实测教程",
            "platform": "csdn",
            "title": "",
            "summary": "",
            "content_md": "",
            "tags": [],
        },
    )
    assert calls == ["primary", "backup"]
    assert result["model"] == "backup"
    assert result["model_label"] == "备用模型"
    assert result["attempts"] == 2
    assert result["title"] == "Harbor 发布工作台实测"
    assert result["tags"] == ["Harbor", "发布"]
    assert any("韭菜" in item for item in result["warnings"])
    assert any("Rubbish" in item for item in result["warnings"])


@pytest.mark.asyncio
async def test_generate_assist_polish_strips_code_fence(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(publishing_profile, "get_profile", lambda user_id: {})

    async def fake_invoke(name: str, messages: list[Any], cfg: Any, model_cfg: Any) -> str:
        return "```markdown\n## 正文\n\n润色后的完整内容，保留原有步骤和代码示例。\n```"

    monkeypatch.setattr(assist, "_invoke_candidate", fake_invoke)
    result = await assist.generate_assist(
        "user-a",
        {
            "action": "polish",
            "instructions": "更紧凑",
            "platform": "cnblogs",
            "content_md": "## 正文\n\n原始内容，包含步骤和代码示例。",
            "tags": [],
        },
    )
    assert result["content_md"].startswith("## 正文")
    assert "```" not in result["content_md"]
    assert "title" not in result


@pytest.mark.asyncio
async def test_generate_assist_rejects_empty_content_for_polish():
    with pytest.raises(ValueError):
        await assist.generate_assist(
            "user-a",
            {"action": "polish", "content_md": "   ", "platform": "cnblogs"},
        )
    with pytest.raises(ValueError):
        await assist.generate_assist(
            "user-a",
            {"action": "metadata", "content_md": "", "platform": "juejin"},
        )


@pytest.mark.asyncio
async def test_generate_assist_raises_when_all_models_fail(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary", ["backup"]), _model("backup"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(publishing_profile, "get_profile", lambda user_id: {})

    async def fake_invoke(name: str, messages: list[Any], cfg: Any, model_cfg: Any) -> str:
        raise RuntimeError("503 unavailable")

    monkeypatch.setattr(assist, "_invoke_candidate", fake_invoke)
    with pytest.raises(assist.ModelUnavailableError) as exc_info:
        await assist.generate_assist(
            "user-a",
            {"action": "metadata", "content_md": "足够长的正文内容，用于测试模型全部失败。", "platform": "csdn"},
        )
    assert "模型暂时不可用" in str(exc_info.value)
    summary = assist_usage.get_usage_summary("user-a")
    assert summary["today"]["requests"] == 1
    assert summary["today"]["failed"] == 1
    assert summary["recent"][0]["success"] is False
    assert summary["recent"][0]["attempts"] == 2
    assert summary["recent"][0]["failed_models"] == ["primary", "backup"]


@pytest.mark.asyncio
async def test_generate_assist_records_tokens_and_fallback_usage(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary", ["backup"], "主模型"), _model("backup", label="备用模型"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(publishing_profile, "get_profile", lambda user_id: {})

    async def fake_invoke(name: str, messages: list[Any], cfg: Any, model_cfg: Any) -> dict[str, Any]:
        if name == "primary":
            raise RuntimeError("429 rate limited")
        return {
            "content": json.dumps(
                {
                    "title": "生成结果标题",
                    "summary": "生成结果摘要",
                    "content_md": "## 正文\n\n这是一段足够长的生成正文内容，用来验证 token 和用量记录。",
                    "tags": ["Harbor", "写作"],
                },
                ensure_ascii=False,
            ),
            "prompt_tokens": 120,
            "completion_tokens": 80,
            "total_tokens": 200,
        }

    monkeypatch.setattr(assist, "_invoke_candidate", fake_invoke)
    result = await assist.generate_assist(
        "user-a",
        {"action": "metadata", "content_md": "用于提炼元信息的原始正文内容。", "platform": "juejin", "instructions": "更具体"},
    )
    assert result["model"] == "backup"
    summary = assist_usage.get_usage_summary("user-a")
    assert summary["today"]["requests"] == 1
    assert summary["today"]["succeeded"] == 1
    assert summary["today"]["failed"] == 0
    assert summary["today"]["prompt_tokens"] == 120
    assert summary["today"]["completion_tokens"] == 80
    assert summary["today"]["total_tokens"] == 200
    assert summary["totals"]["total_tokens"] == 200
    assert summary["models"][0]["model"] == "backup"
    assert summary["models"][0]["model_label"] == "备用模型"
    assert summary["recent"][0]["failed_models"] == ["primary"]
    assert summary["recent"][0]["duration_ms"] >= 0



def test_extract_partial_json_string_handles_partial_escapes():
    raw = '{"title":"标题","content_md":"## 第一段\\n\\n包含\\"引号\\"和\\u4e2d文'
    assert assist._extract_partial_json_string(raw, "content_md") == '## 第一段\n\n包含"引号"和中文'
    assert assist._extract_partial_json_string('{"title":"只有标题"', "content_md") == ""
    assert assist._extract_partial_json_string('{"content_md":"abc\\', "content_md") == "abc"


@pytest.mark.asyncio
async def test_generate_assist_stream_draft_yields_incremental_content(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary", label="主模型"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(publishing_profile, "get_profile", lambda user_id: {})
    payload_json = json.dumps(
        {
            "title": "流式标题",
            "summary": "流式摘要",
            "content_md": "## 流式正文\n\n第一段内容，包含\"引号\"与\n换行，并且继续写下去以便验证流式输出的完整性。\n\n第二段内容已经足够长，可以正常通过正文长度校验。",
            "tags": ["Harbor", "流式"],
        },
        ensure_ascii=False,
    )
    # Split mid-escape and mid-key to exercise incremental extraction.
    parts = [payload_json[:25], payload_json[25:70], payload_json[70:120], payload_json[120:]]

    async def fake_stream(name, messages, cfg, model_cfg, usage_out):
        for chunk in parts:
            yield chunk
        usage_out.update({"prompt_tokens": 100, "completion_tokens": 150, "total_tokens": 250})

    monkeypatch.setattr(assist, "_stream_candidate", fake_stream)
    events = [
        event
        async for event in assist.generate_assist_stream(
            "user-a",
            {"action": "draft", "platform": "csdn", "instructions": "写流式测试"},
        )
    ]
    assert events[0] == {"type": "attempt", "attempt": 1, "model": "primary", "model_label": "主模型"}
    deltas = "".join(event["text"] for event in events if event["type"] == "delta")
    assert deltas == "## 流式正文\n\n第一段内容，包含\"引号\"与\n换行，并且继续写下去以便验证流式输出的完整性。\n\n第二段内容已经足够长，可以正常通过正文长度校验。"
    done = [event for event in events if event["type"] == "done"]
    assert len(done) == 1
    assert done[0]["result"]["title"] == "流式标题"
    assert done[0]["result"]["tags"] == ["Harbor", "流式"]
    summary = assist_usage.get_usage_summary("user-a")
    assert summary["today"]["succeeded"] == 1
    assert summary["today"]["total_tokens"] == 250
    assert summary["recent"][0]["action"] == "draft"


@pytest.mark.asyncio
async def test_generate_assist_stream_falls_back_and_records_failed_attempt(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary", ["backup"], "主模型"), _model("backup", label="备用模型"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(publishing_profile, "get_profile", lambda user_id: {})
    calls: list[str] = []

    async def fake_stream(name, messages, cfg, model_cfg, usage_out):
        calls.append(name)
        if name == "primary":
            yield '{"title":"坏的"'
            raise RuntimeError("stream interrupted")
        yield json.dumps(
            {
                "title": "备用模型生成的标题",
                "summary": "备用模型生成的摘要",
                "content_md": "## 正文\n\n这是备用模型生成的足够长的正文内容，用来验证回退后的最终结果可以被正确解析。",
                "tags": ["备用"],
            },
            ensure_ascii=False,
        )
        usage_out.update({"prompt_tokens": 11, "completion_tokens": 22, "total_tokens": 33})

    monkeypatch.setattr(assist, "_stream_candidate", fake_stream)
    events = [
        event
        async for event in assist.generate_assist_stream(
            "user-a",
            {"action": "draft", "platform": "cnblogs", "instructions": "写测试"},
        )
    ]
    attempts = [event for event in events if event["type"] == "attempt"]
    assert [event["model"] for event in attempts] == ["primary", "backup"]
    done = [event for event in events if event["type"] == "done"]
    assert done[0]["result"]["model"] == "backup"
    assert done[0]["result"]["attempts"] == 2
    assert calls == ["primary", "backup"]
    summary = assist_usage.get_usage_summary("user-a")
    assert summary["recent"][0]["failed_models"] == ["primary"]
    assert summary["recent"][0]["attempts"] == 2


@pytest.mark.asyncio
async def test_generate_assist_stream_polish_deltas_and_error_event(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary", ["backup"], "主模型"), _model("backup"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(publishing_profile, "get_profile", lambda user_id: {})
    polish_parts = ["## 标题\n\n", "润色后的第一段内容，", "保留所有步骤和代码示例。"]

    async def fake_stream(name, messages, cfg, model_cfg, usage_out):
        for chunk in polish_parts:
            yield chunk
        usage_out.update({"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50})

    monkeypatch.setattr(assist, "_stream_candidate", fake_stream)
    events = [
        event
        async for event in assist.generate_assist_stream(
            "user-a",
            {"action": "polish", "platform": "cnblogs", "content_md": "原始正文，包含步骤和代码示例。"},
        )
    ]
    deltas = "".join(event["text"] for event in events if event["type"] == "delta")
    assert deltas == "".join(polish_parts)
    assert events[-1]["type"] == "done"
    assert events[-1]["result"]["content_md"] == "".join(polish_parts)

    async def always_fail(name, messages, cfg, model_cfg, usage_out):
        if False:
            yield ""
        raise RuntimeError("503 upstream down")

    monkeypatch.setattr(assist, "_stream_candidate", always_fail)
    error_events = [
        event
        async for event in assist.generate_assist_stream(
            "user-b",
            {"action": "metadata", "platform": "csdn", "content_md": "足够长的原始正文内容。"},
        )
    ]
    assert error_events[-1]["type"] == "error"
    assert error_events[-1]["status"] == 503
    assert "模型暂时不可用" in error_events[-1]["message"]
    summary_b = assist_usage.get_usage_summary("user-b")
    assert summary_b["today"]["failed"] == 1
    assert summary_b["recent"][0]["success"] is False


def test_parse_action_response_salvages_malformed_json_strings():
    raw = (
        '{"title":"容错标题","summary":"容错摘要","content_md":"## 正文\n\n这里包含未转义的换行，'
        '但是字段内容本身是可读的足够长正文，用于验证 JSON 容错恢复不会把整篇文章丢掉。",'
        '"tags":["Harbor","容错"]}'
    )
    parsed = assist._parse_action_response("draft", raw)
    assert parsed is not None
    assert parsed["title"] == "容错标题"
    assert parsed["content_md"].startswith("## 正文")
    assert parsed["tags"] == ["Harbor", "容错"]


def test_assist_parse_json_object_handles_prose_and_braces() -> None:
    from app.publishing.assist import _parse_json_object

    parsed = _parse_json_object('下面是结果：\n```json\n{"title":"标题 {x}","content_md":"正文 {a}","tags":["A"]}\n```\n多余的大括号 }')
    assert parsed == {"title": "标题 {x}", "content_md": "正文 {a}", "tags": ["A"]}


@pytest.mark.asyncio
async def test_generate_assist_falls_back_when_model_hits_output_limit(monkeypatch: pytest.MonkeyPatch):
    config = _config(_model("primary", ["backup"]), _model("backup", label="备用模型"))
    monkeypatch.setattr(assist, "get_app_config", lambda: config)
    monkeypatch.setattr(publishing_profile, "get_profile", lambda user_id: {})
    calls: list[str] = []

    async def fake_invoke(name: str, messages: list[Any], cfg: Any, model_cfg: Any) -> dict[str, Any]:
        calls.append(name)
        if name == "primary":
            return {
                "content": '{"title": "截断", "summary": "截断", "content_md": "## 正文\\n\\n```python\\nclass A:',
                "finish_reason": "length",
                "prompt_tokens": 100,
                "completion_tokens": 8192,
                "total_tokens": 8292,
            }
        return {
            "content": '{"title": "完整文章", "summary": "这是完整摘要，说明具体做法与限制。", "content_md": "## 正文\\n\\n完整正文在这里说明具体步骤、验证结果和限制条件，确保长度超过最低要求。", "tags": ["Python"]}',
            "finish_reason": "stop",
            "prompt_tokens": 100,
            "completion_tokens": 200,
            "total_tokens": 300,
        }

    monkeypatch.setattr(assist, "_invoke_candidate", fake_invoke)
    result = await assist.generate_assist(
        "user-a",
        {"action": "draft", "platform": "cnblogs", "title": "", "summary": "", "content_md": "", "tags": []},
    )
    assert calls == ["primary", "backup"]
    assert result["title"] == "完整文章"
    assert result["model"] == "backup"


def test_model_candidates_keep_explicit_priority_before_fallbacks(monkeypatch: pytest.MonkeyPatch):
    config = _config(
        _model("first", ["stale-a", "stale-b", "stale-c"]),
        _model("stale-a"),
        _model("stale-b"),
        _model("stale-c"),
        _model("second"),
        _model("third"),
    )
    monkeypatch.setenv("HARBOR_PUBLISHING_MODELS", "first,second,third")
    assert [name for name, _ in assist._model_candidates(config, None)] == [
        "first",
        "second",
        "third",
        "stale-a",
        "stale-b",
        "stale-c",
    ]
