# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent limits`: how many agents you hold as drafts, running and paused,
each against its limit, as ``GET /api/runtimes/v1/agents/limits`` answers.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from typer.testing import CliRunner

from agent_runtimes.__main__ import app
from agent_runtimes.client.agent_client import AgentRefusedError
from agent_runtimes.commands import agent_list

REACHED = "You hold 5 running agents, the most you may: pause or delete one first."

LIMITS: Dict[str, Any] = {
    "drafts": {"count": 2, "max": 5, "reached": False},
    "running": {"count": 5, "max": 5, "reached": True, "message": REACHED},
    "paused": {"count": 1, "max": 5, "reached": False},
}


class FakeClient:
    def __init__(self, refused: bool = False) -> None:
        self.refused = refused

    def agent_limits(self) -> Dict[str, Any]:
        if self.refused:
            raise AgentRefusedError(401, "Your token is not valid.")
        return LIMITS


def _run(monkeypatch: Any, *args: str, refused: bool = False) -> Any:
    monkeypatch.setattr(
        agent_list, "_make_client", lambda **_: FakeClient(refused=refused)
    )
    return CliRunner().invoke(app, ["limits", *args])


def test_limits_are_a_table_with_the_reached_ones_sentence(monkeypatch: Any) -> None:
    result = _run(monkeypatch)
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split("|")[1:-1] == [
        " Agents  ",
        " Count ",
        " Max ",
        " Reached ",
    ]
    assert [line.split("|")[1].strip() for line in lines[2:5]] == [
        "drafts",
        "running",
        "paused",
    ]
    assert "| running | 5     | 5   | yes     |" in lines
    assert lines[-1] == REACHED


def test_limits_as_json(monkeypatch: Any) -> None:
    result = _run(monkeypatch, "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"limits": LIMITS}


def test_a_refusal_is_a_sentence(monkeypatch: Any) -> None:
    result = _run(monkeypatch, refused=True)
    assert result.exit_code == 1
    assert "Your agent limits could not be read: Your token is not valid." in (
        result.output
    )


def test_the_client_reads_each_kind_of_the_answer(monkeypatch: Any) -> None:
    from agent_runtimes.client.agent_client import AgentClient

    asked = []

    def call(self: Any, method: str, path: str = "", **_: Any) -> Dict[str, Any]:
        asked.append((method, path))
        return {"success": True, **LIMITS}

    monkeypatch.setattr(AgentClient, "_agents_call", call)
    client = AgentClient.__new__(AgentClient)
    assert client.agent_limits() == LIMITS
    assert asked == [("GET", "/limits")]
