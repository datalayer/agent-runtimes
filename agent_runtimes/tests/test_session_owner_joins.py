# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agent's owner joins every person's session of it, and posts in it.

Each of the person's messages says who posted it (``author``: ``{kind,
uid, name, handle, emoji}``), stamped on the server from the request's caller and
never from what a client said; a message kept before authors were stamped
says ``null``. Listed for the owner, another person's session is
``joinable``; anybody else drives nothing of it, as before. A joined
session stays its opener's in the store.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)

from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import Caller, person_handle
from agent_runtimes.context.usage import serialize_messages
from agent_runtimes.routes import agentspecs
from agent_runtimes.sessions import sessions_of
from agent_runtimes.sessions.authors import (
    author_of,
    posting_as,
    stamp_asked,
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
from agent_runtimes.tests.test_chat_is_a_session import (  # noqa: F401 - fixtures
    AGENT,
    VERCEL,
    _text_of,
    steward,
    web,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    _keep,
    _open,
    owned,
)

NAMES = {"ada": "Ada Lovelace", "bob": "Bob Smith", "carol": "Carol Jones"}
#: The emoji each chose for their profile: Carol chose none.
EMOJIS = {"ada": "🦊", "bob": "🐢", "carol": ""}


def _author(person: str) -> Dict[str, Any]:
    return {
        "kind": "person",
        "uid": person,
        "name": NAMES[person],
        "handle": person,
        "emoji": EMOJIS[person],
    }


class NamingVerifier:
    """Each token is the person it names, with their name, handle and emoji."""

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        return Caller(
            kind="person",
            uid=token,
            name=NAMES.get(token, ""),
            handle=token,
            emoji=EMOJIS.get(token, ""),
        )


@pytest.fixture(autouse=True)
def named(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:  # noqa: F811 - the fixture
    """Verify tokens with the person's name and handle.

    Yields
    ------
    None
        While the test runs.
    """
    monkeypatch.setattr(agentspecs, "VERIFIER", NamingVerifier())
    yield


def _users(thread: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [m for m in thread["messages"] if m["role"] == "user"]


def test_the_owner_posts_in_a_collaborators_session_as_themselves(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    bob = uid("own-bob")
    at = f"{S()}/{bob}"
    posted = remote.post(
        f"{at}/messages", headers=as_("ada"), json={"text": "Ada joins in"}
    )
    events_of(posted)
    thread = remote.get(f"{at}/messages", headers=as_("bob")).json()
    users = _users(thread)
    assert [m["content"].split("\n")[0] for m in users] == [
        "Hello from bob",
        "Ada joins in",
    ]
    assert [m["author"] for m in users] == [_author("bob"), _author("ada")]
    assert [m["name"] for m in users] == ["Bob Smith", "Ada Lovelace"]
    # Assistants carry no author.
    assert all(
        "author" not in m for m in thread["messages"] if m["role"] == "assistant"
    )
    # The owner reads the same, said joinable; the session stays Bob's.
    seen = remote.get(f"{at}/messages", headers=as_("ada")).json()
    assert (seen["owner_uid"], seen["joinable"]) == ("bob", True)
    assert "readonly" not in seen
    assert [m["author"] for m in _users(seen)] == [_author("bob"), _author("ada")]
    live = held_sessions.session_of(bob)
    assert live is not None and live.scope == "bob"
    kept = sessions_of("notes-assistant")
    assert kept is not None
    assert asyncio.run(kept.get(bob)).scope == "bob"
    # Bob goes on in it, as Bob.
    events_of(
        remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Thanks"})
    )
    thread = remote.get(f"{at}/messages", headers=as_("bob")).json()
    assert [m["author"]["uid"] for m in _users(thread)] == ["bob", "ada", "bob"]


def test_a_sessions_export_carries_each_messages_author(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """What a pause or an end writes down (the export the Operator keeps in
    Solr) says who wrote each of the person's messages, as the thread does:
    ``metadata.author`` on its request, by uid; an import keeps it."""
    _open(remote, "own-bob", "bob")
    bob = uid("own-bob")
    events_of(
        remote.post(
            f"{S()}/{bob}/messages", headers=as_("ada"), json={"text": "Ada joins in"}
        )
    )
    kept = sessions_of("notes-assistant")
    assert kept is not None
    exported = asyncio.run(kept.export(bob))
    asked = [
        m
        for m in exported["messages"]
        if m["kind"] == "request"
        and any(p["part_kind"] == "user-prompt" for p in m["parts"])
    ]
    assert [m["metadata"]["author"] for m in asked] == [
        _author("bob"),
        _author("ada"),
    ]
    assert all(
        "author" not in (m.get("metadata") or {})
        for m in exported["messages"]
        if m["kind"] == "response"
    )
    asyncio.run(kept.import_(exported, replace=True))
    again = asyncio.run(kept.export(bob))
    assert [
        m["metadata"]["author"]["uid"]
        for m in again["messages"]
        if m["kind"] == "request"
        and any(p["part_kind"] == "user-prompt" for p in m["parts"])
    ] == ["bob", "ada"]


def test_anybody_but_the_owner_is_refused_another_persons_session(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    at = f"{S()}/{uid('own-bob')}"
    refused = remote.post(f"{at}/messages", headers=as_("carol"), json={"text": "Hi"})
    assert refused.status_code == 404
    assert remote.post(f"{at}/stop", headers=as_("carol")).status_code == 404
    thread = remote.get(f"{at}/messages", headers=as_("bob")).json()
    assert [m["content"].split("\n")[0] for m in _users(thread)] == ["Hello from bob"]


def test_rows_say_joinable_and_never_readonly(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-ada", "ada")
    _open(remote, "own-bob", "bob")
    _keep("kept-carol", "carol")
    rows = {
        row["session_uid"]: row
        for row in remote.get(f"{S()}?everyone=true", headers=as_("ada")).json()[
            "sessions"
        ]
    }
    said = {
        name: (rows[uid(name)]["yours"], rows[uid(name)]["joinable"])
        for name in ("own-ada", "own-bob", "kept-carol")
    }
    assert said == {
        "own-ada": (True, False),
        "own-bob": (False, True),
        "kept-carol": (False, True),
    }
    assert all("readonly" not in row for row in rows.values())
    one = remote.get(f"{S()}/{uid('own-bob')}", headers=as_("ada")).json()
    assert (one["joinable"], one["owner_uid"]) == (True, "bob")
    assert "readonly" not in one


def test_a_message_kept_before_authors_says_none(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _keep("kept-carol", "carol")
    kept = sessions_of("notes-assistant")
    assert kept is not None
    carol = uid("kept-carol")

    async def said_before() -> None:
        conversation = await kept.conversation(carol)
        conversation.messages.extend(
            [
                ModelRequest(
                    parts=[UserPromptPart("Old words")], metadata={"id": "u0"}
                ),
                ModelResponse(parts=[TextPart("Old answer")], metadata={"id": "a0"}),
            ]
        )
        await kept.save(conversation)

    asyncio.run(said_before())
    thread = remote.get(f"{S()}/{carol}/messages", headers=as_("ada")).json()
    [user] = _users(thread)
    assert user["content"] == "Old words"
    assert user["author"] is None and "name" not in user


def test_a_vercel_chat_is_stamped_with_its_poster_whatever_it_says(
    steward: Any,  # noqa: F811 - the fixture
    web: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Bob opens it while the runtime is assigned to nobody (a runtime of
    # Bob's own machine); once it is Ada's, only she opens one of her own.
    monkeypatch.delenv("DATALAYER_USER_UID", raising=False)
    chat = uid("vercel-joined")
    forged = {"kind": "person", "uid": "mallory", "name": "Mallory", "handle": None}

    def post(person: str, said: List[str], answers: List[str]) -> str:
        messages: List[Dict[str, Any]] = []
        for index, text in enumerate(said):
            messages.append(
                {
                    "id": f"u{index}",
                    "role": "user",
                    "parts": [{"type": "text", "text": text}],
                    "metadata": {"author": forged},
                }
            )
            if index < len(answers):
                messages.append(
                    {
                        "id": f"a{index}",
                        "role": "assistant",
                        "parts": [{"type": "text", "text": answers[index]}],
                    }
                )
        return _text_of(
            web.post(
                VERCEL,
                headers=as_(person),
                json={
                    "id": chat,
                    "trigger": "submit-message",
                    "sdkVersion": 6,
                    "messages": messages,
                },
            )
        )

    first = post("bob", ["Bob asks"], [])
    monkeypatch.setenv("DATALAYER_USER_UID", "ada")
    # Not held any more: the owner holds it again as Bob's, and posts in it.
    held_sessions._SESSIONS.pop(chat, None)
    post("ada", ["Bob asks", "Ada asks"], [first])
    monkeypatch.delenv("DATALAYER_USER_UID", raising=False)
    thread = web.get(f"{S(AGENT)}/{chat}/messages", headers=as_("bob")).json()
    monkeypatch.setenv("DATALAYER_USER_UID", "ada")
    assert [m["author"] for m in _users(thread)] == [_author("bob"), _author("ada")]
    # Ada's turn over Vercel AI is told to whoever else is connected too.
    adas = [op for op in _said(chat) if op.body["by"] == "ada"]
    assert [op.body["said"]["role"] for op in adas][:1] == ["user"]
    assert adas[0].body["said"]["author"] == _author("ada")
    assert "assistant" in {op.body["said"]["role"] for op in adas}
    kept = sessions_of(AGENT)
    assert kept is not None
    assert asyncio.run(kept.get(chat)).scope == "bob"
    # Somebody not the agent's owner is refused it.
    refused = web.post(
        VERCEL,
        headers=as_("carol"),
        json={
            "id": chat,
            "trigger": "submit-message",
            "sdkVersion": 6,
            "messages": [
                {"id": "c0", "role": "user", "parts": [{"type": "text", "text": "Hi"}]}
            ],
        },
    )
    assert refused.status_code in (403, 404, 409)


def test_authors_are_stamped_inside_a_turn_alone() -> None:
    asked = ModelRequest(
        parts=[UserPromptPart("Hi")], metadata={"id": "u1", "author": {"uid": "x"}}
    )
    answered = ModelResponse(parts=[TextPart("Hello")], metadata={"id": "a1"})
    stamp_asked([asked, answered])
    assert asked.metadata == {"id": "u1", "author": {"uid": "x"}}
    with posting_as(author_of(Caller(kind="person", uid="ada", name="Ada"))):
        stamp_asked([asked, answered])
    assert asked.metadata == {
        "id": "u1",
        "author": {
            "kind": "person",
            "uid": "ada",
            "name": "Ada",
            "handle": None,
            "emoji": "",
        },
    }
    assert answered.metadata == {"id": "a1"}
    # A caller stamped none takes away what a client said.
    with posting_as(author_of(Caller(kind="visitor", uid="v"))):
        stamp_asked([asked])
    assert asked.metadata == {"id": "u1"}
    # What the agent's context snapshot is built from says it too.
    with posting_as(_author("ada")):
        stamp_asked([asked])
    [serialized] = serialize_messages([asked])
    assert serialized["author"] == _author("ada")


def test_a_persons_handle_is_read_from_their_token() -> None:
    assert person_handle({"user": {"handle": "ada"}}) == "ada"
    assert person_handle({"user": {}}) == ""
    assert person_handle({}) == ""


def test_an_import_keeps_only_the_authors_its_importer_may_vouch_for() -> None:
    """A person's import keeps their own authors alone; the platform keeps all."""
    from agent_runtimes.agents.callers import Caller
    from agent_runtimes.sessions.authors import authors_imported

    def asked(uid: str) -> Dict[str, Any]:
        author = {"kind": "person", "uid": uid, "name": uid, "handle": None}
        return {"kind": "request", "parts": [], "metadata": {"author": author, "x": 1}}

    messages = [asked("ada"), asked("bob"), {"kind": "response", "parts": []}]
    ada = authors_imported(messages, Caller(kind="person", uid="ada"))
    assert [(m.get("metadata") or {}).get("author", {}).get("uid") for m in ada] == [
        "ada",
        None,
        None,
    ]
    # Whatever else the metadata says stays.
    assert ada[1]["metadata"] == {"x": 1}
    visitor = authors_imported(messages, Caller(kind="visitor"))
    assert all("author" not in (m.get("metadata") or {}) for m in visitor)
    assert authors_imported(messages, Caller(kind="local")) == messages


def test_a_codes_questions_answered_say_who_answered_after_the_opener(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """A session whose code asks as it starts: the opener is the person's
    first words, before what the code asks; each answer is stamped with
    whoever posted it, though it reaches a turn that was not their request's."""
    from agentspecs.agents import dump_agent
    from agentspecs.agents import get_agent as spec_of

    runtime.make(
        "customer-interview",
        dump_agent(spec_of("customer-interview")),
        {"agentspec_uid": "app-ci", "version": 1, "purpose": "test"},
    )
    at = f"{S('customer-interview')}/{uid('interview-authors')}"
    events_of(
        remote.post(
            S("customer-interview"),
            headers=as_("ada"),
            json={"opener": "Hello", "session_uid": uid("interview-authors")},
        )
    )
    for answer in ("Yes", "Why people leave after the trial."):
        events_of(
            remote.post(f"{at}/messages", headers=as_("ada"), json={"text": answer})
        )
    thread = remote.get(f"{at}/messages", headers=as_("ada")).json()
    users = _users(thread)
    assert [m["content"] for m in users] == [
        "Hello",
        "Yes",
        "Why people leave after the trial.",
    ]
    assert [m["author"] for m in users] == [_author("ada")] * 3


def _said(scope: str) -> List[Any]:
    """The said ops the session told everybody connected, in order."""
    return [
        frame.op
        for frame in held_sessions.UI_HUB.ops(scope)
        if frame.op.op == "meta" and held_sessions.SAID_KEY in frame.op.body
    ]


def test_what_a_turn_said_is_told_to_everybody_connected_with_its_author(
    owned: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """The run stream reaches only who posted the turn: as it ends, each
    message it added is told on the session's ui socket — the person's with
    its author, emoji and all, and the agent's answer — each ``by`` the
    turn's poster, each once, under its id in the thread."""
    _open(remote, "said-bob", "bob")
    bob = uid("said-bob")
    opened = _said(bob)
    assert opened and {op.body["by"] for op in opened} == {"bob"}
    assert opened[0].body["said"]["role"] == "user"
    assert opened[0].body["said"]["author"] == _author("bob")
    at = f"{S()}/{bob}"
    events_of(
        remote.post(f"{at}/messages", headers=as_("ada"), json={"text": "Ada joins in"})
    )
    told = _said(bob)[len(opened) :]
    asked, *answered = told
    assert asked.body["said"]["content"].split("\n")[0] == "Ada joins in"
    assert asked.body["said"]["author"] == _author("ada")
    assert asked.body["said"]["author"]["emoji"] == "🦊"
    assert {op.body["by"] for op in told} == {"ada"}
    assert answered and {op.body["said"]["role"] for op in answered} == {"assistant"}
    assert all("author" not in op.body["said"] for op in answered)
    # Each op is named by its message, said once, as the thread says them.
    thread = remote.get(f"{at}/messages", headers=as_("bob")).json()
    assert [op.id for op in _said(bob)] == [m["id"] for m in thread["messages"]]
    assert all(op.id == op.body["said"]["id"] for op in _said(bob))
