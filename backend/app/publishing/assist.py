"""Model-backed writing assistance for the publishing workbench.

The assistant only produces suggestions for the editor; it never creates,
updates or publishes a draft by itself. Model calls go through Harbor's
existing model configuration and walk the configured fallback chain.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage

from harbor.config.app_config import get_app_config
from harbor.models import create_chat_model

from . import assist_usage
from . import profile as publishing_profile

logger = logging.getLogger(__name__)

AssistAction = Literal["draft", "polish", "metadata"]

_MIN_POLISH_CHARS = 20
_MIN_DRAFT_CHARS = 40
_ATTEMPT_TIMEOUT_FLOOR = 15.0
_ATTEMPT_TIMEOUT_CEILING = 75.0
_MAX_ATTEMPTS = 5


class AssistError(RuntimeError):
    """Base error for writing assistance."""


class ModelUnavailableError(AssistError):
    """Raised when every configured model candidate failed."""


def _clean_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    return text[:limit]


def _clean_tags(value: Any) -> list[str]:
    if isinstance(value, str):
        raw_items = re.split(r"[,，\n]", value)
    elif isinstance(value, list):
        raw_items = value
    else:
        raw_items = []
    tags: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        item = str(raw).strip().lstrip("#").strip()
        if not item:
            continue
        item = item[:80]
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        tags.append(item)
        if len(tags) >= 10:
            break
    return tags


def _normalize_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        chunks: list[str] = []
        for block in content:
            if isinstance(block, str):
                chunks.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    chunks.append(text)
                elif isinstance(block.get("content"), str):
                    chunks.append(str(block["content"]))
        return "\n".join(chunks).strip()
    return str(content or "").strip()


def _strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2:
            lines = lines[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
    return cleaned


def _parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = _strip_code_fence(text)
    candidates = [cleaned]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _system_prompt(profile: dict[str, Any]) -> str:
    rules = [
        "你是 Harbor 内容工作室的中文技术写作者。",
        "直接写具体事实、步骤、取舍与可验证结果；避免模板化开头、空洞总结、口号式排比和过度营销语气。",
        "不要机械使用「首先/其次/最后」「第一/第二/第三」分段，不要反复使用「不是……而是……」句式，段落长度随内容自然变化。",
        "不要编造不存在的命令、数据、链接、人物或经历；不确定的信息用自然方式提示读者核实。",
        "只输出要求的正文或 JSON，不要输出解释、前言或 Markdown 代码围栏包裹整段结果。",
    ]
    voice = str(profile.get("voice") or "").strip()
    if voice:
        rules.append(f"写作口吻：{voice}")
    taboos = [str(item).strip() for item in (profile.get("taboos") or []) if str(item).strip()]
    if taboos:
        rules.append(f"必须避开的内容禁区：{', '.join(taboos)}")
    signature_tags = [str(item).strip() for item in (profile.get("signature_tags") or []) if str(item).strip()]
    if signature_tags:
        rules.append(f"常用标签（可优先选用但不强制）：{', '.join(signature_tags)}")
    extra_rules = str(profile.get("extra_rules") or "").strip()
    if extra_rules:
        rules.append(f"补充规则：{extra_rules}")
    return "\n".join(rules)


def _platform_tag_guidance(platform: str) -> str:
    if platform == "csdn":
        return "标签 6–8 个"
    if platform == "juejin":
        return "标签 2–5 个"
    return "标签 4–8 个"


def _build_messages(action: AssistAction, payload: dict[str, Any], profile: dict[str, Any]) -> list[Any]:
    platform = str(payload.get("platform") or "cnblogs")
    title = str(payload.get("title") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    content = str(payload.get("content_md") or "").strip()
    tags = [str(item) for item in (payload.get("tags") or []) if str(item).strip()]
    instructions = str(payload.get("instructions") or "").strip()
    context = [
        f"目标平台：{platform}",
        f"当前标题：{title or '（空）'}",
        f"当前摘要：{summary or '（空）'}",
        f"当前标签：{', '.join(tags) if tags else '（空）'}",
        f"用户要求：{instructions or '（无额外要求）'}",
    ]
    if action == "draft":
        if content:
            context.append(
                "现有正文/大纲（作为素材或结构参考，不要机械重复，最终写成完整文章）：\n" + content
            )
        tag_rule = _platform_tag_guidance(platform)
        task = (
            "请基于上面的信息写一篇可直接发布的完整中文文章，并只返回一个合法 JSON 对象，格式为：\n"
            '{"title":"不超过 60 字的标题","summary":"60–110 字的摘要","content_md":"完整 Markdown 正文","tags":["标签1","标签2"]}\n'
            f"要求：标题准确具体，不使用问号式标题党；正文使用 Markdown 二级小标题、必要时给出可复现代码或步骤，1500–3000 字（用户有明确字数要求时按用户要求）；{tag_rule}。"
        )
    elif action == "polish":
        context.append("需要润色的正文：\n" + content)
        focus = instructions or "保持原意和结构，提升清晰度与可读性，减少空话和重复表达"
        task = (
            "请润色上面的 Markdown 正文，只返回润色后的完整 Markdown 正文，不要额外标题、解释或代码围栏。"
            f"润色重点：{focus}。必须保留原有事实、命令、代码块、链接、表格和结构，不要编造新的事实或删掉关键步骤。"
        )
    else:
        context.append("正文：\n" + content)
        tag_rule = _platform_tag_guidance(platform)
        task = (
            "请根据正文提炼发布所需的元信息，只返回一个合法 JSON 对象，格式为：\n"
            '{"title":"不超过 60 字的标题","summary":"60–110 字的摘要","tags":["标签1","标签2"]}\n'
            f"要求：标题准确具体、不使用问号式标题党；摘要说明文章解决的具体问题；{tag_rule}。"
        )
    human = "\n\n".join(context) + "\n\n" + task
    return [SystemMessage(content=_system_prompt(profile)), HumanMessage(content=human)]


def _model_candidates(config: Any, requested: str | None) -> list[tuple[str, Any]]:
    models = list(getattr(config, "models", None) or [])
    by_name = {
        str(getattr(model, "name", "")).strip(): model
        for model in models
        if str(getattr(model, "name", "")).strip()
    }
    if not by_name:
        raise ModelUnavailableError("尚未配置可用模型")
    if requested:
        first = requested.strip()
        if first not in by_name:
            raise ValueError(f"模型 {first} 不存在")
    else:
        first = str(getattr(models[0], "name", "")).strip()

    ordered: list[str] = []

    def add(name: str) -> None:
        if not name or name in ordered or name not in by_name:
            return
        ordered.append(name)
        for fallback in getattr(by_name[name], "fallbacks", None) or []:
            add(str(fallback))

    add(first)
    for model in models:
        add(str(getattr(model, "name", "")).strip())
    return [(name, by_name[name]) for name in ordered[:_MAX_ATTEMPTS]]


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _safe_error(exc: Exception) -> str:
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    message = re.sub(r"\b(?:sk|ghp|Bearer)[-_A-Za-z0-9.]{8,}", "[redacted]", message)
    return message[:180]


async def _invoke_candidate(name: str, messages: list[Any], config: Any, model_cfg: Any) -> str:
    raw_timeout = getattr(model_cfg, "request_timeout", None) or 60.0
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError):
        timeout = 60.0
    timeout = max(_ATTEMPT_TIMEOUT_FLOOR, min(timeout, _ATTEMPT_TIMEOUT_CEILING))

    async def _call() -> Any:
        model = await asyncio.to_thread(
            create_chat_model,
            name,
            app_config=config,
            attach_tracing=False,
        )
        return await model.ainvoke(messages)

    response = await asyncio.wait_for(_call(), timeout=timeout)
    content = _normalize_content(getattr(response, "content", response))
    usage = getattr(response, "usage_metadata", None)
    if not isinstance(usage, dict):
        metadata = getattr(response, "response_metadata", None)
        token_usage = metadata.get("token_usage") if isinstance(metadata, dict) else None
        usage = token_usage if isinstance(token_usage, dict) else {}
    prompt_tokens = _safe_int(usage.get("input_tokens") or usage.get("prompt_tokens"))
    completion_tokens = _safe_int(usage.get("output_tokens") or usage.get("completion_tokens"))
    total_tokens = _safe_int(usage.get("total_tokens")) or prompt_tokens + completion_tokens
    return {
        "content": content,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }


def _parse_action_response(action: AssistAction, text: str) -> dict[str, Any] | None:
    if action == "polish":
        cleaned = _strip_code_fence(text)
        if len(cleaned) < _MIN_POLISH_CHARS:
            return None
        return {"content_md": cleaned[:300_000]}

    parsed = _parse_json_object(text)
    if parsed is None:
        return None
    title = _clean_text(parsed.get("title"), 200)
    summary = _clean_text(parsed.get("summary"), 1000)
    tags = _clean_tags(parsed.get("tags"))
    if action == "metadata":
        if not title and not summary and not tags:
            return None
        return {
            "title": title or None,
            "summary": summary or None,
            "tags": tags or None,
        }

    content_md = _clean_text(parsed.get("content_md"), 300_000)
    if len(content_md) < _MIN_DRAFT_CHARS:
        return None
    if not title:
        return None
    return {
        "title": title,
        "summary": summary or None,
        "content_md": content_md,
        "tags": tags or None,
    }


async def generate_assist(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate or polish draft content using the configured model fallback chain."""
    action = str(payload.get("action") or "").strip().lower()
    if action not in {"draft", "polish", "metadata"}:
        raise ValueError("不支持的写作动作")
    action_typed: AssistAction = action  # type: ignore[assignment]
    content_md = str(payload.get("content_md") or "").strip()
    if action_typed in {"polish", "metadata"} and not content_md:
        raise ValueError("请先填写正文，再使用该写作动作")

    platform = str(payload.get("platform") or "cnblogs")
    profile = await asyncio.to_thread(publishing_profile.get_profile, user_id)
    messages = _build_messages(action_typed, payload, profile)
    config = await asyncio.to_thread(get_app_config)
    candidates = _model_candidates(config, payload.get("model"))
    started = time.monotonic()
    last_error = ""
    attempts = 0
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    failed_models: list[str] = []
    last_name = ""
    last_label = ""
    for name, model_cfg in candidates:
        attempts += 1
        last_name = name
        last_label = str(getattr(model_cfg, "display_name", None) or name)
        try:
            invoked = await _invoke_candidate(name, messages, config, model_cfg)
        except Exception as exc:  # noqa: BLE001 - try the next configured candidate
            failed_models.append(name)
            last_error = _safe_error(exc)
            logger.warning("Publishing assist candidate %s failed: %s", name, last_error)
            continue
        if isinstance(invoked, dict):
            raw = str(invoked.get("content") or "")
            attempt_prompt = _safe_int(invoked.get("prompt_tokens"))
            attempt_completion = _safe_int(invoked.get("completion_tokens"))
            attempt_total = _safe_int(invoked.get("total_tokens")) or attempt_prompt + attempt_completion
        else:
            raw = str(invoked or "")
            attempt_prompt = attempt_completion = attempt_total = 0
        prompt_tokens += attempt_prompt
        completion_tokens += attempt_completion
        total_tokens += attempt_total
        parsed = _parse_action_response(action_typed, raw)
        if parsed is None:
            failed_models.append(name)
            last_error = "模型返回内容为空或格式不符合要求"
            logger.warning("Publishing assist candidate %s returned invalid output", name)
            continue
        warnings: list[str] = []
        check_draft = {
            "title": parsed.get("title") or payload.get("title") or "",
            "summary": parsed.get("summary") or payload.get("summary") or "",
            "content_md": parsed.get("content_md") or payload.get("content_md") or "",
            "tags": parsed.get("tags") or payload.get("tags") or [],
        }
        profile_errors, profile_warnings = publishing_profile.check_content_against_profile(check_draft, profile)
        warnings.extend(profile_errors)
        warnings.extend(profile_warnings)
        result: dict[str, Any] = {
            "action": action_typed,
            "model": name,
            "model_label": last_label,
            "warnings": list(dict.fromkeys(warnings)),
            "attempts": attempts,
        }
        for key in ("title", "summary", "content_md", "tags"):
            if key in parsed:
                result[key] = parsed[key]
        await asyncio.to_thread(
            assist_usage.record_generation,
            user_id,
            action=action_typed,
            platform=platform,
            model=name,
            model_label=last_label,
            success=True,
            attempts=attempts,
            duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            failed_models=failed_models,
        )
        return result

    await asyncio.to_thread(
        assist_usage.record_generation,
        user_id,
        action=action_typed,
        platform=platform,
        model=last_name or "unavailable",
        model_label=last_label or "unavailable",
        success=False,
        attempts=attempts,
        duration_ms=int((time.monotonic() - started) * 1000),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        failed_models=failed_models,
        error=last_error,
    )
    raise ModelUnavailableError(f"模型暂时不可用：{last_error or '请稍后重试'}")
