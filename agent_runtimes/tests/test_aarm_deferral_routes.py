# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A hosted agent's deferrals, settled from outside its runtime (AARM R4).

A call the mediator defers waits in the runtime's store until a resolver its
policy names settles it. The runtime lists what waits and resolves one at
``/api/v1/agents/{agent_uid}/aarm/deferrals``, with the agent routes' own
authentication: only a person the policy's ``resolvers`` names resolves it,
and ``agent conformance aarm deferrals|resolve --agent`` reaches it.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

import pytest
from agent_shield.aarm import FileDeferrals
from agent_shield.aarm.deferral import new_deferral
from agent_shield.policy import Policy
from agent_shield.policy.aarm import Aarm, ContextRule, Timeouts
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic_ai.messages import ToolCallPart
from typer.testing import CliRunner

from agent_runtimes.agents.callers import LOCAL, Caller
from agent_runtimes.agents.enforcement import AgentRulesCapability
from agent_runtimes.guardrails import aarm
from agent_runtimes.routes import agentspecs
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

AGENT = "01HZX3Q5V7W8Y9ZABCDEFGHJKM"
PERSON = "01PERSON"
TRIAGE = AGENT_CATALOGUE["inbox-triage"]
SEARCH = "google-workspace__search_gmail_messages"


@pytest.fixture
def caller(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Caller]:
    """Who calls the runtime, and the runtime's one agent, ``app-1`` on Datalayer."""
    from agent_runtimes.agents import sessions

    held = {"caller": Caller(kind="person", uid=PERSON)}

    def agent_of(agent_uid: str) -> Any:
        if agent_uid != AGENT:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=404, detail=f"No agent {agent_uid} is on this runtime."
            )
        return "agent-1", None

    async def caller_of(agent_id: str, request: Any) -> Any:
        return agentspecs.Authorized(held["caller"], None)

    monkeypatch.setattr(agentspecs, "_agent_of", agent_of)
    monkeypatch.setattr(agentspecs, "_caller_of", caller_of)
    monkeypatch.setattr(
        sessions, "session_app", lambda agent_id: (TRIAGE, {"agentspec_uid": "app-1"})
    )
    return held


@pytest.fixture
def client(caller: Dict[str, Caller]) -> TestClient:
    app = FastAPI()
    app.include_router(agentspecs.router, prefix="/api/v1")
    return TestClient(app)


def waiting(deferral_id: str, *, resolvers: List[str], agent: str = "app-1") -> None:
    FileDeferrals().create(
        new_deferral(
            deferral_id,
            session="s-1",
            receipt="r1",
            reason="a resolver reads mail searches",
            title="`search`",
            tool="search",
            action_class="read",
            action="0" * 64,
            requester=None,
            agent={"id": agent},
            resolvers=resolvers,
            timeout_seconds=60,
        )
    )


ROUTE = f"/api/v1/agents/{AGENT}/aarm/deferrals"


def test_a_person_lists_what_waits_for_them_and_the_machine_everything_of_its_agent(
    client: TestClient, caller: Dict[str, Caller]
) -> None:
    waiting("d1", resolvers=[PERSON])
    waiting("d2", resolvers=["user:01SOMEBODY"])
    waiting("d3", resolvers=[PERSON], agent="app-2")
    assert [row["id"] for row in client.get(ROUTE).json()["deferrals"]] == ["d1"]
    caller["caller"] = LOCAL
    assert [row["id"] for row in client.get(ROUTE).json()["deferrals"]] == ["d1", "d2"]
    caller["caller"] = Caller(kind="visitor", uid="anon")
    refused = client.get(ROUTE)
    assert refused.status_code == 403
    assert refused.json()["detail"] == agentspecs.DEFERRALS_ARE_PEOPLES


def test_the_settled_of_the_last_day_are_listed_with_who_why_and_when(
    client: TestClient, caller: Dict[str, Caller]
) -> None:
    waiting("d1", resolvers=[PERSON])
    waiting("d2", resolvers=[PERSON])
    waiting("d3", resolvers=["user:01SOMEBODY"])
    waiting("d4", resolvers=[PERSON], agent="app-2")
    assert (
        client.post(
            f"{ROUTE}/d1/resolve", json={"outcome": "deny", "note": "not now"}
        ).status_code
        == 200
    )
    FileDeferrals().resolve("d3", "allow", by="user:01SOMEBODY", method="api")
    FileDeferrals().resolve("d4", "allow", by=PERSON, method="api")
    listed = client.get(ROUTE).json()
    assert [row["id"] for row in listed["deferrals"]] == ["d2"]
    (settled,) = listed["settled"]
    assert settled["id"] == "d1"
    resolution = settled["resolution"]
    assert (resolution["outcome"], resolution["by"], resolution["note"]) == (
        "deny",
        PERSON,
        "not now",
    )
    assert resolution["at"]
    # The machine reads every one of its agent's, never another agent's.
    caller["caller"] = LOCAL
    settled_rows = client.get(ROUTE).json()["settled"]
    assert sorted(row["id"] for row in settled_rows) == ["d1", "d3"]
    ats = [row["resolution"]["at"] for row in settled_rows]
    assert ats == sorted(ats, reverse=True), "newest first"


def test_one_past_its_deadline_is_denied_by_its_time_and_listed_as_settled(
    client: TestClient,
) -> None:
    waiting("d1", resolvers=[PERSON])
    store = FileDeferrals()
    row = store.get("d1")
    store.create({**row, "expires_at": "2020-01-01T00:00:00.000+00:00"})
    listed = client.get(ROUTE).json()
    assert listed["deferrals"] == []
    (settled,) = listed["settled"]
    assert settled["id"] == "d1"
    assert (settled["resolution"]["by"], settled["resolution"]["method"]) == (
        "shield",
        "timeout",
    )
    assert store.get("d1")["resolution"]["outcome"] == "deny", "written, not only said"


def test_a_settlement_older_than_the_day_is_not_listed(client: TestClient) -> None:
    waiting("d1", resolvers=[PERSON])
    store = FileDeferrals()
    resolved = store.resolve("d1", "allow", by=PERSON, method="api")
    resolved["resolution"]["at"] = "2020-01-01T00:00:00.000+00:00"
    store.create(resolved)
    assert client.get(ROUTE).json()["settled"] == []


def test_only_a_resolver_the_policy_names_resolves(
    client: TestClient, caller: Dict[str, Caller]
) -> None:
    waiting("d1", resolvers=[f"user:{PERSON}"])
    waiting("d2", resolvers=[])
    waiting("d3", resolvers=[PERSON], agent="app-2")
    caller["caller"] = Caller(kind="person", uid="01SOMEBODY")
    refused = client.post(f"{ROUTE}/d1/resolve", json={"outcome": "allow"})
    assert refused.status_code == 403
    assert refused.json()["detail"] == (
        f"01SOMEBODY may not resolve the deferral d1: its policy names user:{PERSON}."
    )
    caller["caller"] = LOCAL
    assert (
        client.post(f"{ROUTE}/d1/resolve", json={"outcome": "allow"}).status_code == 403
    )
    caller["caller"] = Caller(kind="person", uid=PERSON)
    assert (
        client.post(f"{ROUTE}/d1/resolve", json={"outcome": "maybe"}).status_code == 400
    )
    resolved = client.post(
        f"{ROUTE}/d1/resolve", json={"outcome": "deny", "note": "not now"}
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["resolution"]["by"] == f"user:{PERSON}"
    assert FileDeferrals().get("d1")["resolution"]["note"] == "not now"
    again = client.post(f"{ROUTE}/d1/resolve", json={"outcome": "allow"})
    assert again.status_code == 409
    nobody = client.post(f"{ROUTE}/d2/resolve", json={"outcome": "allow"})
    assert nobody.status_code == 403 and "names no resolver" in nobody.json()["detail"]
    # Another agent's is not this agent's to resolve, nor said to wait here.
    assert (
        client.post(f"{ROUTE}/d3/resolve", json={"outcome": "allow"}).status_code == 404
    )
    assert (
        client.post(f"{ROUTE}/no-such/resolve", json={"outcome": "allow"}).status_code
        == 404
    )


def deferring_to(resolver: str) -> Policy:
    return Policy(
        scope="organization",
        aarm=Aarm(
            context=[
                ContextRule(
                    name="a resolver reads mail searches",
                    decision="defer",
                    after=[aarm.RUNTIME_LABEL],
                    classes=["read"],
                )
            ],
            timeouts=Timeouts(defer_seconds=60),
            resolvers=[resolver],
        ),
    )


@pytest.mark.asyncio
async def test_the_waiting_call_goes_on_once_resolved_through_the_route(
    client: TestClient,
) -> None:
    receipts: List[Dict[str, Any]] = []
    rules = AgentRulesCapability(
        app=TRIAGE,
        agentspec_uid="app-1",
        known_mcp_tools=lambda: {SEARCH},
        documents=lambda: [deferring_to(PERSON)],
        receipted=receipts.append,
    )

    async def resolver() -> None:
        while not FileDeferrals().pending():
            await asyncio.sleep(0.05)
        deferral = FileDeferrals().pending()[0]["id"]
        answer = await asyncio.to_thread(
            client.post, f"{ROUTE}/{deferral}/resolve", json={"outcome": "allow"}
        )
        assert answer.status_code == 200, answer.text

    resolving = asyncio.create_task(resolver())
    args = {"query": "x"}
    ran = await rules.before_tool_execute(
        None, call=ToolCallPart(SEARCH, args), tool_def=None, args=dict(args)
    )
    await resolving
    assert ran == args
    assert [receipt["decision"] for receipt in receipts] == ["DEFER", "ALLOW"]
    assert receipts[1]["resolution"]["by"] == PERSON


def test_the_cli_reaches_a_running_agent(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.commands import sessions
    from agent_runtimes.commands.aarm import app

    monkeypatch.setattr(sessions, "_token", lambda: "")
    sessions.use_client(lambda base: client)
    try:
        waiting("d1", resolvers=[PERSON])
        runner = CliRunner()
        listed = runner.invoke(app, ["deferrals", "--agent", AGENT])
        assert listed.exit_code == 0, listed.output
        assert "d1" in listed.output and f"resolved by {PERSON}" in listed.output
        refused = runner.invoke(
            app, ["resolve", "d1", "allow", "--agent", AGENT, "--by", "ana"]
        )
        assert refused.exit_code == 2
        resolved = runner.invoke(
            app, ["resolve", "d1", "allow", "--agent", AGENT, "--note", "ok"]
        )
        assert resolved.exit_code == 0, resolved.output
        assert f"resolved allow by {PERSON}" in resolved.output
        again = runner.invoke(app, ["resolve", "d1", "allow", "--agent", AGENT])
        assert again.exit_code == 1
        assert (
            "The runtime refused (409): The deferral d1 was already resolved"
            in again.output
        )
    finally:
        sessions.use_client(None)


def test_the_cli_names_the_runtime_it_needs(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_runtimes.commands import sessions
    from agent_runtimes.commands.aarm import app

    monkeypatch.setattr(sessions, "_token", lambda: "")
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    result = CliRunner().invoke(app, ["deferrals", "--agent", AGENT])
    assert result.exit_code == 2
    assert "No runtime is named" in result.output
