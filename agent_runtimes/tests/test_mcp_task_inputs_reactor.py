# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a task asks is answered by the session's person, against the reactor MCP server.

A tool of the Datalayer MCP server's toolset that stops on a question
(``input_required``) is answered where the person answers approvals: one
tool approval, decided once, sent back with one ``tasks/update``. Counted:
``tools/call``, ``subscriptions/listen`` and ``tasks/update``, no
``tasks/get`` beyond the one read after the answer.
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

from agent_runtimes.mcp import task_inputs
from agent_runtimes.mcp.displays import DisplayMCPToolset
from agent_runtimes.mcp.held_calls import SESSION_HEADER
from agent_runtimes.mcp.task_inputs import answered_by_the_person, calling
from agent_runtimes.mcp.tasks import TaskHandle
from agent_runtimes.routes import tool_approvals

pytestmark = pytest.mark.skipif(
    not hasattr(served.TaskSettings(), "notifications"),
    reason="needs a reactor MCP server that tells a task's changes",
)

GATEWAY = "https://mcp.example/mcp"


class Work(McpExtension):
    """A tool that asks before it goes on."""

    def manifest(self) -> PluginManifest:
        return PluginManifest(name="work", version="1.0.0")

    @tool(task="optional")
    async def publish(self) -> str:
        """Ask before publishing."""
        task = current_task()
        assert task is not None
        answers = await task.require_input(
            {
                "go": {
                    "method": "elicitation/create",
                    "params": {"message": "Publish the report?"},
                }
            },
            message="waits for Ann",
        )
        return f"answered {answers['go']['action']}"


class Http:
    """What a toolset reads of its HTTP client: the headers."""

    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers


class Live:
    """A session, as much as an approval and an op need of it."""

    agent_id = "writer"

    def __init__(self, uid: str) -> None:
        self.uid = uid
        self.ops: list[Any] = []

    def show_op(self, op: Any) -> None:
        self.ops.append(op)


def _counted(client: Client) -> list[str]:
    """The methods of every request the client sends from now on."""
    sent: list[str] = []
    dispatcher = client.session._dispatcher  # noqa: SLF001
    raw = dispatcher.send_raw_request

    async def send_raw_request(method: str, params: Any, opts: Any = None) -> Any:
        if method != "tools/list":
            sent.append(method)
        return await raw(method, params, opts)

    dispatcher.send_raw_request = send_raw_request
    return sent


def _text(result: Any) -> str:
    return "".join(getattr(part, "text", "") for part in result.content)


@pytest.fixture()
def session(monkeypatch: pytest.MonkeyPatch) -> Live:
    """Every request is Ada's, in session S1 of this runtime."""
    token = AccessToken(token="ada", client_id="tests", scopes=[], subject="ada")
    monkeypatch.setattr(reactor_oauth, "get_access_token", lambda: token)
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", GATEWAY)
    live = Live("S1")
    monkeypatch.setattr(
        "agent_runtimes.agents.sessions.session_of",
        lambda uid: live if uid == "S1" else None,
    )
    return live


def _tasks_of_the_toolset() -> Any:
    """The Tasks extension as the Datalayer MCP server's toolset declares it."""
    toolset = DisplayMCPToolset(
        GATEWAY, id="datalayer", http_client=Http({SESSION_HEADER: "S1"})
    )
    [tasks] = toolset._tasks_extension()  # noqa: SLF001
    return tasks


async def _decided(approve: bool) -> Any:
    """Decide the one approval that waits, as the person does in the chat."""
    for _ in range(400):
        waiting = [
            record
            for record in tool_approvals._APPROVALS.values()  # noqa: SLF001
            if record.status == "pending"
            and (record.tool_call_id or "").startswith("mcp_task:")
        ]
        if waiting and waiting[0].uid in tool_approvals._PENDING_APPROVAL_EVENTS:  # noqa: SLF001
            [record] = waiting
            await tool_approvals._update_approval(  # noqa: SLF001
                record.uid, "approved" if approve else "rejected", None
            )
            tool_approvals.signal_approval_event(record.uid, approve)
            return record
        await asyncio.sleep(0.01)
    raise AssertionError("no approval was asked")


@pytest.mark.asyncio
@pytest.mark.parametrize(("approve", "action"), [(True, "accept"), (False, "decline")])
async def test_what_a_task_asks_is_one_approval_and_one_update(
    session: Live, approve: bool, action: str
) -> None:
    server = (
        build_host([Work(), served.extension(TaskSettings(cancel_grace_seconds=0.2))])
        .build()
        .server
    )
    tasks = _tasks_of_the_toolset()
    async with Client(
        server, mode=LATEST_MODERN_VERSION, extensions=[tasks], cache=None
    ) as client:
        sent = _counted(client)
        calling("publish")
        asked = asyncio.ensure_future(client.call_tool("publish", {}))
        record = await _decided(approve)
        result = await asyncio.wait_for(asked, 10)
    assert _text(result) == f"answered {action}"
    # The approval says the tool, what is asked and for which agent.
    assert record.tool_name == "publish" and record.agent_id == "writer"
    assert record.tool_args["asks"] == "Publish the report?"
    assert record.tool_call_id == f"mcp_task:{record.tool_args['task']}:go"
    # One call, one stream, one answer: the task is not polled while it waits.
    assert sent.count("tools/call") == 1
    assert sent.count("subscriptions/listen") == 1
    assert sent.count("tasks/update") == 1
    assert sent.count("tasks/get") <= 1
    # The page was told the task waits, then that it ended.
    said = [op.body["mcp_task"] for op in session.ops]
    assert said[-1]["status"] == "completed"
    assert any(
        one["status"] == "input_required" and one["waits_for"] == "Ann" for one in said
    )


def _asks(requests: Any, message: str = "") -> TaskHandle:
    return TaskHandle(
        task_id="T1",
        status="input_required",
        status_message=message,
        input_requests=requests,
    )


@pytest.mark.asyncio
async def test_only_what_a_person_can_answer_is_answered() -> None:
    asked: list[tuple[str, str, dict[str, Any], str]] = []

    async def ask(
        conversation: str, tool: str, arguments: dict[str, Any], key: str
    ) -> bool:
        asked.append((conversation, tool, arguments, key))
        return True

    # Nothing asked of this client, or no session: nobody is asked.
    assert await answered_by_the_person("S1", "datalayer", _asks(None), ask=ask) is None
    confirm = {"method": "elicitation/create", "params": {"message": "Go on?"}}
    assert (
        await answered_by_the_person("", "datalayer", _asks({"a": confirm}), ask=ask)
        is None
    )
    assert asked == []
    # A form is not filled in the person's name, a sampling request is left.
    form = {
        "method": "elicitation/create",
        "params": {
            "message": "Which region?",
            "requestedSchema": {"properties": {"region": {"type": "string"}}},
        },
    }
    sampling = {"method": "sampling/createMessage", "params": {}}
    answers = await answered_by_the_person(
        "S1",
        "datalayer",
        _asks({"a": confirm, "b": form, "c": sampling}),
        ask=ask,
    )
    assert answers == {"a": {"action": "accept"}, "b": {"action": "cancel"}}
    [(conversation, tool, arguments, key)] = asked
    assert (conversation, key) == ("S1", "mcp_task:T1:a")
    assert arguments == {"asks": "Go on?", "task": "T1", "server": "datalayer"}


@pytest.mark.asyncio
async def test_an_approval_nobody_decided_in_time_is_a_cancel() -> None:
    async def late(*_: Any) -> bool:
        raise TimeoutError("nobody answered")

    confirm = {"method": "elicitation/create", "params": {"message": "Go on?"}}
    assert await answered_by_the_person(
        "S1", "datalayer", _asks({"a": confirm}), ask=late
    ) == {"a": {"action": "cancel"}}
    assert task_inputs.CANCEL == "cancel"
