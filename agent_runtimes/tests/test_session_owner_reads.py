# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agent's owner reads every person's sessions of it, read-only.

Collaborators talk to the owner's agent on the owner's runtime, each in a
session of their own. `GET /{agent_uid}/sessions?everyone=true` lists every
person's for the agent's owner alone (as the token of the deployment's
principal held here says, `its_owner`; a Preview's, the runtime's owner),
each said ``yours`` or ``readonly`` with whose it is (``owner_uid``); the
owner reads another person's session, its conversation and its messages,
held here or kept, and drives nothing of it. A collaborator's own session
says ``owner_can_read``.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import principal
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.routes.agentspecs import NOT_THE_AGENTS_OWNER
from agent_runtimes.sessions import sessions_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    principal_token_of,
    remote,
    runtime,
    uid,
)

DEPLOYMENT = "dep-owned"
DEPLOYED: Dict[str, Any] = {
    "agentspec_uid": "app-1",
    "deployment_uid": DEPLOYMENT,
    "version": 2,
}


@pytest.fixture()
def owned(runtime: Runtime) -> Iterator[Runtime]:  # noqa: F811 - the fixture
    """The agent serves a deployment of Ada's: its principal's token held
    here names her account; nobody administers an organization.

    Yields
    ------
    Runtime
        The runtime, owned by Ada.
    """

    async def token(deployment: str, bearer: str) -> Dict[str, Any]:
        return {
            "access_token": principal_token_of("ada"),
            "expires_in": 3600,
            "principal_uid": "principal-7",
        }

    async def administers_nothing(bearer: str) -> List[Dict[str, Any]]:
        return []

    principal.use_asker(token)
    principal.use_memberships_asker(administers_nothing)
    principal.forget_principal_token(DEPLOYMENT)
    principal.give_principal_token(
        DEPLOYMENT,
        principal_token_of("ada"),
        expires_in=3600,
        principal_uid="principal-7",
    )
    runtime.make("notes-assistant", ASSISTANT, DEPLOYED)
    yield runtime
    principal.use_memberships_asker(None)
    principal.forget_principal_token(DEPLOYMENT)


def _open(client: TestClient, name: str, person: str) -> Dict[str, Any]:
    """A session of the deployment, opened by ``person``: its ``agent.session``."""
    started = events_of(
        client.post(
            S(),
            headers=as_(person),
            json={
                "deployment_uid": DEPLOYMENT,
                "opener": f"Hello from {person}",
                "session_uid": uid(name),
            },
        )
    )
    return started[0]["value"]


def _keep(name: str, person: str, state: str = "paused") -> None:
    """A session of ``person``'s the store keeps, which this runtime does not hold."""
    kept = sessions_of("notes-assistant")
    assert kept is not None
    asyncio.run(kept.open(scope=person, session_uid=uid(name), title="Kept"))
    if state != "open":
        asyncio.run(kept.set_details(uid(name), state=state))


def _spent(operation: str, person: str) -> int:
    return len(held_sessions._SPENT.get((operation, f"person:{person}"), ()))


def test_the_owner_lists_everyones_sessions_each_said_yours_or_readonly(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-ada", "ada")
    _open(remote, "own-bob", "bob")
    _keep("kept-carol", "carol")
    rows = {
        row.get("uid") or row["session_uid"]: row
        for row in remote.get(f"{S()}?everyone=true", headers=as_("ada")).json()[
            "sessions"
        ]
    }
    assert set(rows) == {uid("own-ada"), uid("own-bob"), uid("kept-carol")}
    ada, bob, carol = (
        rows[uid("own-ada")],
        rows[uid("own-bob")],
        rows[uid("kept-carol")],
    )
    assert (ada["owner_uid"], ada["yours"], ada["readonly"]) == ("ada", True, False)
    assert (bob["owner_uid"], bob["yours"], bob["readonly"]) == ("bob", False, True)
    assert (carol["owner_uid"], carol["yours"], carol["readonly"]) == (
        "carol",
        False,
        True,
    )
    assert (bob["held"], carol["held"], carol["state"]) == (True, False, "paused")
    # Nothing another person presses with goes to the owner.
    assert "actions" not in bob
    # Filters hold as ever.
    paused = remote.get(f"{S()}?everyone=true&state=paused", headers=as_("ada")).json()[
        "sessions"
    ]
    assert [row["session_uid"] for row in paused] == [uid("kept-carol")]
    # Without everyone, her own alone, said as ever.
    own = remote.get(S(), headers=as_("ada")).json()["sessions"]
    assert [row["uid"] for row in own] == [uid("own-ada")]
    assert "readonly" not in own[0] and "yours" not in own[0]


def test_a_collaborator_asking_for_everyones_is_refused_in_a_sentence(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-ada", "ada")
    _open(remote, "own-bob", "bob")
    refused = remote.get(f"{S()}?everyone=true", headers=as_("bob"))
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        NOT_THE_AGENTS_OWNER,
    )
    # His own, as ever.
    assert [
        row["uid"] for row in remote.get(S(), headers=as_("bob")).json()["sessions"]
    ] == [uid("own-bob")]


def test_the_owner_reads_a_collaborators_session_read_only(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    _keep("kept-carol", "carol")
    bob = uid("own-bob")
    held = held_sessions.session_of(bob)
    assert held is not None
    acted_as = dict(held.acts_as)
    said = remote.get(f"{S()}/{bob}", headers=as_("ada")).json()
    assert (said["uid"], said["owner_uid"], said["readonly"]) == (bob, "bob", True)
    assert "actions" not in said and "harness_session" not in said
    before = (_spent("export", "ada"), _spent("export", "bob"))
    exported = remote.get(f"{S()}/{bob}/conversation", headers=as_("ada")).json()
    assert (exported["session_uid"], exported["owner_uid"], exported["readonly"]) == (
        bob,
        "bob",
        True,
    )
    assert exported["messages"]
    # The owner's read counts against the owner's budget, not Bob's.
    assert (_spent("export", "ada"), _spent("export", "bob")) == (
        before[0] + 1,
        before[1],
    )
    thread = remote.get(f"{S()}/{bob}/messages", headers=as_("ada")).json()
    assert (thread["uid"], thread["owner_uid"], thread["readonly"]) == (
        bob,
        "bob",
        True,
    )
    assert [m["role"] for m in thread["messages"]] == ["user", "assistant"]
    assert thread["messages"][0]["content"].startswith("Hello from bob")
    # Reading takes nothing of it in hand: it still acts as it did for Bob.
    again = held_sessions.session_of(bob)
    assert again is not None and again.acts_as == acted_as
    # A paused one the store keeps, read the same way.
    carol = uid("kept-carol")
    kept = remote.get(f"{S()}/{carol}", headers=as_("ada")).json()
    assert (kept["owner_uid"], kept["readonly"], kept["state"]) == (
        "carol",
        True,
        "paused",
    )
    kept_export = remote.get(f"{S()}/{carol}/conversation", headers=as_("ada")).json()
    assert (kept_export["owner_uid"], kept_export["readonly"]) == ("carol", True)
    kept_thread = remote.get(f"{S()}/{carol}/messages", headers=as_("ada")).json()
    assert (kept_thread["owner_uid"], kept_thread["readonly"]) == ("carol", True)
    assert kept_thread["messages"] == []
    # Nobody else reads it: a collaborator reading another's is told nothing exists.
    assert remote.get(f"{S()}/{bob}", headers=as_("carol")).status_code == 404
    assert remote.get(f"{S()}/{bob}/messages", headers=as_("carol")).status_code == 404
    assert remote.get(f"{S()}/{carol}/messages", headers=as_("bob")).status_code == 404
    assert (
        remote.get(f"{S()}/{carol}/conversation", headers=as_("bob")).status_code == 404
    )


def test_the_owner_drives_nothing_of_a_collaborators_session(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    _keep("kept-carol", "carol")
    for session in (uid("own-bob"), uid("kept-carol")):
        at = f"{S()}/{session}"
        assert (
            remote.put(at, headers=as_("ada"), json={"title": "Mine"}).status_code
            == 404
        )
        assert remote.post(f"{at}/fork", headers=as_("ada"), json={}).status_code == (
            404
        )
        assert remote.delete(at, headers=as_("ada")).status_code == 404
    bob = f"{S()}/{uid('own-bob')}"
    assert (
        remote.post(
            f"{bob}/messages", headers=as_("ada"), json={"text": "Hi"}
        ).status_code
        == 404
    )
    assert remote.post(f"{bob}/stop", headers=as_("ada")).status_code == 404
    # Nor is it written over by an import, with replace or without.
    for query in ("?replace=true", ""):
        written = remote.put(
            f"{S()}/{uid('kept-carol')}/conversation{query}",
            headers=as_("ada"),
            json={"session_uid": uid("kept-carol"), "messages": []},
        )
        assert written.status_code == 409
        assert "is not yours" in written.json()["detail"]
    assert (
        remote.get(f"{S()}/{uid('kept-carol')}", headers=as_("carol")).status_code
        == 200
    )
    # Bob's goes on, his alone: its title his, its turns his.
    said = remote.get(bob, headers=as_("bob")).json()
    assert (said["title"], said["turns"]) == ("Hello from bob", 1)
    kept = sessions_of("notes-assistant")
    assert kept is not None
    assert asyncio.run(kept.get(uid("kept-carol"))).title == "Kept"


def test_a_collaborators_own_session_says_the_owner_reads_it(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    opened = _open(remote, "own-bob", "bob")
    assert opened["owner_can_read"] is True
    _keep("kept-bob", "bob")
    for session in (uid("own-bob"), uid("kept-bob")):
        said = remote.get(f"{S()}/{session}", headers=as_("bob")).json()
        assert said["owner_can_read"] is True and "readonly" not in said
        exported = remote.get(
            f"{S()}/{session}/conversation", headers=as_("bob")
        ).json()
        assert exported["owner_can_read"] is True
    thread = remote.get(f"{S()}/{uid('own-bob')}/messages", headers=as_("bob")).json()
    assert thread["owner_can_read"] is True
    # The owner's own says nothing of it.
    ada = _open(remote, "own-ada", "ada")
    assert "owner_can_read" not in ada
    assert (
        "owner_can_read"
        not in remote.get(f"{S()}/{uid('own-ada')}", headers=as_("ada")).json()
    )


def test_a_previews_owner_is_the_runtimes_owner(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATALAYER_USER_UID", "ada")
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    started = events_of(
        remote.post(
            S(),
            headers=as_("bob"),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": "Hello",
                "session_uid": uid("preview-bob"),
            },
        )
    )
    assert started[0]["value"]["owner_can_read"] is True
    rows = remote.get(f"{S()}?everyone=true", headers=as_("ada")).json()["sessions"]
    assert [(row["uid"], row["readonly"]) for row in rows] == [
        (uid("preview-bob"), True)
    ]
    assert remote.get(f"{S()}?everyone=true", headers=as_("bob")).status_code == 403
    thread = remote.get(
        f"{S()}/{uid('preview-bob')}/messages", headers=as_("ada")
    ).json()
    assert thread["readonly"] is True
