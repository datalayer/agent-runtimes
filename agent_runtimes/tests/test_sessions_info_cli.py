# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions info <address>`: the chat's /info, out of a chat."""

from __future__ import annotations

import json
from typing import Any, Dict

import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions

ADDRESS = "01JLEAD000000000000000000A:01JSESSION0000000000000000"

INFO: Dict[str, Any] = {
    "address": ADDRESS,
    "name": "Team drill",
    "agent": {"name": "Team Pydantic", "slug": "team-pydantic", "always_on": True},
    "runs_as": {"uid": "U1", "handle": "ann", "name": "Ann"},
    "person": {"uid": "U1", "handle": "ann", "name": "Ann"},
    "you": {"standing": "person", "level": "execute"},
    "state": "open",
    "mode": "session",
    "turns": 2,
    "duration_seconds": 75,
    "usage": {"total_tokens": 1000, "input_tokens": 900, "output_tokens": 100},
    "sharing": {
        "audience": "shared",
        "shared_by": {"uid": "U1", "handle": "ann"},
        "with": [{"kind": "user", "uid": "U2", "handle": "bob", "level": "execute"}],
    },
    "collaborators": [],
}


def test_info_draws_the_session_and_says_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """One read at ai-agents, drawn as /info draws it, or printed as JSON."""
    asked = []

    async def session_info(token: str, address: str) -> Dict[str, Any]:
        asked.append((token, address))
        return INFO

    monkeypatch.setattr(cloud_sessions, "session_info", session_info)
    monkeypatch.setattr(sessions, "_token", lambda: "tok")
    runner = CliRunner()
    drawn = runner.invoke(sessions.app, ["info", ADDRESS])
    assert drawn.exit_code == 0, drawn.output
    assert "Team drill" in drawn.output and "bob" in drawn.output
    # Its mode, in words: what an agent invited into it reads.
    assert "Session mode" in drawn.output
    said = runner.invoke(sessions.app, ["info", ADDRESS, "--json"])
    assert json.loads(said.output)["turns"] == 2
    assert asked == [("tok", ADDRESS), ("tok", ADDRESS)]


def test_info_says_the_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A refusal of ai-agents is its sentence, exit 1."""

    async def session_info(token: str, address: str) -> Dict[str, Any]:
        raise cloud_sessions.CloudSessionsRefused("No session is at that address.")

    monkeypatch.setattr(cloud_sessions, "session_info", session_info)
    monkeypatch.setattr(sessions, "_token", lambda: "tok")
    said = CliRunner().invoke(sessions.app, ["info", ADDRESS])
    assert said.exit_code == 1
    assert "No session is at that address." in said.output
