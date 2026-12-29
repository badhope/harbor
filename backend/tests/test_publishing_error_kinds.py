"""Tests for structured publish error classification."""

from __future__ import annotations

from app.publishing.error_kinds import classify_publish_error, classify_record_error


def test_classify_common_publish_errors():
    assert classify_publish_error("未登录或登录已过期")["code"] == "auth"
    assert classify_publish_error("滑块验证失败")["code"] == "captcha"
    assert classify_publish_error("HTTP 429 请求数限制")["code"] == "rate_limit"
    assert classify_publish_error("文章标签（实得：无）")["code"] == "validation"
    assert classify_publish_error("发布成功但回读校验未通过")["code"] == "review"
    assert classify_publish_error("Connection timeout")["code"] == "transient"
    assert classify_publish_error("something odd")["code"] == "unknown"


def test_classify_record_prefers_persisted_code_and_review_status():
    assert classify_record_error({"error": "x", "error_kind": "transient"})["code"] == "transient"
    assert classify_record_error({"status": "verification_failed", "error": ""})["code"] == "review"
    assert classify_record_error({"status": "failed", "error": None}) is None
    assert classify_publish_error("发布成功但公开页 404")["code"] == "review"
