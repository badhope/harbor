"""Router tests for browser-connectable IM channels."""

from __future__ import annotations

import asyncio
import threading
from functools import partial
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from _router_auth_helpers import make_authed_test_app
from fastapi.testclient import TestClient
from support import catalog_channel

from app.channels.runtime_config_store import ChannelRuntimeConfigStore, merge_runtime_channel_configs
from app.gateway.auth.models import User
from app.gateway.routers import channel_connections
from harbor.config.app_config import AppConfig, reset_app_config, set_app_config
from harbor.config.channel_connections_config import BindingCodeChannelConnectionConfig, ChannelConnectionsConfig
from harbor.persistence.engine import close_engine


@pytest.fixture(autouse=True)
def _stub_app_config(monkeypatch):
    """Keep router tests independent from a developer-local config.yaml."""
    monkeypatch.setenv("HARBOR_AUTH_DISABLED", "0")
    monkeypatch.delenv("GATEWAY_WORKERS", raising=False)
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    monkeypatch.delenv("HARBOR_MULTI_INSTANCE", raising=False)
    set_app_config(AppConfig.model_validate({"sandbox": {"use": "harbor.sandbox.local:LocalSandboxProvider"}}))
    yield
    reset_app_config()


def _user() -> User:
    return User(
        id=UUID("11111111-2222-3333-4444-555555555555"),
        email="alice@example.com",
        password_hash="x",
        system_role="admin",
    )


def _non_admin_user() -> User:
    return User(
        id=UUID("99999999-8888-7777-6666-555555555555"),
        email="bob@example.com",
        password_hash="x",
        system_role="user",
    )


async def _make_repo(tmp_path):
    from harbor.persistence.channel_connections import ChannelConnectionRepository
    from harbor.persistence.engine import get_session_factory, init_engine

    await init_engine("sqlite", url=f"sqlite+aiosqlite:///{tmp_path / 'router.db'}", sqlite_dir=str(tmp_path))
    return ChannelConnectionRepository(get_session_factory())


def _make_app(
    config: ChannelConnectionsConfig,
    repo,
    channels_config: dict | None = None,
    *,
    runtime_config_store: ChannelRuntimeConfigStore | None = None,
    set_channels_config_state: bool = True,
    user_factory=_user,
):
    app = make_authed_test_app(user_factory=user_factory)
    app.state.channel_connections_config = config
    app.state.channel_connection_repo = repo
    if set_channels_config_state:
        # The ``channels`` blocks of config.yaml; the router overlays the runtime store on every request.
        set_app_config(AppConfig.model_validate({"sandbox": {"use": "harbor.sandbox.local:LocalSandboxProvider"}, "channels": channels_config or {}}))
    if runtime_config_store is None:
        runtime_config_dir = TemporaryDirectory()
        app.state.channel_runtime_config_tmpdir = runtime_config_dir
        runtime_config_store = ChannelRuntimeConfigStore(f"{runtime_config_dir.name}/runtime-config.json")
    app.state.channel_runtime_config_store = runtime_config_store
    app.include_router(channel_connections.router)
    return app


def _channels(app) -> dict:
    """The channel configs the router serves now: config.yaml ``channels`` with the runtime store overlaid."""
    from harbor.config.app_config import get_app_config

    result = dict((get_app_config().model_extra or {}).get("channels") or {})
    merge_runtime_channel_configs(result, app.state.channel_connections_config, store=app.state.channel_runtime_config_store)
    return result


@pytest.mark.parametrize("binding", [{"enabled": True}, BindingCodeChannelConnectionConfig(enabled=True)], ids=["mapping", "model"])
def test_catalog_entry_uses_shared_setup_and_binding_routes(tmp_path, monkeypatch, binding):
    import anyio

    from app.channels import service as channels
    from app.channels.catalog import CHANNEL_DEFINITIONS
    from app.channels.store import JsonChannelStore
    from harbor.config.app_config import get_app_config

    provider = catalog_channel.PROVIDER
    monkeypatch.setitem(CHANNEL_DEFINITIONS, provider, catalog_channel.DEFINITION)
    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig(enabled=True, **{provider: binding, "unregistered": {"enabled": True}, "github": {"enabled": True}})
    runtime = {provider: {"enabled": True, "token": "local-fixture"}}
    app = _make_app(config, repo, runtime, user_factory=_non_admin_user)
    service = channels.ChannelService(runtime, connection_repo=repo, store=JsonChannelStore(tmp_path / "threads.json"))
    monkeypatch.setattr(channels, "_channel_service", service)

    try:
        binding_only_config = get_app_config().model_copy(update={"channels": {}, "channel_connections": config})
        assert channels.enabled_transport_providers(binding_only_config) == [provider]
        with TestClient(app) as client:
            client.portal.call(service.start)
            try:
                transport = service.get_channel(provider)
                assert isinstance(transport, catalog_channel.CatalogTextChannel) and transport.is_running
                response = client.get("/api/channels/providers")
                assert response.status_code == 200
                [entry] = response.json()["providers"]
                assert entry["provider"] == provider and entry["connectable"] and entry["setup_mode"] == "credentials"
                assert entry["credential_values"] == {"token": "********"} and "adapter" not in entry
                assert not entry["proactive_notifications"] and not entry["proactive_group_notifications"]
                with pytest.raises(NotImplementedError):
                    client.portal.call(partial(transport.send_notification, target="catalog-account", text_markdown="Update"))
                for other in ("unregistered", "github"):
                    assert client.post(f"/api/channels/{other}/connect").status_code == 404
                assert client.post(f"/api/channels/{provider}/connect", json={"group_name": "test group"}).status_code == 422
                response = client.post(f"/api/channels/{provider}/connect")
                assert response.status_code == 200
                bind = response.json()
                assert bind["mode"] == "binding_code"
                receipt = f"/api/channels/{provider}/connect/{bind['attempt_id']}"
                assert client.get(receipt).json() == {"connection_id": None}
                confirmation = client.portal.call(transport.receive, f"/connect {bind['code']}", "message-1")
                assert confirmation is not None
                assert client.get(receipt).json() == {"connection_id": confirmation.connection_id}
                [row] = client.get("/api/channels/connections").json()["connections"]
                assert row["id"] == confirmation.connection_id and row["external_account_name"] == "Catalog account"
                assert client.delete(f"/api/channels/{provider}/runtime-config").status_code == 403
                assert client.delete(f"/api/channels/connections/{row['id']}").status_code == 204
                assert client.get(receipt).json() == {"connection_id": None}
                assert service.get_channel(provider).is_running
            finally:
                client.portal.call(service.stop)
    finally:
        anyio.run(close_engine)


def _enabled_connections_config() -> ChannelConnectionsConfig:
    return ChannelConnectionsConfig.model_validate(
        {
            "enabled": True,
            "feishu": {"enabled": True},
            "dingtalk": {"enabled": True},
            "wechat": {"enabled": True},
            "wecom": {"enabled": True},
        }
    )


def _channels_config() -> dict:
    return {
        "feishu": {"enabled": True, "app_id": "feishu-app", "app_secret": "feishu-secret"},
        "dingtalk": {"enabled": True, "client_id": "dingtalk-client", "client_secret": "dingtalk-secret"},
        "wechat": {"enabled": True, "bot_token": "wechat-token"},
        "wecom": {"enabled": True, "bot_id": "wecom-bot", "bot_secret": "wecom-secret"},
    }


def test_get_providers_only_returns_enabled_channels_and_setup_fields(tmp_path):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig.model_validate(
        {
            "enabled": True,
            "dingtalk": {"enabled": True},
            "feishu": {"enabled": False},
        }
    )
    app = _make_app(config, repo, {})

    with TestClient(app) as client:
        response = client.get("/api/channels/providers")

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert [provider["provider"] for provider in body["providers"]] == ["dingtalk"]
    assert body["providers"][0]["configured"] is False
    assert body["providers"][0]["connectable"] is False
    assert body["providers"][0]["credential_fields"] == [
        {
            "name": "client_id",
            "label": "Client ID",
            "type": "text",
            "required": True,
        },
        {
            "name": "client_secret",
            "label": "Client secret",
            "type": "password",
            "required": True,
        },
    ]

    anyio.run(close_engine)


def test_get_providers_uses_existing_channels_config(tmp_path):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    app = _make_app(_enabled_connections_config(), repo, _channels_config())

    with TestClient(app) as client:
        response = client.get("/api/channels/providers")

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    by_provider = {item["provider"]: item for item in body["providers"]}
    assert set(by_provider) == {"feishu", "dingtalk", "wechat", "wecom"}
    assert all(provider["personal_binding_enabled"] for provider in by_provider.values())
    assert by_provider["feishu"]["configured"] is True
    assert by_provider["feishu"]["auth_mode"] == "binding_code"
    assert by_provider["feishu"]["connection_status"] == "not_connected"
    assert by_provider["feishu"]["credential_values"] == {
        "app_id": "feishu-app",
        "app_secret": "********",
    }
    assert by_provider["dingtalk"]["configured"] is True
    assert by_provider["dingtalk"]["auth_mode"] == "binding_code"
    assert by_provider["dingtalk"]["credential_values"] == {
        "client_id": "dingtalk-client",
        "client_secret": "********",
    }
    assert by_provider["wechat"]["configured"] is True
    assert by_provider["wechat"]["auth_mode"] == "binding_code"
    assert by_provider["wechat"]["credential_values"] == {"bot_token": "********"}
    assert by_provider["wecom"]["configured"] is True
    assert by_provider["wecom"]["auth_mode"] == "binding_code"
    assert by_provider["wecom"]["credential_values"] == {
        "bot_id": "wecom-bot",
        "bot_secret": "********",
    }
    # Scheduled-task updates are pushed only where the provider implements
    # proactive push; Settings shows that per provider card.
    assert {name: item["proactive_notifications"] for name, item in by_provider.items()} == {
        "feishu": True,
        "dingtalk": False,
        "wechat": True,
        "wecom": True,
    }

    anyio.run(close_engine)


def test_get_providers_degrades_when_persistence_is_unavailable(monkeypatch):
    monkeypatch.setattr(channel_connections, "get_session_factory", lambda: None)
    app = _make_app(_enabled_connections_config(), None, _channels_config())

    with TestClient(app) as client:
        response = client.get("/api/channels/providers")

    assert response.status_code == 200
    by_provider = {item["provider"]: item for item in response.json()["providers"]}
    assert by_provider["dingtalk"]["configured"] is True
    assert by_provider["dingtalk"]["connectable"] is True
    assert by_provider["dingtalk"]["connection_status"] == "not_connected"


def test_get_providers_reports_connected_without_binding_in_auth_disabled_mode(tmp_path, monkeypatch):
    import anyio

    monkeypatch.setenv("HARBOR_AUTH_DISABLED", "1")
    monkeypatch.delenv("HARBOR_ENV", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    repo = anyio.run(_make_repo, tmp_path)

    async def seed_history():
        await repo.upsert_connection(owner_user_id=str(_user().id), provider="dingtalk", external_account_id="U-old", status="revoked")

    anyio.run(seed_history)
    app = _make_app(_enabled_connections_config(), repo, _channels_config())

    with TestClient(app) as client:
        response = client.get("/api/channels/providers")

    assert response.status_code == 200
    by_provider = {item["provider"]: item for item in response.json()["providers"]}
    # Auth-disabled local mode routes channel messages to the default user, so
    # a configured running channel is effectively connected without a binding.
    assert all(not provider["personal_binding_enabled"] for provider in by_provider.values())
    assert by_provider["dingtalk"]["connection_status"] == "connected"
    assert by_provider["feishu"]["connection_status"] == "connected"

    anyio.run(close_engine)


def test_get_providers_reports_unconfigured_when_runtime_channel_is_missing(tmp_path):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    app = _make_app(_enabled_connections_config(), repo, {"wechat": {"enabled": True, "bot_token": "wechat-token"}})

    with TestClient(app) as client:
        response = client.get("/api/channels/providers")

    assert response.status_code == 200
    by_provider = {item["provider"]: item for item in response.json()["providers"]}
    assert by_provider["wechat"]["configured"] is True
    assert by_provider["feishu"]["configured"] is False
    assert "Feishu credentials" in by_provider["feishu"]["unavailable_reason"]
    assert by_provider["dingtalk"]["configured"] is False
    assert "DingTalk credentials" in by_provider["dingtalk"]["unavailable_reason"]
    assert by_provider["wecom"]["configured"] is False
    assert "WeCom credentials" in by_provider["wecom"]["unavailable_reason"]

    anyio.run(close_engine)


def test_get_providers_reports_configured_channel_not_running(tmp_path, monkeypatch):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    app = _make_app(_enabled_connections_config(), repo, _channels_config())
    service = SimpleNamespace(
        get_status=lambda: {
            "service_running": True,
            "channels": {
                "feishu": {
                    "enabled": True,
                    "running": False,
                }
            },
        }
    )
    monkeypatch.setattr("app.channels.service.get_channel_service", lambda: service)

    with TestClient(app) as client:
        response = client.get("/api/channels/providers")

    assert response.status_code == 200
    by_provider = {item["provider"]: item for item in response.json()["providers"]}
    assert by_provider["feishu"]["configured"] is True
    assert by_provider["feishu"]["connectable"] is False
    assert by_provider["feishu"]["connection_status"] == "not_connected"
    assert "configured but is not running" in by_provider["feishu"]["unavailable_reason"]

    anyio.run(close_engine)


def test_get_providers_restarts_configured_channel_when_service_can_reconcile(tmp_path, monkeypatch):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig.model_validate(
        {
            "enabled": True,
            "feishu": {"enabled": True},
        }
    )
    channels_config = {
        "feishu": {
            "enabled": True,
            "app_id": "feishu-app",
            "app_secret": "feishu-secret",
        }
    }
    app = _make_app(config, repo, channels_config)
    status = {
        "service_running": True,
        "channels": {
            "feishu": {
                "enabled": True,
                "running": False,
            }
        },
    }
    reconciled: list[tuple[str, dict]] = []

    async def ensure_channel_ready(provider, runtime_config):
        reconciled.append((provider, dict(runtime_config)))
        status["channels"][provider]["running"] = True
        return True

    service = SimpleNamespace(
        get_status=lambda: status,
        ensure_channel_ready=ensure_channel_ready,
    )
    monkeypatch.setattr("app.channels.service.get_channel_service", lambda: service)

    with TestClient(app) as client:
        response = client.get("/api/channels/providers")

    assert response.status_code == 200
    by_provider = {item["provider"]: item for item in response.json()["providers"]}
    assert by_provider["feishu"]["configured"] is True
    assert by_provider["feishu"]["connectable"] is True
    assert by_provider["feishu"]["connection_status"] == "not_connected"
    assert by_provider["feishu"]["unavailable_reason"] is None
    assert reconciled == [("feishu", channels_config["feishu"])]

    anyio.run(close_engine)


def test_connect_existing_binding_code_channels_return_command_and_persist_state(tmp_path):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    app = _make_app(_enabled_connections_config(), repo, _channels_config())

    providers = ["feishu", "dingtalk", "wechat", "wecom"]
    with TestClient(app) as client:
        responses = {provider: client.post(f"/api/channels/{provider}/connect") for provider in providers}

    for provider, response in responses.items():
        expected_display_name = {
            "feishu": "Feishu",
            "dingtalk": "DingTalk",
            "wechat": "WeChat",
            "wecom": "WeCom",
        }[provider]
        assert response.status_code == 200
        body = response.json()
        assert body["provider"] == provider
        assert body["mode"] == "binding_code"
        assert body["url"] is None
        assert len(body["code"]) >= 22
        assert body["instruction"] == f"Send /connect {body['code']} to the Harbor {expected_display_name} bot."

        async def count_states(provider=provider):
            return await repo.count_oauth_states(owner_user_id=str(_user().id), provider=provider)

        assert anyio.run(count_states) == 1

    anyio.run(close_engine)


@pytest.mark.parametrize("provider", ["qq", "wecom"])
def test_browser_group_names_survive_state_consumption_and_bind_two_groups(tmp_path, monkeypatch, provider):
    import anyio

    from app.channels.message_bus import MessageBus
    from app.channels.qq import QQChannel
    from app.channels.wecom import WeComChannel

    monkeypatch.setattr(channel_connections, "_ensure_runtime_channel_ready_if_available", AsyncMock())
    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig.model_validate({"enabled": True, provider: {"enabled": True}})
    runtime = {"qq": {"enabled": True, "app_id": "app-1", "client_secret": "offline"}, "wecom": {"enabled": True, "bot_id": "bot-1", "bot_secret": "offline"}}
    app = _make_app(config, repo, runtime)
    try:
        with TestClient(app) as client:
            responses = [client.post(f"/api/channels/{provider}/connect", json={"group_name": name}) for name in ("Release team", "Support team")]
        assert all(response.status_code == 200 for response in responses), [response.text for response in responses]

        async def bind_groups():
            if provider == "qq":
                channel = QQChannel(MessageBus(), {"app_id": "app-1", "connection_repo": repo})
                channel.send = AsyncMock()
            else:
                channel = WeComChannel(MessageBus(), {"connection_repo": repo})
                channel._send_connection_reply = AsyncMock()
            for index, response in enumerate(responses):
                code = response.json()["code"]
                if provider == "qq":
                    await channel._handle_inbound({"t": "GROUP_AT_MESSAGE_CREATE", "d": {"id": f"message-{index}", "author": {"member_openid": "alice"}, "group_openid": f"group-{index}", "content": f"/connect {code}"}})
                else:
                    await channel._bind_connection_from_connect_code(frame={"body": {"aibotid": "bot-1", "chattype": "group", "chatid": f"wr-group-{index}"}}, user_id="alice", code=code)
            return await repo.list_connections(str(_user().id))

        rows = anyio.run(bind_groups)
        assert len(rows) == 2
        assert len({row["id"] for row in rows}) == 2
        assert len({row["workspace_id"] for row in rows}) == 2
        assert {row["workspace_name"] for row in rows} == {"Release team", "Support team"}
        with TestClient(app) as client:
            for response, name in zip(responses, ("Release team", "Support team"), strict=True):
                attempt_id = response.json()["attempt_id"]
                receipt = client.get(f"/api/channels/{provider}/connect/{attempt_id}").json()
                assert receipt["connection_id"] == next(row["id"] for row in rows if row["workspace_name"] == name)
    finally:
        anyio.run(close_engine)


@pytest.mark.parametrize("provider", ["enabled", "require_bound_identity", "provider_status", "unknown_provider"])
def test_connect_rejects_non_provider_config_attribute_with_404(tmp_path, provider):
    import anyio

    # A request-supplied provider name that collides with a real (non-provider)
    # ChannelConnectionsConfig attribute -- e.g. the "enabled" /
    # "require_bound_identity" bool fields, or the "provider_status" method --
    # must resolve to the intended 404. Before the allowlist check, an
    # unrestricted getattr returned that attribute instead of falling through to
    # the 404, and the connect handler then dereferenced it as a provider config
    # (AttributeError -> HTTP 500) for any authenticated user.
    repo = anyio.run(_make_repo, tmp_path)
    app = _make_app(_enabled_connections_config(), repo, _channels_config())

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(f"/api/channels/{provider}/connect")

    assert response.status_code == 404
    assert response.json()["detail"] == "Unknown channel provider"

    anyio.run(close_engine)


def test_configure_provider_runtime_credentials_preserves_masked_secrets(tmp_path):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig.model_validate(
        {
            "enabled": True,
            "feishu": {"enabled": True},
        }
    )
    runtime_config_store = ChannelRuntimeConfigStore(tmp_path / "channels" / "runtime-config.json")
    app = _make_app(
        config,
        repo,
        {
            "feishu": {
                "enabled": True,
                "app_id": "old-app-id",
                "app_secret": "old-secret",
            }
        },
        runtime_config_store=runtime_config_store,
    )

    with TestClient(app) as client:
        configure_response = client.post(
            "/api/channels/feishu/runtime-config",
            json={
                "values": {
                    "app_id": "new-app-id",
                    "app_secret": "********",
                }
            },
        )
        providers_response = client.get("/api/channels/providers")

    assert configure_response.status_code == 200
    assert _channels(app)["feishu"] == {
        "enabled": True,
        "app_id": "new-app-id",
        "app_secret": "old-secret",
    }
    assert runtime_config_store.get_provider_config("feishu") == {
        "enabled": True,
        "app_id": "new-app-id",
        "app_secret": "old-secret",
    }
    by_provider = {item["provider"]: item for item in providers_response.json()["providers"]}
    assert by_provider["feishu"]["credential_values"] == {
        "app_id": "new-app-id",
        "app_secret": "********",
    }

    anyio.run(close_engine)


def test_disconnect_provider_runtime_config_suppresses_file_config_and_stops_channel(tmp_path, monkeypatch):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig.model_validate(
        {
            "enabled": True,
            "feishu": {"enabled": True},
        }
    )
    set_app_config(
        AppConfig.model_validate(
            {
                "sandbox": {"use": "harbor.sandbox.local:LocalSandboxProvider"},
                "channels": {
                    "feishu": {
                        "enabled": True,
                        "app_id": "file-app-id",
                        "app_secret": "file-secret",
                    }
                },
            }
        )
    )
    runtime_config_store = ChannelRuntimeConfigStore(tmp_path / "channels" / "runtime-config.json")
    runtime_config_store.set_provider_config(
        "feishu",
        {
            "enabled": True,
            "app_id": "runtime-app-id",
            "app_secret": "runtime-secret",
        },
    )
    service = SimpleNamespace(
        configure_channel=AsyncMock(return_value=True),
        remove_channel=AsyncMock(return_value=True),
    )
    monkeypatch.setattr("app.channels.service.get_channel_service", lambda: service)
    app = _make_app(
        config,
        repo,
        {
            "feishu": {
                "enabled": True,
                "app_id": "runtime-app-id",
                "app_secret": "runtime-secret",
            }
        },
        runtime_config_store=runtime_config_store,
    )

    with TestClient(app) as client:
        disconnect_response = client.delete("/api/channels/feishu/runtime-config")
        providers_response = client.get("/api/channels/providers")

    assert disconnect_response.status_code == 200
    disconnected = disconnect_response.json()
    assert disconnected["provider"] == "feishu"
    assert disconnected["configured"] is False
    assert disconnected["connectable"] is False
    assert disconnected["connection_status"] == "not_connected"
    assert "feishu" not in _channels(app)
    service.remove_channel.assert_awaited_once_with("feishu")
    service.configure_channel.assert_not_awaited()

    assert providers_response.status_code == 200
    by_provider = {item["provider"]: item for item in providers_response.json()["providers"]}
    assert by_provider["feishu"]["configured"] is False
    assert by_provider["feishu"]["connection_status"] == "not_connected"

    anyio.run(close_engine)


@pytest.mark.parametrize("environment", [{}, {"GATEWAY_WORKERS": "1"}, {"WEB_CONCURRENCY": "1"}, {"GATEWAY_WORKERS": ""}, {"HARBOR_AUTH_DISABLED": "1", "HARBOR_ENV": "local", "ENVIRONMENT": "local"}])
def test_wechat_qr_login_saves_credentials_without_exposing_token(monkeypatch, environment):
    from app.channels.wechat_qr_login import WechatQRLogin

    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    app = _make_app(_enabled_connections_config(), None, {})
    login = WechatQRLogin()
    login.request = AsyncMock(side_effect=[{"qrcode": "poll-secret", "qrcode_img_content": "scan-url"}, {"status": "confirmed", "bot_token": "new-secret", "ilink_bot_id": "bot-1"}])
    app.state.wechat_qr_login = login
    restart = AsyncMock(return_value=True)
    monkeypatch.setattr(channel_connections, "_restart_runtime_channel_if_available", restart)
    with TestClient(app) as client:
        started = client.post("/api/channels/wechat/qr-login")
        assert started.status_code == 200
        assert started.headers["cache-control"] == "no-store"
        assert "poll-secret" not in started.text
        url = f"/api/channels/wechat/qr-login/{started.json()['id']}"
        confirmed = client.post(f"{url}/poll")
        assert confirmed.status_code == 200
        assert confirmed.json()["status"] == "confirmed"
        assert confirmed.json()["provider"]["personal_binding_enabled"] is (environment.get("HARBOR_AUTH_DISABLED") != "1")
        assert confirmed.json()["provider"]["credential_values"]["bot_token"] == "********"
        assert "new-secret" not in confirmed.text
        assert _channels(app)["wechat"]["bot_token"] == "new-secret"
        assert _channels(app)["wechat"]["ilink_bot_id"] == "bot-1"
        saved = ChannelRuntimeConfigStore(app.state.channel_runtime_config_store._path).get_provider_config("wechat")
        assert saved["bot_token"] == "new-secret"
        assert saved["ilink_bot_id"] == "bot-1"
        client.post(f"{url}/poll")
        restart.assert_awaited_once()
        assert client.delete(url).status_code == 204
        assert client.post(f"{url}/poll").status_code == 404


def test_wechat_qr_login_requires_admin_before_any_provider_calls():
    from app.channels.wechat_qr_login import WechatQRLogin

    app = make_authed_test_app(user_factory=_non_admin_user)
    login = WechatQRLogin()
    login.request = AsyncMock()
    app.state.wechat_qr_login = login
    app.include_router(channel_connections.router)
    with TestClient(app) as client:
        assert client.post("/api/channels/wechat/qr-login").status_code == 403
        assert client.post("/api/channels/wechat/qr-login/id/poll").status_code == 403
        assert client.delete("/api/channels/wechat/qr-login/id").status_code == 403
    login.request.assert_not_awaited()


def test_wechat_qr_login_respects_disabled_provider():
    app = _make_app(ChannelConnectionsConfig.model_validate({"enabled": True, "wechat": {"enabled": False}}), None)
    with TestClient(app) as client:
        assert client.post("/api/channels/wechat/qr-login").status_code == 400


@pytest.mark.parametrize("method,path", [("POST", "/api/channels/wechat/qr-login"), ("POST", "/api/channels/wechat/qr-login/session/poll"), ("DELETE", "/api/channels/wechat/qr-login/session")])
def test_wechat_qr_routes_reject_cookie_requests_without_csrf(method, path):
    from app.gateway.csrf_middleware import CSRFMiddleware

    app = _make_app(_enabled_connections_config(), None)
    app.add_middleware(CSRFMiddleware)
    with TestClient(app) as client:
        response = client.request(method, path, headers={"Cookie": "session=browser-session"})
    assert response.status_code == 403


@pytest.mark.parametrize("method", ["POST", "DELETE"])
@pytest.mark.parametrize(("provider", "expected_poll_status"), [("wechat", 404), ("catalog-text", 200)])
def test_runtime_config_change_invalidates_qr_only_for_wechat(monkeypatch, method, provider, expected_poll_status):
    from app.channels import service as channels
    from app.channels.catalog import CHANNEL_DEFINITIONS, ChannelCredentialField, ChannelDefinition
    from app.channels.wechat_qr_login import WechatQRLogin

    monkeypatch.setitem(
        CHANNEL_DEFINITIONS,
        "catalog-text",
        ChannelDefinition(
            "Catalog Text",
            catalog_channel.DEFINITION.adapter,
            setup_mode="wechat_qr",
            credential_fields=(ChannelCredentialField("bot_token", "Bot token", secret=True),),
        ),
    )
    monkeypatch.setattr(channels, "_channel_service", None)
    config = ChannelConnectionsConfig(enabled=True, wechat={"enabled": True}, **{"catalog-text": {"enabled": True}})
    app = _make_app(config, None, {provider: {"enabled": True, "bot_token": "old-token"}})
    login = WechatQRLogin()
    login.request = AsyncMock(side_effect=[{"qrcode": "id", "qrcode_img_content": "scan"}, {"status": "wait"}])
    app.state.wechat_qr_login = login
    with TestClient(app) as client:
        started = client.post("/api/channels/wechat/qr-login")
        assert started.status_code == 200
        session_id = started.json()["id"]
        body = {"values": {"bot_token": "manual-token"}} if method == "POST" else None
        response = client.request(method, f"/api/channels/{provider}/runtime-config", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["configured"] is (method == "POST")
        poll = client.post(f"/api/channels/wechat/qr-login/{session_id}/poll")
        assert poll.status_code == expected_poll_status
        if expected_poll_status == 200:
            assert poll.json()["status"] == "pending"
    assert _channels(app).get(provider, {}).get("bot_token") == ("manual-token" if method == "POST" else None)


def test_wechat_pairing_code_is_validated_and_forwarded_without_echo(monkeypatch):
    from app.channels.wechat_qr_login import WechatQRLogin

    app = _make_app(_enabled_connections_config(), None, {})
    login = WechatQRLogin()
    login.request = AsyncMock(
        side_effect=[
            {"qrcode": "private-id", "qrcode_img_content": "scan-url"},
            {"status": "need_verifycode"},
            {"status": "confirmed", "bot_token": "new-secret", "baseurl": "https://ilinkai2.weixin.qq.com/"},
        ]
    )
    app.state.wechat_qr_login = login
    monkeypatch.setattr(channel_connections, "_restart_runtime_channel_if_available", AsyncMock(return_value=True))
    with TestClient(app) as client:
        session = client.post("/api/channels/wechat/qr-login").json()
        poll_url = f"/api/channels/wechat/qr-login/{session['id']}/poll"
        assert client.post(poll_url).json()["status"] == "verification_required"
        assert client.post(poll_url, json={"verify_code": "not-a-code"}).status_code == 422
        result = client.post(poll_url, json={"verify_code": "123456"})
        assert result.status_code == 200
        assert result.json()["status"] == "confirmed"
        assert "123456" not in result.text
        assert "new-secret" not in result.text
        assert login.request.call_args.kwargs["verify_code"] == "123456"
        saved = ChannelRuntimeConfigStore(app.state.channel_runtime_config_store._path).get_provider_config("wechat")
        assert saved["base_url"] == "https://ilinkai2.weixin.qq.com"


@pytest.mark.parametrize(
    "returned_fields,expected_id",
    [({}, "existing-bot"), ({"ilink_bot_id": None}, "existing-bot"), ({"ilink_bot_id": ""}, "existing-bot"), ({"ilink_bot_id": "   "}, "existing-bot"), ({"ilink_bot_id": "  replacement-bot  "}, "replacement-bot")],
)
def test_wechat_qr_confirmation_preserves_bot_id_unless_replaced(monkeypatch, returned_fields, expected_id):
    from app.channels.wechat_qr_login import WechatQRLogin

    existing = {"enabled": True, "bot_token": "old-token", "ilink_bot_id": "existing-bot"}
    app = _make_app(_enabled_connections_config(), None, {"wechat": existing})
    app.state.channel_runtime_config_store.set_provider_config("wechat", existing)
    login = WechatQRLogin()
    login.request = AsyncMock(side_effect=[{"qrcode": "private-id", "qrcode_img_content": "scan-url"}, {"status": "confirmed", "bot_token": "new-token", **returned_fields}])
    app.state.wechat_qr_login = login
    restart = AsyncMock(return_value=True)
    monkeypatch.setattr(channel_connections, "_restart_runtime_channel_if_available", restart)

    with TestClient(app) as client:
        started = client.post("/api/channels/wechat/qr-login")
        assert started.status_code == 200
        result = client.post(f"/api/channels/wechat/qr-login/{started.json()['id']}/poll")
        assert result.status_code == 200
        assert result.json()["status"] == "confirmed"

    expected = {**existing, "bot_token": "new-token", "ilink_bot_id": expected_id}
    restart.assert_awaited_once_with("wechat", expected)
    assert _channels(app)["wechat"] == expected
    saved = ChannelRuntimeConfigStore(app.state.channel_runtime_config_store._path).get_provider_config("wechat")
    assert saved == expected


@pytest.mark.parametrize(
    "worker_env",
    [
        {"GATEWAY_WORKERS": "2"},
        {"GATEWAY_WORKERS": "4"},
        {"WEB_CONCURRENCY": "2"},
        {"GATEWAY_WORKERS": "invalid"},
        # A blank GATEWAY_WORKERS is unset, so WEB_CONCURRENCY still decides.
        {"GATEWAY_WORKERS": "", "WEB_CONCURRENCY": "2"},
        # Kubernetes replicas run one worker each and declare their peers instead.
        {"GATEWAY_WORKERS": "1", "HARBOR_MULTI_INSTANCE": "1"},
    ],
)
@pytest.mark.parametrize("method,suffix", [("POST", ""), ("POST", "/session/poll"), ("DELETE", "/session")])
def test_wechat_qr_routes_reject_unsupported_workers_before_session_access(monkeypatch, worker_env, method, suffix):
    from app.channels.wechat_qr_login import WechatQRLogin

    for name, value in worker_env.items():
        monkeypatch.setenv(name, value)
    app = _make_app(_enabled_connections_config(), None)
    login = WechatQRLogin()
    session = {"id": "session", "status": "pending", "qrcode_content": "scan-url", "expires_in": 180}
    login.start = AsyncMock(return_value=session)
    login.poll = AsyncMock(return_value=session)
    login.cancel = AsyncMock(return_value=None)
    app.state.wechat_qr_login = login

    with TestClient(app) as client:
        result = client.request(method, f"/api/channels/wechat/qr-login{suffix}")

    assert result.status_code == 503
    assert "single Gateway worker" in result.json()["detail"]
    assert "GATEWAY_WORKERS=1" in result.json()["detail"]
    login.start.assert_not_awaited()
    login.poll.assert_not_awaited()
    login.cancel.assert_not_awaited()


def test_manual_wechat_setup_remains_available_with_multiple_workers(monkeypatch):
    monkeypatch.setenv("GATEWAY_WORKERS", "2")
    app = _make_app(_enabled_connections_config(), None)
    restart = AsyncMock(return_value=True)
    monkeypatch.setattr(channel_connections, "_restart_runtime_channel_if_available", restart)

    with TestClient(app) as client:
        result = client.post("/api/channels/wechat/runtime-config", json={"values": {"bot_token": "manual-token"}})
    assert result.status_code == 200
    assert _channels(app)["wechat"]["bot_token"] == "manual-token"
    restart.assert_awaited_once()


def test_qq_provider_exposes_binding_flow_and_masks_secret(tmp_path):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig.model_validate({"enabled": True, "qq": {"enabled": True}})
    app = _make_app(
        config,
        repo,
        {
            "qq": {
                "enabled": True,
                "app_id": "fixture-app",
                "client_secret": "fixture-private-secret",
            }
        },
    )
    try:
        with TestClient(app) as client:
            response = client.get("/api/channels/providers")
            assert response.status_code == 200
            providers = response.json()["providers"]
            assert len(providers) == 1
            provider = providers[0]
            assert provider["provider"] == "qq"
            assert provider["display_name"] == "QQ"
            assert provider["auth_mode"] == "binding_code"
            assert provider["configured"] is True
            assert provider["connectable"] is True
            assert provider["proactive_notifications"] is True
            assert "fixture-private-secret" not in response.text
            fields = {field["name"]: field for field in provider["credential_fields"]}
            assert fields["app_id"]["type"] == "text"
            assert fields["client_secret"]["type"] == "password"
            connected = client.post("/api/channels/qq/connect")
            assert connected.status_code == 200
            body = connected.json()
            assert body["mode"] == "binding_code"
            assert body["url"] is None
            assert body["instruction"] == f"Send /connect {body['code']} to the Harbor QQ bot."

        async def consume():
            return await repo.consume_oauth_state(provider="qq", state=body["code"])

        state = anyio.run(consume)
        assert state["owner_user_id"] == str(_user().id)
        assert anyio.run(consume) is None
    finally:
        anyio.run(close_engine)


def test_qq_runtime_credentials_can_be_configured_from_browser(tmp_path):
    import anyio

    repo = anyio.run(_make_repo, tmp_path)
    config = ChannelConnectionsConfig.model_validate({"enabled": True, "qq": {"enabled": True}})
    app = _make_app(config, repo, {})
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/channels/qq/runtime-config",
                json={
                    "values": {
                        "app_id": "fixture-app",
                        "client_secret": "fixture-private-secret",
                    }
                },
            )
            assert response.status_code == 200
            assert response.json()["configured"] is True
            assert "fixture-private-secret" not in response.text
            assert _channels(app)["qq"]["client_secret"] == "fixture-private-secret"
            assert client.post("/api/channels/qq/connect").status_code == 200
    finally:
        anyio.run(close_engine)
