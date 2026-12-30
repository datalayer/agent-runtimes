# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A team in one session end to end, in process: a person's ``@agent`` in a session, through
ai-agents, back into the session; and an agent attached to it.

The runtime app holds Bob's session S of *Notes Assistant*; Ada, the agent's
owner, follows S on its ui socket. ai-agents is a small ASGI app reached
over the runtime's own HTTP calls (``DATALAYER_AI_AGENTS_URL``): its two
mention routes answer as services' ``endpoints/session_mentions.py`` does, the
mentionable list as JSON and the mentions as ``application/x-ndjson``, one
event a line, shaped as ``services/session_mentions._line`` writes them. No
relay hook is set: the runtime's own lister, hand-off and presence run.

Every wait is bounded: a socket read by ``anyio.fail_after`` in the socket's
own loop, a poll by a monotonic deadline, so a hang fails the test.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import anyio
import httpx
import pytest
from agent_teams.mentions import mentionable, relay
from agent_teams.mentions.contract import MENTION_OP, WORKING_OP
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from agent_runtimes.sessions import attached
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    as_,
    remote,
    runtime,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    owned,
)
from agent_runtimes.tests.test_team_attached import (  # noqa: F401 - fixtures
    CLAUDE,
    AttachedVerifier,
    invited,
)
from agent_runtimes.tests.test_team_relay import (
    CRITIC,
    RESEARCHER,
    _agents_said,
    _held,
    _messages,
    _row,
)

#: Where the fake ai-agents is reached.
AI_AGENTS = "http://ai-agents.team.test"
#: An agent Bob may not run: ai-agents refuses it.
KEEPER = "01MKEEPER00000000000000000"
#: The longest one wait of a test lasts, in seconds.
WAIT_S = 20.0


def _line(event: str, agent_uid: str, **said: Any) -> bytes:
    """One event, as services' ``session_mentions._line`` writes it."""
    return (
        json.dumps(
            {"event": event, "agent_uid": agent_uid, **said}, separators=(",", ":")
        )
        + "\n"
    ).encode()


class FakeAiAgents:
    """The mention routes of ai-agents: who Bob may mention, and the mentions run."""

    def __init__(self) -> None:
        self.listed: List[Tuple[str, str]] = []
        self.handed: List[Tuple[str, Dict[str, Any], str]] = []
        #: The row of S's own agent, when ai-agents lists it too.
        self.own: List[Any] = []
        self.answers: Dict[str, Any] = {
            RESEARCHER: "Found it.",
            CRITIC: "Looks fine.",
            KEEPER: (
                "refused",
                "@keeper is not yours to run: ask its owner to share it with you to run.",
            ),
        }
        self.app = FastAPI()
        prefix = "/api/ai-agents/v1/agents/sessions/{address}"

        @self.app.get(f"{prefix}/mentionable")
        async def mentionable_route(address: str, request: Request) -> Dict[str, Any]:
            self.listed.append((address, request.headers.get("authorization", "")))
            return {
                "success": True,
                "agents": [
                    _row(RESEARCHER, "Researcher", "ada", True),
                    _row(CRITIC, "Critic", "zoe", False),
                    _row(KEEPER, "Keeper", "zoe", False),
                    *self.own,
                ],
            }

        @self.app.post(f"{prefix}/mentions")
        async def mentions_route(address: str, request: Request) -> StreamingResponse:
            body = await request.json()
            bearer = request.headers.get("authorization", "")
            self.handed.append((address, body, bearer))
            return StreamingResponse(
                self._events(body), media_type="application/x-ndjson"
            )

    async def _events(self, body: Dict[str, Any]) -> Any:
        for agent_uid in body["mentions"]:
            answer = self.answers[agent_uid]
            if isinstance(answer, tuple):
                yield _line("refused", agent_uid, sentence=answer[1])
                continue
            row = {RESEARCHER: ("Researcher", "ada"), CRITIC: ("Critic", "zoe")}[
                agent_uid
            ]
            yield _line(
                "working",
                agent_uid,
                name=row[0],
                emoji="🔬",
                since="2026-01-01T00:00:00+00:00",
            )
            yield _line(
                "answered",
                agent_uid,
                name=row[0],
                emoji="🔬",
                runs_as={"kind": "user", "handle": row[1]},
                session=f"{agent_uid}:01MANSWERSESS10N0000000000",
                text=answer,
            )


class _Routed(httpx.AsyncBaseTransport):
    """The fake ai-agents for its host; the network for any other."""

    def __init__(self, app: FastAPI) -> None:
        self._fake = httpx.ASGITransport(app=app)
        self._network = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == httpx.URL(AI_AGENTS).host:
            return await self._fake.handle_async_request(request)
        return await self._network.handle_async_request(request)


@pytest.fixture()
def ai_agents(
    invited: AttachedVerifier,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[FakeAiAgents]:
    """The runtime asks the fake ai-agents, with no relay hook set.

    Yields
    ------
    FakeAiAgents
        What it was asked.
    """
    fake = FakeAiAgents()
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AI_AGENTS)
    real = httpx.AsyncClient

    class Client(real):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs.setdefault("transport", _Routed(fake.app))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    relay.forget()
    mentionable.use_lister(None)
    yield fake
    mentionable.forget()
    relay.forget()


# --- bounded socket reads ------------------------------------------------------------------


def _receive(ws: Any) -> Dict[str, Any]:
    """The socket's next frame, or a failure after `WAIT_S`."""

    async def bounded() -> Any:
        with anyio.fail_after(WAIT_S):
            return await ws._send_rx.receive()

    message = ws.portal.call(bounded)
    ws._raise_on_close(message)
    return dict(json.loads(message["text"]))


def _hello(ws: Any, token: str, scope: str) -> Dict[str, Any]:
    ws.send_text(
        json.dumps({"t": "hello", "token": token, "scope": scope, "since": None})
    )
    return _receive(ws)


def _body_on(
    ws: Any, wanted: Callable[[Dict[str, Any]], bool], seen: Optional[List[Any]] = None
) -> Dict[str, Any]:
    """The body of the next op the socket tells that ``wanted`` accepts."""
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        frame = _receive(ws)
        op = frame.get("op") or {}
        body = op.get("body") if frame.get("t") == "op" else None
        if isinstance(body, dict):
            if seen is not None:
                seen.append(body)
            if wanted(body):
                return body
    raise AssertionError("The socket never told it.")


def _working(body: Dict[str, Any]) -> bool:
    return WORKING_OP in body


def _said_by(kind: str) -> Callable[[Dict[str, Any]], bool]:
    def said(body: Dict[str, Any]) -> bool:
        message = body.get("said")
        return (
            isinstance(message, dict)
            and (message.get("author") or {}).get("kind") == kind
        )

    return said


def _settled() -> None:
    """Every relay task done, within `WAIT_S`."""
    deadline = time.monotonic() + WAIT_S
    while relay._TASKS and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not relay._TASKS


# --- the tests ------------------------------------------------------------------------------


def test_a_mention_goes_through_ai_agents_and_everybody_reads_the_answer(
    ai_agents: FakeAiAgents,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    live, at = _held(remote, "e2e-researcher")
    with remote.websocket_connect("/api/v1/agents/ui?channel=web") as ada:
        assert _hello(ada, "ada", live.uid)["t"] == "welcome"
        posted = remote.post(
            f"{at}/messages",
            headers=as_("bob"),
            json={"text": "@researcher what is a monad?"},
        )
        assert posted.status_code == 200, posted.text
        seen: List[Dict[str, Any]] = []
        # Ada, who did not post, sees it at work, then its answer, then done.
        started = _body_on(ada, _working, seen)
        assert started[WORKING_OP]["uid"] == RESEARCHER
        assert started[WORKING_OP]["name"] == "Researcher"
        told = _body_on(ada, _said_by("agent"), seen)
        assert told["by"] == RESEARCHER
        assert told["said"]["content"] == "Found it."
        ended = _body_on(ada, lambda body: _working(body) and body[WORKING_OP] is None)
        assert ended["uid"] == RESEARCHER
    [answer] = _agents_said(remote, at)
    author = answer["author"]
    assert (author["kind"], author["uid"], author["name"]) == (
        "agent",
        RESEARCHER,
        "Researcher",
    )
    assert author["runs_as"] == {"kind": "user", "handle": "ada"}
    assert author["session"] == f"{RESEARCHER}:01MANSWERSESS10N0000000000"
    # Asked as Bob, once each: who he may mention, then the mention.
    assert ai_agents.listed == [(live.address, "Bearer bob")]
    [(address, body, bearer)] = ai_agents.handed
    assert (address, bearer) == (live.address, "Bearer bob")
    assert body["mentions"] == [RESEARCHER]
    assert body["text"] == "@researcher what is a monad?"
    # The same account as S's agent: S's last messages go with it.
    assert body["context"] and body["context"][0]["content"].startswith("Hello")
    _settled()


def test_a_message_for_another_agent_alone_runs_it_and_not_its_sessions_own(
    ai_agents: FakeAiAgents,
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    live, at = _held(remote, "e2e-others")
    model = owned.models["notes-assistant"]
    # ai-agents lists S's own agent under a name of its own.
    ai_agents.own = [_row(live.agent_uid, "Scribe", "ada", True)]
    with remote.websocket_connect("/api/v1/agents/ui?channel=web") as ada:
        assert _hello(ada, "ada", live.uid)["t"] == "welcome"
        posted = remote.post(
            f"{at}/messages", headers=as_("bob"), json={"text": "@researcher dig"}
        )
        assert posted.status_code == 200, posted.text
        # A run with nothing in it: no answer of S's own agent.
        assert "RUN_FINISHED" in posted.text and "TEXT_MESSAGE" not in posted.text
        seen: List[Dict[str, Any]] = []
        # Ada reads Bob's message, then Researcher's answer.
        asked = _body_on(
            ada,
            lambda body: (body.get("said") or {}).get("content") == "@researcher dig",
            seen,
        )
        assert asked["by"] == "bob"
        told = _body_on(ada, _said_by("agent"), seen)
        assert told["said"]["content"] == "Found it."
    _settled()
    # S's own agent ran for the opener only; one read of who may be mentioned.
    assert len(model.prompts) == 1
    assert ai_agents.listed == [(live.address, "Bearer bob")]
    assert [body["mentions"] for _, body, _ in ai_agents.handed] == [[RESEARCHER]]
    # Named as ai-agents lists it, alone or with another: S's own agent answers.
    for text, handed in (("@scribe go on", 1), ("@scribe and @critic, go on", 2)):
        answered = remote.post(
            f"{at}/messages", headers=as_("bob"), json={"text": text}
        )
        assert "TEXT_MESSAGE_CONTENT" in answered.text
        _settled()
        assert len(ai_agents.handed) == handed
    assert len(model.prompts) == 3
    # Held for the session's poster: ai-agents was asked once for the three.
    assert len(ai_agents.listed) == 1


def test_an_answer_naming_an_agent_runs_nothing(
    ai_agents: FakeAiAgents,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    ai_agents.answers[RESEARCHER] = "Ask @critic, it knows."
    live, at = _held(remote, "e2e-hops")
    remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "@researcher ?"})
    [answer] = _agents_said(remote, at)
    assert answer["content"] == "Ask @critic, it knows."
    _settled()
    # One hand-off: the agent's answer named @critic and nothing ran.
    assert len(ai_agents.handed) == 1


def test_another_accounts_agent_gets_the_text_only_and_a_refusal_reaches_only_the_poster(
    ai_agents: FakeAiAgents,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    from reactor.ui import MetaOp

    live, at = _held(remote, "e2e-refused")
    with (
        remote.websocket_connect("/api/v1/agents/ui?channel=web") as ada,
        remote.websocket_connect("/api/v1/agents/ui?channel=web") as bob,
    ):
        assert _hello(ada, "ada", live.uid)["t"] == "welcome"
        assert _hello(bob, "bob", live.uid)["t"] == "welcome"
        remote.post(
            f"{at}/messages",
            headers=as_("bob"),
            json={"text": "@critic and @keeper, have a look"},
        )
        # Bob reads Critic's answer and the refusal, in whichever order.
        told: List[Dict[str, Any]] = []

        def refused_of(bodies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            return [
                body
                for body in bodies
                if "not yours to run" in str((body.get("said") or {}).get("content"))
            ]

        _body_on(
            bob,
            lambda body: (
                bool(refused_of(told)) and any(_said_by("agent")(one) for one in told)
            ),
            told,
        )
        [refused] = refused_of(told)
        assert refused["said"]["content"] == (
            "@keeper is not yours to run: ask its owner to share it with you to run."
        )
        assert refused[relay.ONLY_FOR] == "person:bob"
        # Ada reads Critic's answer, never the refusal: everything up to a
        # mark said after both reaches her.
        seen: List[Dict[str, Any]] = []
        _body_on(ada, _said_by("agent"), seen)
        live.show_op(MetaOp(scope=live.uid, id="mark", body={"mark": True}))
        _body_on(ada, lambda body: body.get("mark") is True, seen)
        assert not any("not yours" in json.dumps(body) for body in seen)
    # Both handed in one call; another account's agents: no context at all.
    [(_, body, _)] = ai_agents.handed
    assert body["mentions"] == [CRITIC, KEEPER] and "context" not in body
    # The refusal is told, never kept.
    assert all("not yours" not in str(m["content"]) for m in _messages(remote, at))
    _settled()


def test_an_attached_agent_is_handed_the_mention_and_answers_as_itself(
    ai_agents: FakeAiAgents,
    invited: AttachedVerifier,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    live, at = _held(remote, "e2e-attached")
    invited.invited = live.address
    with (
        remote.websocket_connect("/api/v1/agents/ui?channel=web") as bob,
        remote.websocket_connect("/api/v1/agents/ui?channel=cli") as claude,
    ):
        assert _hello(bob, "bob", live.uid)["t"] == "welcome"
        assert _hello(claude, "attached", live.uid)["t"] == "welcome"
        posted = remote.post(
            f"{at}/messages",
            headers=as_("bob"),
            json={"text": "@claude-code look at the failing test"},
        )
        assert posted.status_code == 200, posted.text
        # Claude Code, on its own socket, is handed the mention, quoted.
        handed = _body_on(claude, lambda body: MENTION_OP in body)[MENTION_OP]
        assert handed["to"] == CLAUDE and handed["session"] == live.address
        assert "@claude-code look at the failing test" in handed["text"]
        # Bob sees it at work, never the mention handed to Claude Code.
        bobs: List[Any] = []
        working = _body_on(bob, _working, bobs)
        assert working[WORKING_OP]["uid"] == CLAUDE
        # It answers through its attached caller, replying to the mention.
        answered = remote.post(
            f"{at}/messages",
            headers=as_("attached"),
            json={
                "text": "Line 12 divides by zero. @researcher agrees?",
                "external_event_id": handed["uid"],
            },
        )
        assert answered.status_code == 200, answered.text
        told = _body_on(bob, _said_by("agent"), bobs)
        assert told["said"]["author"]["client"] == "claude-code"
        assert told["said"]["author"]["sponsor"] == {"uid": "bob", "name": "Bob"}
        done = _body_on(
            bob, lambda body: _working(body) and body[WORKING_OP] is None, bobs
        )
        assert done["uid"] == CLAUDE
        assert not any(MENTION_OP in body for body in bobs)
    # A bridge connecting again reads the mention again from its cursor.
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as again:
        assert _hello(again, "attached", live.uid)["t"] == "welcome"
        replayed = _body_on(again, lambda body: MENTION_OP in body)[MENTION_OP]
        assert replayed["uid"] == handed["uid"]
    _settled()
    # On this runtime: never handed to ai-agents, and its answer, naming
    # @researcher, ran nothing.
    assert ai_agents.handed == []
    assert [m["content"] for m in _agents_said(remote, at)] == [
        "Line 12 divides by zero. @researcher agrees?"
    ]
    attached.forget(live.uid)
