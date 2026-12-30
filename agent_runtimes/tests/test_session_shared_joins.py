# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Somebody a session is shared with lists it, reads it and posts in it.

The platform says who a session is shared with (`sessions.shared`, here its
stand-in): a person it is shared with sees it after their own in the
agent's sessions, said ``shared`` with who shared it and ``joinable``;
reads its messages and posts in it, each of their messages stamped as
theirs; and never renames, forks or deletes it. Whether they are let in is
asked of ai-agents with the session's address. Anybody it is not shared
with drives nothing of it, as before. The session stays its opener's.

A session is shared at a level, which the platform says: to be written in
(``execute``, what the tests above share at), or to be read (``view``) —
somebody it is shared with to read lists it, reads it, follows it on the ui
socket and exports it, and posts nothing: no message, no file, no interrupt,
no press.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import opening
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import Caller
from agent_runtimes.routes import agentspecs
from agent_runtimes.sessions import agent_uid_of, sessions_of, shared
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_joins import (  # noqa: F401 - fixtures
    NamingVerifier,
    _author,
    _users,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    DEPLOYMENT,
    _keep,
    _open,
    owned,
)


class Platform:
    """The ai-agents service, as far as a runtime asks it what is shared: who each
    session is shared with, and by whom.
    """

    def __init__(self) -> None:
        #: session uid -> (who shared it, the people it is shared with).
        self.shares: Dict[str, Tuple[str, List[str]]] = {}
        #: session uid -> the level it is shared at (`shared.WRITE` unsaid).
        self.levels: Dict[str, str] = {}
        self.asked: List[Tuple[str, str]] = []

    def share(
        self, name: str, by: str, *people: str, level: str = shared.WRITE
    ) -> None:
        self.shares[uid(name)] = (by, list(people))
        self.levels[uid(name)] = level
        shared.forget_shared()

    async def ask(
        self, path: str, bearer: str, params: Optional[Dict[str, str]] = None
    ) -> Any:
        # The token names the person (`NamingVerifier`).
        self.asked.append((path, bearer))
        if path.endswith("/sharing/mine"):
            session_uid = path.split("/")[1].split(":")[1]
            by, people = self.shares.get(session_uid, ("", []))
            if bearer not in people:
                return None
            return {
                "success": True,
                "standing": "shared",
                "shared_by_uid": by,
                "level": self.levels[session_uid],
            }
        agent = (params or {}).get("agent_uid", "")
        return {
            "success": True,
            "sessions": [
                {
                    "uid": session_uid,
                    "address": f"{agent}:{session_uid}",
                    "shared_by_uid": by,
                    "shared": True,
                    "shared_level": self.levels[session_uid],
                }
                for session_uid, (by, people) in self.shares.items()
                if bearer in people
            ],
        }


@pytest.fixture()
def platform(
    owned: Runtime,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Platform]:
    """The platform's word on what is shared, and tokens that name people.

    Yields
    ------
    Platform
        What a test shares with whom.
    """
    monkeypatch.setattr(agentspecs, "VERIFIER", NamingVerifier())
    said = Platform()
    shared.use_shared_asker(said.ask)
    yield said
    shared.use_shared_asker(None)


def _rows(
    client: TestClient, person: str, query: str = ""
) -> Dict[str, Dict[str, Any]]:
    listed = client.get(f"{S()}{query}", headers=as_(person))
    assert listed.status_code == 200, listed.text
    return {
        row.get("uid") or row["session_uid"]: row for row in listed.json()["sessions"]
    }


def test_a_shared_session_is_listed_after_their_own_said_shared_and_by_whom(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    _open(remote, "own-carol", "carol")
    _keep("kept-bob", "bob")
    assert set(_rows(remote, "carol")) == {uid("own-carol")}
    platform.share("own-bob", "bob", "carol")
    platform.share("kept-bob", "ada", "carol")
    rows = _rows(remote, "carol")
    assert list(rows) == [uid("own-carol"), uid("own-bob"), uid("kept-bob")]
    own, held, kept = rows.values()
    assert "shared" not in own and "joinable" not in own
    assert (held["owner_uid"], held["yours"], held["joinable"]) == ("bob", False, True)
    assert (held["shared"], held["shared_by_uid"], held["held"]) == (True, "bob", True)
    assert (held["shared_level"], kept["shared_level"]) == ("execute", "execute")
    assert (kept["shared_by_uid"], kept["held"], kept["state"]) == (
        "ada",
        False,
        "paused",
    )
    # Nothing of what its person presses is said to somebody it is shared with.
    assert "actions" not in held
    # Filtered as their own are.
    assert set(_rows(remote, "carol", "?state=paused")) == {uid("kept-bob")}
    # Its person lists it as theirs, and somebody it is not shared with does not.
    assert "shared" not in _rows(remote, "bob")[uid("own-bob")]
    assert _rows(remote, "dave") == {}


def test_somebody_it_is_shared_with_reads_it_and_posts_in_it_as_themselves(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    asked: List[Tuple[str, str, str, bool]] = []

    async def lets_in(
        deployment: str, bearer: str, session: str, reading: bool
    ) -> Tuple[int, str]:
        asked.append((deployment, bearer, session, reading))
        return 200, ""

    opening.use_session_opener(lets_in)
    _open(remote, "own-bob", "bob")
    bob = uid("own-bob")
    at = f"{S()}/{bob}"
    # Not shared with her: not said to exist, read or driven.
    assert remote.get(f"{at}/messages", headers=as_("carol")).status_code == 404
    assert (
        remote.post(
            f"{at}/messages", headers=as_("carol"), json={"text": "Hi"}
        ).status_code
        == 404
    )
    platform.share("own-bob", "bob", "carol")
    seen = remote.get(f"{at}/messages", headers=as_("carol"))
    assert seen.status_code == 200, seen.text
    thread = seen.json()
    assert (thread["owner_uid"], thread["joinable"]) == ("bob", True)
    assert (thread["shared"], thread["shared_by_uid"]) == (True, "bob")
    assert thread["shared_level"] == "execute"
    described = remote.get(at, headers=as_("carol")).json()
    assert (described["owner_uid"], described["joinable"], described["shared"]) == (
        "bob",
        True,
        True,
    )
    events_of(
        remote.post(
            f"{at}/messages", headers=as_("carol"), json={"text": "Carol joins in"}
        )
    )
    users = _users(remote.get(f"{at}/messages", headers=as_("bob")).json())
    assert [m["content"].split("\n")[0] for m in users] == [
        "Hello from bob",
        "Carol joins in",
    ]
    assert [m["author"] for m in users] == [_author("bob"), _author("carol")]
    # Whether she is let in was asked of ai-agents with the session's address.
    address = f"{agent_uid_of('notes-assistant')}:{bob}"
    assert (DEPLOYMENT, "carol", address, False) in asked
    # The session stays Bob's.
    live = held_sessions.session_of(bob)
    assert live is not None and live.scope == "bob"
    kept = sessions_of("notes-assistant")
    assert kept is not None and asyncio.run(kept.get(bob)).scope == "bob"
    # She does not rename, fork or delete it.
    assert (
        remote.put(at, headers=as_("carol"), json={"name": "Mine"}).status_code == 404
    )
    assert remote.post(f"{at}/fork", headers=as_("carol"), json={}).status_code == 404
    assert remote.delete(at, headers=as_("carol")).status_code == 404
    # Somebody else still drives nothing of it.
    assert remote.get(f"{at}/messages", headers=as_("dave")).status_code == 404
    # Unshared, she is nobody to it again.
    platform.share("own-bob", "bob")
    assert remote.get(f"{at}/messages", headers=as_("carol")).status_code == 404
    opening.use_session_opener(None)


def test_a_shared_session_the_agent_refuses_them_is_not_posted_in(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """Shared with her, but ai-agents does not let her in (the agent is not
    running on her behalf, or has spent its limit): its sentence, nothing posted."""
    refusal = "Notes has spent its limit for today: try again tomorrow."

    async def refuses(
        deployment: str, bearer: str, session: str, reading: bool
    ) -> Tuple[int, str]:
        return (200, "") if reading else (403, refusal)

    _open(remote, "own-bob", "bob")
    at = f"{S()}/{uid('own-bob')}"
    platform.share("own-bob", "bob", "carol")
    opening.use_session_opener(refuses)
    refused = remote.post(f"{at}/messages", headers=as_("carol"), json={"text": "Hi"})
    assert (refused.status_code, refused.json()["detail"]) == (403, refusal)
    # A read spends nothing: it is read still.
    assert remote.get(f"{at}/messages", headers=as_("carol")).status_code == 200
    assert len(_users(remote.get(f"{at}/messages", headers=as_("bob")).json())) == 1
    opening.use_session_opener(None)


def test_somebody_the_agent_does_not_let_in_is_let_in_for_the_session_shared_with_them(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """The agent's own sharing does not name Carol: she opens no session of
    it. The session shared with her is hers to read and post in, on its
    messages route and over AG-UI, and no other."""
    not_named = "Notes is not shared with you."

    async def agent_lets_in(deployment: str, bearer: str) -> Tuple[int, str]:
        return (403, not_named) if bearer == "carol" else (200, "")

    async def session_lets_in(
        deployment: str, bearer: str, session: str, reading: bool
    ) -> Tuple[int, str]:
        by, people = platform.shares.get(session.split(":")[1], ("", []))
        return (200, "") if bearer in people else (403, not_named)

    _open(remote, "own-bob", "bob")
    _open(remote, "other-bob", "bob")
    opening.use_opener(agent_lets_in)
    opening.use_session_opener(session_lets_in)
    platform.share("own-bob", "bob", "carol")
    # No session of her own.
    refused = remote.post(
        S(),
        headers=as_("carol"),
        json={"deployment_uid": DEPLOYMENT, "opener": "Hi", "session_uid": uid("c1")},
    )
    assert (refused.status_code, refused.json()["detail"]) == (403, not_named)
    at = f"{S()}/{uid('own-bob')}"
    events_of(remote.post(f"{at}/messages", headers=as_("carol"), json={"text": "One"}))
    run: Dict[str, Any] = {
        "threadId": uid("own-bob"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m9", "role": "user", "content": "Two"}],
        "tools": [],
        "context": [],
        "forwardedProps": {},
    }
    over = remote.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/", headers=as_("carol"), json=run
    )
    assert over.status_code == 200, over.text
    events_of(over)
    users = _users(remote.get(f"{at}/messages", headers=as_("bob")).json())
    assert [m["author"]["uid"] for m in users] == ["bob", "carol", "carol"]
    # Bob's other session is not shared with her: nothing of it, either way.
    other = f"{S()}/{uid('other-bob')}"
    assert remote.get(f"{other}/messages", headers=as_("carol")).status_code == 404
    elsewhere = remote.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/",
        headers=as_("carol"),
        json={**run, "threadId": uid("other-bob")},
    )
    assert elsewhere.status_code == 404
    # A thread of her own over AG-UI opens nothing: the agent does not let her in.
    fresh = remote.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/",
        headers=as_("carol"),
        json={**run, "threadId": uid("carol-new")},
    )
    assert (fresh.status_code, fresh.json()["detail"]) == (403, not_named)
    opening.use_session_opener(None)


def test_a_kept_session_shared_with_them_is_read_from_the_store(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _keep("kept-bob", "bob")
    at = f"{S()}/{uid('kept-bob')}"
    assert remote.get(at, headers=as_("carol")).status_code == 404
    platform.share("kept-bob", "bob", "carol")
    described = remote.get(at, headers=as_("carol"))
    assert described.status_code == 200, described.text
    said = described.json()
    assert (said["owner_uid"], said["joinable"], said["shared"], said["held"]) == (
        "bob",
        True,
        True,
        False,
    )
    read = remote.get(f"{at}/messages", headers=as_("carol"))
    assert read.status_code == 200 and read.json()["shared_by_uid"] == "bob"


# --- what somebody a session is shared with does not do ------------------------


def _shared_with_carol(remote: TestClient, platform: Platform, name: str) -> str:  # noqa: F811
    """A session of Bob's, shared with Carol by Bob: where it is."""
    _open(remote, name, "bob")
    platform.share(name, "bob", "carol")
    return f"{S()}/{uid(name)}"


def test_somebody_it_is_shared_with_drives_nothing_but_their_posts(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """Every route but reading, posting, the file that goes with a post,
    interrupting a turn of their own and exporting answers 404, as for a
    session that is not theirs."""
    at = _shared_with_carol(remote, platform, "own-bob")
    carol = as_("carol")
    rule = {"name": "no-buying", "decision": "deny", "classes": ["buy"]}
    refused = {
        "rename": remote.put(at, headers=carol, json={"name": "Mine"}),
        "delete": remote.delete(at, headers=carol),
        "fork": remote.post(f"{at}/fork", headers=carol, json={}),
        "import": remote.put(
            f"{at}/conversation", headers=carol, json={"messages": []}
        ),
        "swap": remote.post(f"{at}/agent", headers=carol, json={"agent": "other"}),
        "press": remote.post(
            f"{at}/press",
            headers=carol,
            json={"action": "again", "display_id": "app", "token": "t"},
        ),
        "page": remote.post(f"{at}/page", headers=carol, json={"inputs": {}}),
        "rules": remote.get(f"{at}/rules", headers=carol),
        "rule added": remote.post(f"{at}/rules", headers=carol, json=rule),
        "rule removed": remote.delete(f"{at}/rules/no-buying", headers=carol),
        "settings": remote.put(f"{at}/settings", headers=carol, json={"values": {}}),
        "switches": remote.get(f"{at}/switches", headers=carol),
        "switch": remote.put(
            f"{at}/switches",
            headers=carol,
            json={"kind": "tool_approval", "tool": "search", "approved": True},
        ),
        "skill switch": remote.put(
            f"{at}/switches",
            headers=carol,
            json={"kind": "skill_approval", "skill": "pdf", "approved": True},
        ),
        "window": remote.post(f"{at}/window", headers=carol, json={"data": {}}),
        "audio": remote.post(
            f"{at}/audio",
            headers={**carol, "Content-Type": "audio/ogg"},
            content=b"OggS",
        ),
        "stop": remote.post(f"{at}/stop", headers=carol),
        "resume": remote.post(f"{at}/resume", headers=carol, json={}),
    }
    assert {name: answer.status_code for name, answer in refused.items()} == {
        name: 404 for name in refused
    }
    # Nothing of it changed: it is open still, and Bob's.
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None and (live.state, live.scope) == ("open", "bob")
    # What they do: read, export, post.
    assert remote.get(f"{at}/messages", headers=carol).status_code == 200
    assert remote.get(f"{at}/conversation", headers=carol).status_code == 200
    events_of(remote.post(f"{at}/messages", headers=carol, json={"text": "Hi"}))
    # Its opener still does every one of those.
    assert remote.get(f"{at}/switches", headers=as_("bob")).status_code == 200
    assert remote.get(f"{at}/rules", headers=as_("bob")).status_code == 200


def test_somebody_it_is_shared_with_never_resumes_it_nor_posts_in_it_paused(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _shared_with_carol(remote, platform, "own-bob")
    carol = as_("carol")
    assert remote.post(f"{at}/stop", headers=as_("bob")).status_code == 200
    # Paused and held here: read, never posted in, never resumed.
    assert remote.get(f"{at}/messages", headers=carol).status_code == 200
    assert (
        remote.post(f"{at}/messages", headers=carol, json={"text": "Hi"}).status_code
        == 404
    )
    assert remote.post(f"{at}/resume", headers=carol, json={}).status_code == 404
    run = {
        "threadId": uid("own-bob"),
        "runId": "run-1",
        "messages": [{"id": "m1", "role": "user", "content": "Hi"}],
        "tools": [],
        "context": [],
        "forwardedProps": {},
    }
    over = remote.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/", headers=carol, json=run
    )
    assert over.status_code == 404
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None and live.state == "paused"
    # One the store keeps and no runtime holds: not held again for them.
    _keep("kept-bob", "bob")
    platform.share("kept-bob", "bob", "carol")
    kept = f"{S()}/{uid('kept-bob')}"
    assert remote.get(f"{kept}/messages", headers=carol).status_code == 200
    assert remote.post(f"{kept}/resume", headers=carol, json={}).status_code == 404
    assert (
        remote.post(f"{kept}/messages", headers=carol, json={"text": "Hi"}).status_code
        == 404
    )
    again = remote.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/",
        headers=carol,
        json={**run, "threadId": uid("kept-bob")},
    )
    # Answered as anybody it is not shared with is: nothing held again.
    stranger = remote.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/",
        headers=as_("dave"),
        json={**run, "threadId": uid("kept-bob")},
    )
    assert again.status_code == stranger.status_code == 409
    assert again.json() == stranger.json()
    assert held_sessions.session_of(uid("kept-bob")) is None
    # Its opener resumes the paused one, and she posts again.
    assert remote.post(f"{at}/resume", headers=as_("bob"), json={}).status_code == 200
    events_of(remote.post(f"{at}/messages", headers=carol, json={"text": "Back"}))


def test_a_run_of_theirs_changes_none_of_its_settings_profile_or_modes(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    assert agentspecs._guest_props(
        {
            "settings": {"tone": "curt"},
            "profile": "fast",
            "modes": {"depth": "deep"},
            "header": {"model": "big"},
            "action": {"name": "again"},
            "user_token": "t",
            "files": ["f1"],
            "press": "p-1",
        }
    ) == {"files": ["f1"], "press": "p-1"}
    assert agentspecs._guest_props(None) == {}
    at = _shared_with_carol(remote, platform, "own-bob")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    before = (dict(live.settings), dict(live.modes))
    run = {
        "threadId": uid("own-bob"),
        "runId": "run-1",
        "messages": [{"id": "m1", "role": "user", "content": "Hi"}],
        "tools": [],
        "context": [],
        # Not values by id: refused with 422 for whoever may send settings.
        "forwardedProps": {"agent": {"settings": "curt", "modes": "deep"}},
    }
    url = "/api/v1/agents/agents/notes-assistant/ag-ui/"
    assert remote.post(url, headers=as_("bob"), json=run).status_code == 422
    over = remote.post(url, headers=as_("carol"), json=run)
    assert over.status_code == 200, over.text
    events_of(over)
    assert (dict(live.settings), dict(live.modes)) == before
    assert at


def test_they_answer_only_what_a_turn_of_their_own_asks(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    from reactor.ui import UiAction, UiActionRefused

    at = _shared_with_carol(remote, platform, "own-bob")
    carol, dave = Caller(kind="person", uid="carol"), Caller(kind="person", uid="dave")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    # As the route that lets her post says her (`_may_drive`).
    live.joined_by(carol, shared=True)
    assert live.shared_with(carol)
    assert not live.shared_with(Caller(kind="person", uid="bob"))
    # Bob's turn waits on a question.
    live.turn = "waiting"
    try:
        assert live.turn_posted_by(Caller(kind="person", uid="bob"))
        assert not live.may_answer(carol) and not live.pressed_by(carol)
        assert not live.may_answer(dave)
        # Bob, the agent's owner once joined, and the session's own requests do.
        assert live.may_answer(Caller(kind="person", uid="bob"))
        assert live.may_answer(None)
        live.joined_by(Caller(kind="person", uid="ada"))
        assert live.may_answer(Caller(kind="person", uid="ada"))
        # Her message answers nothing of it, on the messages route and over AG-UI.
        answered = remote.post(
            f"{at}/messages", headers=as_("carol"), json={"text": "Yes"}
        )
        assert (answered.status_code, answered.json()["detail"]) == (
            403,
            held_sessions.NOT_YOURS_TO_ANSWER,
        )
        press = UiAction(action="reactor.answer", display_id="q", token="t")
        with pytest.raises(UiActionRefused):
            live.press_up(carol, press)
        held_sessions.set_request_poster(carol)
        try:
            with pytest.raises(held_sessions.SessionRefused) as refused:
                live._answer_waiting(text="Yes")
            assert refused.value.status == 403
            # Nor anything else it offers.
            with pytest.raises(held_sessions.SessionRefused) as pressed:
                live.pressed(UiAction(action="again", display_id="app", token="t"))
            assert (pressed.value.status, str(pressed.value)) == (
                403,
                held_sessions.NOT_YOURS_TO_ANSWER,
            )
        finally:
            held_sessions.set_request_poster(None)
        # A turn she posted that waits is hers to answer.
        live._turn_poster_uid = "carol"
        assert live.may_answer(carol) and live.pressed_by(carol)
        assert not live.may_answer(dave)
    finally:
        live.turn = "idle"
    # Nothing waits: she presses nothing.
    assert not live.pressed_by(carol)


def test_they_interrupt_a_turn_of_their_own_and_no_other(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _shared_with_carol(remote, platform, "own-bob")
    # The last turn is Bob's.
    assert remote.post(f"{at}/interrupt", headers=as_("carol")).status_code == 404
    events_of(remote.post(f"{at}/messages", headers=as_("carol"), json={"text": "Hi"}))
    assert remote.post(f"{at}/interrupt", headers=as_("carol")).status_code == 200
    events_of(remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Mine"}))
    assert remote.post(f"{at}/interrupt", headers=as_("carol")).status_code == 404
    assert remote.post(f"{at}/interrupt", headers=as_("bob")).status_code == 200


def test_a_turn_they_post_remembers_nothing_and_recalls_nothing(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents import memory as app_memories

    asked: List[Tuple[str, Any]] = []
    original = app_memories.remember_for

    def recording(caller: Any, token: str) -> None:
        asked.append((str(caller.uid), token))
        original(caller, token)

    monkeypatch.setattr(app_memories, "remember_for", recording)
    at = _shared_with_carol(remote, platform, "own-bob")
    assert asked[-1] == ("bob", "bob")
    events_of(
        remote.post(
            f"{at}/messages", headers=as_("carol"), json={"text": "Remember me"}
        )
    )
    # Neither Bob's kept token nor Carol's own: the turn's memory is withheld.
    whose, token = asked[-1]
    assert whose == "bob" and isinstance(token, app_memories.Withheld)
    assert token == app_memories.SHARED_TURN and token not in ("bob", "carol")
    # Withheld: no uid to recall under, no token to write with.
    import contextvars

    def turn() -> Any:
        app_memories.remember_for(Caller(kind="person", uid="bob"), token)
        return app_memories.rememberer()

    who = contextvars.copy_context().run(turn)
    assert (who.user_id, who.token, who.withheld) == (
        "",
        "",
        app_memories.SHARED_TURN,
    )
    # The agent's owner joining remembers with Bob's token, as before.
    events_of(remote.post(f"{at}/messages", headers=as_("ada"), json={"text": "Hi"}))
    assert asked[-1] == ("bob", "bob")
    # And Bob's own turn after hers remembers as his.
    events_of(remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Hi"}))
    assert asked[-1] == ("bob", "bob")


def test_unshared_an_open_ui_socket_is_closed_and_they_are_dropped(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    from starlette.websockets import WebSocketDisconnect

    at = _shared_with_carol(remote, platform, "own-bob")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    carol = Caller(kind="person", uid="carol")

    def hello(ws: Any, token: str) -> Dict[str, Any]:
        ws.send_text(
            json.dumps({"t": "hello", "token": token, "scope": live.uid, "since": None})
        )
        return dict(ws.receive_json())

    # Somebody it is not shared with: 4403.
    with remote.websocket_connect("/api/v1/agents/ui") as ws:
        ws.send_text(
            json.dumps(
                {"t": "hello", "token": "dave", "scope": live.uid, "since": None}
            )
        )
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4403
    # Her standing is asked again before each frame, in this test.
    monkeypatch.setattr(agentspecs, "JOINER_RECHECK_SECONDS", 0.0)
    with remote.websocket_connect("/api/v1/agents/ui") as ws:
        assert hello(ws, "carol")["t"] == "welcome"
        assert live.shared_with(carol)
        # Still shared: frames go on.
        ws.send_text(json.dumps({"t": "ping"}))
        frames = [ws.receive_json()]
        while frames[-1]["t"] != "pong":
            frames.append(ws.receive_json())
        # Unshared: the next frame is not delivered, the socket closes 4403.
        platform.share("own-bob", "bob")
        ws.send_text(json.dumps({"t": "ping"}))
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                assert ws.receive_json()["t"] != "pong"
        assert closed.value.code == 4403
    assert not live.shared_with(carol) and "carol" not in live._guests
    # Its opener's socket is never asked again.
    with remote.websocket_connect("/api/v1/agents/ui") as ws:
        assert hello(ws, "bob")["t"] == "welcome"
        ws.send_text(json.dumps({"t": "ping"}))
        frames = [ws.receive_json()]
        while frames[-1]["t"] != "pong":
            frames.append(ws.receive_json())
    assert at


# --- shared to be read --------------------------------------------------------


def _read_by_carol(remote: TestClient, platform: Platform, name: str) -> str:  # noqa: F811
    """A session of Bob's, shared with Carol by Bob to read: where it is."""
    _open(remote, name, "bob")
    platform.share(name, "bob", "carol", level=shared.READ)
    return f"{S()}/{uid(name)}"


def test_shared_to_read_they_list_it_read_it_and_export_it(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _read_by_carol(remote, platform, "own-bob")
    carol = as_("carol")
    row = _rows(remote, "carol")[uid("own-bob")]
    assert (row["shared"], row["shared_by_uid"], row["shared_level"]) == (
        True,
        "bob",
        "view",
    )
    assert (row["owner_uid"], row["yours"], row["joinable"]) == ("bob", False, True)
    seen = remote.get(f"{at}/messages", headers=carol)
    assert seen.status_code == 200, seen.text
    thread = seen.json()
    assert (thread["shared"], thread["shared_level"]) == (True, "view")
    assert [m["content"].split("\n")[0] for m in _users(thread)] == ["Hello from bob"]
    described = remote.get(at, headers=carol).json()
    assert (described["shared"], described["shared_level"]) == (True, "view")
    assert remote.get(f"{at}/conversation", headers=carol).status_code == 200


def test_shared_to_read_they_post_nothing(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """No message, no interrupt, no file, over no protocol: refused in the
    sentence that says the session is shared with them to read."""
    at = _read_by_carol(remote, platform, "own-bob")
    carol = as_("carol")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    posted = remote.post(f"{at}/messages", headers=carol, json={"text": "Carol"})
    assert (posted.status_code, posted.json()["detail"]) == (
        403,
        agentspecs.SHARED_TO_READ,
    )
    interrupted = remote.post(f"{at}/interrupt", headers=carol)
    assert (interrupted.status_code, interrupted.json()["detail"]) == (
        403,
        agentspecs.SHARED_TO_READ,
    )
    over_agui = remote.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/",
        headers=carol,
        json={
            "threadId": live.uid,
            "runId": "r1",
            "state": None,
            "messages": [{"id": "m1", "role": "user", "content": "Carol"}],
            "tools": [],
            "context": [],
            "forwardedProps": {},
        },
    )
    assert over_agui.status_code == 403, over_agui.text
    assert agentspecs.SHARED_TO_READ in over_agui.text

    def upload(who: str) -> Any:
        return remote.post(
            "/api/v1/agents/agents/notes-assistant/files",
            headers={
                **as_(who),
                "X-Reactor-Scope": live.uid,
                "X-Reactor-File-Name": "note.txt",
                "Content-Type": "text/plain",
            },
            content=b"hello",
        )

    assert upload("bob").status_code == 200, upload("bob").text
    assert upload("carol").status_code == 404, upload("carol").text
    # Nothing of hers is in it; she is no poster of any turn, and presses nothing.
    users = _users(remote.get(f"{at}/messages", headers=as_("bob")).json())
    assert [m["content"].split("\n")[0] for m in users] == ["Hello from bob"]
    reader = Caller(kind="person", uid="carol")
    assert live.shared_with(reader)
    assert not live.turn_posted_by(reader) and not live.pressed_by(reader)
    assert not live.may_answer(reader)
    # Every other route stays closed to her, as to anybody a session is shared with.
    assert remote.put(at, headers=carol, json={"name": "Mine"}).status_code == 404
    assert remote.delete(at, headers=carol).status_code == 404
    assert remote.post(f"{at}/stop", headers=carol).status_code == 404
    # Somebody it is not shared with is told nothing of it.
    assert (
        remote.post(
            f"{at}/messages", headers=as_("dave"), json={"text": "Hi"}
        ).status_code
        == 404
    )
    # Raised to writing by the platform, she posts; lowered again, she reads.
    platform.share("own-bob", "bob", "carol")
    events_of(remote.post(f"{at}/messages", headers=carol, json={"text": "Carol"}))
    platform.share("own-bob", "bob", "carol", level=shared.READ)
    again = remote.post(f"{at}/messages", headers=carol, json={"text": "More"})
    assert again.status_code == 403
    assert remote.get(f"{at}/messages", headers=carol).status_code == 200


def test_shared_to_read_they_follow_it_on_the_ui_socket_and_press_nothing(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    from starlette.websockets import WebSocketDisconnect

    _read_by_carol(remote, platform, "own-bob")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    reader = Caller(kind="person", uid="carol")
    monkeypatch.setattr(agentspecs, "JOINER_RECHECK_SECONDS", 0.0)
    with remote.websocket_connect("/api/v1/agents/ui") as ws:
        ws.send_text(
            json.dumps(
                {"t": "hello", "token": "carol", "scope": live.uid, "since": None}
            )
        )
        assert ws.receive_json()["t"] == "welcome"
        assert live.shared_with(reader) and not live.pressed_by(reader)
        ws.send_text(json.dumps({"t": "ping"}))
        frames = [ws.receive_json()]
        while frames[-1]["t"] != "pong":
            frames.append(ws.receive_json())
        # Unshared: the socket closes 4403, as for anybody it is shared with.
        platform.share("own-bob", "bob")
        ws.send_text(json.dumps({"t": "ping"}))
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                assert ws.receive_json()["t"] != "pong"
        assert closed.value.code == 4403
    assert not live.shared_with(reader)


def test_shared_to_read_a_paused_session_is_read_and_never_resumed(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _read_by_carol(remote, platform, "own-bob")
    carol = as_("carol")
    assert remote.post(f"{at}/stop", headers=as_("bob")).status_code == 200
    assert remote.get(f"{at}/messages", headers=carol).status_code == 200
    assert remote.post(f"{at}/resume", headers=carol, json={}).status_code == 404
    # Paused, she is told no more than anybody it is shared with: nothing is posted.
    posted = remote.post(f"{at}/messages", headers=carol, json={"text": "Carol"})
    assert posted.status_code == 404


def test_the_level_is_what_the_platform_says_and_nothing_else() -> None:
    asked: List[str] = []
    answers: List[Any] = []

    async def ask(path: str, bearer: str, params: Any = None) -> Any:
        asked.append(path)
        return answers[-1]

    shared.use_shared_asker(ask)
    try:
        for level in (shared.READ, shared.WRITE):
            answers.append(
                {"standing": "shared", "shared_by_uid": "bob", "level": level}
            )
            shared.forget_shared()
            share = asyncio.run(shared.share_of(ADDRESS, "carol", "t"))
            assert share == shared.Share("bob", level)
            assert share is not None and share.writes is (level == shared.WRITE)
            assert shared.remembered_share(ADDRESS, "carol") == share
        # A listing's rows are remembered at their level; one with none is left out.
        answers.append(
            {
                "sessions": [
                    {
                        "uid": "S1",
                        "address": "A:S1",
                        "shared_by_uid": "bob",
                        "shared_level": "view",
                    },
                    {
                        "uid": "S2",
                        "address": "A:S2",
                        "shared_by_uid": "bob",
                        "shared_level": "execute",
                    },
                    {"uid": "S3", "address": "A:S3", "shared_by_uid": "bob"},
                    {
                        "uid": "S4",
                        "address": "A:S4",
                        "shared_by_uid": "bob",
                        "shared_level": "update",
                    },
                ]
            }
        )
        shared.forget_shared()
        rows = asyncio.run(shared.shared_rows("A", "carol", "t"))
        assert [row["uid"] for row in rows] == ["S1", "S2"]
        assert shared.remembered_share("A:S1", "carol") == shared.Share("bob", "view")
        assert shared.remembered_share("A:S2", "carol") == BOBS
        assert shared.remembered_share("A:S3", "carol") is None
        assert shared.remembered_share("A:S4", "carol") is None
    finally:
        shared.use_shared_asker(None)


# --- what the platform's answers are remembered as -----------------------------


class _Answer:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def _ai_agents(monkeypatch: pytest.MonkeyPatch, answer: Any) -> List[str]:
    """The ai-agents service, as `shared._ask` calls it on a runtime on Datalayer: what
    it answers (an `_Answer`, or an exception raised), and the urls asked.
    """
    import httpx

    from agent_runtimes.sessions import agents as session_agents
    from agent_runtimes.sessions.addresses import CLOUD

    asked: List[str] = []

    class Client:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "Client":
            return self

        async def __aexit__(self, *exc: Any) -> None:
            return None

        async def get(self, url: str, **kwargs: Any) -> Any:
            asked.append(url)
            assert kwargs["headers"] == {"Authorization": "Bearer carol-token"}
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(shared, "_ai_agents_url", lambda: "https://ai-agents.test")
    monkeypatch.setattr(session_agents, "runtime_locality", lambda: CLOUD)
    shared.use_shared_asker(None)
    return asked


ADDRESS = "01JAGENT0000000000000000AA:01JSESS00000000000000000AA"

#: What a session Bob shared to be written in gives.
BOBS = shared.Share("bob", shared.WRITE)


def test_ai_agents_not_answering_shares_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    for answer in (
        httpx.ReadTimeout("too slow"),
        httpx.ConnectError("gone"),
        _Answer(500, {"standing": "shared"}),
        _Answer(404, {"detail": "No such session."}),
        _Answer(200, ValueError("not JSON")),
    ):
        asked = _ai_agents(monkeypatch, answer)
        assert asyncio.run(shared._ask("/x/sharing/mine", "carol-token")) is None
        assert asked == [f"https://ai-agents.test{shared.SESSIONS_PATH}/x/sharing/mine"]
        assert asyncio.run(shared.share_of(ADDRESS, "carol", "carol-token")) is None
    # A standing that is not `shared`, or an answer that is no object: nothing.
    for body in (
        {"standing": "opener", "shared_by_uid": "bob"},
        {"standing": "owner"},
        {"standing": "SHARED"},
        {"standing": True, "shared_by_uid": "bob"},
        # Shared, at a level that is none: nothing (fail closed).
        {"standing": "shared", "shared_by_uid": "bob"},
        {"standing": "shared", "shared_by_uid": "bob", "level": ""},
        {"standing": "shared", "shared_by_uid": "bob", "level": "update"},
        {"standing": "shared", "shared_by_uid": "bob", "level": "EXECUTE"},
        {"standing": "shared", "shared_by_uid": "bob", "level": True},
        {},
        ["shared"],
        "shared",
    ):
        _ai_agents(monkeypatch, _Answer(200, body))
        assert asyncio.run(shared.share_of(ADDRESS, "carol", "carol-token")) is None
    _ai_agents(
        monkeypatch,
        _Answer(
            200, {"standing": "shared", "shared_by_uid": "bob", "level": "execute"}
        ),
    )
    assert asyncio.run(shared.share_of(ADDRESS, "carol", "carol-token")) == BOBS
    # Nobody, no token, a machine of one's own: not asked.
    asked = _ai_agents(monkeypatch, _Answer(200, {"standing": "shared"}))
    assert asyncio.run(shared.share_of(ADDRESS, "", "carol-token")) is None
    assert asyncio.run(shared.share_of(ADDRESS, "dave", "")) is None
    assert asyncio.run(shared._ask("/x/sharing/mine", "")) is None
    from agent_runtimes.sessions import agents as session_agents

    monkeypatch.setattr(session_agents, "runtime_locality", lambda: "local")
    assert asyncio.run(shared._ask("/x/sharing/mine", "carol-token")) is None
    assert asked == []


def test_an_answer_is_remembered_a_minute_and_no_longer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [1000.0]
    monkeypatch.setattr(shared.time, "monotonic", lambda: now[0])
    answers: List[Any] = [
        {"standing": "shared", "shared_by_uid": "bob", "level": "execute"}
    ]
    asked: List[str] = []

    async def ask(path: str, bearer: str, params: Any = None) -> Any:
        asked.append(path)
        return answers[-1]

    shared.use_shared_asker(ask)
    try:
        assert asyncio.run(shared.share_of(ADDRESS, "carol", "t")) == BOBS
        # Unshared at once, remembered still: one call a minute.
        answers.append(None)
        now[0] += shared.REMEMBERED_SECONDS - 1
        assert asyncio.run(shared.share_of(ADDRESS.lower(), "carol", "t")) == BOBS
        assert shared.remembered_share(ADDRESS, "carol") == BOBS
        assert len(asked) == 1
        now[0] += 1
        assert shared.remembered_share(ADDRESS, "carol") is None
        assert asyncio.run(shared.share_of(ADDRESS, "carol", "t")) is None
        assert len(asked) == 2
        # A refusal is remembered as long.
        answers.append(
            {"standing": "shared", "shared_by_uid": "bob", "level": "execute"}
        )
        assert asyncio.run(shared.share_of(ADDRESS, "carol", "t")) is None
        now[0] += shared.REMEMBERED_SECONDS
        assert asyncio.run(shared.share_of(ADDRESS, "carol", "t")) == BOBS
    finally:
        shared.use_shared_asker(None)


def test_what_is_remembered_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(shared.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(shared, "MAX_REMEMBERED", 5)

    async def nothing(path: str, bearer: str, params: Any = None) -> Any:
        return None

    shared.use_shared_asker(nothing)
    try:
        # Addresses nobody holds, from one caller: never more than the cap.
        for index in range(20):
            now[0] += 1
            asyncio.run(shared.share_of(f"A:{index:026d}", "mallory", "t"))
            assert len(shared._STANDINGS) <= 5
        assert [address for address, _ in shared._STANDINGS] == [
            f"A:{index:026d}" for index in range(15, 20)
        ]
        # The expired ones go at the next answer kept.
        now[0] += shared.REMEMBERED_SECONDS
        asyncio.run(shared.share_of("A:LAST", "mallory", "t"))
        assert list(shared._STANDINGS) == [("A:LAST", "mallory")]
    finally:
        shared.use_shared_asker(None)


# --- the principal's token, renewed for the session shared with them -----------


def test_the_principals_token_is_asked_for_naming_the_session_they_post_in(
    platform: Platform,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """The agent's own sharing does not name Carol: asked with her token
    alone, ai-agents gives its runtime no principal's token and her turn
    dies when the one held runs out. It is asked naming the session."""
    from agent_runtimes.agents import principal
    from agent_runtimes.tests.test_app_sessions import principal_token_of

    asked: List[Tuple[str, str, str]] = []

    async def token(deployment: str, bearer: str) -> Dict[str, Any]:
        named = principal.POSTED_SESSION.get()
        asked.append((deployment, bearer, named))
        if bearer == "carol" and not named:
            raise principal.PrincipalTokenMissing("Notes is not shared with you.")
        return {
            "access_token": principal_token_of("ada"),
            "expires_in": 0,
            "principal_uid": "principal-7",
        }

    at = _shared_with_carol(remote, platform, "own-bob")
    address = f"{agent_uid_of('notes-assistant')}:{uid('own-bob')}"
    principal.use_asker(token)
    # The token held has run out: every request asks again.
    principal.give_principal_token(
        DEPLOYMENT, principal_token_of("ada"), expires_in=0, principal_uid="principal-7"
    )
    events_of(remote.post(f"{at}/messages", headers=as_("carol"), json={"text": "Hi"}))
    assert (DEPLOYMENT, "carol", address) in asked
    assert all(named == address for _, bearer, named in asked if bearer == "carol")
    # Its opener's own request names no session.
    asked.clear()
    events_of(remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Hi"}))
    assert asked and all((bearer, named) == ("bob", "") for _, bearer, named in asked)


def test_ai_agents_is_asked_for_the_principals_token_with_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    from agent_runtimes.agents import egress_principal, principal

    sent: List[Tuple[str, Any]] = []

    class Answer:
        status_code = 200

        def json(self) -> Dict[str, Any]:
            return {"access_token": "t", "expires_in": 60, "principal_uid": "p"}

    class Client:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "Client":
            return self

        async def __aexit__(self, *exc: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> Answer:
            sent.append((url, kwargs.get("params")))
            return Answer()

    async def asked(deployment: str, url: str, ask: Any) -> Any:
        return await ask({})

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr(principal, "_asked_with_proof", asked)
    monkeypatch.setattr(egress_principal, "at_egress", lambda: False)
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "https://ai-agents.test")

    async def ask(session: str) -> None:
        principal.POSTED_SESSION.set(session)
        await principal._ask_ai_agents("dep-1", "carol-token")

    asyncio.run(ask(ADDRESS))
    asyncio.run(ask(""))
    assert [params for _, params in sent] == [{"session": ADDRESS}, None]
    assert all(url.endswith("/deployments/dep-1/principal-token") for url, _ in sent)


# --- acting in the name of who posts, never of who opened it -------------------------


def test_somebody_it_is_shared_with_who_has_not_let_it_act_in_their_name_is_told_so(
    platform: Platform,
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bob let the agent act in his name, Carol did not: her turn in his
    session goes without the servers in each user's name — never reached
    with his token — and both the agent and her stream are told why.
    """
    from types import SimpleNamespace

    from pydantic_ai.toolsets import FunctionToolset

    from agent_runtimes.agents import acting
    from agent_runtimes.agents.principal import principal_uid_of
    from agent_runtimes.mcp import datalayer_gateway, displays
    from agent_runtimes.models.models import remember_agentspec_instance
    from agent_runtimes.tests.test_app_sessions import Said
    from agent_runtimes.tests.test_session_owner_reads import DEPLOYED

    sent: List[str] = []

    def client(headers: Optional[Dict[str, str]] = None, **kwargs: Any) -> Any:
        sent.append(str((headers or {}).get("Authorization")))
        return SimpleNamespace()

    class Gateway(FunctionToolset[Any]):
        """The gateway's toolset, reaching nothing."""

        def __init__(self, url: str, *, id: str, **kwargs: Any) -> None:
            super().__init__(id=id)

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)
    monkeypatch.setattr(displays, "DisplayMCPToolset", Gateway)
    asked: List[Tuple[str, str]] = []

    async def iam(deployment: str, bearer: str) -> Optional[Dict[str, Any]]:
        asked.append((deployment, bearer))
        if bearer == "bob":
            return {"access_token": "bobs-acting-token", "expires_in": 900}
        return None

    told: List[str] = []
    said = Said.said

    def heard(self: Said, messages: List[Any]) -> str:
        told.append(str(getattr(messages[-1], "instructions", None) or ""))
        return said(self, messages)

    monkeypatch.setattr(Said, "said", heard)
    acting.forget_acting()
    acting.use_iam(iam)
    # What the create route remembers of the agent it makes for a deployment.
    remember_agentspec_instance("notes-assistant", DEPLOYED)
    acting.remember_servers_in_users_name(
        "notes-assistant", [SimpleNamespace(server="odoo", acts_as="user")]
    )
    # Carol posts from a terminal, in the session: the hint names its command.
    notice = acting.goes_without_instruction(["odoo"], "cli")
    assert "`agent sessions join <address> --in-my-name`" in notice
    try:
        _open(remote, "own-bob", "bob")
        at = f"{S()}/{uid('own-bob')}"
        # Bob's turn reaches Odoo with the token minted in his name, and is told nothing.
        assert sent == ["Bearer bobs-acting-token"]
        assert asked == [(DEPLOYMENT, "bob")]
        assert told and notice not in told[-1]
        platform.share("own-bob", "bob", "carol")
        events = events_of(
            remote.post(
                f"{at}/messages",
                headers={**as_("carol"), "X-Datalayer-Channel": "cli"},
                json={"text": "Carol joins in"},
            )
        )
        # IAM was asked once more, with her own token: his is never used for her.
        assert asked == [(DEPLOYMENT, "bob"), (DEPLOYMENT, "carol")]
        assert sent == ["Bearer bobs-acting-token"]
        # The agent is told why, and so is her stream.
        assert notice in told[-1]
        assert [
            event["value"]
            for event in events
            if event.get("type") == "CUSTOM"
            and event.get("name") == acting.ACTING_REQUIRED_EVENT
        ] == [
            {
                "deployment_uid": DEPLOYMENT,
                "principal_uid": principal_uid_of(DEPLOYMENT),
                # Whose turn it was: a chat shows its notice to her alone.
                "person_uid": "carol",
                "servers": ["odoo"],
            }
        ]
        # Bob's next turn, within his token's lifetime: IAM is not asked
        # again, and nothing is said of what Carol's went without.
        events = events_of(
            remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Again"})
        )
        assert asked == [(DEPLOYMENT, "bob"), (DEPLOYMENT, "carol")]
        assert sent == ["Bearer bobs-acting-token"] * 2
        assert notice not in told[-1]
        assert not [
            event
            for event in events
            if event.get("name") == acting.ACTING_REQUIRED_EVENT
        ]
    finally:
        acting.use_iam(None)
        acting.forget_acting()
        acting.remember_servers_in_users_name("notes-assistant", None)
        remember_agentspec_instance("notes-assistant", None)
