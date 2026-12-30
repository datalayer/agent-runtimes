# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A coding agent hosted on Datalayer is mentioned like any Datalayer agent.

Claude Code, Codex and OpenCode run in a runtime as harness agents
(`adapters.acp_agent.ACPAgent`, over ACP): made by the same create route,
with sessions of their own. Named in another agent's session S, such an
agent is run by ai-agents (`agent_teams.mentions.relay`) in a session of its own for the
poster, sent the mention over A2A with the mentions extension (`agent_teams.mentions.a2a`,
``runs_on`` S): its turn's answer is the task's artifact ai-agents posts in
S, and no
mention is relayed from that session. Its tool approvals stay its own: the
manager it was made with, never the poster's.

On the ACP SDK's fake agent (``fixtures/acp_fake_agent.py``), served as the
catalogue harness ``fake``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from agent_teams.mentions import relay
from agent_teams.mentions.contract import EXTENSION_URI, EXTENSIONS_HEADER
from fastapi.testclient import TestClient

from agent_runtimes.adapters.acp_agent import WORKSPACE_VARIABLE, ACPAgent
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.routes import agents as agents_route
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.tests.test_acp_agent import catalogued_fake
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    events_of,
    local,
    runtime,
    uid,
)

#: The harness agent, as the runtime started with ``--harness`` names it.
CODER = "claude-code"


@pytest.fixture()
def hosted(
    runtime: Runtime,  # noqa: F811 - the fixture
    local: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[TestClient]:
    """Make S's agent and a coding agent on the fake harness, on a runtime
    assigned to nobody: the machine itself posts.

    Yields
    ------
    TestClient
        The runtime, called from the machine itself.
    """
    from agent_runtimes.app import _create_harness_agent
    from agent_runtimes.tests.test_app_sessions import ASSISTANT

    monkeypatch.delenv("DATALAYER_USER_UID", raising=False)
    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    catalogued_fake(monkeypatch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv(WORKSPACE_VARIABLE, str(workspace))
    monkeypatch.setenv("AGENT_RUNTIMES_AGENT_NAME", CODER)
    runtime.make("notes-assistant", ASSISTANT, {})
    local.portal.call(_create_harness_agent, local.app, "fake", "/api/v1")
    yield local
    relay.forget()
    made = agents_route._agents.pop(CODER, None)
    if made is not None:
        local.portal.call(made[0].cleanup)
    agents_route._agentspecs.pop(CODER, None)
    from agent_runtimes.sessions import forget_sessions

    forget_sessions(CODER)


def _opened(client: TestClient, name: str) -> Any:
    """Open S, by the machine itself: the session held."""
    started = events_of(
        client.post(S(), json={"opener": "Hello", "session_uid": uid(name)})
    )
    assert started[0]["value"]["state"] == "open", started
    live = held_sessions.session_of(uid(name))
    assert live is not None
    return live


def test_a_mention_opens_a_session_of_a_hosted_coding_agent_that_relays_nothing(
    hosted: TestClient,
) -> None:
    """Run the harness's turn in the session ai-agents opens for a mention,
    its answer in the stream ai-agents reads, and no mention relayed from it."""
    live = _opened(hosted, "team-harness-in")
    agent = agents_route._agents[CODER][0]
    assert isinstance(agent, ACPAgent)
    approvals = agent.approvals
    handed: List[Any] = []

    async def hand_off(address: str, body: Dict[str, Any], bearer: str) -> Any:
        handed.append(body)
        yield {}  # pragma: no cover - never handed

    relay.use(hand_off=hand_off)
    # ai-agents sends it as Ada, from another machine: not the machine itself.
    machine = hosted._transport.client
    hosted._transport.client = ("10.0.0.4", 50000)
    try:
        sent = hosted.post(
            f"/api/v1/agents/{agent_uid_of(CODER)}/a2a/",
            headers={
                "Authorization": "Bearer ada",
                EXTENSIONS_HEADER: EXTENSION_URI,
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "message/send",
                "params": {
                    "message": {
                        "role": "user",
                        "messageId": "team-m-harness-1",
                        "parts": [
                            {
                                "text": f"From Ada in session {live.address}: @{CODER} hello"
                            }
                        ],
                        "metadata": {
                            EXTENSION_URI: {
                                "mentioned_in": live.address,
                                "poster": "ada",
                                "message_id": "m-harness-1",
                                "runs_as": {"kind": "user", "handle": "ada"},
                            }
                        },
                    }
                },
            },
        )
    finally:
        hosted._transport.client = machine
    assert sent.status_code == 200, sent.text
    task = sent.json()["result"]["task"]
    own = held_sessions.session_of(task["contextId"])
    assert own is not None
    assert own.runs_on == {"kind": relay.RELAYED, "address": live.address}
    assert own.opened_by.uid == "ada"
    assert task["status"]["state"] == "completed", task["status"]
    said = "".join(
        part["text"] for artifact in task["artifacts"] for part in artifact["parts"]
    )
    assert "done" in said
    # Its opener names an agent: nothing is relayed from a session a mention opened.
    assert handed == []
    assert relay._TASKS == set()
    # The harness asks its approvals of the manager it was made with.
    assert agent.approvals is approvals
