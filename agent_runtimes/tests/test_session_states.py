# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The session's shape and states in the record.

A session is `open` or `paused` — the record's word, written on every
change — and, while open, the runtime says its turn phase beside it
(`turn`: idle, running, waiting); an ended session is deleted, its export
answered. `stopped` is no state: posted, it is refused in a sentence; in the
code, the only `stopped` left is the run's end word (`RUN_ENDS`). The
`session` entry carries the session's shape (agent, harness, runs_on,
title); `paused` entries say the state; a runtime stopping gracefully
writes `paused` for every open session it holds.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions
from agent_runtimes.agents.record import SESSION_KINDS, SESSION_STATES, session_facts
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

PACKAGE = Path(sessions.__file__).resolve().parents[2]


def _open(client: TestClient, name: str, person: str = "ada") -> None:
    events_of(
        client.post(
            S(),
            headers=as_(person),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": "One",
                "session_uid": uid(name),
            },
        )
    )


def _state_entries(made: Runtime, name: str) -> List[Dict[str, Any]]:
    return [
        {"kind": e["kind"], **e["payload"]}
        for e in made.records
        if e["session_uid"] == uid(name) and e["kind"] in ("session", "paused", "ended")
    ]


def test_the_shape_in_the_record_and_describe(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    _open(remote, "session-0101")
    [opened] = _state_entries(runtime, "session-0101")
    assert opened == {
        "kind": "session",
        "agentspec": "notes-assistant",
        "state": "open",
        "agent": "notes-assistant",
        "harness": None,
        "runs_on": {"kind": "runtime", "uid": "local"},
        "title": "",
    }
    said = remote.get(f"{S()}/{uid('session-0101')}", headers=as_("ada")).json()
    assert {
        k: said[k]
        for k in (
            "state",
            "turn",
            "held",
            "harness",
            "title",
            "runs_on",
            "turns",
        )
    } == {
        "state": "open",
        "turn": "idle",
        "held": True,
        "harness": None,
        # The first turn's first line, until the person gives one.
        "title": "One",
        "runs_on": {"kind": "runtime", "uid": "local"},
        "turns": 1,
    }


def test_describe_after_each_operation_and_the_entries(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    _open(remote, "session-0102")
    paused = remote.post(f"{S()}/{uid('session-0102')}/stop", headers=as_("ada")).json()
    assert (paused["state"], paused["turn"]) == ("paused", "idle")
    # Stop of a paused one: 409.
    again = remote.post(f"{S()}/{uid('session-0102')}/stop", headers=as_("ada"))
    assert (again.status_code, again.json()["detail"]) == (
        409,
        f"Session {uid('session-0102')} is paused already.",
    )
    events_of(
        remote.post(f"{S()}/{uid('session-0102')}/resume", headers=as_("ada"), json={})
    )
    assert (
        remote.get(f"{S()}/{uid('session-0102')}", headers=as_("ada")).json()["state"]
        == "open"
    )
    # Resume of an open one: 409.
    open_again = remote.post(
        f"{S()}/{uid('session-0102')}/resume", headers=as_("ada"), json={}
    )
    assert (open_again.status_code, open_again.json()["detail"]) == (
        409,
        f"Session {uid('session-0102')} is open, not paused.",
    )
    states = [(e["kind"], e["state"]) for e in _state_entries(runtime, "session-0102")]
    assert states == [
        ("session", "open"),
        ("paused", "paused"),
        ("session", "open"),
    ]
    [paused_entry] = [
        e for e in _state_entries(runtime, "session-0102") if e["kind"] == "paused"
    ]
    assert paused_entry["cancelled"] == {}
    # Ended: deleted, its export answered; nothing of it stays, its record included.
    ended = remote.delete(f"{S()}/{uid('session-0102')}", headers=as_("ada"))
    assert ended.status_code == 200, ended.text
    assert ended.json()["session_uid"] == uid("session-0102")
    assert _state_entries(runtime, "session-0102") == []
    assert (
        remote.get(f"{S()}/{uid('session-0102')}", headers=as_("ada")).status_code
        == 404
    )


def test_stopped_posted_answers_422_in_a_sentence(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    refused = remote.get(f"{S()}?state=stopped", headers=as_("ada"))
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "There is no session state 'stopped': one of open, paused.",
    )
    with pytest.raises(sessions.SessionRefused, match="no session state 'running'"):
        sessions.check_state("running")
    assert sessions.STATES == SESSION_STATES == ("open", "paused")
    assert sessions.TURNS == ("idle", "running", "waiting")
    assert set(SESSION_KINDS) == {
        "paused",
        "ended",
        "swapped",
        "forked",
        "imported",
        "exported",
        "titled",
    }
    assert set(session_facts(None)) == {"agent", "harness", "runs_on", "title"}


def test_a_graceful_stop_leaves_paused_entries_for_two_held_sessions(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    _open(remote, "session-0103")
    _open(remote, "session-0104", person="bob")
    import asyncio

    paused = asyncio.run(sessions.pause_held())
    assert sorted(paused) == sorted([uid("session-0103"), uid("session-0104")])
    for name in ("session-0103", "session-0104"):
        assert [e["state"] for e in _state_entries(runtime, name)] == ["open", "paused"]
        held = sessions.session_of(uid(name))
        assert held is not None and held.state == "paused"
    # Already paused: a second graceful stop pauses nothing more.
    assert asyncio.run(sessions.pause_held()) == []


def test_the_only_stopped_left_in_the_code_is_the_runs_end_word() -> None:
    for relative in (
        "agent_runtimes/agents/sessions.py",
        "agent_runtimes/routes/agentspecs.py",
    ):
        lines = (PACKAGE / relative).read_text().splitlines()
        for number, line in enumerate(lines, 1):
            if '"stopped"' not in line:
                continue
            around = "\n".join(lines[max(0, number - 3) : number + 1])
            assert (
                "RUN_ENDS" in around
                or "ended(" in around
                or "served_apps" in around
                or line.strip().startswith("#")
            ), f"{relative}:{number}: {line.strip()}"
