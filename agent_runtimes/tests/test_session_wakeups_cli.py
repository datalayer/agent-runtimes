# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's wake-ups from a terminal: `agent sessions wakeups`.

The MCP server is a stand-in for `hosted_client.connect` that counts what is
asked of it. Each command opens one session and calls `team_wake` once;
`ls` calls `team_members` too only when there is a wake-up to print. A
refusal of the server is its sentence, exit 1.
"""

from __future__ import annotations

import json
import re
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Iterator, List, Tuple

import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import session_board, sessions
from agent_runtimes.mcp.hosted_client import MCPToolError

runner = CliRunner()

ADDRESS = "01JAGENT000000000000000000:01JSESSION0000000000000000"
RESEARCHER = "01JRESEARCHER0000000000000"
WAKE = {
    "wake_id": "wake-1",
    "member": RESEARCHER,
    "when": "every 10m",
    "due": "2031-03-04T09:00:00+00:00",
    "ends": "2031-03-11T09:00:00+00:00",
    "note": "Check the build",
}
MEMBERS = {
    "members": [
        {"agent_uid": RESEARCHER, "name": "Researcher", "mention": "researcher"}
    ]
}


class Server:
    """What stands for the MCP server: its answers by tool, and what was asked."""

    def __init__(self) -> None:
        self.answers: Dict[str, Any] = {}
        self.opened = 0
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    async def call(self, tool: str, /, **arguments: Any) -> List[Any]:
        self.calls.append((tool, arguments))
        answer = self.answers[tool]
        if isinstance(answer, Exception):
            raise answer
        return [answer]

    @asynccontextmanager
    async def connect(self, url: Any = None, **how: Any) -> AsyncIterator["Server"]:
        self.opened += 1
        yield self


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    made = Server()
    monkeypatch.setattr(sessions, "_token", lambda: "a-token")
    session_board.use_connect(made.connect)
    yield made
    session_board.use_connect(None)


def test_help_names_the_four_verbs() -> None:
    result = runner.invoke(sessions.app, ["wakeups", "--help"])
    assert result.exit_code == 0
    said = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    for verb in ("ls", "add", "renew", "rm"):
        assert verb in said


def test_add_is_one_call_with_the_tools_own_arguments(server: Server) -> None:
    other = {**WAKE, "wake_id": "wake-0", "note": "Something else"}
    server.answers["team_wake"] = {"wake_ups": [other, WAKE], "ended": 0}
    result = runner.invoke(
        sessions.app,
        [
            "wakeups", "add", ADDRESS, "@researcher", "every 10m",
            "--note", "Check the build", "--start", "2031-03-04T09:00",
            "--end", "2031-03-04T18:00", "--timezone", "Europe/Brussels",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert server.opened == 1
    assert server.calls == [
        (
            "team_wake",
            {
                "session": ADDRESS,
                "action": "set",
                "member": "researcher",
                "when": "every 10m",
                "note": "Check the build",
                "start": "2031-03-04T09:00",
                "end": "2031-03-04T18:00",
                "timezone": "Europe/Brussels",
            },
        )
    ]
    # The wake-up set, said as `ls` says one, its member as it was typed.
    assert result.output.startswith("Set: @researcher  every 10m  due 2031-03-04")
    assert result.output.strip().endswith("wake-1")
    assert RESEARCHER not in result.output


def test_add_says_what_was_asked_when_the_answer_lists_it_not(server: Server) -> None:
    server.answers["team_wake"] = {"wake_ups": [], "ended": 0}
    result = runner.invoke(
        sessions.app,
        ["wakeups", "add", ADDRESS, "researcher", "in 20m", "--note", "Look again"],
    )
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "Set: @researcher  in 20m"


def test_add_needs_a_note_and_a_refusal_is_the_servers_sentence(
    server: Server,
) -> None:
    unsaid = runner.invoke(
        sessions.app, ["wakeups", "add", ADDRESS, "researcher", "in 20m"]
    )
    assert unsaid.exit_code == 2 and server.calls == []
    sentence = "You hold 10 wake-ups pending in this session, the most: end one first."
    server.answers["team_wake"] = MCPToolError("team_wake", sentence)
    refused = runner.invoke(
        sessions.app,
        ["wakeups", "add", ADDRESS, "researcher", "in 20m", "--note", "Look again"],
    )
    assert refused.exit_code == 1
    assert sentence in refused.output and "team_wake:" not in refused.output


def test_ls_with_none_pending_is_one_call(server: Server) -> None:
    server.answers["team_wake"] = {"wake_ups": [], "ended": 0}
    result = runner.invoke(sessions.app, ["wakeups", ADDRESS])
    assert result.exit_code == 0, result.output
    assert server.opened == 1
    assert server.calls == [
        ("team_wake", {"session": ADDRESS, "action": "list", "member": ""})
    ]
    assert "No wake-up is pending in this session." in result.output


def test_ls_names_the_member_with_one_more_call(server: Server) -> None:
    server.answers["team_wake"] = {"wake_ups": [WAKE], "ended": 0}
    server.answers["team_members"] = MEMBERS
    result = runner.invoke(
        sessions.app, ["wakeups", "ls", ADDRESS, "--member", "@researcher"]
    )
    assert result.exit_code == 0, result.output
    assert server.opened == 1
    assert [tool for tool, _ in server.calls] == ["team_wake", "team_members"]
    assert server.calls[0][1]["member"] == "researcher"
    assert "@researcher  every 10m  due 2031-03-04T09:00:00+00:00" in result.output
    assert "ends 2031-03-11T09:00:00+00:00 unless renewed" in result.output
    assert "“Check the build”" in result.output and "wake-1" in result.output
    assert RESEARCHER not in result.output


def test_ls_json_is_the_servers_answer_in_one_call(server: Server) -> None:
    server.answers["team_wake"] = {"wake_ups": [WAKE], "ended": 0}
    result = runner.invoke(sessions.app, ["wakeups", "ls", ADDRESS, "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"wake_ups": [WAKE], "ended": 0}
    assert [tool for tool, _ in server.calls] == ["team_wake"]


def test_a_wake_up_that_waits_for_its_member_says_so(server: Server) -> None:
    server.answers["team_wake"] = {
        "wake_ups": [{**WAKE, "due": "", "ends": ""}],
        "ended": 0,
    }
    server.answers["team_members"] = MEMBERS
    result = runner.invoke(sessions.app, ["wakeups", ADDRESS])
    assert "due at its member's next wait" in result.output


def test_renew_is_one_call_and_says_the_new_end(server: Server) -> None:
    server.answers["team_wake"] = {"wake_ups": [WAKE], "ended": 0}
    result = runner.invoke(sessions.app, ["wakeups", "renew", ADDRESS, "wake-1"])
    assert result.exit_code == 0, result.output
    assert server.opened == 1
    assert server.calls == [
        ("team_wake", {"session": ADDRESS, "action": "renew", "wake_id": "wake-1"})
    ]
    assert result.output.startswith("Renewed: ")
    assert "ends 2031-03-11T09:00:00+00:00 unless renewed" in result.output


def test_rm_is_one_call(server: Server) -> None:
    server.answers["team_wake"] = {"wake_ups": [], "ended": 1}
    result = runner.invoke(sessions.app, ["wakeups", "rm", ADDRESS, "wake-1"])
    assert result.exit_code == 0, result.output
    assert server.opened == 1
    assert server.calls == [
        ("team_wake", {"session": ADDRESS, "action": "end", "wake_id": "wake-1"})
    ]
    assert result.output.strip() == "Ended: wake-1"


def test_a_refusal_is_the_servers_sentence_and_exits_1(server: Server) -> None:
    sentence = "Only the person a repeating wake-up runs for renews it."
    server.answers["team_wake"] = MCPToolError("team_wake", sentence)
    result = runner.invoke(sessions.app, ["wakeups", "renew", ADDRESS, "wake-1"])
    assert result.exit_code == 1
    assert sentence in result.output
    assert "team_wake:" not in result.output
