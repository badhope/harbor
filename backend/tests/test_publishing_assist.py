"""Tests for model-backed publishing writing assistance."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.publishing import assist
from app.publishing import profile as publishing_profile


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
