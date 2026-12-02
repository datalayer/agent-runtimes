# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The session list, held and kept, and a session's title.

`GET /{agent_uid}/sessions` lists the caller's sessions of the agent, those
this runtime holds and those its store keeps, filtered; `GET
/{agent_uid}/sessions/{session_uid}` answers a kept one the runtime does not
hold, for its owner alone; a title comes from the first turn's first line
until the person gives one; a session is deleted by its owner alone, its
export answered.
"""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from agent_runtimes.sessions import sessions_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.utils.ulid import new_ulid


def _seed(name: str, owner: str = "ada", title: str = "", state: str = "open") -> None:
    """A session the agent's store keeps, which this runtime does not hold."""
    kept = sessions_of("notes-assistant")
    assert kept is not None
    asyncio.run(kept.open(scope=owner, session_uid=uid(name), title=title))
    if state != "open":
        asyncio.run(kept.set_details(uid(name), state=state))


def _open(
    client: TestClient, name: str, person: str = "ada", opener: str = "One"
) -> None:
    events_of(
        client.post(
            S(),
            headers=as_(person),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": opener,
                "session_uid": uid(name),
            },
        )
    )


def _uids(client: TestClient, query: str = "", who: str = "ada") -> list:
    return [
        s["uid"] if "uid" in s else s["session_uid"]
        for s in client.get(f"{S()}{query}", headers=as_(who)).json()["sessions"]
    ]


def test_the_list_holds_the_held_and_the_kept_and_filtered(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    _open(remote, "session-l001")
    _open(remote, "session-l002")
    _seed("session-l010", state="paused")
    _seed("session-l012", title="The refactor")
    _seed("session-l014", owner="bob")
    listed = remote.get(S(), headers=as_("ada")).json()
    rows = {s.get("uid") or s["session_uid"]: s for s in listed["sessions"]}
    assert set(rows) == {
        uid("session-l001"),
        uid("session-l002"),
        uid("session-l010"),
        uid("session-l012"),
    }
    assert uid("session-l014") not in rows
    assert (
        rows[uid("session-l001")]["held"]
        and rows[uid("session-l001")]["turn"] == "idle"
    )
    assert (
        not rows[uid("session-l010")]["held"]
        and rows[uid("session-l010")]["state"] == "paused"
    )
    assert rows[uid("session-l012")]["title"] == "The refactor"
    # Filters.
    assert _uids(remote, "?state=paused") == [uid("session-l010")]
    assert _uids(remote, "?q=refactor") == [uid("session-l012")]
    assert len(_uids(remote, "?limit=1")) == 1
    refused = remote.get(f"{S()}?state=stopped", headers=as_("ada"))
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "There is no session state 'stopped': one of open, paused.",
    )
    # Bob sees his, and nothing of Ada's.
    assert _uids(remote, who="bob") == [uid("session-l014")]


def test_a_kept_session_is_answered_to_its_owner_alone(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    _open(remote, "session-l000")
    fork = remote.post(
        f"{S()}/{uid('session-l000')}/fork", headers=as_("ada"), json={}
    ).json()
    forked = fork["session_uid"]
    said = remote.get(f"{S()}/{forked}", headers=as_("ada")).json()
    assert (said["session_uid"], said["held"], said["state"], said["turns"]) == (
        forked,
        False,
        "open",
        1,
    )
    assert said["forked_from"] == uid("session-l000")
    # A stranger's — an organization admin's too — is a 404, not a 403.
    assert remote.get(f"{S()}/{forked}", headers=as_("bob")).status_code == 404
    assert remote.get(f"{S()}/{new_ulid()}", headers=as_("ada")).status_code == 404


def test_a_title_from_the_first_turn_and_renamed(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    _open(
        remote,
        "session-l030",
        opener="Refactor the billing module so that it handles the new tax rules\nand more",
    )
    said = remote.get(f"{S()}/{uid('session-l030')}", headers=as_("ada")).json()
    assert (
        said["title"]
        == "Refactor the billing module so that it handles the new tax rules"[:60]
    )
    assert len(said["title"]) == 60
    [titled] = [
        e for e in runtime.entries("titled") if e["session_uid"] == uid("session-l030")
    ]
    assert titled["payload"] == {"title": said["title"]}
    renamed = remote.put(
        f"{S()}/{uid('session-l030')}",
        headers=as_("ada"),
        json={"title": "The refactor"},
    ).json()
    assert renamed["title"] == "The refactor"
    too_long = remote.put(
        f"{S()}/{uid('session-l030')}",
        headers=as_("ada"),
        json={"title": "x" * 201},
    )
    assert (too_long.status_code, too_long.json()["detail"]) == (
        422,
        "A session's title is at most 200 characters; this one has 201.",
    )
    assert [
        e["payload"]["title"]
        for e in runtime.entries("titled")
        if e["session_uid"] == uid("session-l030")
    ][-1] == "The refactor"
    # A kept session this runtime does not hold is renamed through the store.
    _seed("session-l031")
    renamed = remote.put(
        f"{S()}/{uid('session-l031')}",
        headers=as_("ada"),
        json={"title": "Kept"},
    ).json()
    assert renamed["title"] == "Kept"
    kept = sessions_of("notes-assistant")
    assert kept is not None
    assert asyncio.run(kept.get(uid("session-l031"))).title == "Kept"
    assert (
        remote.put(
            f"{S()}/{uid('session-l031')}",
            headers=as_("bob"),
            json={"title": "Mine"},
        ).status_code
        == 404
    )


def test_a_session_is_deleted_by_its_owner_alone_its_export_answered(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    _seed("session-d001", state="paused")
    # A stranger's is a 404, and nothing is deleted.
    assert (
        remote.delete(f"{S()}/{uid('session-d001')}", headers=as_("bob")).status_code
        == 404
    )
    assert (
        remote.get(f"{S()}/{uid('session-d001')}", headers=as_("ada")).status_code
        == 200
    )
    deleted = remote.delete(f"{S()}/{uid('session-d001')}", headers=as_("ada"))
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["session_uid"] == uid("session-d001")
    assert (
        remote.get(f"{S()}/{uid('session-d001')}", headers=as_("ada")).status_code
        == 404
    )
    assert (
        remote.delete(f"{S()}/{uid('session-d001')}", headers=as_("ada")).status_code
        == 404
    )
    # One this runtime holds open: ended, then deleted.
    _open(remote, "session-d002")
    ended = remote.delete(f"{S()}/{uid('session-d002')}", headers=as_("ada"))
    assert ended.status_code == 200, ended.text
    assert ended.json()["session_uid"] == uid("session-d002")
    assert (
        remote.get(f"{S()}/{uid('session-d002')}", headers=as_("ada")).status_code
        == 404
    )
