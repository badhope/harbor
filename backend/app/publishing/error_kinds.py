"""Structured classification for publish failures and unverified records.

Postiz classifies provider failures into ``refresh-token`` / ``bad-body`` /
``retry`` / ``disconnect`` so the worker can decide whether a retry is safe.
Harbor never retries an ambiguous publish automatically, but operators still
need to know what kind of action is required.  This module derives one stable
code + operator hint from the human-readable error text already stored on
publication records.  Existing records stay compatible: classification runs on
read when ``error_kind`` was not persisted yet.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ErrorKind:
    code: str
    label: str
    hint: str
    retryable: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


_ERROR_KINDS: dict[str, ErrorKind] = {
    "auth": ErrorKind(
        code="auth",
        label="登录态失效",
        hint="重新从已登录浏览器导出该平台会话后再发布。",
    ),
    "captcha": ErrorKind(
        code="captcha",
        label="验证码/人机验证",
        hint="需要人工在浏览器完成验证，验证后重试。",
    ),
    "rate_limit": ErrorKind(
        code="rate_limit",
        label="频率限制/额度不足",
        hint="平台频控或模型额度受限，稍后重试或切换模型。",
        retryable=True,
    ),
    "validation": ErrorKind(
        code="validation",
        label="发布前校验未通过",
        hint="按错误信息修改稿件字段或发布设置后重试。",
    ),
    "review": ErrorKind(
        code="review",
        label="审核中/回读未确认",
        hint="平台可能仍在审核或异步回写，等待后重新复检，不要重复发布。",
    ),
    "transient": ErrorKind(
        code="transient",
        label="临时故障",
        hint="网络或平台临时不可用，稍后重试前先复检是否已发布。",
        retryable=True,
    ),
    "unknown": ErrorKind(
        code="unknown",
        label="未分类错误",
        hint="先查看错误详情并复检公开页，确认未发布后再重试。",
    ),
}

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "auth",
        re.compile(
            r"登录|会话|未登录|重新导出|401|unauthorized|authenticat|cookie|token.{0,8}(?:失效|过期)",
            re.IGNORECASE,
        ),
    ),
    (
        "captcha",
        re.compile(r"验证码|滑块|人机验证|安全验证|captcha|验证失败", re.IGNORECASE),
    ),
    (
        "rate_limit",
        re.compile(
            r"429|限流|频繁|额度|quota|rate.?limit|3小时之内|投稿.{0,6}限制|请求数限制",
            re.IGNORECASE,
        ),
    ),
    (
        "review",
        re.compile(
            r"审核中|待审核|审核未通过|未公开|回读.{0,8}(?:未|失败|不)|verification.?failed|尚未公开|状态是.{0,4}审核|文章状态|公开页.{0,8}404|\b404\b",
            re.IGNORECASE,
        ),
    ),
    (
        "validation",
        re.compile(
            r"预检|校验|标签|封面|标题|摘要|参数|不能为空|过长|不足|不支持|未填好|必填|格式|未达到|不符合|禁用写法|素材未支持",
            re.IGNORECASE,
        ),
    ),
    (
        "transient",
        re.compile(
            r"timeout|timed out|超时|连接|connection|网络|502|503|504|temporarily|稍后重试|服务不可用",
            re.IGNORECASE,
        ),
    ),
)


def classify_publish_error(error: str | None, *, status: str | None = None) -> dict[str, Any] | None:
    """Return a stable classification dict, or ``None`` when there is no error."""
    text = str(error or "").strip()
    if not text:
        if str(status or "") == "verification_failed":
            return _ERROR_KINDS["review"].as_dict()
        return None
    for code, pattern in _PATTERNS:
        if pattern.search(text):
            return _ERROR_KINDS[code].as_dict()
    return _ERROR_KINDS["unknown"].as_dict()


def classify_record_error(record: dict[str, Any]) -> dict[str, Any] | None:
    """Classify a stored publication record, preferring a persisted code."""
    stored = str(record.get("error_kind") or "").strip()
    if stored in _ERROR_KINDS:
        return _ERROR_KINDS[stored].as_dict()
    return classify_publish_error(
        str(record.get("error") or "") or None,
        status=str(record.get("status") or ""),
    )


def error_kind_label(code: str | None) -> str:
    return (_ERROR_KINDS.get(str(code or "")) or _ERROR_KINDS["unknown"]).label