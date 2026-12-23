"""Opening the isolated saver must leave the Gateway loop responsive."""

from __future__ import annotations

import asyncio
import importlib
import sys

import pytest


@pytest.mark.asyncio
async def test_checkpoint_peer_lifetime_does_not_block_gateway_loop(monkeypatch, tmp_path):
    import harbor.agents.thread_state  # noqa: F401
    import harbor.subagents as package
    from harbor.config.app_config import AppConfig
    from harbor.runtime.checkpointer.async_provider import make_checkpointer
    from harbor.subagents.checkpoints import subagent_checkpoint_runtime

    monkeypatch.delitem(sys.modules, "harbor.subagents.executor", raising=False)
    monkeypatch.delattr(package, "executor", raising=False)
    executor = importlib.import_module("harbor.subagents.executor")
    config = AppConfig.model_validate(
        {
            "database": {"backend": "sqlite", "sqlite_dir": str(tmp_path)},
            "subagent_runtime": {"checkpoint_enabled": True},
            "sandbox": {"use": "harbor.sandbox.local:LocalSandboxProvider"},
        }
    )
    try:
        async with make_checkpointer(config) as saver:
            async with subagent_checkpoint_runtime(config, saver) as runtime:
                assert runtime.loop is not asyncio.get_running_loop()
                assert runtime.saver is not saver
                await saver.setup()
            assert runtime.closed
    finally:
        await asyncio.to_thread(executor._shutdown_isolated_subagent_loop)
        if getattr(package, "executor", None) is executor:
            delattr(package, "executor")
