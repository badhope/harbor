"""Model-backed writing assistance for the publishing workbench.

The assistant only produces suggestions for the editor; it never creates,
updates or publishes a draft by itself. Model calls go through Harbor's
existing model configuration and walk the configured fallback chain.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.utils.json import parse_partial_json

from harbor.config.app_config import get_app_config
from harbor.models import create_chat_model

from . import assist_usage
from . import profile as publishing_profile

logger = logging.getLogger(__name__)

AssistAction = Literal["draft", "polish", "metadata"]

_MIN_POLISH_CHARS = 20
_MIN_DRAFT_CHARS = 40
_ATTEMPT_TIMEOUT_FLOOR = 15.0
_ATTEMPT_TIMEOUT_CEILING = 240.0
_MAX_ATTEMPTS = 8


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
    """Parse the first complete JSON object, tolerating prose or code fences around it."""
    cleaned = _strip_code_fence(text)
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", cleaned):
        try:
            parsed, _ = decoder.raw_decode(cleaned, match.start())
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _system_prompt(profile: dict[str, Any]) -> str:
    rules = [
        "你是一个写过真实项目的中文技术作者，不装专家，也不写成公众号模板。",
        "直接写具体事实、步骤、取舍与可验证结果；避免模板化开头、空洞总结、口号式排比和过度营销语气。",
        "段落像真人写的：一段 1–3 句，平均句长 20 字左右，长段和单句成段交错；不要每段都三句、不要连续三段一样长、不要一段塞五句。",
        "不要机械使用「首先/其次/最后」「第一/第二/第三」「一方面/另一方面」结构化段落；不要用「不是……而是……」「不仅……而且……」「既……又……」句式。",
        "不要写空泛词：赋能、抓手、闭环、护城河、极大提升、显著优化、未来可期、一文讲透、深度解析、多维度、全方位；不要凑三点五点清单。",
        "开头 100 字内给具体场景、故障、动作或结果，不用「在当今」「随着……的发展」「本文将」起手；结尾写具体未解决的问题或下一步，不写「综上所述」「值得注意的是」「希望对你有帮助」「你怎么看」。",
        "代码块必须完整可复制；不把伪代码冒充真实运行结果，不编造公司新闻、人物、薪资、面试或精确统计。",
        "不要编造不存在的命令、数据、链接、人物或经历；不确定的信息用自然方式提示读者核实。",
        "标题写窄题：具体对象/工具/报错 + 动作 + 结果，不写问号党、夸张标题、内部项目名或 System 404 之类程序前缀。",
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
    ordered: list[str] = []

    def add(name: str) -> None:
        if not name or name in ordered or name not in by_name:
            return
        ordered.append(name)
        for fallback in getattr(by_name[name], "fallbacks", None) or []:
            add(str(fallback))

    if requested:
        first = requested.strip()
        if first not in by_name:
            raise ValueError(f"模型 {first} 不存在")
        add(first)
    else:
        # Prefer the operator-selected high-quality free models for writing
        # while the global chat model order stays untouched. Add every explicit
        # priority before expanding per-model fallbacks so one model's long stale
        # chain cannot crowd the rest of the operator list out of _MAX_ATTEMPTS.
        priority = [
            item.strip()
            for item in (os.getenv("HARBOR_PUBLISHING_MODELS") or "").split(",")
            if item.strip()
        ]
        for name in priority:
            if name in by_name and name not in ordered:
                ordered.append(name)
        for name in priority:
            if name in by_name:
                for fallback in getattr(by_name[name], "fallbacks", None) or []:
                    add(str(fallback))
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


def _attempt_timeout(model_cfg: Any) -> float:
    raw_timeout = getattr(model_cfg, "request_timeout", None) or 60.0
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError):
        timeout = 60.0
    return max(_ATTEMPT_TIMEOUT_FLOOR, min(timeout, _ATTEMPT_TIMEOUT_CEILING))


def _extract_usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage_metadata", None)
    if not isinstance(usage, dict):
        metadata = getattr(response, "response_metadata", None)
        token_usage = metadata.get("token_usage") if isinstance(metadata, dict) else None
        usage = token_usage if isinstance(token_usage, dict) else {}
    prompt_tokens = _safe_int(usage.get("input_tokens") or usage.get("prompt_tokens"))
    completion_tokens = _safe_int(usage.get("output_tokens") or usage.get("completion_tokens"))
    total_tokens = _safe_int(usage.get("total_tokens")) or prompt_tokens + completion_tokens
    if not (prompt_tokens or completion_tokens or total_tokens):
        return {}
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }


def _finish_reason(response: Any) -> str:
    """Return the provider finish/stop reason when the SDK exposes it."""
    metadata = getattr(response, "response_metadata", None)
    if not isinstance(metadata, dict):
        metadata = {}
    for key in ("finish_reason", "stop_reason", "finishReason", "stopReason"):
        value = metadata.get(key)
        if value:
            return str(value).strip().lower()
    return ""


_TRUNCATED_FINISH_REASONS = {"length", "max_tokens", "max_output_tokens", "model_length"}


async def _invoke_candidate(name: str, messages: list[Any], config: Any, model_cfg: Any) -> dict[str, Any]:
    timeout = _attempt_timeout(model_cfg)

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
    usage = _extract_usage(response)
    return {
        "content": content,
        "finish_reason": _finish_reason(response),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
    }


async def _stream_candidate(
    name: str,
    messages: list[Any],
    config: Any,
    model_cfg: Any,
    usage_out: dict[str, int],
) -> AsyncIterator[str]:
    timeout = _attempt_timeout(model_cfg)
    model = await asyncio.to_thread(
        create_chat_model,
        name,
        app_config=config,
        attach_tracing=False,
    )
    iterator = model.astream(messages).__aiter__()
    deadline = time.monotonic() + timeout
    finish_reason = ""
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("模型流式响应超时")
            try:
                chunk = await asyncio.wait_for(iterator.__anext__(), timeout=remaining)
            except StopAsyncIteration:
                break
            usage = _extract_usage(chunk)
            if usage:
                usage_out.update(usage)
            chunk_reason = _finish_reason(chunk)
            if chunk_reason:
                finish_reason = chunk_reason
            text = _normalize_content(getattr(chunk, "content", ""))
            if text:
                yield text
        if finish_reason in _TRUNCATED_FINISH_REASONS:
            raise RuntimeError("模型输出达到长度上限，内容被截断")
    finally:
        aclose = getattr(iterator, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception:  # noqa: BLE001 - best-effort stream cleanup
                pass


def _parse_partial_object(raw: str) -> dict[str, Any] | None:
    """Parse the first object (even truncated) with LangChain's battle-tested repairer."""
    cleaned = _strip_code_fence(str(raw or ""))
    for match in re.finditer(r"\{", cleaned):
        try:
            parsed = parse_partial_json(cleaned[match.start() :])
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _extract_partial_json_string(raw: str, key: str) -> str:
    """Extract a string field from a streaming/truncated JSON response."""
    parsed = _parse_partial_object(raw)
    value = parsed.get(key) if isinstance(parsed, dict) else None
    return value if isinstance(value, str) else ""


def _extract_json_string_array(raw: str, key: str) -> list[str]:
    parsed = _parse_partial_object(raw)
    value = parsed.get(key) if isinstance(parsed, dict) else None
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _salvage_action_fields(text: str, action: AssistAction) -> dict[str, Any] | None:
    """Recover fields from slightly malformed or truncated model JSON."""
    parsed = _parse_partial_object(text)
    if parsed is None:
        return None
    if action == "draft":
        content_md = parsed.get("content_md")
        if not isinstance(content_md, str) or not content_md.strip():
            return None
        return {
            "title": parsed.get("title") if isinstance(parsed.get("title"), str) else "",
            "summary": parsed.get("summary") if isinstance(parsed.get("summary"), str) else "",
            "content_md": content_md,
            "tags": _extract_json_string_array(text, "tags"),
        }
    title = parsed.get("title") if isinstance(parsed.get("title"), str) else ""
    summary = parsed.get("summary") if isinstance(parsed.get("summary"), str) else ""
    tags = _extract_json_string_array(text, "tags")
    if not (title or summary or tags):
        return None
    return {"title": title, "summary": summary, "tags": tags}


def _parse_action_response(action: AssistAction, text: str) -> dict[str, Any] | None:
    if action == "polish":
        cleaned = _strip_code_fence(text)
        if len(cleaned) < _MIN_POLISH_CHARS:
            return None
        return {"content_md": cleaned[:300_000]}

    parsed = _parse_json_object(text)
    if parsed is None:
        parsed = _salvage_action_fields(text, action)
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


def _result_from_parsed(
    action: AssistAction,
    payload: dict[str, Any],
    parsed: dict[str, Any],
    profile: dict[str, Any],
    model: str,
    model_label: str,
    attempts: int,
) -> dict[str, Any]:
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
        "action": action,
        "model": model,
        "model_label": model_label,
        "warnings": list(dict.fromkeys(warnings)),
        "attempts": attempts,
    }
    for key in ("title", "summary", "content_md", "tags"):
        if key in parsed:
            result[key] = parsed[key]
    return result


async def _prepare_run(
    user_id: str, payload: dict[str, Any]
) -> tuple[AssistAction, str, list[Any], Any, list[tuple[str, Any]], dict[str, Any]]:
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
    return action_typed, platform, messages, config, candidates, profile


def _usage_from_candidate_result(invoked: Any) -> tuple[str, int, int, int]:
    if isinstance(invoked, dict):
        raw = str(invoked.get("content") or "")
        prompt_tokens = _safe_int(invoked.get("prompt_tokens"))
        completion_tokens = _safe_int(invoked.get("completion_tokens"))
        total_tokens = _safe_int(invoked.get("total_tokens")) or prompt_tokens + completion_tokens
        return raw, prompt_tokens, completion_tokens, total_tokens
    return str(invoked or ""), 0, 0, 0


def _candidate_was_truncated(invoked: Any) -> bool:
    if not isinstance(invoked, dict):
        return False
    return str(invoked.get("finish_reason") or "").strip().lower() in _TRUNCATED_FINISH_REASONS


async def generate_assist(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate or polish draft content using the configured model fallback chain."""
    action_typed, platform, messages, config, candidates, profile = await _prepare_run(user_id, payload)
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
        raw, attempt_prompt, attempt_completion, attempt_total = _usage_from_candidate_result(invoked)
        prompt_tokens += attempt_prompt
        completion_tokens += attempt_completion
        total_tokens += attempt_total
        if _candidate_was_truncated(invoked):
            failed_models.append(name)
            last_error = "模型输出达到长度上限，内容被截断"
            logger.warning("Publishing assist candidate %s hit its output length limit", name)
            continue
        parsed = _parse_action_response(action_typed, raw)
        if parsed is None:
            failed_models.append(name)
            last_error = "模型返回内容为空或格式不符合要求"
            logger.warning("Publishing assist candidate %s returned invalid output", name)
            continue
        if action_typed == "draft":
            from .automation_style import content_completeness_issues

            draft_content = str(parsed.get("content_md") or "")
            issues = content_completeness_issues(draft_content)
            if issues:
                failed_models.append(name)
                last_error = "模型返回草稿不完整：" + "；".join(issues[:3])
                logger.warning("Publishing assist candidate %s returned incomplete draft: %s", name, last_error)
                continue
        result = _result_from_parsed(action_typed, payload, parsed, profile, name, last_label, attempts)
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


async def generate_assist_stream(user_id: str, payload: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    """Stream writing-assistant progress, deltas, and a final result as NDJSON events."""
    started = time.monotonic()
    try:
        action_typed, platform, messages, config, candidates, profile = await _prepare_run(user_id, payload)
    except ValueError as exc:
        yield {"type": "error", "message": str(exc), "status": 400}
        return

    attempts = 0
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    failed_models: list[str] = []
    last_error = ""
    last_name = ""
    last_label = ""
    for name, model_cfg in candidates:
        attempts += 1
        last_name = name
        last_label = str(getattr(model_cfg, "display_name", None) or name)
        yield {"type": "attempt", "attempt": attempts, "model": name, "model_label": last_label}
        usage_out = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        chunks: list[str] = []
        emitted_content = 0
        try:
            async for chunk in _stream_candidate(name, messages, config, model_cfg, usage_out):
                chunks.append(chunk)
                if action_typed == "polish":
                    yield {"type": "delta", "text": chunk}
                elif action_typed == "draft":
                    raw_so_far = "".join(chunks)
                    partial = _extract_partial_json_string(raw_so_far, "content_md")
                    if len(partial) > emitted_content:
                        yield {"type": "delta", "text": partial[emitted_content:]}
                        emitted_content = len(partial)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - try the next configured candidate
            failed_models.append(name)
            last_error = _safe_error(exc)
            prompt_tokens += _safe_int(usage_out.get("prompt_tokens"))
            completion_tokens += _safe_int(usage_out.get("completion_tokens"))
            total_tokens += _safe_int(usage_out.get("total_tokens"))
            logger.warning("Publishing assist stream candidate %s failed: %s", name, last_error)
            continue

        prompt_tokens += _safe_int(usage_out.get("prompt_tokens"))
        completion_tokens += _safe_int(usage_out.get("completion_tokens"))
        total_tokens += _safe_int(usage_out.get("total_tokens")) or (
            _safe_int(usage_out.get("prompt_tokens")) + _safe_int(usage_out.get("completion_tokens"))
        )
        raw = "".join(chunks)
        parsed = _parse_action_response(action_typed, raw)
        if parsed is None:
            failed_models.append(name)
            last_error = "模型返回内容为空或格式不符合要求"
            logger.warning("Publishing assist stream candidate %s returned invalid output", name)
            continue
        result = _result_from_parsed(action_typed, payload, parsed, profile, name, last_label, attempts)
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
        yield {"type": "done", "result": result}
        return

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
    yield {"type": "error", "message": f"模型暂时不可用：{last_error or '请稍后重试'}", "status": 503}
