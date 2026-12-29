# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions rename` of a session no runtime holds (ended) renames it where Datalayer keeps it."""

from __future__ import annotations

from typing import Any, Dict, List

import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions

ADDRESS = "01JLEAD000000000000000000A:01JSESSION0000000000000000"


def _nowhere(*args: Any, **kwargs: Any) -> Any:
    raise sessions.SessionNotLive("No session of yours is on Datalayer.")


def _refused_there(*args: Any, **kwargs: Any) -> Any:
    raise sessions.SessionsRefused("The runtime holding it refused you.")


def test_an_ended_session_is_renamed_at_ai_agents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: List[Any] = []

    async def rename_ended_session(
        token: str, address: str, said: str
    ) -> Dict[str, Any]:
        asked.append((token, address, said))
        return {"address": address, "state": "ended", "title": said, "name": said}

    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setattr(sessions, "place_of_address", _nowhere)
    monkeypatch.setattr(sessions, "_token", lambda: "tok")
    monkeypatch.setattr(cloud_sessions, "rename_ended_session", rename_ended_session)
    said = CliRunner().invoke(sessions.app, ["rename", ADDRESS, "Kept"])
    assert said.exit_code == 0, said.output
    assert asked == [("tok", ADDRESS, "Kept")]
    assert "Kept" in said.output


def test_signed_out_the_refusal_stands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setattr(sessions, "place_of_address", _nowhere)
    monkeypatch.setattr(sessions, "_token", lambda: "")
    said = CliRunner().invoke(sessions.app, ["rename", ADDRESS, "Kept"])
    assert said.exit_code == 1
    assert "No session of yours" in said.output


def test_a_live_session_refused_keeps_its_runtimes_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: List[Any] = []

    async def rename_ended_session(*args: Any) -> Dict[str, Any]:
        asked.append(args)
        return {}

    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setattr(sessions, "place_of_address", _refused_there)
    monkeypatch.setattr(sessions, "_token", lambda: "tok")
    monkeypatch.setattr(cloud_sessions, "rename_ended_session", rename_ended_session)
    said = CliRunner().invoke(sessions.app, ["rename", ADDRESS, "Kept"])
    assert said.exit_code == 1
    assert "The runtime holding it refused you." in said.output
    assert asked == []
