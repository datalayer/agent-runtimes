# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A runtime's resume gives its sessions back held, by itself.

The Operator resuming a runtime gives each agent its conversations back in
one call (``PUT /api/v1/agents/{agent_uid}/conversations``). The runtime
then holds again every session that was open, as its person's own resume
would (``POST …/sessions/{s}/resume``): open, where it runs said again, read
and joined with no command of anybody's. A session its person had paused
comes back paused, held by nobody. One that cannot be held again is said
so, with why, and is paused in its store — the others held all the same.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions
from agent_runtimes.agents.callers import runtime_token
from agent_runtimes.agents.record import runtime_runs_on
from agent_runtimes.sessions import agent_uid_of, forget_sessions, sessions_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    answer_of,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)

AGENT = "notes-assistant"
INSTANCE = {"agentspec_uid": "app-1"}


def _conversations() -> str:
    return f"/api/v1/agents/{agent_uid_of(AGENT)}/conversations"


def _platform() -> Dict[str, str]:
    return {"Authorization": f"Bearer {runtime_token()}"}


def _opened(client: TestClient, name: str, person: str = "ada") -> str:
    """A session ``person`` opened with one turn; its uid."""
    events_of(
        client.post(
            S(),
            headers=as_(person),
            json={"session_uid": uid(name), "opener": f"Hello from {name}"},
        )
    )
    return uid(name)


def _paused_and_resumed(made: Runtime, client: TestClient) -> Dict[str, Any]:
    """The runtime's pause and resume, as the Operator drives them: the
    agent's conversations exported, the agent made again on a runtime that
    holds nothing, the conversations given back. The import's answer.
    """
    exported = client.get(_conversations(), headers=_platform())
    assert exported.status_code == 200, exported.text
    sessions.forget_sessions()
    forget_sessions(AGENT)
    made.make(AGENT, ASSISTANT, INSTANCE)
    given_back = client.put(_conversations(), headers=_platform(), json=exported.json())
    assert given_back.status_code == 200, given_back.text
    return {one["session_uid"]: one for one in given_back.json()["imported"]}


def test_a_resumed_runtime_holds_the_sessions_its_pause_paused_and_no_other(
    runtime: Runtime,  # noqa: F811
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make(AGENT, ASSISTANT, INSTANCE)
    first = _opened(remote, "resume-held-1")
    second = _opened(remote, "resume-held-2")
    by_hand = _opened(remote, "resume-paused-by-hand")
    # Its person paused one before the runtime's pause.
    stopped = remote.post(f"{S()}/{by_hand}/stop", headers=as_("ada"))
    assert stopped.status_code == 200, stopped.text

    imported = _paused_and_resumed(runtime, remote)

    # The two that were open are held again, open, on this runtime.
    for session_uid in (first, second):
        assert imported[session_uid]["held"] is True
        assert imported[session_uid]["state"] == "open"
        assert imported[session_uid]["runs_on"] == runtime_runs_on()
        assert "not_held" not in imported[session_uid]
        live = sessions.session_of(session_uid)
        assert live is not None and live.state == "open"
        assert (live.opened_by.kind, live.opened_by.uid) == ("person", "ada")
        assert live.acts_as == {"kind": "person", "uid": "ada"}
        shown = remote.get(f"{S()}/{session_uid}", headers=as_("ada")).json()
        assert shown["held"] is True
        assert shown["runs_on"] == runtime_runs_on()
        assert shown["state"] == "open"
    # Their person goes on with no resume of their own, the conversation there.
    answer = answer_of(
        events_of(
            remote.post(
                f"{S()}/{first}/messages", headers=as_("ada"), json={"text": "Again"}
            )
        )
    )
    assert answer.startswith("Heard 2: Again")
    # Another person's is still not said to exist.
    assert remote.get(f"{S()}/{first}", headers=as_("bob")).status_code == 404
    # The one its person paused came back paused, held by nobody, no reason said.
    assert imported[by_hand]["held"] is False
    assert imported[by_hand]["state"] == "paused"
    assert "not_held" not in imported[by_hand]
    assert sessions.session_of(by_hand) is None
    kept = remote.get(f"{S()}/{by_hand}", headers=as_("ada")).json()
    assert (kept["held"], kept["state"]) == (False, "paused")
    # Each one held again says so in its record, as a person's resume does.
    resumed: List[str] = [
        entry["summary"]
        for entry in runtime.entries("session")
        if entry["summary"] == "A session of Notes Assistant resumed"
    ]
    assert len(resumed) == 2


def test_a_session_that_cannot_be_held_again_says_why_and_the_others_are_held(
    runtime: Runtime,  # noqa: F811
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make(AGENT, ASSISTANT, INSTANCE)
    held = _opened(remote, "resume-held-3")
    # A session its store keeps without saying who opened it.
    kept = sessions_of(AGENT)
    assert kept is not None
    nobodys = asyncio.run(kept.open(scope="ada")).session_uid

    imported = _paused_and_resumed(runtime, remote)

    assert imported[held]["held"] is True
    assert sessions.session_of(held) is not None
    assert imported[nobodys]["held"] is False
    assert "kept without saying who opened it" in imported[nobodys]["not_held"]
    assert imported[nobodys]["state"] == "paused"
    # Held by nobody, and paused in its store: nothing says it runs.
    assert sessions.session_of(nobodys) is None
    again = sessions_of(AGENT)
    assert again is not None
    assert asyncio.run(again.get(nobodys)).state == "paused"


def test_an_import_with_no_session_holds_nothing(
    runtime: Runtime,  # noqa: F811
    remote: TestClient,  # noqa: F811
) -> None:
    runtime.make(AGENT, ASSISTANT, INSTANCE)
    assert _paused_and_resumed(runtime, remote) == {}
    assert not sessions._SESSIONS
