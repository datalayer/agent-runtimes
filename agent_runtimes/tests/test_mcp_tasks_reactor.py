# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The tasks client against the reactor MCP server, in memory, counted.

A call that became a task is followed on one ``subscriptions/listen`` stream
opened right after the call answered: two requests, ``tools/call`` and
``subscriptions/listen``, and no ``tasks/get`` while the stream tells. A
task that waits for an answer says so to ``on_input``, whose answer goes
back with one ``tasks/update``.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from mcp.client import Client
from mcp.server.auth.provider import AccessToken
from mcp.types.version import LATEST_MODERN_VERSION
from reactor import PluginManifest
from reactor_mcp_server import McpExtension, build_host, tool
from reactor_mcp_server import oauth as reactor_oauth
from reactor_mcp_server.extensions import tasks as served
from reactor_mcp_server.extensions.tasks import TaskSettings, current_task

from agent_runtimes.mcp.tasks import TaskHandle, TasksClient

pytestmark = pytest.mark.skipif(
    not hasattr(served.TaskSettings(), "notifications"),
    reason="needs a reactor MCP server that tells a task's changes",
)


class Work(McpExtension):
    """Tools that take their time, and a gate to let them end."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()

    def manifest(self) -> PluginManifest:
        return PluginManifest(name="work", version="1.0.0")

    @tool(task="optional")
    async def crunch(self, n: int = 1) -> str:
        """Crunch, as a task for a client that speaks tasks."""
        await self.gate.wait()
        return f"crunched {n}"

    @tool(task="optional")
    async def approve(self) -> str:
        """Ask before going on."""
        task = current_task()
        assert task is not None
        answers = await task.require_input(
            {"ok": {"method": "elicitation/create", "params": {"message": "Go on?"}}},
            message="waits for Ann",
        )
        return f"answered {answers['ok']['action']}"


def _counted(client: Client) -> list[str]:
    """The methods of every request the client sends from now on."""
    sent: list[str] = []
    dispatcher = client.session._dispatcher  # noqa: SLF001
    raw = dispatcher.send_raw_request

    async def send_raw_request(method: str, params: Any, opts: Any = None) -> Any:
        # The SDK's own read of a tool's output schema is not the extension's.
        if method != "tools/list":
            sent.append(method)
        return await raw(method, params, opts)

    dispatcher.send_raw_request = send_raw_request
    return sent


@pytest.fixture()
def ada(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every request is Ada's."""
    token = AccessToken(token="ada", client_id="tests", scopes=[], subject="ada")
    monkeypatch.setattr(reactor_oauth, "get_access_token", lambda: token)


def _server() -> tuple[Any, Work]:
    work = Work()
    extension = served.extension(
        TaskSettings(cancel_grace_seconds=0.2, inline_seconds=0)
    )
    return build_host([work, extension]).build().server, work


def _text(result: Any) -> str:
    return "".join(getattr(part, "text", "") for part in result.content)


@pytest.mark.asyncio
async def test_a_task_followed_on_a_listen_is_two_requests_and_no_poll(
    ada: None,
) -> None:
    server, work = _server()
    statuses: list[str] = []
    tasks = TasksClient(on_status=lambda handle: statuses.append(handle.status))
    async with Client(
        server, mode=LATEST_MODERN_VERSION, extensions=[tasks], cache=None
    ) as client:
        sent = _counted(client)
        calling = asyncio.ensure_future(client.call_tool("crunch", {"n": 3}))
        # Long enough for a poll at the server's interval to have been made.
        for _ in range(200):
            await asyncio.sleep(0.01)
            if "subscriptions/listen" in sent:
                break
        await asyncio.sleep(0.3)
        assert not calling.done()
        work.gate.set()
        result = await asyncio.wait_for(calling, 10)
    assert _text(result) == "crunched 3"
    assert sent == ["tools/call", "subscriptions/listen"]
    assert statuses[0] == "working" and statuses[-1] == "completed"
    # Followed no more once it ended.
    assert tasks.watcher._followed == set()  # noqa: SLF001


@pytest.mark.asyncio
async def test_without_a_listen_the_task_is_polled(ada: None) -> None:
    server, work = _server()
    async with Client(
        server,
        mode=LATEST_MODERN_VERSION,
        extensions=[TasksClient(listens=False)],
        cache=None,
    ) as client:
        sent = _counted(client)
        calling = asyncio.ensure_future(client.call_tool("crunch", {"n": 1}))
        await asyncio.sleep(0.05)
        work.gate.set()
        result = await asyncio.wait_for(calling, 15)
    assert _text(result) == "crunched 1"
    assert sent[0] == "tools/call" and "subscriptions/listen" not in sent
    assert set(sent[1:]) == {"tasks/get"}


@pytest.mark.asyncio
async def test_a_task_that_waits_says_for_whom_and_is_answered_once(ada: None) -> None:
    server, _ = _server()
    asked: list[TaskHandle] = []

    async def on_input(handle: TaskHandle) -> dict[str, Any]:
        asked.append(handle)
        return {"ok": {"action": "accept"}}

    async with Client(
        server,
        mode=LATEST_MODERN_VERSION,
        extensions=[TasksClient(on_input=on_input)],
        cache=None,
    ) as client:
        sent = _counted(client)
        result = await asyncio.wait_for(client.call_tool("approve", {}), 10)
    assert _text(result) == "answered accept"
    assert len(asked) == 1 and asked[0].waits_for == "Ann"
    assert sent.count("tasks/update") == 1 and sent.count("subscriptions/listen") == 1
    assert sent.count("tools/call") == 1
