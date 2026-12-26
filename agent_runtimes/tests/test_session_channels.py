# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A place a session declared posts in it, and does nothing else.

A channel token (`sessions.channels`) names no person: the one session it
posts in, and who wrote in the place. Its messages enter that session as
turns, each stamped *<name> in Slack channel #<place>*; it reaches no other
route and no other session, resumes nothing, answers nothing another
person's turn asks, and its turns read and write nothing of the opener's
memory.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import callers
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import Caller, CallerVerifier
from agent_runtimes.routes import agentspecs
from agent_runtimes.sessions import agent_uid_of, channels, said, sessions_of
from agent_runtimes.sessions.authors import author_of, authors_imported
from agent_runtimes.tests.test_app_host_sessions import (  # noqa: F401 - helpers
    HOST_TOKEN,
    _ai_agents,
)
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
    NAMES,
    _author,
    _users,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    DEPLOYMENT,
    _open,
    owned,
)

GENERAL = ("slack", "Slack", "channel", "general", "#")


class ChannelVerifier:
    """A token ``slack:<name>`` is who wrote in #general, for the session
    `declared`; any other token is the person it names.
    """

    def __init__(self) -> None:
        #: The address of the session that declared the channel.
        self.declared = ""
        self.deployment = DEPLOYMENT

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        if token.startswith("slack:"):
            name = token.partition(":")[2]
            return Caller(
                kind="channel",
                uid=f"channel:{name.lower()}",
                visit="inst-1",
                deployment_uid=self.deployment,
                name=name,
                session=self.declared,
                channel=GENERAL,
            )
        return Caller(kind="person", uid=token, name=NAMES.get(token, ""), handle=token)


@pytest.fixture()
def slack(
    owned: Runtime,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[ChannelVerifier]:
    """Verify tokens that name people, and those of a Slack channel.

    Yields
    ------
    ChannelVerifier
        Which session declared the channel.
    """
    verifier = ChannelVerifier()
    monkeypatch.setattr(agentspecs, "VERIFIER", verifier)
    yield verifier


def _declared(client: TestClient, verifier: ChannelVerifier, name: str) -> str:
    """Open Bob's session ``name``, which declared the channel: its route."""
    _open(client, name, "bob")
    verifier.declared = f"{agent_uid_of('notes-assistant')}:{uid(name)}"
    return f"{S()}/{uid(name)}"


ANN = {
    "kind": "channel",
    "uid": "channel:ann",
    "name": "Ann",
    "handle": None,
    "emoji": "",
    "channel": {
        "kind": "slack",
        "label": "Slack",
        "place": "channel",
        "name": "general",
        "sigil": "#",
    },
}


def test_a_message_from_the_channel_is_a_turn_known_by_who_wrote_it_and_where(
    slack: ChannelVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _declared(remote, slack, "own-bob")
    posted = remote.post(
        f"{at}/messages",
        headers=as_("slack:Ann"),
        json={"text": "Where is my order?", "external_event_id": "Ev1"},
    )
    events = events_of(posted)
    assert any(event.get("type") == "RUN_FINISHED" for event in events)
    users = _users(remote.get(f"{at}/messages", headers=as_("bob")).json())
    assert [m["content"].split("\n")[0] for m in users] == [
        "Hello from bob",
        "Where is my order?",
    ]
    assert [m["author"]["kind"] for m in users] == ["person", "channel"]
    assert users[1]["author"] == ANN
    assert channels.said_by(users[1]["author"]) == "Ann in Slack channel #general"
    assert said.lead_of(users[1]["author"]) == "Ann in Slack channel #general"
    # A redelivery of the same Slack event runs nothing again.
    events_of(
        remote.post(
            f"{at}/messages",
            headers=as_("slack:Ann"),
            json={"text": "Where is my order?", "external_event_id": "Ev1"},
        )
    )
    assert len(_users(remote.get(f"{at}/messages", headers=as_("bob")).json())) == 2
    # The session stays Bob's: in the store, and in its export.
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None and live.scope == "bob"
    kept = sessions_of("notes-assistant")
    assert kept is not None and asyncio.run(kept.get(uid("own-bob"))).scope == "bob"
    exported = remote.get(f"{at}/conversation", headers=as_("bob")).json()
    authors = [
        (m.get("metadata") or {}).get("author")
        for m in exported["messages"]
        if (m.get("metadata") or {}).get("author")
    ]
    assert authors[-1] == ANN


def test_a_client_never_says_a_channels_author_itself(
    slack: ChannelVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """The author is the token's, never the body's; an export edited by hand
    keeps no channel author for a person who imports it."""
    assert author_of(Caller(kind="host", uid="alice")) is None
    assert author_of(Caller(kind="visitor", uid="v")) is None
    edited = [{"kind": "request", "parts": [], "metadata": {"author": ANN}}]
    kept = authors_imported(edited, Caller(kind="person", uid="carol"))
    assert kept == [{"kind": "request", "parts": [], "metadata": {}}]
    assert channels.said_by({"kind": "person", "name": "Ann"}) == ""
    assert channels.said_by(None) == ""


def test_a_channel_reaches_the_one_session_that_declared_it(
    slack: ChannelVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _declared(remote, slack, "own-bob")
    _open(remote, "other-bob", "bob")
    other = f"{S()}/{uid('other-bob')}"
    ann = as_("slack:Ann")
    refused = remote.post(f"{other}/messages", headers=ann, json={"text": "Hi"})
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        channels.NOT_ITS_SESSION,
    )
    assert len(_users(remote.get(f"{other}/messages", headers=as_("bob")).json())) == 1
    # A token whose session is of another deployment posts in nothing here.
    slack.deployment = "dep-other"
    assert (
        remote.post(f"{at}/messages", headers=ann, json={"text": "Hi"}).status_code
        == 404
    )
    slack.deployment = DEPLOYMENT
    # A token that names no session reaches nothing.
    slack.declared = ""
    assert (
        remote.post(f"{at}/messages", headers=ann, json={"text": "Hi"}).status_code
        == 403
    )
    assert len(_users(remote.get(f"{at}/messages", headers=as_("bob")).json())) == 1


def test_a_channel_does_nothing_but_post_messages(
    slack: ChannelVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _declared(remote, slack, "own-bob")
    ann = as_("slack:Ann")
    run: Dict[str, Any] = {
        "threadId": uid("own-bob"),
        "runId": "run-1",
        "state": None,
        "messages": [{"id": "m9", "role": "user", "content": "Two"}],
        "tools": [],
        "context": [],
        "forwardedProps": {},
    }
    refused = {
        "read": remote.get(f"{at}/messages", headers=ann),
        "describe": remote.get(at, headers=ann),
        "export": remote.get(f"{at}/conversation", headers=ann),
        "list": remote.get(S(), headers=ann),
        "open": remote.post(
            S(), headers=ann, json={"deployment_uid": DEPLOYMENT, "opener": "Hi"}
        ),
        "rename": remote.put(at, headers=ann, json={"title": "Mine"}),
        "fork": remote.post(f"{at}/fork", headers=ann, json={}),
        "delete": remote.delete(at, headers=ann),
        "stop": remote.post(f"{at}/stop", headers=ann),
        "resume": remote.post(f"{at}/resume", headers=ann, json={}),
        "interrupt": remote.post(f"{at}/interrupt", headers=ann),
        "press": remote.post(f"{at}/press", headers=ann, json={}),
        "switches": remote.get(f"{at}/switches", headers=ann),
        "rules": remote.get(f"{at}/rules", headers=ann),
        "ag-ui": remote.post(
            "/api/v1/agents/agents/notes-assistant/ag-ui/", headers=ann, json=run
        ),
        "current": remote.get("/api/v1/agents/current", headers=ann),
        "feedback": remote.post(
            "/api/v1/agents/feedback",
            headers=ann,
            json={"session": uid("own-bob"), "liked": True},
        ),
    }
    assert {name: answer.status_code for name, answer in refused.items()} == {
        name: 403 for name in refused
    }
    assert {answer.json()["detail"] for answer in refused.values()} == {
        channels.NOT_ITS_SESSION
    }
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None and (live.state, live.scope) == ("open", "bob")
    assert len(_users(remote.get(f"{at}/messages", headers=as_("bob")).json())) == 1


def test_a_paused_session_is_never_resumed_nor_posted_in_from_a_channel(
    slack: ChannelVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _declared(remote, slack, "own-bob")
    assert remote.post(f"{at}/stop", headers=as_("bob")).status_code == 200
    ann = as_("slack:Ann")
    assert (
        remote.post(f"{at}/messages", headers=ann, json={"text": "Hi"}).status_code
        == 404
    )
    assert remote.post(f"{at}/resume", headers=ann, json={}).status_code == 403
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None and live.state == "paused"
    # Its person resumes it, and the channel posts again.
    assert remote.post(f"{at}/resume", headers=as_("bob"), json={}).status_code == 200
    events_of(remote.post(f"{at}/messages", headers=ann, json={"text": "Hi"}))
    assert len(_users(remote.get(f"{at}/messages", headers=as_("bob")).json())) == 2


def test_a_channel_answers_only_what_a_turn_of_its_own_writer_asks(
    slack: ChannelVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _declared(remote, slack, "own-bob")
    ann = Caller(kind="channel", uid="channel:ann", name="Ann", channel=GENERAL)
    ben = Caller(kind="channel", uid="channel:ben", name="Ben", channel=GENERAL)
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    # A channel is never the agent's owner who joined: only ever a guest.
    live.joined_by(ann)
    assert not live.shared_with(ann) and not live.may_answer(ann)
    live.joined_by(ann, shared=True)
    assert live.shared_with(ann) and not live.answers_to(ann)
    # Bob's turn waits on a question, or on an approval.
    live.turn = "waiting"
    try:
        assert not live.may_answer(ann) and not live.pressed_by(ann)
        answered = remote.post(
            f"{at}/messages", headers=as_("slack:Ann"), json={"text": "Yes, approve"}
        )
        assert (answered.status_code, answered.json()["detail"]) == (
            403,
            held_sessions.NOT_YOURS_TO_ANSWER,
        )
        # What Ann's own turn asks is Ann's to answer, and not Ben's.
        live._turn_poster_uid = "channel:ann"
        assert live.may_answer(ann) and not live.may_answer(ben)
        refused = remote.post(
            f"{at}/messages", headers=as_("slack:Ben"), json={"text": "Yes"}
        )
        assert refused.status_code == 403
    finally:
        live.turn = "idle"
    assert len(_users(remote.get(f"{at}/messages", headers=as_("bob")).json())) == 1


def test_a_turn_from_a_channel_remembers_nothing_and_recalls_nothing(
    slack: ChannelVerifier,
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
    at = _declared(remote, slack, "own-bob")
    assert asked[-1] == ("bob", "bob")
    events_of(
        remote.post(
            f"{at}/messages", headers=as_("slack:Ann"), json={"text": "Remember me"}
        )
    )
    whose, token = asked[-1]
    assert whose == "bob" and isinstance(token, app_memories.Withheld)
    assert token == app_memories.SHARED_TURN and token not in ("bob", "slack:Ann")
    # Bob's own turn after hers remembers as his.
    events_of(remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Hi"}))
    assert asked[-1] == ("bob", "bob")
    # Never the opener's kept token, even were it no guest.
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    stranger = Caller(kind="channel", uid="channel:zed", name="Zed")
    held_sessions.set_request_poster(stranger)
    try:
        assert isinstance(live.memory_token("slack:Zed"), app_memories.Withheld)
    finally:
        held_sessions.set_request_poster(None)


def test_the_one_route_a_channel_token_reaches() -> None:
    address = "01M8P53TTBQCWPW690WYN6S5HM:01M8NTK3FQCP9VVBF92A2ZXVAH"
    caller = Caller(kind="channel", uid="channel:ann", session=address)
    base = "/api/v1/agents/01M8P53TTBQCWPW690WYN6S5HM/sessions"
    own = f"{base}/01M8NTK3FQCP9VVBF92A2ZXVAH"
    assert channels.reaches(caller, "POST", f"{own}/messages")
    assert channels.reaches(caller, "post", f"{own.lower()}/messages/")
    for method, path in (
        ("GET", f"{own}/messages"),
        ("", f"{own}/messages"),
        ("POST", f"{own}/resume"),
        ("POST", f"{own}/messages/extra"),
        ("POST", f"{base}/01M8NTK3FQCP9VVBF92A2ZXVAJ/messages"),
        ("POST", base),
        ("POST", "/api/v1/agents/agents/notes/ag-ui/"),
    ):
        assert not channels.reaches(caller, method, path), (method, path)
    assert not channels.reaches(Caller(kind="channel"), "POST", f"{own}/messages")
    assert channels.posts_in(caller, address.lower())
    assert not channels.posts_in(Caller(kind="person", uid="bob"), address)


def test_a_channel_token_is_what_ai_agents_says_it_stands_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whoami = {
        "sub": "channel:9f8e",
        "azp": "inst-1",
        "deployment_uid": "dep-1",
        "agentspec_uid": "app-1",
        "scope": "session",
        "expires_in": 600,
        "visitor": False,
        "channel": {
            "kind": "slack",
            "label": "Slack",
            "place": "channel",
            "sigil": "#",
            "id": "C0GENERAL",
            "name": "general",
            "session": "01m8p53ttbqcwpw690wyn6s5hm:01m8ntk3fqcp9vvbf92a2zxvah",
            "author": "Ann\n  Lee",
        },
    }
    _ai_agents(monkeypatch, (200, whoami))
    caller = asyncio.run(CallerVerifier().verify(HOST_TOKEN, "app-1"))
    assert caller == Caller(
        kind="channel",
        uid="channel:9f8e",
        agentspec_uid="app-1",
        visit="inst-1",
        scopes=("session",),
        deployment_uid="dep-1",
        name="Ann Lee",
        session="01M8P53TTBQCWPW690WYN6S5HM:01M8NTK3FQCP9VVBF92A2ZXVAH",
        channel=GENERAL,
    )
    assert author_of(caller) == {**ANN, "uid": "channel:9f8e", "name": "Ann Lee"}
    # A channel that names no session is nobody: its token is refused (401).
    assert channels.channel_caller({"channel": {"kind": "slack"}}) is None
    assert channels.channel_caller({"channel": {"session": "A:B"}}) is None
    assert channels.channel_caller({"sub": "alice"}) is None
    # Removed from its session, or its workspace uninstalled, ai-agents refuses
    # the token and the runtime with it, within a minute at most.
    assert callers.HOST_CACHE_SECONDS <= 60


def test_a_channel_token_that_names_no_session_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents.callers import CallerRefused

    said_of_it = {
        "sub": "channel:9f8e",
        "azp": "inst-1",
        "deployment_uid": "dep-1",
        "expires_in": 600,
        "channel": {"kind": "slack", "name": "general"},
    }
    _ai_agents(monkeypatch, (200, said_of_it))
    with pytest.raises(CallerRefused) as refused:
        asyncio.run(CallerVerifier().verify(HOST_TOKEN, "app-1"))
    assert refused.value.status == 401


def test_a_turn_from_a_channel_asks_nobody_for_an_approval() -> None:
    """A call that waits for a person is not made, in a sentence, and no
    approval is asked for; what the rules do without asking is done, and a
    person's own turn is asked as ever."""
    from agent_runtimes.agents.rules import ASK_FIRST, DO_IT
    from agent_runtimes.sessions.authors import posting_as

    ann = {
        "kind": "channel",
        "uid": "channel:abc",
        "name": "Ann",
        "handle": None,
        "emoji": "",
        "channel": {
            "kind": "slack",
            "label": "Slack",
            "place": "channel",
            "name": "C0GENERAL",
            "sigil": "",
        },
    }
    bob = {"kind": "person", "uid": "bob", "name": "Bob", "handle": None, "emoji": ""}
    assert channels.channel_refusal("send_mail", ASK_FIRST) == ""
    with posting_as(ann):
        refusal = channels.channel_refusal("send_mail", ASK_FIRST)
        assert refusal.startswith("From a Slack channel nobody is asked: `send_mail`")
        assert "did nothing" in refusal and "in Datalayer" in refusal
        assert channels.channel_refusal("read_file", DO_IT) == ""
    with posting_as(bob):
        assert channels.channel_refusal("send_mail", ASK_FIRST) == ""
    with posting_as(None):
        assert channels.channel_refusal("send_mail", ASK_FIRST) == ""


def test_an_approval_deferred_in_a_channels_turn_is_denied_and_never_created(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guardrail that would ask ai-agents for an approval denies the
    call instead, with the channel's sentence: its manager is never reached."""
    from agent_runtimes.guardrails import tool_approvals
    from agent_runtimes.sessions.authors import posting_as

    class Call:
        tool_name = "send_mail"
        tool_call_id = "call-1"

    class Requests:
        approvals = [Call()]

    capability = tool_approvals.ToolsGuardrailCapability
    resolving = capability.handle_deferred_tool_calls
    one = capability.__new__(capability)

    def never() -> Any:
        raise AssertionError("no approval is asked for a channel's turn")

    monkeypatch.setattr(one, "_get_manager", never, raising=False)
    ann = {
        "kind": "channel",
        "uid": "channel:abc",
        "name": "Ann",
        "channel": {"kind": "slack", "label": "Slack", "place": "channel"},
    }
    with posting_as(ann):
        results = asyncio.run(resolving(one, None, requests=Requests()))
    assert results is not None
    denied = results.approvals["call-1"]
    assert isinstance(denied, tool_approvals.ToolDenied)
    assert "From a Slack channel nobody is asked: `send_mail`" in denied.message
