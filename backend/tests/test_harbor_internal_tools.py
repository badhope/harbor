import json
from types import SimpleNamespace

from harbor.community.harbor_internal import tools as internal_tools


def test_harbor_status_reports_browser_and_redacts_secrets(monkeypatch):
    config = SimpleNamespace(
        models=[
            SimpleNamespace(
                name="m1",
                display_name="Model 1",
                model="upstream-1",
                fallbacks=["m2"],
                supports_vision=True,
                api_key="must-not-leak",
            )
        ],
        tools=[
            SimpleNamespace(name="browser_navigate", group="browser"),
            SimpleNamespace(name="browser_human_click", group="browser"),
            SimpleNamespace(name="cnblogs_publish", group="web"),
        ],
        skills=SimpleNamespace(container_path="/mnt/skills"),
        tool_groups=[SimpleNamespace(name="browser"), SimpleNamespace(name="system")],
        tool_search=SimpleNamespace(enabled=True),
        scheduler=SimpleNamespace(enabled=True),
        agents_api=SimpleNamespace(enabled=True),
        computer_use=SimpleNamespace(enabled=False),
    )
    monkeypatch.setattr(internal_tools, "get_app_config", lambda: config)
    payload = json.loads(internal_tools.harbor_status_tool.invoke({}))
    assert payload["browser"] == {
        "enabled": True,
        "tools": ["browser_human_click", "browser_navigate"],
        "live_preview": True,
        "human_like_click": True,
    }
    assert payload["internal"]["cnblogs_publish"] is True
    assert "must-not-leak" not in json.dumps(payload)
