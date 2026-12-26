# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session shared to write, lowered to read while a turn of theirs waits.

Somebody a session is shared with answers what a turn of their own asks.
Lowered to read while that turn waits, they answer it no more, on the
messages route and over AG-UI: the turn keeps waiting for the session's
person, who answers it.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import Caller
from agent_runtimes.routes import agentspecs
from agent_runtimes.sessions import shared
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    as_,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    owned,
)
from agent_runtimes.tests.test_session_shared_joins import (  # noqa: F401 - fixtures
    Platform,
    _shared_with_carol,
    platform,
)


def test_lowered_to_read_while_their_turn_waits_they_answer_it_no_more(
    platform: Platform,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _shared_with_carol(remote, platform, "own-bob")
    carol, bob = Caller(kind="person", uid="carol"), Caller(kind="person", uid="bob")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    live.joined_by(carol, shared=True)
    # A turn she posted waits on a question: hers to answer.
    live.turn = "waiting"
    live._turn_poster_uid = "carol"
    try:
        assert live.may_answer(carol) and live.pressed_by(carol)
        # Lowered to read by the platform while it waits.
        platform.share("own-bob", "bob", "carol", level=shared.READ)
        answered = remote.post(
            f"{at}/messages", headers=as_("carol"), json={"text": "Yes"}
        )
        assert (answered.status_code, answered.json()["detail"]) == (
            403,
            agentspecs.SHARED_TO_READ,
        )
        over_agui = remote.post(
            "/api/v1/agents/agents/notes-assistant/ag-ui/",
            headers=as_("carol"),
            json={
                "threadId": live.uid,
                "runId": "r1",
                "state": None,
                "messages": [{"id": "m1", "role": "user", "content": "Yes"}],
                "tools": [],
                "context": [],
                "forwardedProps": {"agent": {"press": "q"}},
            },
        )
        assert over_agui.status_code == 403, over_agui.text
        assert agentspecs.SHARED_TO_READ in over_agui.text
        interrupted = remote.post(f"{at}/interrupt", headers=as_("carol"))
        assert (interrupted.status_code, interrupted.json()["detail"]) == (
            403,
            agentspecs.SHARED_TO_READ,
        )
        # Nothing answered it: it waits still, for the session's person.
        assert live.turn == "waiting"
        assert live.may_answer(bob)
        # She reads it as before.
        assert remote.get(f"{at}/messages", headers=as_("carol")).status_code == 200
    finally:
        live.turn = "idle"
