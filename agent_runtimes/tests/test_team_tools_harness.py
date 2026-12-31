# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A native agent (Claude Code, Codex) is lent the team tools in a turn of an agent team.

An agent written in Python is given the gateway's team tools for a team's
turn as a toolset of its run (`datalayer_gateway.toolsets_for_the_run`). A
harness takes its MCP servers when its session opens: in a team's turn the
runtime lends it the same server (``…/mcp?only=teams``) at an address on the
pod's loopback, and signs each request there with the agent's own key, which
the harness never holds. On the ACP SDK's fake agent, which says the servers
its session was opened with.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_runtimes.adapters.acp_agent import ACPAgent
from agent_runtimes.guardrails.shield_policy import policies_of
from agent_runtimes.mcp import lent_stdio
from agent_runtimes.mcp.auth import agent_key
from agent_runtimes.mcp.datalayer_gateway import (
    TEAMS_SERVER_ID,
    gateway_url,
    in_team_turn,
)
from agent_runtimes.mcp.held_calls import SESSION_HEADER
from agent_runtimes.routes import mcp_lent
from agent_runtimes.tests.test_acp_agent import (
    FAKE,
    an_agent,
    fake_harness,
    texts,
    turn,
    workspace,  # noqa: F401 - a fixture
)
from agent_runtimes.tests.test_lent_credential import _chunks
from agent_runtimes.types import HarnessAcpSpec

POD = ("127.0.0.1", 50000)


class SignIn:
    """The agent's own sign-in, standing in: a token and a proof for each request."""

    def __init__(self) -> None:
        self.signed: List[str] = []

    async def headers(self, method: str, url: str) -> Dict[str, str]:
        self.signed.append(f"{method} {url}")
        return {
            "Authorization": "DPoP the-agents-token",
            "DPoP": f"proof-{len(self.signed)}",
        }

    def forget(self) -> None:
        return None


@pytest.fixture()
def signed_in(monkeypatch: pytest.MonkeyPatch) -> SignIn:
    """Sign this runtime in as an agent of the platform's."""
    sign_in = SignIn()
    monkeypatch.setattr(agent_key, "sign_in_of_this_runtime", lambda: sign_in)
    return sign_in


@pytest.fixture()
def gateway() -> Iterator[List[httpx.Request]]:
    """Stand in for the gateway, keeping what reaches it.

    Yields
    ------
    List[httpx.Request]
        The requests it got.
    """
    seen: List[httpx.Request] = []

    def answered(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=_chunks(b'{"ok": true}'),
        )

    mcp_lent.use_client(
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(answered))
    )
    yield seen
    mcp_lent.use_client(None)


def _team_agent(workspace: Path, **kwargs: Any) -> ACPAgent:  # noqa: F811
    return an_agent(
        workspace,
        policies=policies_of(None, [TEAMS_SERVER_ID]),
        environment={"FAKE_AGENT_MCP_HTTP": "1"},
        **kwargs,
    )


async def _in_team_turn(agent: ACPAgent, session: str) -> str:
    """One turn of an agent team: said for the turn's own task, as the team route does."""

    async def told() -> str:
        in_team_turn(True)
        return texts(await turn(agent, "mcp", session=session))

    return await asyncio.ensure_future(told())


@pytest.mark.asyncio
async def test_a_team_turn_is_lent_the_team_tools_signed_with_the_agents_own_key(
    workspace: Path,  # noqa: F811
    signed_in: SignIn,
    gateway: List[httpx.Request],
) -> None:
    agent = _team_agent(workspace)
    try:
        # Outside a team's turn: nothing is lent, as before.
        assert "mcp: []" in texts(await turn(agent, "mcp", session="chat"))
        assert agent._handles == []
        # In one: the team tools, at an address on the pod's loopback.
        said = await _in_team_turn(agent, "team-1")
        assert f"mcp: ['{TEAMS_SERVER_ID}:http']" in said
        [handle] = agent._handles
        lent = lent_stdio.held(handle)
        assert lent["url"] == f"{gateway_url()}?only=teams" and lent["token"] == ""
        # The same session's next team turn opens nothing more.
        assert f"{TEAMS_SERVER_ID}:http" in await _in_team_turn(agent, "team-1")
        assert agent._handles == [handle]
        rows = [row for row in agent.audit.rows if row["event"] == "mcp"]
        assert {(row["name"], row["decision"]) for row in rows} == {
            (TEAMS_SERVER_ID, "allow")
        }
        # The harness reaches it with no credential of its own: each request
        # is signed here, a new proof each, with the turn's conversation.
        runtime = FastAPI()
        runtime.include_router(mcp_lent.router, prefix="/api/v1")
        pod = TestClient(runtime, client=POD)
        for _ in range(2):
            answer = pod.post(
                f"/api/v1/mcp/lent/{handle}",
                headers={"Authorization": "Bearer what-the-harness-says"},
                content=b'{"jsonrpc": "2.0"}',
            )
            assert answer.status_code == 200, answer.text
        first, second = gateway
        assert str(first.url) == f"{gateway_url()}?only=teams"
        assert first.headers["authorization"] == "DPoP the-agents-token"
        assert (first.headers["dpop"], second.headers["dpop"]) == ("proof-1", "proof-2")
        assert first.headers[SESSION_HEADER] == "team-1"
        assert signed_in.signed == [f"POST {gateway_url()}?only=teams"] * 2
        assert "the-agents-token" not in repr(agent.sessions) + said
    finally:
        await agent.cleanup()
    # What was lent answers nothing once the agent is gone.
    with pytest.raises(ValueError):
        lent_stdio.held(handle)


@pytest.mark.asyncio
async def test_a_session_opened_outside_a_team_turn_is_not_the_team_turns(
    workspace: Path,  # noqa: F811
    signed_in: SignIn,
) -> None:
    agent = _team_agent(workspace)
    try:
        assert "mcp: []" in texts(await turn(agent, "mcp", session="s"))
        first = agent._acp_of["s"]
        # A team's turn in the same conversation: a session of its own, lent the tools.
        assert f"{TEAMS_SERVER_ID}:http" in await _in_team_turn(agent, "s")
        assert agent._acp_of["s"] != first
    finally:
        await agent.cleanup()


@pytest.mark.asyncio
async def test_nothing_is_lent_with_nobody_to_sign_in_as_or_to_a_harness_that_takes_none(
    workspace: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    # A runtime that runs no agent of the platform's.
    monkeypatch.setattr(agent_key, "sign_in_of_this_runtime", lambda: None)
    agent = _team_agent(workspace)
    try:
        assert "mcp: []" in await _in_team_turn(agent, "t")
    finally:
        await agent.cleanup()
    # A harness whose spec says it takes no MCP server.
    monkeypatch.setattr(agent_key, "sign_in_of_this_runtime", SignIn)
    none = _team_agent(
        workspace,
        harness=fake_harness(
            acp=HarnessAcpSpec(command=sys.executable, args=[str(FAKE)], mcp="none")
        ),
    )
    try:
        assert "mcp: []" in await _in_team_turn(none, "t")
    finally:
        await none.cleanup()


def test_a_toolset_is_held_with_one_credential() -> None:
    with pytest.raises(ValueError, match="one credential"):
        lent_stdio.hold("teams", "https://mcp.example/mcp", "")
    with pytest.raises(ValueError, match="one credential"):
        lent_stdio.hold("teams", "https://mcp.example/mcp", "token", auth=object())
