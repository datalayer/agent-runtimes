# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session joined by the agent's owner stays its opener's: what is
remembered in it, an import under its uid, and its thread's state.

- A turn the owner posts in another person's session remembers in the
  opener's memories, with the opener's token — the runtimes service keeps a
  memory under the person the token names — never the owner's. With no
  token of the opener's held, nothing is remembered, said.
- An import under the uid of another person's session, held or kept, is
  the same 404 as every other route answers; the agent's owner, who reads
  it, is told it is held or kept.
- A thread says its session's state: open, or paused.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List, Tuple

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import memory as app_memories
from agent_runtimes.agents import record
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import Caller
from agent_runtimes.agents.memory import (
    NO_OPENER_TOKEN,
    AgentMemory,
    key_of,
    remember_for,
    rememberer,
    withheld,
)
from agent_runtimes.memory import MemoryCapability, datalayer_backend
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_joins import named  # noqa: F401
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    _keep,
    _open,
    owned,
)


@pytest.fixture()
def remembered(monkeypatch: pytest.MonkeyPatch) -> Iterator[List[Tuple[str, str]]]:
    """Each turn's `remember_for`: whose session, and the token it remembers with.

    Yields
    ------
    list
        ``(opener uid, token)`` for each turn, in order.
    """
    asked: List[Tuple[str, str]] = []
    original = app_memories.remember_for

    def recording(caller: Any, token: str) -> None:
        asked.append((str(caller.uid), token))
        original(caller, token)

    monkeypatch.setattr(app_memories, "remember_for", recording)
    yield asked


def _post(client: TestClient, session: str, who: str, text: str) -> None:
    events_of(
        client.post(f"{S()}/{session}/messages", headers=as_(who), json={"text": text})
    )


def test_a_turn_the_owner_posts_remembers_in_the_openers_memories(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
    remembered: List[Tuple[str, str]],
) -> None:
    _open(remote, "mem-bob", "bob")
    bob = uid("mem-bob")
    # Bob's own turn: Bob's memories, with Bob's token.
    assert remembered[-1] == ("bob", "bob")
    _post(remote, bob, "ada", "remember that my favourite colour is green")
    # Ada joined and posted: still Bob's memories, with Bob's token, never Ada's.
    assert remembered[-1] == ("bob", "bob")
    assert all(token == "bob" for _, token in remembered)
    live = held_sessions.session_of(bob)
    assert live is not None and live.scope == "bob"


def test_a_joined_turn_with_no_token_of_the_openers_remembers_nothing(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "mem-bob-2", "bob")
    live = held_sessions.session_of(uid("mem-bob-2"))
    assert live is not None
    # As a runtime that held it again holds it: no request of Bob's since.
    live._opener_token = ""
    held_sessions.set_request_poster(Caller(kind="person", uid="ada"))
    try:
        assert live.memory_token("ada") == ""
    finally:
        held_sessions.set_request_poster(None)
    # Bob's own request gives it back.
    held_sessions.set_request_poster(Caller(kind="person", uid="bob"))
    try:
        assert live.memory_token("bob-renewed") == "bob-renewed"
    finally:
        held_sessions.set_request_poster(None)
    held_sessions.set_request_poster(Caller(kind="person", uid="ada"))
    try:
        assert live.memory_token("ada") == "bob-renewed"
    finally:
        held_sessions.set_request_poster(None)


def test_on_datalayer_a_person_with_no_token_has_nothing_remembered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never under the runtime's owner, whose token the runtime asks with."""
    from agent_runtimes.models import models

    monkeypatch.setenv("DATALAYER_USER_UID", "ada")
    monkeypatch.setattr(models, "effective_inference_provider", lambda: "datalayer")

    def turn(caller: Caller) -> Tuple[str, str]:
        async def run() -> Tuple[str, str]:
            remember_for(caller, "")
            return rememberer().user_id, withheld()

        return asyncio.run(run())

    assert turn(Caller(kind="person", uid="bob")) == ("", NO_OPENER_TOKEN)
    # The runtime's owner needs none: the runtime asks with its owner's.
    assert turn(Caller(kind="person", uid="ada")) == ("ada", "")


def test_a_joined_turns_memory_is_kept_with_the_openers_token_and_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What the runtimes service is sent: the opener's bearer (whose it is)
    and the session's ULID (where `agent memory ls --session` finds it)."""
    from agent_runtimes.models import models, offered

    monkeypatch.setattr(models, "effective_inference_provider", lambda: "datalayer")
    monkeypatch.setattr(offered, "inference_token", lambda: "owner-inference-token")
    sent: List[httpx.Request] = []

    def service(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"memory": {"user_id": "bob"}})

    real = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(service)
        return real(**kwargs)

    monkeypatch.setattr(datalayer_backend.httpx, "AsyncClient", client)
    capability = MemoryCapability(
        backend=AgentMemory(key_of("app-1")), agent_id=None, withheld=withheld
    )
    toolset = capability.get_toolset()
    assert toolset is not None
    remember = toolset.tools["remember"].function
    session = "01KS0000000000000000000001"

    async def turn() -> str:
        # The turn of Bob's session Ada posted: Bob's, with Bob's token.
        remember_for(Caller(kind="person", uid="bob"), "bob-token")
        record._SESSION.set(f"01KS00000000000000000000AG:{session}")
        return await remember("my favourite colour is green")

    assert asyncio.run(turn()) == "Stored in memory."
    [kept] = sent
    assert kept.headers["authorization"] == "Bearer bob-token"
    body: Dict[str, Any] = __import__("json").loads(kept.content)
    assert body["session_id"] == session
    assert body["agent_id"] == "app:app-1"


def test_an_import_over_another_persons_session_is_not_said_to_exist(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "imp-bob", "bob")
    bob = uid("imp-bob")
    exported = remote.get(f"{S()}/{bob}/conversation", headers=as_("bob")).json()
    agent_uid = S().split("/")[4]
    not_kept = f"No session {agent_uid}:{bob} is kept here."
    # Carol is neither its opener nor the agent's owner: the same 404 as a read.
    read = remote.get(f"{S()}/{bob}/messages", headers=as_("carol"))
    imported = remote.put(
        f"{S()}/{bob}/conversation", headers=as_("carol"), json=exported
    )
    assert (read.status_code, read.json()["detail"]) == (404, not_kept)
    assert (imported.status_code, imported.json()["detail"]) == (404, not_kept)
    # Its opener and the agent's owner, who reads it, are told it is held.
    for who in ("bob", "ada"):
        held = remote.put(f"{S()}/{bob}/conversation", headers=as_(who), json=exported)
        assert held.status_code == 409, (who, held.text)
        assert "is held here" in held.json()["detail"]
    # Kept in the store and not held: the same.
    _keep("imp-carol", "carol")
    carol = uid("imp-carol")
    planted = {**exported, "session_uid": carol}
    stranger = remote.put(
        f"{S()}/{carol}/conversation", headers=as_("bob"), json=planted
    )
    assert (stranger.status_code, stranger.json()["detail"]) == (
        404,
        f"No session {agent_uid}:{carol} is kept here.",
    )
    owner = remote.put(f"{S()}/{carol}/conversation", headers=as_("ada"), json=planted)
    assert owner.status_code == 409, owner.text
    assert "kept here already" in owner.json()["detail"]


def test_a_thread_says_its_sessions_state(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "state-bob", "bob")
    bob = uid("state-bob")
    for who in ("bob", "ada"):
        said = remote.get(f"{S()}/{bob}/messages", headers=as_(who))
        assert said.status_code == 200, said.text
        assert said.json()["state"] == "open"
    paused = remote.post(f"{S()}/{bob}/stop", headers=as_("bob"))
    assert paused.status_code == 200, paused.text
    for who in ("bob", "ada"):
        said = remote.get(f"{S()}/{bob}/messages", headers=as_(who))
        assert said.status_code == 200, said.text
        assert said.json()["state"] == "paused"
        assert [
            m["author"]["uid"] for m in said.json()["messages"] if m["role"] == "user"
        ] == ["bob"]
    # The owner reads it from the store as well, when no runtime holds it.
    held_sessions._SESSIONS.pop(bob, None)
    kept = remote.get(f"{S()}/{bob}/messages", headers=as_("ada"))
    assert kept.status_code == 200, kept.text
    assert kept.json()["state"] == "paused"
