# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The session routes under the agent's ULID: an agent created with its
ULID, a conversation exported and imported whole, a session forked, a
session deleted with its export answered, the platform's routes for the
runtime's own token alone, one person's sessions unseen by another.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions
from agent_runtimes.agents.callers import runtime_token
from agent_runtimes.sessions import agent_uid_of, sessions_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    local,
    remote,
    runtime,
    uid,
)
from agent_runtimes.utils.ulid import new_ulid


def _turn(client: TestClient, session: str, text: str, person: str = "ada") -> str:
    """One turn of a session, by a person."""
    said = events_of(
        client.post(
            f"{S()}/{session}/messages", headers=as_(person), json={"text": text}
        )
    )
    return "".join(
        str(e.get("delta") or "")
        for e in said
        if e.get("type") == "TEXT_MESSAGE_CONTENT"
    )


def _opened(
    client: TestClient, session: str, person: str = "ada", opener: str = "Hello"
) -> List[Dict[str, Any]]:
    return events_of(
        client.post(
            S(),
            headers=as_(person),
            json={"session_uid": session, "opener": opener},
        )
    )


def test_an_agent_is_created_with_its_ulid_and_lists_it(local: TestClient) -> None:  # noqa: F811
    given = new_ulid()
    created = local.post(
        "/api/v1/runtime-agents",
        json={
            "name": "routes-probe",
            "model": "test",
            "agent_library": "pydantic-ai",
            "transport": "ag-ui",
            "agent_uid": given.lower(),
        },
    )
    try:
        assert created.status_code == 200, created.text
        assert created.json()["agent_uid"] == given
        listed = local.get("/api/v1/runtime-agents").json()["agents"]
        [agent] = [a for a in listed if a["id"] == "routes-probe"]
        assert agent["agent_uid"] == given
        assert agent_uid_of("routes-probe") == given
        # Named by an agentspec nobody made: none.
        assert local.get("/api/v1/runtime-agents?agent_spec_id=nope").json() == {
            "agents": []
        }
        # A uid that is none is refused in a sentence.
        refused = local.post(
            "/api/v1/runtime-agents",
            json={
                "name": "routes-probe-2",
                "model": "test",
                "transport": "ag-ui",
                "agent_uid": "x",
            },
        )
        assert refused.status_code == 422
        assert "is a ULID" in refused.json()["detail"]
    finally:
        local.delete("/api/v1/runtime-agents/routes-probe")
    assert sessions_of("routes-probe") is None


def test_a_conversation_is_exported_and_imported_whole_under_its_uid(
    runtime: Runtime,
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("route-0001"))
    _turn(remote, uid("route-0001"), "Two")
    exported = remote.get(
        f"{S()}/{uid('route-0001')}/conversation", headers=as_("ada")
    ).json()
    assert (
        exported["address"] == f"{agent_uid_of('notes-assistant')}:{uid('route-0001')}"
    )
    assert exported["details"]["scope"] == "ada"
    assert exported["details"]["turns"] == 2
    assert [m["kind"] for m in exported["messages"]] == ["request", "response"] * 2
    assert exported["usage"]["requests"] == 2
    # Round trip: the same JSON, imported under another uid onto the same agent.
    imported = remote.put(
        f"{S()}/{uid('route-0002')}/conversation",
        headers=as_("ada"),
        content=json.dumps({**exported, "session_uid": uid("route-0002")}),
    )
    assert imported.status_code == 201, imported.text
    assert imported.json()["turns"] == 2
    assert (
        imported.json()["address"]
        == f"{agent_uid_of('notes-assistant')}:{uid('route-0002')}"
    )
    again = remote.get(
        f"{S()}/{uid('route-0002')}/conversation", headers=as_("ada")
    ).json()
    # The same, each answer marked as one this agent did not give here.
    marked = [message.pop("metadata") or {} for message in again["messages"]]
    assert [one.pop("imported", None) for one in marked] == [None, True] * 2
    said = [message.pop("metadata") or {} for message in exported["messages"]]
    assert (again["messages"], marked) == (exported["messages"], said)
    # Imported, it is gone on with: resumed, then a third turn.
    events_of(
        remote.post(f"{S()}/{uid('route-0002')}/resume", headers=as_("ada"), json={})
    )
    assert _turn(remote, uid("route-0002"), "Three").startswith("Heard 3")
    # Kept already: refused unless replaced; another uid in the body is refused.
    assert (
        remote.put(
            f"{S()}/{uid('route-0002')}/conversation",
            headers=as_("ada"),
            content=json.dumps(exported),
        ).status_code
        == 422
    )
    assert (
        remote.put(
            f"{S()}/{uid('route-0001')}/conversation",
            headers=as_("ada"),
            content=json.dumps(exported),
        ).status_code
        == 409
    )
    # An export that is not one.
    assert (
        remote.put(
            f"{S()}/{uid('route-0003')}/conversation", headers=as_("ada"), content=b"[]"
        ).status_code
        == 422
    )


def test_a_fork_shares_the_history_and_goes_its_own_way(
    runtime: Runtime,
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("route-0010"))
    _turn(remote, uid("route-0010"), "Two")
    forked = remote.post(
        f"{S()}/{uid('route-0010')}/fork", headers=as_("ada"), json={"name": "Branch"}
    )
    assert forked.status_code == 201, forked.text
    fork = forked.json()
    assert fork["forked_from"] == uid("route-0010")
    assert (fork["turns"], fork["name"], fork["state"]) == (2, "Branch", "open")
    # Somebody else's: not found.
    assert (
        remote.post(
            f"{S()}/{uid('route-0010')}/fork", headers=as_("bob"), json={}
        ).status_code
        == 404
    )
    # The fork is resumed and goes on; the source stays at two turns.
    events_of(
        remote.post(f"{S()}/{fork['session_uid']}/resume", headers=as_("ada"), json={})
    )
    assert _turn(remote, fork["session_uid"], "Three").startswith("Heard 3")
    assert (
        remote.get(f"{S()}/{uid('route-0010')}", headers=as_("ada")).json()["turns"]
        == 2
    )
    assert (
        remote.get(f"{S()}/{fork['session_uid']}", headers=as_("ada")).json()["turns"]
        == 3
    )
    # A cut: the first message alone.
    half = remote.post(
        f"{S()}/{uid('route-0010')}/fork", headers=as_("ada"), json={"at": 1}
    ).json()
    assert half["turns"] == 1
    listed = remote.get(S(), headers=as_("ada")).json()["sessions"]
    assert {s["session_uid"] for s in listed} == {
        uid("route-0010"),
        fork["session_uid"],
        half["session_uid"],
    }
    assert remote.get(S(), headers=as_("bob")).json()["sessions"] == []


def test_delete_answers_the_export_and_a_held_session_is_ended_first(
    runtime: Runtime,
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("route-0020"))
    assert sessions.session_of(uid("route-0020")) is not None
    deleted = remote.delete(f"{S()}/{uid('route-0020')}", headers=as_("ada"))
    assert deleted.status_code == 200
    exported = deleted.json()
    assert exported["session_uid"] == uid("route-0020")
    assert [m["kind"] for m in exported["messages"]] == ["request", "response"]
    assert sessions.session_of(uid("route-0020")) is None
    assert (
        remote.get(f"{S()}/{uid('route-0020')}", headers=as_("ada")).status_code == 404
    )
    # Deleted twice: not found.
    assert (
        remote.delete(f"{S()}/{uid('route-0020')}", headers=as_("ada")).status_code
        == 404
    )
    # A paused session the runtime does not hold is deleted from the store alone.
    _opened(remote, uid("route-0021"))
    remote.post(f"{S()}/{uid('route-0021')}/stop", headers=as_("ada"))
    sessions._SESSIONS.pop(uid("route-0021"))
    assert (
        remote.delete(f"{S()}/{uid('route-0021')}", headers=as_("bob")).status_code
        == 404
    )
    gone = remote.delete(f"{S()}/{uid('route-0021')}", headers=as_("ada")).json()
    assert gone["details"]["state"] == "paused"
    assert remote.get(S(), headers=as_("ada")).json()["sessions"] == []


def test_the_agents_conversations_are_the_platforms_with_the_runtimes_token(
    runtime: Runtime,
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("route-0030"))
    _opened(remote, uid("route-0031"), person="bob")
    # A person is refused: their own session has its own route.
    refused = remote.get(
        f"/api/v1/agents/{agent_uid_of('notes-assistant')}/conversations",
        headers=as_("ada"),
    )
    assert refused.status_code == 403
    assert "the platform's to export and import" in refused.json()["detail"]
    # The runtime's own token: every session of the agent, whoever opened it.
    platform = {"Authorization": f"Bearer {runtime_token()}"}
    everything = remote.get(
        f"/api/v1/agents/{agent_uid_of('notes-assistant')}/conversations",
        headers=platform,
    ).json()
    assert everything["agent_uid"] == agent_uid_of("notes-assistant")
    assert everything["agent_spec_id"] == "notes-assistant"
    assert {c["details"]["scope"] for c in everything["conversations"]} == {
        "ada",
        "bob",
    }
    # A new runtime, the same agent ULID: the Operator imports them all, each its owner's.
    store_before = sessions_of("notes-assistant")
    sessions.forget_sessions()
    from agent_runtimes.sessions import forget_sessions

    forget_sessions("notes-assistant")
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    assert sessions_of("notes-assistant") is not store_before
    imported = remote.put(
        f"/api/v1/agents/{agent_uid_of('notes-assistant')}/conversations",
        headers=platform,
        content=json.dumps(everything),
    )
    assert imported.status_code == 200, imported.text
    assert {s["scope"] for s in imported.json()["imported"]} == {"ada", "bob"}
    assert [
        s["session_uid"] for s in remote.get(S(), headers=as_("bob")).json()["sessions"]
    ] == [uid("route-0031")]
    # Each was open: the runtime holds it again by itself, as its opener's.
    assert {s["held"] for s in imported.json()["imported"]} == {True}
    his = remote.get(f"{S()}/{uid('route-0031')}", headers=as_("bob")).json()
    assert (his["held"], his["state"]) == (True, "open")
    # Bob has nothing to resume, and Ada does not see his.
    assert (
        remote.post(
            f"{S()}/{uid('route-0031')}/resume", headers=as_("bob"), json={}
        ).status_code
        == 409
    )
    assert (
        remote.get(f"{S()}/{uid('route-0031')}", headers=as_("ada")).status_code == 404
    )
    # The runtime's own token imports one session too, keeping whose it is.
    one = everything["conversations"][0]
    remote.delete(f"{S()}/{one['session_uid']}", headers=as_(one["details"]["scope"]))
    back = remote.put(
        f"{S()}/{one['session_uid']}/conversation",
        headers=platform,
        content=json.dumps(one),
    )
    assert back.status_code == 201, back.text
    assert back.json()["scope"] == one["details"]["scope"]


def test_an_address_names_the_agent_and_a_wrong_one_is_not_found(
    runtime: Runtime,
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("route-0040"))
    assert (
        remote.get(
            f"/api/v1/agents/{new_ulid()}/sessions", headers=as_("ada")
        ).status_code
        == 404
    )
    assert (
        remote.get(
            f"/api/v1/agents/{new_ulid()}/sessions/{uid('route-0040')}",
            headers=as_("ada"),
        ).status_code
        == 404
    )
    refused = remote.post(
        S(), headers=as_("ada"), json={"session_uid": "session-x", "opener": "Hi"}
    )
    assert refused.status_code == 422
    assert "is a ULID" in refused.json()["detail"]
    renamed = remote.put(
        f"{S()}/{uid('route-0040')}", headers=as_("ada"), json={"name": "Named"}
    ).json()
    assert renamed["name"] == "Named"
    assert (
        remote.get(f"{S()}/{uid('route-0040')}", headers=as_("ada")).json()["name"]
        == "Named"
    )
    assert (
        remote.put(
            f"{S()}/{uid('route-0040')}", headers=as_("bob"), json={"name": "Mine"}
        ).status_code
        == 404
    )


def test_a_silent_open_streams_a_whole_run(
    runtime: Runtime,
    remote: TestClient,  # noqa: F811
) -> None:
    """New in a sessions pane opens a session with nothing to say: its stream is a run that
    starts and finishes (no agent ran), so a client does not read it as cut short."""
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    events = _opened(remote, uid("route-silent"), opener="")
    kinds = [e.get("type") for e in events]
    assert "RUN_STARTED" in kinds and "RUN_FINISHED" in kinds, kinds
    assert kinds.index("RUN_STARTED") < kinds.index("RUN_FINISHED")
    assert "TEXT_MESSAGE_CONTENT" not in kinds
