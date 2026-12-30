
from app.publishing import registry
from app.publishing.adapters.base import PlatformAdapter, PlatformError
from app.publishing.status_machine import append_error_history, publication_stage


def test_publication_stage_marks_unconfirmed_post_as_reviewing() -> None:
    assert publication_stage(None) == "draft"
    assert publication_stage({"status": "verified"}) == "verified"
    assert publication_stage({"status": "published"}) == "published"
    assert publication_stage({"status": "verification_failed", "post_id": "1"}) == "reviewing"
    assert publication_stage({"status": "failed", "post_id": "1"}) == "reviewing"
    assert publication_stage({"status": "failed", "post_id": None}) == "failed"


def test_append_error_history_caps_and_skips_consecutive_duplicates() -> None:
    history = append_error_history([], error="请求超时", status="failed", at="2026-12-30T01:00:00Z")
    assert history == [
        {"at": "2026-12-30T01:00:00Z", "status": "failed", "error": "请求超时", "error_kind": "transient"}
    ]
    duplicate = append_error_history(history, error="请求超时", status="failed", at="2026-12-30T02:00:00Z")
    assert duplicate == history
    second = append_error_history(history, error="验证码拦截", status="failed", at="2026-12-30T02:00:00Z")
    assert [item["error_kind"] for item in second] == ["transient", "captcha"]
    for index in range(20):
        second = append_error_history(second, error=f"错误 {index}", status="failed", at=f"2026-12-30T03:{index:02d}:00Z")
    assert len(second) == 10
    assert second[-1]["error"] == "错误 19"


class _MinimalAdapter(PlatformAdapter):
    id = "minimal"
    name = "Minimal"
    description = ""
    capabilities = ["publish"]
    default_post_type = "article"
    account_mode = "credentials"

    def check_account(self, user_id: str):
        return {}

    def get_options(self, user_id: str):
        return {}

    def preflight(self, draft, user_id, *, strict: bool = True):
        return {"ok": True, "errors": [], "warnings": [], "error": None}

    def publish(self, draft, user_id, *, strict: bool = True):
        return {"ok": True}

    def verify(self, publication, user_id):
        return {"ok": True}


def test_adapter_capability_contract_exposes_map_and_defaults() -> None:
    adapter = registry.get_adapter("cnblogs")
    catalog = adapter.catalog_entry()
    capability_map = catalog["capability_map"]
    assert capability_map["publish"] is True
    assert capability_map["verify"] is True
    assert capability_map["get_drafts"] is True
    assert capability_map["update_post"] is True
    assert capability_map["delete_post"] is True

    minimal = _MinimalAdapter()
    assert minimal.catalog_entry()["capability_map"]["get_drafts"] is False
    for method in ("get_drafts", "update_post", "delete_post", "upload_content_image"):
        try:
            if method == "get_drafts":
                minimal.get_drafts("user-a")
            elif method == "update_post":
                minimal.update_post("user-a", {}, {})
            elif method == "delete_post":
                minimal.delete_post("user-a", {})
            else:
                minimal.upload_content_image("user-a", "/tmp/x.png")
        except PlatformError as exc:
            assert str(exc)
        else:
            raise AssertionError(f"{method} should raise PlatformError by default")
