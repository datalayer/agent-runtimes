# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Where the runtime declares the Tasks extension, and what a page is told.

The toolset of the Datalayer MCP server declares it, so a long tool
(``team_ask``, ``team_wait``) is followed as a task; a toolset of any other
server declares nothing more than before. Each change of a task is one
``mcp_task`` op on the ui socket of the session the call was made in.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from agent_runtimes.mcp import displays
from agent_runtimes.mcp.displays import TASK_OP, DisplayMCPToolset, task_told
from agent_runtimes.mcp.held_calls import SESSION_HEADER
from agent_runtimes.mcp.tasks import TASKS_EXTENSION, TaskHandle

GATEWAY = "https://mcp.example/mcp"


class Http:
    """What a toolset reads of its HTTP client: the headers."""

    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers


class Live:
    """A session, as much as telling it an op needs."""

    def __init__(self, uid: str) -> None:
        self.uid = uid
        self.ops: list[Any] = []

    def show_op(self, op: Any) -> None:
        self.ops.append(op)


@pytest.fixture(autouse=True)
def gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", GATEWAY)


def declared(toolset: DisplayMCPToolset) -> list[str]:
    return [extension.identifier for extension in toolset._tasks_extension()]


def test_the_datalayer_mcp_server_s_toolset_declares_tasks() -> None:
    toolset = DisplayMCPToolset(f"{GATEWAY}?only=teams", id="datalayer")
    assert declared(toolset) == [TASKS_EXTENSION]
    client = toolset._build_client(auth=None, headers=None)
    assert TASKS_EXTENSION in client._session_kwargs["extensions"]


def test_another_server_s_toolset_declares_nothing_more() -> None:
    toolset = DisplayMCPToolset("https://other.example/mcp", id="other")
    assert declared(toolset) == []
    client = toolset._build_client(auth=None, headers=None)
    assert TASKS_EXTENSION not in client._session_kwargs["extensions"]


def test_a_task_s_change_is_one_op_on_its_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live = Live("S1")
    monkeypatch.setattr(
        "agent_runtimes.agents.sessions.session_of",
        lambda uid: live if uid == "S1" else None,
    )
    toolset = DisplayMCPToolset(
        GATEWAY, id="datalayer", http_client=Http({SESSION_HEADER: "S1"})
    )
    [tasks] = toolset._tasks_extension()
    waiting = TaskHandle(
        task_id="T1",
        status="input_required",
        status_message="waits for Ann",
        input_requests={"ok": {"method": "elicitation/create"}},
    )
    tasks._on_status(waiting)
    [op] = live.ops
    assert op.scope == "S1" and op.id == f"{TASK_OP}:T1"
    since = op.body[TASK_OP]["since"]
    assert datetime.fromisoformat(since).tzinfo is not None
    assert op.body == {
        TASK_OP: {
            "task_id": "T1",
            "server": "datalayer",
            "status": "input_required",
            "message": "waits for Ann",
            "waits_for": waiting.waits_for or "",
            "since": since,
        }
    }


def test_a_task_says_since_when_it_waits_and_no_longer_once_it_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live = Live("S1")
    monkeypatch.setattr(
        "agent_runtimes.agents.sessions.session_of",
        lambda uid: live if uid == "S1" else None,
    )

    def told(status: str, message: str = "") -> dict[str, Any]:
        task_told(
            "S1",
            "datalayer-teams",
            TaskHandle(task_id="T1", status=status, status_message=message),
            to="01MRESEARCHER",
        )
        return dict(live.ops[-1].body[TASK_OP])

    assert "since" not in told("working")
    first = told("input_required", "waits for Ann")
    assert first["waits_for"] == "Ann" and first["since"]
    # The same wait told again says the same time; another person, a time of its own.
    held = getattr(live, displays._WAITS)
    held["T1"] = ("Ann", "2031-03-04T09:00:00+00:00")
    assert told("input_required", "waits for Ann")["since"] == held["T1"][1]
    assert told("input_required", "waits for Bob")["since"] != (
        "2031-03-04T09:00:00+00:00"
    )
    # Going on, or ended: nothing waits, and nothing is kept of it.
    assert "since" not in told("working")
    assert held == {}
    told("input_required", "waits for Ann")
    assert "since" not in told("completed") and held == {}


def test_nothing_is_told_outside_a_session_or_for_one_not_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def none_held(uid: str) -> None:
        asked.append(uid)

    monkeypatch.setattr("agent_runtimes.agents.sessions.session_of", none_held)
    done = TaskHandle(task_id="T2", status="completed")
    task_told("", "datalayer", done)
    assert asked == []
    task_told("S9", "datalayer", done)
    assert asked == ["S9"]


def test_a_page_that_cannot_be_told_fails_no_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(uid: str) -> Any:
        raise RuntimeError("no registry")

    monkeypatch.setattr("agent_runtimes.agents.sessions.session_of", broken)
    task_told("S1", "datalayer", TaskHandle(task_id="T3", status="working"))
    assert displays.TASK_OP == "mcp_task"
