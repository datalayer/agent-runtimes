# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Signed-out sessions, on the Anonymous Shared Runtime.

Through the real routes, in process, on agents made as the create route makes
them: one visitor never reads, drives or lists another's session on the same
runtime; a token reaches the one agent it names; a person is refused
here and a visitor everywhere else; a visitor's turns are limited per day and
a session's life in minutes, each said in a sentence; a turn only reads,
calls its models with the visitor's own token, remembers nothing and keeps no
record; an agent at its address is made here as ai-agents shows it to
somebody not signed in.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Tuple

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import anonymous_shared, callers, opening
from agent_runtimes.agents.anonymous_shared import (
    NOT_HERE,
    ONLY_VISITORS,
    OTHER_AGENT,
    AddressRefused,
    admit_turn,
    ensure_address_agent,
    path_answered,
    turn_api_key,
    use_address_resolver,
    use_turn_token,
    visitor_refusal,
)
from agent_runtimes.agents.callers import Caller, CallerRefused
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.memory import NOT_SIGNED_IN, remember_for, withheld
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.agents.rules import ASK_FIRST, DO_IT
from agent_runtimes.models.offered import InferenceTokenMissing
from agent_runtimes.routes import agents as agent_routes
from agent_runtimes.routes import agentspecs as routes

# The in-process runtime the session API's tests run on (its `runtime` fixture).
from agent_runtimes.tests.test_app_sessions import (
    ASSISTANT,
    Runtime,
    S,
    answer_of,
    events_of,
    remote,  # noqa: F401  (the fixture, registered under its own name)
    runtime,  # noqa: F401  (the fixture, registered under its own name)
    uid,
)


class Visitors:
    """Each token is ``v:<visitor>:<app>``: what ai-inference would say of it.

    ``u:<visitor>:<app>`` is a visitor whose address ai-inference's allowlist
    exempts: its ``/anonymous/whoami`` says ``turns_unlimited``.
    """

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        kind, _, rest = token.partition(":")
        if kind not in ("v", "u"):
            raise CallerRefused(403, ONLY_VISITORS)
        visitor, _, app = rest.partition(":")
        return Caller(
            kind="visitor", uid=visitor, agentspec_uid=app, turns_unlimited=kind == "u"
        )


@pytest.fixture()
def anonymous_shared_runtime(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    from agent_runtimes.app import create_app

    monkeypatch.setenv(anonymous_shared.ANONYMOUS_SHARED_ENV, "notes-assistant")
    monkeypatch.setenv(anonymous_shared.TURNS_ENV, "3")
    monkeypatch.setattr(routes, "VERIFIER", Visitors())
    anonymous_shared.forget_turns()
    with TestClient(create_app(), client=("10.0.0.4", 50000)) as client:
        yield client
    anonymous_shared.forget_turns()


def as_visitor(visitor: str, app: str = "notes-assistant") -> Dict[str, str]:
    return {"Authorization": f"Bearer v:{visitor}:{app}"}


def agui(thread: str, text: str = "Hello") -> Dict[str, Any]:
    return {
        "threadId": uid(thread),
        "runId": f"run-{thread}",
        "state": None,
        "messages": [{"id": f"m-{thread}", "role": "user", "content": text}],
        "tools": [],
        "context": [],
    }


AGUI = "/api/v1/agents/agents/notes-assistant/ag-ui/"


def make_example(runtime: Runtime) -> Any:
    return runtime.make(
        "notes-assistant", ASSISTANT, {"visitor_app": "notes-assistant"}
    )


# --- isolation --------------------------------------------------------------------


def test_one_visitor_never_reaches_anothers_session_on_the_same_runtime(
    runtime: Runtime, anonymous_shared_runtime: TestClient
) -> None:
    make_example(runtime)
    ada = events_of(
        anonymous_shared_runtime.post(
            AGUI,
            headers=as_visitor("tab-ada-0001"),
            json=agui("thread-ada", "My secret plan"),
        )
    )
    assert answer_of(ada)
    said = anonymous_shared_runtime.get(
        f"{S()}/{uid('thread-ada')}", headers=as_visitor("tab-ada-0001")
    ).json()
    assert said["opened_by"] == {"kind": "visitor", "uid": "tab-ada-0001"}
    assert said["acts_as"] == {"kind": "visitor", "uid": "tab-ada-0001"}

    bob = as_visitor("tab-bob-0002")
    # Not read, not driven, not listed, not stopped: it is not said to exist.
    assert (
        anonymous_shared_runtime.get(
            f"{S()}/{uid('thread-ada')}", headers=bob
        ).status_code
        == 404
    )
    assert (
        anonymous_shared_runtime.post(
            f"{S()}/{uid('thread-ada')}/messages",
            headers=bob,
            json={"text": "What did they say?"},
        ).status_code
        == 404
    )
    assert (
        anonymous_shared_runtime.post(
            AGUI, headers=bob, json=agui("thread-ada", "Go on")
        ).status_code
        == 404
    )
    assert (
        anonymous_shared_runtime.post(
            f"{S()}/{uid('thread-ada')}/stop", headers=bob
        ).status_code
        == 404
    )
    assert anonymous_shared_runtime.get(S(), headers=bob).json() == {"sessions": []}

    # Their own, on the same agent, apart.
    own = events_of(
        anonymous_shared_runtime.post(AGUI, headers=bob, json=agui("thread-bob", "Hi"))
    )
    assert "My secret plan" not in answer_of(own)
    listed = anonymous_shared_runtime.get(
        S(), headers=as_visitor("tab-ada-0001")
    ).json()
    assert [entry["uid"] for entry in listed["sessions"]] == [uid("thread-ada")]


def test_a_token_reaches_the_one_application_it_names(
    runtime: Runtime, anonymous_shared_runtime: TestClient
) -> None:
    make_example(runtime)
    other = as_visitor("tab-ada-0001", "web-research")
    refused = anonymous_shared_runtime.post(AGUI, headers=other, json=agui("thread-x"))
    assert refused.status_code == 403 and refused.json()["detail"] == OTHER_AGENT


def test_nobody_without_a_token_and_nobody_signed_in(
    runtime: Runtime, anonymous_shared_runtime: TestClient
) -> None:
    make_example(runtime)
    nobody = anonymous_shared_runtime.post(AGUI, json=agui("thread-y"))
    assert (
        nobody.status_code == 401
        and nobody.json()["detail"] == anonymous_shared.NO_TOKEN
    )
    person = anonymous_shared_runtime.post(
        AGUI, headers={"Authorization": "Bearer ada"}, json=agui("thread-z")
    )
    assert person.status_code == 403 and person.json()["detail"] == ONLY_VISITORS


def test_nothing_is_kept_so_nothing_is_resumed_or_judged(
    runtime: Runtime, anonymous_shared_runtime: TestClient
) -> None:
    make_example(runtime)
    headers = as_visitor("tab-ada-0001")
    resumed = anonymous_shared_runtime.post(
        f"{S()}/{uid('gone-0001')}/resume",
        headers=headers,
        json={},
    )
    assert (
        resumed.status_code == 404
        and resumed.json()["detail"] == anonymous_shared.NOTHING_KEPT
    )
    recorder = AgentRecorder(app=load_agent(ASSISTANT))
    assert not recorder.kept("conversation") and not recorder.kept("feedback")


def test_only_the_application_routes_answer_anybody_but_itself(
    anonymous_shared_runtime: TestClient,
) -> None:
    assert path_answered("POST", "/api/v1/agents/agents/web-research/ag-ui/")
    assert path_answered("GET", "/api/v1/configure/models")
    assert path_answered("GET", "/health/ready")
    assert not path_answered("PUT", "/api/v1/configure/inference/provider")
    assert not path_answered("POST", "/api/v1/runtime-agents")
    # Its agents are read (a session is addressed under its agent's ULID), never made.
    assert path_answered("GET", "/api/v1/runtime-agents")
    made = anonymous_shared_runtime.post(
        "/api/v1/runtime-agents", json={"name": "mine"}
    )
    assert made.status_code == 404
    assert (
        made.json()["detail"]
        == "This route of the Anonymous Shared Runtime is its own."
    )


# --- who it answers, on every runtime ----------------------------------------------


def _token(**claims: Any) -> str:
    return jwt.encode(
        {"exp": time.time() + 300, **claims}, "not-the-platforms", algorithm="HS256"
    )


def _verify(token: str) -> Caller:
    return asyncio.run(callers.CallerVerifier().verify(token))


def test_a_visitors_token_is_refused_by_any_other_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(anonymous_shared.ANONYMOUS_SHARED_ENV, raising=False)
    with pytest.raises(CallerRefused) as refused:
        _verify(
            _token(
                sub="anonymous:j",
                aud=anonymous_shared.ANONYMOUS_AUDIENCE,
                visitor="tab-ada-0001",
            )
        )
    assert (refused.value.status, refused.value.reason) == (403, NOT_HERE)


def test_the_anonymous_shared_runtime_refuses_a_person_and_asks_ai_inference_for_a_visitor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(anonymous_shared.ANONYMOUS_SHARED_ENV, "web-research")
    monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "https://inference.example")
    with pytest.raises(CallerRefused) as refused:
        _verify(_token(sub="u-ada"))
    assert (refused.value.status, refused.value.reason) == (403, ONLY_VISITORS)

    asked: List[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if request.headers["authorization"].endswith("lapsed"):
            return httpx.Response(401, json={"detail": "no"})
        return httpx.Response(
            200,
            json={
                "visitor": "tab-ada-0001",
                "agent": "web-research",
                "expires_in": 200,
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        callers.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
    )
    token = _token(sub="anonymous:j", aud=anonymous_shared.ANONYMOUS_AUDIENCE)
    caller = _verify(token)
    assert caller == Caller(
        kind="visitor", uid="tab-ada-0001", agentspec_uid="web-research"
    )
    assert caller.turns_unlimited is False
    assert asked == ["https://inference.example/api/ai-inference/v1/anonymous/whoami"]
    with pytest.raises(CallerRefused) as lapsed:
        _verify(
            _token(sub="anonymous:k", aud=anonymous_shared.ANONYMOUS_AUDIENCE)
            + "lapsed"
        )
    assert lapsed.value.status == 401


def test_ai_inference_says_whether_a_visitors_address_is_exempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The exemption is decided where the token was minted, from the visitor's
    address and ai-inference's allowlist: the runtime reads it from whoami."""
    monkeypatch.setenv(anonymous_shared.ANONYMOUS_SHARED_ENV, "web-research")
    monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "https://inference.example")

    def answer(request: httpx.Request) -> httpx.Response:
        said: Dict[str, Any] = {
            "visitor": "tab-ada-0001",
            "agent": "web-research",
            "expires_in": 200,
        }
        bearer = request.headers["authorization"].removeprefix("Bearer ")
        # What ai-inference decided when it minted the token, said back here.
        exempt = jwt.decode(bearer, options={"verify_signature": False})["exempt"]
        if exempt is not None:
            said["turns_unlimited"] = exempt
        return httpx.Response(200, json=said)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        callers.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
    )

    def visitor(exempt: Any) -> Caller:
        return _verify(
            _token(
                sub="anonymous:x",
                aud=anonymous_shared.ANONYMOUS_AUDIENCE,
                exempt=exempt,
            )
        )

    assert visitor(True).turns_unlimited is True
    assert visitor(None).turns_unlimited is False
    # Only a true is an exemption.
    assert visitor("yes").turns_unlimited is False


# --- limits --------------------------------------------------------------------------


def test_a_visitor_has_so_many_turns_a_day_whatever_the_session(
    runtime: Runtime, anonymous_shared_runtime: TestClient
) -> None:
    make_example(runtime)
    ada = as_visitor("tab-ada-0001")
    for turn in range(3):
        thread = "thread-a" if turn < 2 else "thread-b"
        response = anonymous_shared_runtime.post(
            AGUI, headers=ada, json=agui(thread, f"Turn {turn}")
        )
        assert response.status_code == 200, response.text
        events_of(response)
    refused = anonymous_shared_runtime.post(
        AGUI, headers=ada, json=agui("thread-c", "One more")
    )
    assert refused.status_code == 429
    assert refused.json()["detail"] == (
        "You have taken today's 3 turns without an account: sign in to keep going, or come back tomorrow."
    )
    # Another visitor's are their own.
    assert (
        anonymous_shared_runtime.post(
            AGUI, headers=as_visitor("tab-bob-0002"), json=agui("thread-d")
        ).status_code
        == 200
    )


def test_an_allowlisted_visitor_is_not_counted_turns(
    runtime: Runtime, anonymous_shared_runtime: TestClient
) -> None:
    """ai-inference's allowlist exempts the address: past the day's 3 turns."""
    make_example(runtime)
    exempt = {"Authorization": "Bearer u:tab-eve-0005:notes-assistant"}
    for turn in range(5):
        response = anonymous_shared_runtime.post(
            AGUI, headers=exempt, json=agui(f"thread-e{turn}", f"Turn {turn}")
        )
        assert response.status_code == 200, response.text
        events_of(response)


def test_an_allowlisted_visitors_session_still_has_its_minutes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(anonymous_shared.SESSION_MINUTES_ENV, "15")
    monkeypatch.setenv(anonymous_shared.TURNS_ENV, "1")
    anonymous_shared.forget_turns()
    now = datetime.now(timezone.utc).isoformat()
    for _ in range(3):
        assert admit_turn("tab-eve-0005", now, unlimited=True) == ""
    # Not counted: an ordinary turn of the same visitor is still their first.
    assert admit_turn("tab-eve-0005", now) == ""
    started = datetime.now(timezone.utc) - timedelta(minutes=16)
    assert admit_turn("tab-eve-0005", started.isoformat(), unlimited=True) == (
        "This conversation without an account has had its 15 minutes: start a new one, or sign in to keep going."
    )
    anonymous_shared.forget_turns()


def test_a_session_lives_so_many_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(anonymous_shared.SESSION_MINUTES_ENV, "15")
    anonymous_shared.forget_turns()
    started = datetime.now(timezone.utc) - timedelta(minutes=16)
    assert admit_turn("tab-ada-0001", started.isoformat()) == (
        "This conversation without an account has had its 15 minutes: start a new one, or sign in to keep going."
    )
    assert admit_turn("tab-ada-0001", datetime.now(timezone.utc).isoformat()) == ""


def test_limits_that_are_not_numbers_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(anonymous_shared.TURNS_ENV, "many")
    with pytest.raises(ValueError, match="is not a whole number"):
        anonymous_shared.turns_a_day()
    monkeypatch.setenv(anonymous_shared.TURNS_ENV, "0")
    with pytest.raises(ValueError, match="is not a positive number"):
        anonymous_shared.turns_a_day()


# --- what a turn is given ----------------------------------------------------------


def test_a_visitors_turn_only_reads_and_asks_nobody() -> None:
    async def in_a_turn() -> Tuple[str, str, str, str]:
        use_turn_token("visitor-token")
        return (
            visitor_refusal("tavily_search", ("read",), DO_IT),
            visitor_refusal("send_mail", ("send",), DO_IT),
            visitor_refusal("lookup", ("read",), ASK_FIRST),
            visitor_refusal("mystery", (), DO_IT),
        )

    reads, sends, asks, unclassed = asyncio.run(in_a_turn())
    assert reads == ""
    assert sends == (
        "Without an account it only reads: `send_mail` would do more than read, so it asked nobody and did nothing."
    )
    assert (
        asks
        == "Without an account nobody is asked: `lookup` waits for a person, so it did nothing."
    )
    assert unclassed.startswith("Without an account it only reads")
    # Outside a visitor's turn, the rules alone decide.
    assert visitor_refusal("send_mail", ("send",), DO_IT) == ""


def test_its_models_are_called_with_the_visitors_token_and_nothing_else() -> None:
    async def outside() -> str:
        return await turn_api_key()

    with pytest.raises(InferenceTokenMissing):
        asyncio.run(outside())

    async def inside() -> str:
        use_turn_token("visitor-token")
        return await turn_api_key()

    assert asyncio.run(inside()) == "visitor-token"


def test_nothing_is_remembered_of_a_visitor() -> None:
    async def turn() -> str:
        remember_for(Caller(kind="visitor", uid="tab-ada-0001"), "visitor-token")
        return withheld()

    assert asyncio.run(turn()) == NOT_SIGNED_IN


# --- an agent at its address -----------------------------------------------------


class Address:
    def __init__(self) -> None:
        self.version = 2
        self.opens = True
        #: Whether its version has code of its own, as ai-agents says it to nobody.
        self.runs_code = False
        self.made: List[Tuple[str, Optional[Dict[str, Any]]]] = []

    async def resolve(self, slug: str) -> Tuple[int, Dict[str, Any]]:
        if slug != "notes":
            return 404, {"detail": "No agent is at this address."}
        return 200, {
            "visitor": True,
            "deployment": {
                "uid": "dep-1",
                "agentspec_uid": "app-1",
                "version": self.version,
                "account_uid": "u-owner",
            },
            "spec": ASSISTANT,
            "session": {
                "opens": self.opens,
                "reason": "" if self.opens else "Without an account it is not run.",
            },
            "runs_code": self.runs_code,
        }

    async def make(self, name: str, body: Optional[Dict[str, Any]]) -> Tuple[int, str]:
        self.made.append((name, body))
        if body is None:
            agent_routes._agentspecs.pop(name, None)
        else:
            agent_routes._agentspecs[name] = {
                "agentspec": body["agentspec"],
                "agentspec_instance": body["agentspec_instance"],
            }
        return 200, ""


@pytest.fixture()
def address(monkeypatch: pytest.MonkeyPatch) -> Iterator[Address]:
    """An address the Anonymous Shared Runtime resolves.

    Yields
    ------
    Address
        The resolver in use, removed after the test.
    """
    monkeypatch.setenv(anonymous_shared.ANONYMOUS_SHARED_ENV, "notes-assistant")
    found = Address()
    use_address_resolver(found.resolve, found.make)
    yield found
    use_address_resolver()
    agent_routes._agentspecs.pop("at-notes", None)


def test_an_address_is_made_here_once_and_again_when_its_version_moves(
    address: Address,
) -> None:
    assert asyncio.run(ensure_address_agent("at:notes")) == "at-notes"
    assert asyncio.run(ensure_address_agent("at:notes")) == "at-notes"
    assert [(name, bool(body)) for name, body in address.made] == [("at-notes", True)]
    made = address.made[0][1] or {}
    assert made["agentspec_instance"] == {
        "agentspec_uid": "app-1",
        "deployment_uid": "dep-1",
        "version": 2,
        "visitor_app": "at:notes",
        # Whose deployment it is (a demo of the books' account reaches them).
        "owner_uid": "u-owner",
    }
    address.version = 3
    asyncio.run(ensure_address_agent("at:notes"))
    assert [(name, bool(body)) for name, body in address.made][1:] == [
        ("at-notes", False),
        ("at-notes", True),
    ]


def test_an_address_a_visitor_may_not_talk_to_is_refused_in_its_sentence(
    address: Address,
) -> None:
    address.opens = False
    with pytest.raises(AddressRefused) as refused:
        asyncio.run(ensure_address_agent("at:notes"))
    assert (refused.value.status, refused.value.reason) == (
        401,
        "Without an account it is not run.",
    )
    with pytest.raises(AddressRefused) as missing:
        asyncio.run(ensure_address_agent("at:elsewhere"))
    assert missing.value.status == 404


def test_a_visitor_is_let_in_to_a_deployment_as_nobody() -> None:
    asked: List[Tuple[str, str]] = []

    async def opens(deployment: str, bearer: str) -> Tuple[int, str]:
        asked.append((deployment, bearer))
        return 200, ""

    opening.use_opener(opens)
    try:
        for visitor in ("tab-ada-0001", "tab-bob-0002"):
            asyncio.run(
                opening.ensure_may_open(
                    "dep-1", Caller(kind="visitor", uid=visitor), "visitor-token"
                )
            )
    finally:
        opening.use_opener(None)
    # Asked with no token, once for every visitor alike.
    assert asked == [("dep-1", "")]


# --- a visitor's page, before it follows the agent ------------------


@pytest.fixture()
def made_address(runtime: Runtime) -> Iterator[Address]:
    """An address whose agent is made as the create route makes it.

    Yields
    ------
    Address
        The address, and what was made of it.
    """
    found = Address()

    async def make(name: str, body: Optional[Dict[str, Any]]) -> Tuple[int, str]:
        """Make the agent as the create route does, and note it."""
        found.made.append((name, body))
        if body is not None:
            runtime.make(name, body["agentspec"], body["agentspec_instance"])
        return 200, ""

    use_address_resolver(found.resolve, make)
    yield found
    use_address_resolver()


AGENT = "/api/v1/agents/visitors/agent"
STATE = "/api/v1/agents/notes-assistant/plugins/state"


def test_a_visitors_page_has_its_address_made_before_it_follows_it(
    made_address: Address, anonymous_shared_runtime: TestClient
) -> None:
    """Made when asked, held then, and the chat speaks to it by the token's name."""
    # Nothing held for the agent until its agent is made: the page's
    # plugin would stand down, and its chat have nothing to speak to.
    assert anonymous_shared_runtime.get(STATE).json()["plugins"] == []
    visitor = as_visitor("tab-ada-0001", "at:notes")
    said = anonymous_shared_runtime.post(AGENT, headers=visitor)
    assert said.status_code == 200, said.text
    # The agent the token reaches, and the agent the page follows.
    assert said.json() == {"agent": "at-notes", "app_id": "notes-assistant"}
    held = anonymous_shared_runtime.get(STATE).json()["plugins"]
    assert [plugin["name"] for plugin in held] == ["agent-app-notes-assistant"]
    # Asked again, it is not made again.
    assert anonymous_shared_runtime.post(AGENT, headers=visitor).status_code == 200
    assert [name for name, body in made_address.made if body] == ["at-notes"]
    # The chat speaks to that agent, and to no agent named by the agent.
    answered = anonymous_shared_runtime.post(
        "/api/v1/agents/agents/at-notes/ag-ui/",
        headers=visitor,
        json=agui("thread-at"),
    )
    assert answered.status_code == 200 and answer_of(events_of(answered))
    named = anonymous_shared_runtime.post(
        "/api/v1/agents/agents/notes-assistant/ag-ui/",
        headers=visitor,
        json=agui("thread-named"),
    )
    assert named.status_code == 403
    assert named.json()["detail"] == OTHER_AGENT


def test_an_example_kept_warm_is_said_as_it_is(
    runtime: Runtime, anonymous_shared_runtime: TestClient
) -> None:
    """An example kept warm is answered as it is, nothing made."""
    make_example(runtime)
    said = anonymous_shared_runtime.post(AGENT, headers=as_visitor("tab-ada-0001"))
    assert said.json() == {"agent": "notes-assistant", "app_id": "notes-assistant"}


def test_what_a_visitor_may_not_have_made_is_refused_in_its_sentence(
    made_address: Address, anonymous_shared_runtime: TestClient
) -> None:
    """Refused in ai-agents' or the runtime's sentence, and nothing made."""
    made_address.opens = False
    closed = anonymous_shared_runtime.post(
        AGENT, headers=as_visitor("tab-ada-0001", "at:notes")
    )
    assert closed.status_code == 401
    assert closed.json()["detail"] == "Without an account it is not run."
    missing = anonymous_shared_runtime.post(
        AGENT, headers=as_visitor("tab-ada-0001", "at:elsewhere")
    )
    assert missing.status_code == 404
    # An example this runtime does not keep: no agent of it here, none made.
    absent = anonymous_shared_runtime.post(
        AGENT, headers=as_visitor("tab-ada-0001", "elsewhere-example")
    )
    assert absent.status_code == 404
    nobody = anonymous_shared_runtime.post(AGENT)
    assert nobody.status_code == 401
    person = anonymous_shared_runtime.post(
        AGENT, headers={"Authorization": "Bearer ada"}
    )
    assert person.status_code == 403 and person.json()["detail"] == ONLY_VISITORS
    assert made_address.made == []


def test_no_runtime_but_the_visitors_makes_a_visitors_agent(remote: TestClient) -> None:
    """Any other runtime refuses it."""
    refused = remote.post(AGENT, headers=as_visitor("tab-ada-0001", "at:notes"))
    assert refused.status_code == 404 and refused.json()["detail"] == NOT_HERE


# --- a Python agent, on the runtime it is kept on ---


def test_the_anonymous_shared_runtime_never_runs_an_address_with_code_of_its_own(
    address: Address,
) -> None:
    """Its plain agent would answer in its code's place: refused, nothing made."""
    address.runs_code = True
    with pytest.raises(AddressRefused) as refused:
        asyncio.run(ensure_address_agent("at:notes"))
    assert (refused.value.status, refused.value.reason) == (
        409,
        anonymous_shared.RUNS_ITS_CODE_ELSEWHERE,
    )
    assert address.made == []


def test_an_answer_that_does_not_say_whether_it_runs_code_is_not_run(
    address: Address, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail fast: never guessed to be a spec."""
    real = address.resolve

    async def unsaid(slug: str) -> Tuple[int, Dict[str, Any]]:
        status, said = await real(slug)
        said.pop("runs_code")
        return status, said

    use_address_resolver(unsaid, address.make)
    with pytest.raises(AddressRefused) as refused:
        asyncio.run(ensure_address_agent("at:notes"))
    assert refused.value.status == 409 and "code of its own" in refused.value.reason
    assert address.made == []


@pytest.fixture()
def kept_runtime(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Tuple[TestClient, Address]]:
    """The runtime deployment dep-1 is kept on: its agent made by the keeper,
    visitors told apart by their token, addresses made as the create route
    makes them.
    """
    from agent_runtimes.app import create_app

    monkeypatch.delenv(anonymous_shared.ANONYMOUS_SHARED_ENV, raising=False)
    monkeypatch.setenv(anonymous_shared.TURNS_ENV, "2")
    monkeypatch.setattr(routes, "VERIFIER", Visitors())
    from agent_runtimes.models.models import remember_agentspec_instance

    kept = {"agentspec_uid": "app-1", "deployment_uid": "dep-1", "version": 2}
    runtime.make("notes-assistant", ASSISTANT, kept)
    # As the create route keeps it: what says the runtime serves dep-1.
    remember_agentspec_instance("notes-assistant", kept)
    found = Address()
    found.runs_code = True

    async def make(name: str, body: Optional[Dict[str, Any]]) -> Tuple[int, str]:
        found.made.append((name, body))
        if body is not None:
            runtime.make(name, body["agentspec"], body["agentspec_instance"])
            remember_agentspec_instance(name, body["agentspec_instance"])
        return 200, ""

    use_address_resolver(found.resolve, make)
    anonymous_shared.forget_turns()
    with TestClient(create_app(), client=("10.0.0.4", 50000)) as client:
        yield client, found
    use_address_resolver()
    anonymous_shared.forget_turns()


def test_the_kept_runtime_talks_to_a_visitor_of_its_own_address(
    kept_runtime: Tuple[TestClient, Address], runtime: Runtime
) -> None:
    """The address's agent made here, for visitors only (nothing kept), the
    chat answered on it, the visitor's turns counted as on the anonymous shared
    runtime; their token reaches nothing else here."""
    client, address = kept_runtime
    visitor = as_visitor("tab-ada-0001", "at:notes")
    said = client.post(AGENT, headers=visitor)
    assert said.status_code == 200, said.text
    assert said.json() == {"agent": "at-notes", "app_id": "notes-assistant"}
    [(name, body)] = address.made
    assert body is not None and body["agentspec_instance"] == {
        "agentspec_uid": "app-1",
        "deployment_uid": "dep-1",
        "version": 2,
        "visitor_app": "at:notes",
        "owner_uid": "u-owner",
    }
    answered = client.post(
        "/api/v1/agents/agents/at-notes/ag-ui/", headers=visitor, json=agui("thread-k1")
    )
    assert answered.status_code == 200 and answer_of(events_of(answered))
    # The keeper's own agent is not the token's.
    named = client.post(AGUI, headers=visitor, json=agui("thread-k2"))
    assert named.status_code == 403 and named.json()["detail"] == OTHER_AGENT
    # Its turns a day, as on the Anonymous Shared Runtime.
    second = client.post(
        "/api/v1/agents/agents/at-notes/ag-ui/", headers=visitor, json=agui("thread-k3")
    )
    assert second.status_code == 200
    third = client.post(
        "/api/v1/agents/agents/at-notes/ag-ui/", headers=visitor, json=agui("thread-k4")
    )
    assert "today's 2 turns" in third.text
    # An example's token is not this runtime's to answer.
    example = client.post(AGENT, headers=as_visitor("tab-ada-0001"))
    assert example.status_code == 403 and example.json()["detail"] == OTHER_AGENT


def test_the_kept_runtime_refuses_an_address_it_does_not_run_or_one_written_as_a_spec(
    kept_runtime: Tuple[TestClient, Address],
) -> None:
    client, address = kept_runtime
    address.runs_code = False
    spec = client.post(AGENT, headers=as_visitor("tab-ada-0001", "at:notes"))
    assert spec.status_code == 409
    assert spec.json()["detail"] == anonymous_shared.SPEC_ON_ANONYMOUS_SHARED
    address.runs_code = True
    real = address.resolve

    async def elsewhere(slug: str) -> Tuple[int, Dict[str, Any]]:
        status, said = await real(slug)
        said["deployment"] = {**said["deployment"], "uid": "dep-other"}
        return status, said

    use_address_resolver(elsewhere, address.make)
    other = client.post(AGENT, headers=as_visitor("tab-ada-0001", "at:notes"))
    assert other.status_code == 409
    assert other.json()["detail"] == anonymous_shared.NOT_SERVED_HERE
    assert address.made == []


def test_a_visitors_token_is_verified_where_a_deployment_is_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A runtime serving a deployment asks ai-inference who the visitor is,
    as the Anonymous Shared Runtime does; one serving none refuses them."""
    from agent_runtimes.agents import principal

    monkeypatch.delenv(anonymous_shared.ANONYMOUS_SHARED_ENV, raising=False)
    monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "https://inference.example")

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"visitor": "tab-ada-0001", "agent": "at:notes", "expires_in": 200},
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        callers.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
    )
    token = _token(sub="anonymous:j", aud=anonymous_shared.ANONYMOUS_AUDIENCE)
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: True)
    assert _verify(token) == Caller(
        kind="visitor", uid="tab-ada-0001", agentspec_uid="at:notes"
    )
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: False)
    with pytest.raises(CallerRefused) as refused:
        _verify(_token(sub="anonymous:k", aud=anonymous_shared.ANONYMOUS_AUDIENCE))
    assert (refused.value.status, refused.value.reason) == (403, NOT_HERE)


def test_a_visitors_turn_on_a_deployment_calls_its_models_with_their_token() -> None:
    """In a visitor's turn their own token, as on the Anonymous Shared Runtime (their
    limits, nobody's account); in anybody else's, the principal's."""

    async def principal_key() -> str:
        return "principal-token"

    key = anonymous_shared.or_visitors_key(principal_key)

    async def anybody() -> str:
        return await key()

    async def a_visitor() -> str:
        use_turn_token("visitor-token")
        return await key()

    assert asyncio.run(anybody()) == "principal-token"
    assert asyncio.run(a_visitor()) == "visitor-token"


def test_nothing_is_kept_of_the_agent_only_visitors_talk_to() -> None:
    from agent_runtimes.agents.record import ALWAYS_KEPT

    app = load_agent(ASSISTANT)
    for kind in sorted(ALWAYS_KEPT):
        # What any other agent of the runtime always keeps, this one does not.
        assert AgentRecorder(app=app).kept(kind)
        assert not AgentRecorder(app=app, visitors=True).kept(kind)


def test_an_example_it_keeps_is_made_when_asked_for_and_not_twice(
    runtime: Runtime,
    anonymous_shared_runtime: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What the Operator asks when it warms a runtime and checks it again: a kept example's agent,
    made if it is not."""
    made: List[str] = []

    async def make(name: str, body: Any) -> Any:
        made.append(name)
        make_example(runtime)
        return 200, ""

    monkeypatch.setattr(
        anonymous_shared, "example_spec", lambda example: {"id": example}
    )
    monkeypatch.setattr(
        anonymous_shared, "_create_body", lambda name, spec, instance: {"name": name}
    )
    monkeypatch.setitem(anonymous_shared._maker, "make", make)
    first = anonymous_shared_runtime.post(AGENT, headers=as_visitor("tab-ada-0001"))
    assert first.json() == {"agent": "notes-assistant", "app_id": "notes-assistant"}
    again = anonymous_shared_runtime.post(AGENT, headers=as_visitor("tab-ada-0002"))
    assert again.status_code == 200 and made == ["notes-assistant"]


def test_an_example_that_cannot_be_made_is_said_in_its_sentence(
    anonymous_shared_runtime: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(anonymous_shared, "example_spec", lambda example: None)
    said = anonymous_shared_runtime.post(AGENT, headers=as_visitor("tab-ada-0001"))
    assert said.status_code == 503
    assert (
        said.json()["detail"] == "There is no example notes-assistant in the catalogue."
    )
