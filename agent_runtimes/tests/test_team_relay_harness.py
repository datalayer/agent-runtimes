# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A native agent hosted in a runtime, never deployed, takes no mention over A2A.

Claude Code, Codex and OpenCode run in a runtime as harness agents
(`adapters.acp_agent.ACPAgent`, over ACP): made by the same create route,
with sessions of their own. A mention is handed over with a mention token
ai-agents signs for an agent's deployment (`agent_teams.mentions.a2a`), and
the session it opens runs as that deployment. A harness agent made on a
runtime with ``--harness`` is no deployment: a mention token for it, valid
as it is, is answered that no such agent is here, and nothing runs. A
sign-in of the poster opens nothing on that route either.

On the ACP SDK's fake agent (``fixtures/acp_fake_agent.py``), served as the
catalogue harness ``fake``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from agent_teams.mentions import relay
from agent_teams.mentions.a2a import mention_call
from agent_teams.mentions.tokens import Poster
from fastapi.testclient import TestClient

from agent_runtimes.adapters.acp_agent import WORKSPACE_VARIABLE, ACPAgent
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.routes import agents as agents_route
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.sessions.team_host import host
from agent_runtimes.tests.test_acp_agent import catalogued_fake
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    events_of,
    local,
    runtime,
    uid,
)
from agent_runtimes.tests.test_team_turns import Ring, ring  # noqa: F401 - fixture

#: The harness agent, as the runtime started with ``--harness`` names it.
CODER = "claude-code"


@pytest.fixture()
def hosted(
    runtime: Runtime,  # noqa: F811 - the fixture
    local: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[TestClient]:
    """Make S's agent and a native agent on the fake harness, on a runtime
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


def test_a_hosted_native_agent_never_deployed_takes_no_mention_over_a2a(
    hosted: TestClient,
    ring: Ring,  # noqa: F811 - the fixture
) -> None:
    """Refuse a valid mention token for a harness agent that is no deployment,
    and a sign-in of the poster, with nothing run and nothing relayed."""
    live = _opened(hosted, "team-harness-in")
    agent = agents_route._agents[CODER][0]
    assert isinstance(agent, ACPAgent)
    coder = agent_uid_of(CODER)
    assert host().runs_agent(coder) is False
    handed: List[Any] = []

    async def hand_off(address: str, body: Dict[str, Any], bearer: str) -> Any:
        handed.append(body)
        yield {}  # pragma: no cover - never handed

    relay.use(hand_off=hand_off)
    sent = mention_call(
        ring.sign,
        agent_uid=coder,
        session=live.address,
        message_id="m-harness-1",
        text=f"From Ada in session {live.address}: @{CODER} hello",
        poster=Poster(uid="ada", name="Ada", handle="ada"),
        agent_runs_as={"kind": "user", "handle": "ada"},
        runs_as="ada",
        verified=True,
    )
    turn = {
        "session": live.address,
        "mode": "team",
        "request_id": "r-harness-1",
        "message_id": "m-harness-1",
        "text": f"From Ada in session {live.address}: @{CODER} hello",
    }
    held = set(held_sessions._SESSIONS)
    # ai-agents sends it from another machine: not the machine itself.
    machine = hosted._transport.client
    hosted._transport.client = ("10.0.0.4", 50000)
    try:
        refused = hosted.post(
            f"/api/v1/agents/{coder}/team/turns",
            headers={"Authorization": sent.headers["Authorization"]},
            json=turn,
        )
        signed_in = hosted.post(
            f"/api/v1/agents/{coder}/team/turns",
            headers={"Authorization": "Bearer ada"},
            json=turn,
        )
    finally:
        hosted._transport.client = machine
    assert refused.status_code == 404, refused.text
    assert refused.json()["detail"] == f"No agent {coder} is on this runtime."
    assert signed_in.status_code == 401, signed_in.text
    # No session was opened, and nothing was relayed.
    assert set(held_sessions._SESSIONS) == held
    assert handed == [] and relay._TASKS == set()
