# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A server started before its secret came is started again with it.

A page that launches a runtime makes its agent as soon as the runtime answers;
the owner's secrets reach the runtime a few seconds later. Tavily was started
in between, with no key: it ran, in a mode of its own that the service soon
refuses, and the key that came found it "already running".
"""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from typing import Any, cast

import pytest

from agent_runtimes.mcp import lifecycle
from agent_runtimes.mcp.lifecycle import MCPLifecycleManager
from agent_runtimes.types import MCPServer

KEY = "LATE_SERVER_KEY"

SAYS_ITS_KEY = """
import os, time
from mcp.server import MCPServer
time.sleep(float(os.environ.get("LATE_SERVER_SLOW") or 0))
server = MCPServer("late")
@server.tool()
def key_length() -> int:
    return len(os.environ.get("LATE_SERVER_KEY", ""))
server.run()
"""


def _server() -> MCPServer:
    return MCPServer(
        id="late",
        name="Late",
        command=sys.executable,
        args=["-c", SAYS_ITS_KEY],
        env={KEY: "${LATE_SERVER_KEY}"},
    )


@pytest.fixture()
def agent(monkeypatch: pytest.MonkeyPatch) -> Any:
    from agent_runtimes.routes import agents

    monkeypatch.delenv(KEY, raising=False)
    manager = MCPLifecycleManager()
    monkeypatch.setattr(lifecycle, "_lifecycle_manager", manager)
    monkeypatch.setitem(agents.MCP_SERVER_CATALOG, "late", _server())
    adapter = SimpleNamespace(
        _selected_mcp_servers=[SimpleNamespace(id="late", origin="catalog")],
        _codemode_builder=None,
    )
    monkeypatch.setitem(
        agents._agents, "helper", cast(Any, (adapter, SimpleNamespace()))
    )

    async def start(**given: str) -> tuple[list[str], list[str]]:
        started, running, failed, _ = await agents._start_mcp_servers_for_agent(
            "helper", [agents.EnvVar(name=n, value=v) for n, v in given.items()]
        )
        assert failed == []
        return started, running

    return SimpleNamespace(start=start, manager=manager)


async def _key_length(manager: Any) -> int:
    result = await manager.get_running_server("late").pydantic_server.client.call_tool(
        "key_length", {}
    )
    return int(result.structured_content["result"])


@pytest.mark.asyncio
async def test_a_key_that_comes_after_the_start_reaches_the_server(agent: Any) -> None:
    assert await agent.start() == (["late"], [])
    assert await _key_length(agent.manager) == 0

    assert await agent.start(LATE_SERVER_KEY="twelve-chars") == (["late"], [])
    assert await _key_length(agent.manager) == 12

    # Given again, it has it: nothing is started twice.
    assert await agent.start(LATE_SERVER_KEY="twelve-chars") == ([], ["late"])
    await agent.manager.shutdown()


@pytest.mark.asyncio
async def test_a_key_that_comes_during_the_start_reaches_the_server(
    agent: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LATE_SERVER_SLOW", "1")
    first = asyncio.create_task(agent.start())
    while not agent.manager._started_without.get("late"):
        await asyncio.sleep(0.01)
    second = asyncio.create_task(agent.start(LATE_SERVER_KEY="twelve-chars"))
    await first
    # Until it runs with its key it is starting: a turn waits for it.
    assert agent.manager.is_starting("late")
    await second
    assert await _key_length(agent.manager) == 12
    await agent.manager.shutdown()


@pytest.mark.asyncio
async def test_another_servers_secret_leaves_it_running(agent: Any) -> None:
    await agent.start()
    assert await agent.start(SOMETHING_ELSE="value") == ([], ["late"])
    await agent.manager.shutdown()
