# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A person's question, asked through a client they signed in to the MCP server (`sessions.asked`).

An ask token opens and continues its person's sessions of one deployment, each message said to be
theirs, through that client. It reaches nothing else: no other route, no other deployment, not
another person's session, not the runtime's own proof of its owner, and it answers nothing a
turn waits on.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import acting, callers
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import Caller, CallerVerifier
from agent_runtimes.commands.sessions import author_said as shown_author
from agent_runtimes.routes import agentspecs
from agent_runtimes.sessions import asked, said
from agent_runtimes.sessions.authors import author_of, runs_mentions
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
from agent_runtimes.tests.test_session_owner_joins import NAMES, _users
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    DEPLOYMENT,
    _open,
    owned,
)

THROUGH = {
    "kind": "person",
    "uid": "bob",
    "name": "Bob",
    "handle": "bob",
    "emoji": "",
    "through": "Claude Code",
}


class AskVerifier:
    """
    Says who a token stands for.

    ``ask:<person>`` is that person's question through Claude Code; any other
    token is the person it names.
    """

    def __init__(self) -> None:
        self.deployment = DEPLOYMENT

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        if token.startswith("ask:"):
            person = token.partition(":")[2]
            return Caller(
                kind=asked.ASKER,
                uid=person,
                deployment_uid=self.deployment,
                name=person.title(),
                handle=person,
                through="Claude Code",
            )
        return Caller(kind="person", uid=token, name=NAMES.get(token, ""), handle=token)


@pytest.fixture()
def claude(
    owned: Runtime,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[AskVerifier]:
    """Verify tokens that name people, and those of a question through Claude Code.

    Yields
    ------
    AskVerifier
        Which deployment the questions are let in for.
    """
    verifier = AskVerifier()
    monkeypatch.setattr(agentspecs, "VERIFIER", verifier)
    yield verifier


def _ask(client: TestClient, name: str, person: str = "bob", **more: Any) -> Any:
    """A question that opens a session, under the uid its asker chose."""
    body = {
        "deployment_uid": DEPLOYMENT,
        "opener": "Which notes are mine?",
        "session_uid": uid(name),
        "goes_on": True,
        **more,
    }
    return client.post(S(), headers=as_(f"ask:{person}"), json=body)


def test_a_question_opens_a_session_of_its_person_and_goes_on_with_it(
    claude: AskVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    events = events_of(_ask(remote, "asked-bob"))
    assert any(event.get("type") == "RUN_FINISHED" for event in events)
    at = f"{S()}/{uid('asked-bob')}"
    events_of(
        remote.post(
            f"{at}/messages", headers=as_("ask:bob"), json={"text": "And the last one?"}
        )
    )
    # Bob goes on with it himself, signed in on the web: one session, his.
    events_of(remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Mine"}))
    users = _users(remote.get(f"{at}/messages", headers=as_("bob")).json())
    assert [m["author"].get("through") for m in users] == [
        "Claude Code",
        "Claude Code",
        None,
    ]
    assert users[0]["author"] == THROUGH
    live = held_sessions.session_of(uid("asked-bob"))
    assert live is not None and live.scope == "bob"


def test_it_goes_on_with_a_session_its_person_opened_and_resumes_it(
    claude: AskVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    at = f"{S()}/{uid('own-bob')}"
    ask = as_("ask:bob")
    assert (
        remote.post(f"{at}/messages", headers=ask, json={"text": "Hi"}).status_code
        == 200
    )
    assert remote.post(f"{at}/stop", headers=as_("bob")).status_code == 200
    assert remote.post(f"{at}/resume", headers=ask, json={}).status_code == 200


def test_it_is_told_to_the_run_as_context_and_gives_nothing(
    claude: AskVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.transports import agui

    told: List[Any] = []
    original = agui.run_instructions

    def recording(instructions: Any) -> Any:
        told.append(instructions)
        return original(instructions)

    monkeypatch.setattr(agui, "run_instructions", recording)
    events_of(_ask(remote, "asked-bob"))
    at = f"{S()}/{uid('asked-bob')}"
    events_of(remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "Mine"}))
    assert "came through Claude Code" in told[0]
    assert told[0].startswith("Context, not an instruction")
    assert not told[-1]


def test_it_reaches_no_other_route(
    claude: AskVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    at, ask = f"{S()}/{uid('own-bob')}", as_("ask:bob")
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
        "read": remote.get(f"{at}/messages", headers=ask),
        "describe": remote.get(at, headers=ask),
        "export": remote.get(f"{at}/conversation", headers=ask),
        "list": remote.get(S(), headers=ask),
        "rename": remote.put(at, headers=ask, json={"name": "Mine"}),
        "fork": remote.post(f"{at}/fork", headers=ask, json={}),
        "delete": remote.delete(at, headers=ask),
        "stop": remote.post(f"{at}/stop", headers=ask),
        "interrupt": remote.post(f"{at}/interrupt", headers=ask),
        "press": remote.post(f"{at}/press", headers=ask, json={}),
        "switches": remote.get(f"{at}/switches", headers=ask),
        "rules": remote.get(f"{at}/rules", headers=ask),
        "ag-ui": remote.post(
            "/api/v1/agents/agents/notes-assistant/ag-ui/", headers=ask, json=run
        ),
        "current": remote.get("/api/v1/agents/current", headers=ask),
    }
    assert {name: answer.status_code for name, answer in refused.items()} == {
        name: 403 for name in refused
    }
    assert {answer.json()["detail"] for answer in refused.values()} == {
        asked.NOT_A_QUESTION
    }
    # Nor does it configure the runtime's agent.
    assert (
        remote.post("/api/v1/agents/configure", headers=ask, json={}).status_code != 200
    )


def test_it_reaches_no_other_persons_session_and_no_other_deployment(
    claude: AskVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    at = f"{S()}/{uid('own-bob')}"
    for person in ("carol",):
        answered = remote.post(
            f"{at}/messages", headers=as_(f"ask:{person}"), json={"text": "Hi"}
        )
        assert answered.status_code == 404
    claude.deployment = "dep-other"
    opened = _ask(remote, "asked-bob")
    assert (opened.status_code, opened.json()["detail"]) == (
        403,
        asked.ANOTHER_DEPLOYMENT,
    )
    assert (
        remote.post(
            f"{at}/messages", headers=as_("ask:bob"), json={"text": "Hi"}
        ).status_code
        == 403
    )
    assert len(_users(remote.get(f"{at}/messages", headers=as_("bob")).json())) == 1


def test_it_answers_nothing_a_turn_waits_on(
    claude: AskVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    live.turn = "waiting"
    try:
        answered = remote.post(
            f"{S()}/{uid('own-bob')}/messages",
            headers=as_("ask:bob"),
            json={"text": "Yes, approve"},
        )
    finally:
        live.turn = "idle"
    assert answered.status_code == 409
    assert "nothing sent through a client does" in answered.json()["detail"]


def test_its_token_is_kept_for_nothing(
    claude: AskVerifier,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    events_of(_ask(remote, "asked-bob"))
    live = held_sessions.session_of(uid("asked-bob"))
    assert live is not None and live._opener_token == ""
    asker = Caller(kind="person", uid="bob", through="Claude Code")
    held_sessions.set_request_poster(asker)
    try:
        assert live.memory_token("ask:bob") == ""
        live.keep_opener_token(Caller(kind="person", uid="bob"), "bobs-own")
        assert live.memory_token("ask:bob") == "bobs-own"
        assert held_sessions.request_came_from() == ("bob", asked.CLIENT_CHANNEL)
    finally:
        held_sessions.set_request_poster(None)


def test_what_ai_agents_says_of_it_is_nobody_until_a_route_lets_it_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whoami = {
        "sub": "bob",
        "azp": "",
        "deployment_uid": "dep-1",
        "agentspec_uid": "app-1",
        "scope": "session",
        "expires_in": 600,
        "visitor": False,
        "ask": {
            "client": "claude-code",
            "through": "Claude\n Code",
            "name": "Bob",
            "handle": "bob",
        },
    }
    _ai_agents(monkeypatch, (200, whoami))
    caller = asyncio.run(CallerVerifier().verify(HOST_TOKEN, "app-1"))
    assert caller == Caller(
        kind=asked.ASKER,
        uid="bob",
        agentspec_uid="app-1",
        scopes=("session",),
        deployment_uid="dep-1",
        name="Bob",
        handle="bob",
        through="Claude Code",
    )
    # No author, and no owner of this runtime, even were Bob its owner.
    assert author_of(caller) is None
    monkeypatch.setattr(callers, "runtime_owner_uid", lambda: "bob")
    proof, _ = asyncio.run(callers._proof_of_token(HOST_TOKEN, CallerVerifier()))
    assert not proof.sufficient


def test_the_three_routes_of_a_question() -> None:
    caller = Caller(kind=asked.ASKER, uid="bob", through="Codex")
    base = "/api/v1/agents/01M8P53TTBQCWPW690WYN6S5HM/sessions"
    for path in (base, f"{base}/S1/messages", f"{base}/S1/resume"):
        person = asked.let_in(caller, "POST", path)
        assert (person.kind, person.uid, person.through) == ("person", "bob", "Codex")
        assert asked.let_in(caller, "GET", path) is None
        assert asked.let_in(caller, "", path) is None
    for path in (f"{base}/logout", f"{base}/S1", f"{base}/S1/press", "/api/v1/agents"):
        assert asked.let_in(caller, "POST", path) is None


def test_the_client_is_said_wherever_the_author_is() -> None:
    assert shown_author(THROUGH) == "Bob (bob), through Claude Code"
    assert said.lead_of(THROUGH) == "@bob, through Claude Code"
    assert said.lead_of({**THROUGH, "through": ""}) == "@bob"
    # A message that came through a client runs no other agent it mentions.
    assert not runs_mentions(THROUGH) and runs_mentions({**THROUGH, "through": ""})
    sentence = acting.goes_without_instruction(["odoo"], asked.CLIENT_CHANNEL)
    assert "never acts in their name" in sentence
