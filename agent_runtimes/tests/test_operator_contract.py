# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The routes and shapes the Operator calls on a runtime, pinned on this side:
a drift on either side fails here or in the Operator's own tests.

- The agents are listed at ``GET /api/v1/runtime-agents`` as ``{agents: [{id,
  agent_uid, agent_spec_id, …}]}``; ``GET /api/v1/agents`` is the agentspecs
  route, answering ``{agentspecs: …}``, never the agents.
- An agent is created at ``POST /api/v1/runtime-agents`` with ``name``
  (required), ``agent_spec_id`` and ``agent_uid`` (alias ``agentUid``); the
  answer carries ``id`` and ``agent_uid``. The Operator resuming a paused
  runtime names each recorded agent's ULID: an agent the pod's setup made
  already, holding no session, is answered under that ULID; one holding
  sessions is a 409.
- One ULID names one agent of a runtime: a create naming a ULID another
  agent there holds is a 409, made or re-keyed alike.
- The whole-agent ``GET`` and ``PUT /api/v1/agents/{agent_uid}/conversations``
  take the runtime's own token (the one the Operator holds) and refuse a
  person with 403.
"""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from agent_runtimes.agents.callers import runtime_token
from agent_runtimes.sessions import agent_uid_of, sessions_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    as_,
    local,
    remote,
    runtime,
)
from agent_runtimes.utils.ulid import new_ulid

#: The routes the Operator calls (`runtime_pause.HttpRuntimeClient`).
AGENTS = "/api/v1/runtime-agents"
CONVERSATIONS = "/api/v1/agents/{agent_uid}/conversations"
SESSION = "/api/v1/agents/{agent_uid}/sessions/{session_uid}"


def _create(client: TestClient, name: str, **more: object) -> object:
    return client.post(
        AGENTS,
        json={
            "name": name,
            "model": "test",
            "agent_library": "pydantic-ai",
            "transport": "ag-ui",
            **more,
        },
    )


def test_the_agents_are_listed_at_runtime_agents_and_agents_is_the_agentspecs_route(
    local: TestClient,  # noqa: F811
) -> None:
    agentspecs = local.get("/api/v1/agents", headers=as_("ada"))
    assert agentspecs.status_code == 200, agentspecs.text
    assert "agentspecs" in agentspecs.json() and "agents" not in agentspecs.json()

    recorded = new_ulid()
    created = _create(local, "contract-probe", agent_spec_id=None, agent_uid=recorded)
    try:
        assert created.status_code == 200, created.text
        answer = created.json()
        assert answer["id"] == "contract-probe" and answer["agent_uid"] == recorded
        listed = local.get(AGENTS)
        assert listed.status_code == 200 and set(listed.json()) == {"agents"}
        [agent] = [a for a in listed.json()["agents"] if a["id"] == "contract-probe"]
        assert agent["agent_uid"] == recorded
        assert "agent_spec_id" in agent
    finally:
        local.delete(f"{AGENTS}/contract-probe")


def test_the_create_needs_a_name_and_an_agent_made_already_takes_the_recorded_uid(
    local: TestClient,  # noqa: F811
) -> None:
    nameless = local.post(AGENTS, json={"agent_spec_id": "x", "agent_uid": new_ulid()})
    assert nameless.status_code == 422
    first = _create(local, "contract-rekey")
    assert first.status_code == 200, first.text
    minted = first.json()["agent_uid"]
    try:
        # The pod's setup made the agent; the Operator creates it again with the
        # recorded ULID (lowercase as a Kubernetes object carries it): the same
        # agent, now under that ULID.
        recorded = new_ulid()
        again = _create(local, "contract-rekey", agentUid=recorded.lower())
        assert again.status_code == 200, again.text
        assert again.json() == {
            **again.json(),
            "id": "contract-rekey",
            "agent_uid": recorded,
        }
        assert agent_uid_of("contract-rekey") == recorded != minted
        [agent] = [
            a for a in local.get(AGENTS).json()["agents"] if a["id"] == "contract-rekey"
        ]
        assert agent["agent_uid"] == recorded
        # Asked again with the same ULID: answered as it is.
        assert (
            _create(local, "contract-rekey", agent_uid=recorded).json()["agent_uid"]
            == recorded
        )
        # Not a ULID: 422; no ULID named: the conflict it always was.
        assert (
            _create(local, "contract-rekey", agent_uid="not-a-ulid").status_code == 422
        )
        assert _create(local, "contract-rekey").status_code == 409
        # Holding a session, its addresses are in use: 409.
        rekeyed = sessions_of("contract-rekey")
        assert rekeyed is not None
        asyncio.run(rekeyed.open(scope="ada"))
        assert _create(local, "contract-rekey", agent_uid=new_ulid()).status_code == 409
        assert agent_uid_of("contract-rekey") == recorded
    finally:
        local.delete(f"{AGENTS}/contract-rekey")


def test_one_ulid_names_one_agent_of_a_runtime(
    local: TestClient,  # noqa: F811
) -> None:
    agent_uid = new_ulid()
    first = _create(local, "contract-one", agent_uid=agent_uid)
    assert first.status_code == 200, first.text
    second = _create(local, "contract-two")
    assert second.status_code == 200, second.text
    try:
        # Another agent made under it: refused, nothing made.
        taken = _create(local, "contract-three", agent_uid=agent_uid.lower())
        assert taken.status_code == 409, taken.text
        assert "contract-one" in taken.json()["detail"]
        assert all(
            a["id"] != "contract-three" for a in local.get(AGENTS).json()["agents"]
        )
        # An agent made already, re-keyed to it: refused, its own ULID kept.
        own = second.json()["agent_uid"]
        rekeyed = _create(local, "contract-two", agent_uid=agent_uid)
        assert rekeyed.status_code == 409, rekeyed.text
        assert agent_uid_of("contract-two") == own
        assert agent_uid_of("contract-one") == agent_uid
    finally:
        for name in ("contract-one", "contract-two", "contract-three"):
            local.delete(f"{AGENTS}/{name}")


def test_the_whole_agents_conversations_take_the_runtimes_own_token(
    remote: TestClient,  # noqa: F811
) -> None:
    # From outside the pod: a person is a person, the runtime's token the machine.
    created = _create(remote, "contract-platform")
    assert created.status_code == 200, created.text
    agent_uid = created.json()["agent_uid"]
    try:
        held = sessions_of("contract-platform")
        assert held is not None
        asyncio.run(held.open(scope="ada"))
        route = CONVERSATIONS.format(agent_uid=agent_uid)
        assert remote.get(route, headers=as_("ada")).status_code == 403
        platform = {"Authorization": f"Bearer {runtime_token()}"}
        exported = remote.get(route, headers=platform)
        assert exported.status_code == 200, exported.text
        assert set(exported.json()) == {"agent_uid", "agent_spec_id", "conversations"}
        assert exported.json()["agent_uid"] == agent_uid
        [conversation] = exported.json()["conversations"]
        assert set(conversation) >= {
            "address",
            "agent_uid",
            "session_uid",
            "details",
            "messages",
            "usage",
        }
        assert (
            remote.put(route, headers=as_("ada"), json=exported.json()).status_code
            == 403
        )
        given_back = remote.put(
            f"{route}?replace=true", headers=platform, json=exported.json()
        )
        assert given_back.status_code == 200, given_back.text
        assert [s["session_uid"] for s in given_back.json()["imported"]] == [
            conversation["session_uid"]
        ]
    finally:
        remote.delete(f"{AGENTS}/contract-platform")
