# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A coding agent hosted on Datalayer is mentioned like any Datalayer agent.

Claude Code, Codex and OpenCode run in a runtime as harness agents
(`adapters.acp_agent.ACPAgent`, over ACP): made by the same create route,
with sessions of their own. Named in another agent's session S, such an
agent is offered by `nexus.mentionable` (reached in this runtime), runs a
turn in a session of its own for the poster (``runs_on`` S), is seen at work
meanwhile, and its answer is posted in S stamped as the agent's. Its tool
approvals stay its own: the manager it was made with, never the poster's.

On the ACP SDK's fake agent (``fixtures/acp_fake_agent.py``), served as the
catalogue harness ``fake``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.adapters.acp_agent import WORKSPACE_VARIABLE, ACPAgent
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import LOCAL
from agent_runtimes.nexus import relay
from agent_runtimes.nexus.contract import WORKING_OP
from agent_runtimes.nexus.mentionable import mentionable_for
from agent_runtimes.routes import agents as agents_route
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.sessions.authors import author_said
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

#: The longest the fake harness's turn, relayed, may take.
TURN_SECONDS = 60.0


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


def _ops(scope: str) -> List[Dict[str, Any]]:
    """Read the ops said on a session's ui socket."""
    return [frame.op.model_dump() for frame in held_sessions.UI_HUB.ops(scope)]


def test_a_hosted_coding_agent_is_offered_as_reached_in_this_runtime(
    hosted: TestClient,
) -> None:
    """Offer the harness agent among the agents of the runtime."""
    live = _opened(hosted, "nexus-harness-offered")
    offered = hosted.portal.call(mentionable_for, live, LOCAL)
    assert [row["mention"] for row in offered] == [f"@{CODER}"]
    (coder,) = offered
    assert coder["agent_uid"] == agent_uid_of(CODER)
    assert coder.get("reach", "runtime") == "runtime"


def test_a_mention_runs_an_acp_turn_and_its_answer_lands_in_the_session(
    hosted: TestClient,
) -> None:
    """Run the harness's turn in its own session, and post its answer in S."""
    live = _opened(hosted, "nexus-harness-runs")
    agent = agents_route._agents[CODER][0]
    assert isinstance(agent, ACPAgent)
    approvals = agent.approvals

    async def posted() -> None:
        """Post the mention as a turn does, in a task of its own."""
        relay.relay_mentions(live, f"@{CODER} hello", LOCAL, "m-harness-1")

    async def mentioned() -> None:
        """Post it, then wait for its relay: bounded, a hang fails."""
        await asyncio.create_task(posted())
        await asyncio.wait_for(asyncio.gather(*list(relay._TASKS)), TURN_SECONDS)

    hosted.portal.call(mentioned)
    last = live.messages[-1]
    author = author_said(last)
    assert author is not None and author["kind"] == "agent"
    assert (author["uid"], author["name"]) == (agent_uid_of(CODER), CODER)
    # Its own session, opened for the poster, says where it was named.
    own = held_sessions.session_of(author["session"].split(":")[1])
    assert own is not None
    assert own.runs_on == {"kind": relay.RELAYED, "address": live.address}
    assert own.opened_by == LOCAL
    assert "done" in held_sessions._words_of(last)
    # Seen at work meanwhile, then gone.
    working = [
        op["body"] for op in _ops(live.uid) if str(op["id"]).startswith(WORKING_OP)
    ]
    assert [body[WORKING_OP] is None for body in working] == [False, True]
    assert working[0][WORKING_OP]["session"] == own.address
    assert all(
        person.get("kind") != "agent"
        for person in held_sessions.PRESENCE.people(live.uid)
    )
    # The harness asks its approvals of the manager it was made with.
    assert agent.approvals is approvals
    # A mention of the same message runs it once.
    turns = own.turns
    hosted.portal.call(mentioned)
    assert own.turns == turns
