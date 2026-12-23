"""Precedence tests for merge_runtime_channel_configs (pure, no event loop)."""

from __future__ import annotations

from types import SimpleNamespace

from app.channels.runtime_config_store import merge_runtime_channel_configs


def _store(data):
    return SimpleNamespace(load_all=lambda: data)


def test_runtime_config_wins_over_yaml_on_shared_keys():
    # The runtime store holds credentials entered from the UI, which exist so a
    # deployment can configure a channel "without needing a config.yaml edit".
    # When the same provider is also present in config.yaml, the UI value the
    # user just saved must win; the yaml value must not silently override it.
    channels_config = {
        "qq": {"app_id": "yaml_app", "client_secret": "from_yaml"},
    }
    connections = SimpleNamespace(enabled=True, qq=SimpleNamespace(enabled=True))
    store = _store({"qq": {"app_id": "user_app", "bot_username": "mybot"}})

    merge_runtime_channel_configs(channels_config, connections, store=store)

    merged = channels_config["qq"]
    # UI-entered value wins on the shared key
    assert merged["app_id"] == "user_app"
    # runtime-only key is added
    assert merged["bot_username"] == "mybot"
    # yaml-only key the UI never set is preserved
    assert merged["client_secret"] == "from_yaml"


def test_runtime_only_provider_is_added():
    channels_config: dict = {}
    connections = SimpleNamespace(enabled=True, qq=SimpleNamespace(enabled=True))
    store = _store({"qq": {"app_id": "user_app"}})

    merge_runtime_channel_configs(channels_config, connections, store=store)

    assert channels_config["qq"] == {"app_id": "user_app"}
