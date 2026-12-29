# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions end <address>`: one session ended on Datalayer, by its
person or the agent's owner, through ai-agents (``POST …/sessions/{address}/end``);
a refusal in ai-agents' sentence.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions as command

runner = CliRunner()

AGENT = "01MB1JF7K3X22WNS3WRVAK2AEG"
SESSION = "01MB1JR21KFJ0N6V7Y3PGCTSMN"
ADDRESS = f"{AGENT}:{SESSION}"


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    state: Dict[str, Any] = {
        "asked": [],
        "answer": (
            200,
            {"success": True, "address": ADDRESS, "state": "ended", "by": "person"},
        ),
    }

    def answer(request: httpx.Request) -> httpx.Response:
        state["asked"].append(
            (request.method, str(request.url), request.headers.get("authorization"))
        )
        status, body = state["answer"]
        return httpx.Response(status, json=body)

    monkeypatch.setattr(cloud_sessions, "_ai_agents_url", lambda: "https://ai")
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    cloud_sessions.use_operator_transport(httpx.MockTransport(answer))
    try:
        yield state
    finally:
        cloud_sessions.use_operator_transport(None)


def test_its_person_ends_a_session(ai_agents: Dict[str, Any]) -> None:
    ended = runner.invoke(command.app, ["end", ADDRESS.lower(), "--yes"])
    assert ended.exit_code == 0, ended.output
    assert ai_agents["asked"] == [
        (
            "POST",
            f"https://ai/api/ai-agents/v1/agents/sessions/{ADDRESS}/end",
            "Bearer the-token",
        )
    ]
    assert f"Ended {ADDRESS}: its conversation is kept" in ended.stdout
    assert "its invites are revoked" in ended.stdout
    ai_agents["answer"] = (
        200,
        {"success": True, "address": ADDRESS, "state": "ended", "by": "agent_owner"},
    )
    owner = runner.invoke(command.app, ["end", ADDRESS, "-y"])
    assert f"Ended {ADDRESS} as the agent's owner" in owner.stdout


def test_a_refusal_is_ai_agents_sentence(ai_agents: Dict[str, Any]) -> None:
    said = "Only the person who opened a session and the agent's owner end it."
    ai_agents["answer"] = (403, {"detail": said})
    refused = runner.invoke(command.app, ["end", ADDRESS, "--yes"])
    assert refused.exit_code == 1
    assert said in refused.output


def test_what_is_no_address_asks_nothing(ai_agents: Dict[str, Any]) -> None:
    refused = runner.invoke(command.app, ["end", "not-an-address", "--yes"])
    assert refused.exit_code == 1
    assert ai_agents["asked"] == []


def test_not_confirmed_ends_nothing(
    ai_agents: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: List[str] = []

    def confirm(question: str) -> bool:
        """Note the question, and answer no."""
        asked.append(question)
        return False

    monkeypatch.setattr(command, "_confirm", confirm)
    kept = runner.invoke(command.app, ["end", ADDRESS])
    assert kept.exit_code == 0 and "Not ended." in kept.stdout
    assert asked and ai_agents["asked"] == []
