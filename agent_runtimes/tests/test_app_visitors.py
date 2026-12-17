# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Signed-out sessions, on the runtime their agent runs on.

Through the real routes, in process, on agents made as the create route makes
them: a visitor is answered only by the runtime that serves the deployment at
the address their token names, spec or code alike, while ai-agents says a
visitor may talk to it; never for another address, never on a runtime that
serves no deployment, and never through a route that makes, configures or
starts anything. One visitor never reads, drives or lists another's session;
a visitor's turns are limited per day and a session's life in minutes, each
said in a sentence; a turn only reads, calls its models with the visitor's own
token, remembers nothing and keeps no record. The owner and a person signed in
are answered as before.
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

from agent_runtimes.agents import callers, opening, visitors
from agent_runtimes.agents.callers import Caller, CallerRefused
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.memory import NOT_SIGNED_IN, remember_for, withheld
from agent_runtimes.agents.own_routes import path_answered
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.agents.rules import ASK_FIRST, DO_IT
from agent_runtimes.agents.visitors import (
    NOT_HERE,
    OTHER_AGENT,
    AddressRefused,
    admit_turn,
    ensure_address_agent,
    use_address_resolver,
    use_turn_token,
    visitor_refusal,
)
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
            # Somebody signed in: answered as on any runtime.
            return Caller(kind="person", uid=token)
        visitor, _, app = rest.partition(":")
        return Caller(
            kind="visitor", uid=visitor, agentspec_uid=app, turns_unlimited=kind == "u"
        )


@pytest.fixture()
def visitors_runtime(
    kept_runtime: Tuple[TestClient, "Address"], monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    """The runtime the deployment at ``notes`` runs on, as its visitors reach it."""
    monkeypatch.setenv(visitors.TURNS_ENV, "3")
    return kept_runtime[0]


def as_visitor(visitor: str, app: str = "at:notes") -> Dict[str, str]:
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


#: The agent a visitor of the address ``notes`` talks to, and the keeper's own.
AGUI = "/api/v1/agents/agents/at-notes/ag-ui/"
KEEPERS = "/api/v1/agents/agents/notes-assistant/ag-ui/"
#: What a visitor's page asks first: which agent its token's address is here.
CURRENT = "/api/v1/agents/current"


def VS() -> str:
    """Where the sessions of the visitors' agent are."""
    return S("at-notes")


def meet(client: TestClient, visitor: str = "tab-ada-0001") -> Dict[str, Any]:
    """A visitor's first call: their agent is held from then on."""
    said = client.get(CURRENT, headers=as_visitor(visitor))
    assert said.status_code == 200, said.text
    return said.json()


# --- isolation --------------------------------------------------------------------


def test_one_visitor_never_reaches_anothers_session_on_the_same_runtime(
    runtime: Runtime, visitors_runtime: TestClient
) -> None:
    meet(visitors_runtime)
    ada = events_of(
        visitors_runtime.post(
            AGUI,
            headers=as_visitor("tab-ada-0001"),
            json=agui("thread-ada", "My secret plan"),
        )
    )
    assert answer_of(ada)
    said = visitors_runtime.get(
        f"{VS()}/{uid('thread-ada')}", headers=as_visitor("tab-ada-0001")
    ).json()
    assert said["opened_by"] == {"kind": "visitor", "uid": "tab-ada-0001"}
    # A visitor still, in nobody's name, of the deployment whose address it is.
    assert said["acts_as"] == {
        "kind": "visitor",
        "uid": "tab-ada-0001",
        "deployment_uid": "dep-1",
    }

    bob = as_visitor("tab-bob-0002")
    # Not read, not driven, not listed, not stopped: it is not said to exist.
    assert (
        visitors_runtime.get(f"{VS()}/{uid('thread-ada')}", headers=bob).status_code
        == 404
    )
    assert (
        visitors_runtime.post(
            f"{VS()}/{uid('thread-ada')}/messages",
            headers=bob,
            json={"text": "What did they say?"},
        ).status_code
        == 404
    )
    assert (
        visitors_runtime.post(
            AGUI, headers=bob, json=agui("thread-ada", "Go on")
        ).status_code
        == 404
    )
    assert (
        visitors_runtime.post(
            f"{VS()}/{uid('thread-ada')}/stop", headers=bob
        ).status_code
        == 404
    )
    assert visitors_runtime.get(VS(), headers=bob).json() == {"sessions": []}

    # Their own, on the same agent, apart.
    own = events_of(
        visitors_runtime.post(AGUI, headers=bob, json=agui("thread-bob", "Hi"))
    )
    assert "My secret plan" not in answer_of(own)
    listed = visitors_runtime.get(VS(), headers=as_visitor("tab-ada-0001")).json()
    assert [entry["uid"] for entry in listed["sessions"]] == [uid("thread-ada")]


def test_a_token_reaches_the_one_application_it_names(
    runtime: Runtime, visitors_runtime: TestClient
) -> None:
    meet(visitors_runtime)
    # A token for anything but an address (an example's id) reaches no agent.
    other = as_visitor("tab-ada-0001", "web-investigator")
    refused = visitors_runtime.post(AGUI, headers=other, json=agui("thread-x"))
    assert refused.status_code == 403 and refused.json()["detail"] == OTHER_AGENT
    # The keeper's own agent is not the token's.
    keepers = visitors_runtime.post(
        KEEPERS, headers=as_visitor("tab-ada-0001"), json=agui("thread-x2")
    )
    assert keepers.status_code == 403 and keepers.json()["detail"] == OTHER_AGENT


def test_nobody_without_a_token(runtime: Runtime, visitors_runtime: TestClient) -> None:
    meet(visitors_runtime)
    nobody = visitors_runtime.post(AGUI, json=agui("thread-y"))
    assert nobody.status_code == 401
    assert visitors_runtime.get(CURRENT).status_code == 401


def test_nothing_is_kept_so_nothing_is_resumed_or_judged(
    runtime: Runtime, visitors_runtime: TestClient
) -> None:
    meet(visitors_runtime)
    headers = as_visitor("tab-ada-0001")
    resumed = visitors_runtime.post(
        f"{VS()}/{uid('gone-0001')}/resume",
        headers=headers,
        json={},
    )
    assert (
        resumed.status_code == 404 and resumed.json()["detail"] == visitors.NOTHING_KEPT
    )
    recorder = AgentRecorder(app=load_agent(ASSISTANT))
    assert not recorder.kept("conversation") and not recorder.kept("feedback")


def test_only_the_application_routes_answer_anybody_but_itself(
    visitors_runtime: TestClient,
) -> None:
    assert path_answered("POST", "/api/v1/agents/agents/web-investigator/ag-ui/")
    assert path_answered("GET", "/api/v1/configure/models")
    assert path_answered("GET", "/health/ready")
    assert not path_answered("PUT", "/api/v1/configure/inference/provider")
    assert not path_answered("POST", "/api/v1/runtime-agents")
    # Its agents are read (a session is addressed under its agent's ULID), never made.
    assert path_answered("GET", "/api/v1/runtime-agents")
    from agent_runtimes.agents.principal import OWN_ROUTES_ONLY

    made = visitors_runtime.post(
        "/api/v1/runtime-agents",
        json={"name": "mine"},
        headers=as_visitor("tab-ada-0001"),
    )
    assert made.status_code == 404
    assert made.json()["detail"] == OWN_ROUTES_ONLY


#: What makes, configures or starts something on a runtime, or is its owner's
#: alone: none answers a visitor, whatever their token.
NOT_A_VISITORS = [
    ("POST", "/api/v1/runtime-agents"),
    ("DELETE", "/api/v1/runtime-agents/notes-assistant"),
    ("PATCH", "/api/v1/runtime-agents/notes-assistant"),
    ("POST", "/api/v1/agents/configure"),
    ("POST", "/api/v1/agents/build"),
    ("POST", "/api/v1/agents/eject"),
    ("POST", "/api/v1/agents/owner-secrets"),
    ("POST", "/api/v1/agents/visitors/agent"),
    ("PUT", "/api/v1/agents/a2a"),
    ("DELETE", "/api/v1/agents/a2a"),
    ("POST", "/api/v1/agents/principal"),
    ("PUT", "/api/v1/configure/inference/provider"),
    ("POST", "/api/v1/configure/from-spec"),
    ("POST", "/api/v1/mcp/servers"),
    ("POST", "/api/v1/sandbox/execute"),
]


@pytest.mark.parametrize("method,path", NOT_A_VISITORS)
def test_a_visitor_never_makes_configures_or_starts_anything(
    visitors_runtime: TestClient, method: str, path: str
) -> None:
    """Held to the agent's own routes, and refused on those that are not theirs:
    nothing is made, configured or started by a visitor's token."""
    before = set(agent_routes._agentspecs)
    answered = visitors_runtime.request(
        method, path, json={}, headers=as_visitor("tab-ada-0001")
    )
    assert answered.status_code in (401, 403, 404, 405), (path, answered.text)
    # Their own agent may be held from the call (it is their address's); nothing else is.
    assert set(agent_routes._agentspecs) - before <= {"at-notes"}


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
    from agent_runtimes.agents import principal

    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: False)
    with pytest.raises(CallerRefused) as refused:
        _verify(
            _token(
                sub="anonymous:j",
                aud=visitors.ANONYMOUS_AUDIENCE,
                visitor="tab-ada-0001",
            )
        )
    assert (refused.value.status, refused.value.reason) == (403, NOT_HERE)


def test_a_runtime_that_serves_a_deployment_asks_ai_inference_for_a_visitor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents import principal

    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: True)
    monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "https://inference.example")

    asked: List[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if request.headers["authorization"].endswith("lapsed"):
            return httpx.Response(401, json={"detail": "no"})
        return httpx.Response(
            200,
            json={
                "visitor": "tab-ada-0001",
                "agent": "at:notes",
                "expires_in": 200,
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        callers.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
    )
    token = _token(sub="anonymous:j", aud=visitors.ANONYMOUS_AUDIENCE)
    caller = _verify(token)
    assert caller == Caller(
        kind="visitor", uid="tab-ada-0001", agentspec_uid="at:notes"
    )
    assert caller.turns_unlimited is False
    assert asked == ["https://inference.example/api/ai-inference/v1/anonymous/whoami"]
    with pytest.raises(CallerRefused) as lapsed:
        _verify(_token(sub="anonymous:k", aud=visitors.ANONYMOUS_AUDIENCE) + "lapsed")
    assert lapsed.value.status == 401


def test_ai_inference_says_whether_a_visitors_address_is_exempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The exemption is decided where the token was minted, from the visitor's
    address and ai-inference's allowlist: the runtime reads it from whoami."""
    from agent_runtimes.agents import principal

    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: True)
    monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "https://inference.example")

    def answer(request: httpx.Request) -> httpx.Response:
        said: Dict[str, Any] = {
            "visitor": "tab-ada-0001",
            "agent": "at:notes",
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
                aud=visitors.ANONYMOUS_AUDIENCE,
                exempt=exempt,
            )
        )

    assert visitor(True).turns_unlimited is True
    assert visitor(None).turns_unlimited is False
    # Only a true is an exemption.
    assert visitor("yes").turns_unlimited is False


# --- limits --------------------------------------------------------------------------


def test_a_visitor_has_so_many_turns_a_day_whatever_the_session(
    runtime: Runtime, visitors_runtime: TestClient
) -> None:
    meet(visitors_runtime)
    ada = as_visitor("tab-ada-0001")
    for turn in range(3):
        thread = "thread-a" if turn < 2 else "thread-b"
        response = visitors_runtime.post(
            AGUI, headers=ada, json=agui(thread, f"Turn {turn}")
        )
        assert response.status_code == 200, response.text
        events_of(response)
    refused = visitors_runtime.post(
        AGUI, headers=ada, json=agui("thread-c", "One more")
    )
    assert refused.status_code == 429
    assert refused.json()["detail"] == (
        "You have taken today's 3 turns without an account: sign in to keep going, or come back tomorrow."
    )
    # Another visitor's are their own.
    assert (
        visitors_runtime.post(
            AGUI, headers=as_visitor("tab-bob-0002"), json=agui("thread-d")
        ).status_code
        == 200
    )


def test_an_allowlisted_visitor_is_not_counted_turns(
    runtime: Runtime, visitors_runtime: TestClient
) -> None:
    """ai-inference's allowlist exempts the address: past the day's 3 turns."""
    meet(visitors_runtime)
    exempt = {"Authorization": "Bearer u:tab-eve-0005:at:notes"}
    for turn in range(5):
        response = visitors_runtime.post(
            AGUI, headers=exempt, json=agui(f"thread-e{turn}", f"Turn {turn}")
        )
        assert response.status_code == 200, response.text
        events_of(response)


def test_an_allowlisted_visitors_session_still_has_its_minutes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(visitors.SESSION_MINUTES_ENV, "15")
    monkeypatch.setenv(visitors.TURNS_ENV, "1")
    visitors.forget_turns()
    now = datetime.now(timezone.utc).isoformat()
    for _ in range(3):
        assert admit_turn("tab-eve-0005", now, unlimited=True) == ""
    # Not counted: an ordinary turn of the same visitor is still their first.
    assert admit_turn("tab-eve-0005", now) == ""
    started = datetime.now(timezone.utc) - timedelta(minutes=16)
    assert admit_turn("tab-eve-0005", started.isoformat(), unlimited=True) == (
        "This conversation without an account has had its 15 minutes: start a new one, or sign in to keep going."
    )
    visitors.forget_turns()


def test_a_session_lives_so_many_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(visitors.SESSION_MINUTES_ENV, "15")
    visitors.forget_turns()
    started = datetime.now(timezone.utc) - timedelta(minutes=16)
    assert admit_turn("tab-ada-0001", started.isoformat()) == (
        "This conversation without an account has had its 15 minutes: start a new one, or sign in to keep going."
    )
    assert admit_turn("tab-ada-0001", datetime.now(timezone.utc).isoformat()) == ""


def test_limits_that_are_not_numbers_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(visitors.TURNS_ENV, "many")
    with pytest.raises(ValueError, match="is not a whole number"):
        visitors.turns_a_day()
    monkeypatch.setenv(visitors.TURNS_ENV, "0")
    with pytest.raises(ValueError, match="is not a positive number"):
        visitors.turns_a_day()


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
        #: The Operator's Agent the deployment runs, as ai-agents names it.
        self.agent_uid = "app-1"
        #: Why a visitor may not talk to it, as ai-agents says it to nobody.
        self.reason = "Without an account it is not run."
        #: How many times ai-agents was asked.
        self.asked = 0
        self.made: List[Tuple[str, Optional[Dict[str, Any]]]] = []

    async def resolve(self, slug: str) -> Tuple[int, Dict[str, Any]]:
        self.asked += 1
        if slug != "notes":
            return 404, {"detail": "No agent is at this address."}
        return 200, {
            "visitor": True,
            "deployment": {
                "uid": "dep-1",
                "agent_uid": self.agent_uid,
                "version": self.version,
                "account_uid": "u-owner",
            },
            "spec": ASSISTANT,
            "session": {
                "opens": self.opens,
                "reason": "" if self.opens else self.reason,
            },
            "running": self.opens,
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
    """An address the runtime that serves its deployment (dep-1) resolves.

    Yields
    ------
    Address
        The resolver in use, removed after the test.
    """
    from agent_runtimes.agents import principal

    monkeypatch.setattr(principal, "deployments_served", lambda: ["dep-1"])
    found = Address()
    use_address_resolver(found.resolve, found.make)
    visitors.forget_addresses()
    yield found
    use_address_resolver()
    visitors.forget_addresses()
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
    # Let in a moment ago and held: ai-agents is not asked at every call.
    assert address.asked == 1
    address.version = 3
    asyncio.run(ensure_address_agent("at:notes", fresh=True))
    assert [(name, bool(body)) for name, body in address.made][1:] == [
        ("at-notes", False),
        ("at-notes", True),
    ]


def test_an_address_agent_serves_the_agent_ai_agents_names_or_is_not_made(
    address: Address,
) -> None:
    """ai-agents names a deployment's agent ``agent_uid``: the visitors' agent serves it.

    Read as ``agentspec_uid``, which ai-agents no longer answers, the agent was made
    serving no agent, and its runs reached nothing of the gateway: the Shopper's
    public demo answered without its Online Shop tools (run1, 6 December 2026).
    """
    address.agent_uid = "01AGENT"
    asyncio.run(ensure_address_agent("at:notes"))
    made = address.made[0][1] or {}
    assert made["agentspec_instance"]["agentspec_uid"] == "01AGENT"
    address.agent_uid = ""
    with pytest.raises(AddressRefused) as refused:
        asyncio.run(ensure_address_agent("at:notes", fresh=True))
    assert refused.value.status == 409
    assert "agent_uid" in refused.value.reason


def test_an_address_let_in_is_asked_of_ai_agents_again_after_a_moment(
    address: Address, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its owner closing it, or it no longer running, is heard by a visitor already talking."""
    asyncio.run(ensure_address_agent("at:notes"))
    address.opens = False
    address.reason = "Notes Assistant is not running: only its owner starts it."
    # Within the moment, believed; asked afresh (a new session), refused at once.
    assert asyncio.run(ensure_address_agent("at:notes")) == "at-notes"
    with pytest.raises(AddressRefused) as fresh:
        asyncio.run(ensure_address_agent("at:notes", fresh=True))
    assert fresh.value.reason == address.reason
    # And once the moment has passed, without being asked for.
    address.opens = True
    asyncio.run(ensure_address_agent("at:notes", fresh=True))
    address.opens = False
    monkeypatch.setattr(visitors, "ADDRESS_SECONDS", 0.0)
    with pytest.raises(AddressRefused) as later:
        asyncio.run(ensure_address_agent("at:notes"))
    assert (later.value.status, later.value.reason) == (401, address.reason)


def test_an_address_this_runtime_does_not_serve_is_never_made_here(
    address: Address, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another agent's address, public and running elsewhere: refused, nothing made."""
    from agent_runtimes.agents import principal

    monkeypatch.setattr(principal, "deployments_served", lambda: ["dep-other"])
    with pytest.raises(AddressRefused) as refused:
        asyncio.run(ensure_address_agent("at:notes"))
    assert (refused.value.status, refused.value.reason) == (
        403,
        visitors.NOT_SERVED_HERE,
    )
    monkeypatch.setattr(principal, "deployments_served", lambda: [])
    with pytest.raises(AddressRefused):
        asyncio.run(ensure_address_agent("at:notes"))
    assert address.made == []
    # A token names an address and nothing else: an example's id reaches no agent.
    with pytest.raises(ValueError):
        visitors.agent_of("web-investigator")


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


# --- a visitor, on the runtime their agent runs on ------------------------------------

STATE = "/api/v1/agents/notes-assistant/plugins/state"
AT_NOTES = {
    "agentspec_uid": "app-1",
    "deployment_uid": "dep-1",
    "version": 2,
    "visitor_app": "at:notes",
    "owner_uid": "u-owner",
}


@pytest.fixture()
def kept_runtime(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Tuple[TestClient, Address]]:
    """The runtime deployment dep-1 runs on, always on: its agent made by the
    keeper, visitors told apart by their token, their address's agent made as
    the create route makes it.
    """
    from agent_runtimes.app import create_app
    from agent_runtimes.models.models import remember_agentspec_instance

    monkeypatch.setenv(visitors.TURNS_ENV, "2")
    monkeypatch.setattr(routes, "VERIFIER", Visitors())
    kept = {"agentspec_uid": "app-1", "deployment_uid": "dep-1", "version": 2}
    # Under an id of its own: on a machine (these tests) two agents of one
    # agent spec id would share a ULID; on a Datalayer runtime each has its own.
    runtime.make("notes-assistant", {**ASSISTANT, "id": "notes-kept"}, kept)
    # As the create route keeps it: what says the runtime serves dep-1.
    remember_agentspec_instance("notes-assistant", kept)
    found = Address()

    async def make(name: str, body: Optional[Dict[str, Any]]) -> Tuple[int, str]:
        found.made.append((name, body))
        if body is not None:
            runtime.make(name, body["agentspec"], body["agentspec_instance"])
            remember_agentspec_instance(name, body["agentspec_instance"])
        return 200, ""

    use_address_resolver(found.resolve, make)
    visitors.forget_turns()
    visitors.forget_addresses()
    with TestClient(create_app(), client=("10.0.0.4", 50000)) as client:
        yield client, found
    use_address_resolver()
    visitors.forget_turns()
    visitors.forget_addresses()


def test_a_visitors_page_asks_which_agent_is_theirs_before_it_follows_it(
    kept_runtime: Tuple[TestClient, Address],
) -> None:
    """No route makes it: held from the visitor's first verified call, said by
    ``GET /agents/current``, and the chat speaks to it by the token's name."""
    client, address = kept_runtime
    visitor = as_visitor("tab-ada-0001")
    said = client.get(CURRENT, headers=visitor)
    assert said.status_code == 200, said.text
    # The agent the token reaches, and the agent the page follows.
    assert (said.json()["agent"], said.json()["app_id"], said.json()["id"]) == (
        "at-notes",
        "notes-assistant",
        "notes-assistant",
    )
    [(name, body)] = address.made
    assert name == "at-notes"
    assert body is not None and body["agentspec_instance"] == AT_NOTES
    held = client.get(STATE).json()["plugins"]
    assert [plugin["name"] for plugin in held] == ["agent-app-notes-assistant"]
    # Asked again, it is not made again.
    assert client.get(CURRENT, headers=visitor).status_code == 200
    assert [name for name, body in address.made if body] == ["at-notes"]
    # The route that made a visitor's agent is gone.
    gone = client.post("/api/v1/agents/visitors/agent", headers=visitor)
    assert gone.status_code in (404, 405)
    # The chat speaks to that agent, and not to the keeper's own.
    answered = client.post(AGUI, headers=visitor, json=agui("thread-at"))
    assert answered.status_code == 200 and answer_of(events_of(answered))
    named = client.post(KEEPERS, headers=visitor, json=agui("thread-named"))
    assert named.status_code == 403
    assert named.json()["detail"] == OTHER_AGENT


def test_a_visitor_is_answered_without_asking_first(
    kept_runtime: Tuple[TestClient, Address],
) -> None:
    """A session opened straight away finds their agent held all the same, and
    their turns a day counted."""
    client, address = kept_runtime
    visitor = as_visitor("tab-ada-0001")
    answered = client.post(AGUI, headers=visitor, json=agui("thread-k1"))
    assert answered.status_code == 200 and answer_of(events_of(answered))
    assert [name for name, body in address.made if body] == ["at-notes"]
    second = client.post(AGUI, headers=visitor, json=agui("thread-k3"))
    assert second.status_code == 200
    third = client.post(AGUI, headers=visitor, json=agui("thread-k4"))
    assert "today's 2 turns" in third.text


@pytest.mark.parametrize(
    "reason",
    [
        "Notes Assistant is not running: only its owner starts it.",
        "Sign in to open it: its owner lets only some people open it.",
        "Notes Assistant has spent its limit for today.",
    ],
)
def test_what_ai_agents_does_not_open_is_refused_in_its_sentence(
    kept_runtime: Tuple[TestClient, Address], reason: str
) -> None:
    """Not running, not public any more, held at its limit: ai-agents' own
    sentence, nothing made, on every route a visitor calls."""
    client, address = kept_runtime
    address.opens = False
    address.reason = reason
    visitor = as_visitor("tab-ada-0001")
    for refused in (
        client.get(CURRENT, headers=visitor),
        client.post(AGUI, headers=visitor, json=agui("thread-closed")),
    ):
        assert refused.status_code == 401, refused.text
        assert refused.json()["detail"] == reason
    assert address.made == []


def test_a_visitor_already_talking_is_refused_once_it_no_longer_opens(
    kept_runtime: Tuple[TestClient, Address],
) -> None:
    client, address = kept_runtime
    visitor = as_visitor("tab-ada-0001")
    assert client.post(AGUI, headers=visitor, json=agui("thread-o1")).status_code == 200
    address.opens = False
    address.reason = "Notes Assistant is not running: only its owner starts it."
    # A new conversation asks ai-agents at once.
    closed = client.post(AGUI, headers=visitor, json=agui("thread-o2"))
    assert closed.status_code == 401 and closed.json()["detail"] == address.reason


def test_another_address_is_refused_on_this_runtime(
    kept_runtime: Tuple[TestClient, Address],
) -> None:
    """A token for address B on the runtime of A: nothing of A, nothing made."""
    client, address = kept_runtime
    elsewhere = as_visitor("tab-ada-0001", "at:elsewhere")
    missing = client.get(CURRENT, headers=elsewhere)
    assert missing.status_code == 404
    on_as_agent = client.post(AGUI, headers=elsewhere, json=agui("thread-b"))
    assert on_as_agent.status_code == 404
    # B exists and is public, and runs on another runtime: not served here.
    real = address.resolve

    async def other(slug: str) -> Tuple[int, Dict[str, Any]]:
        status, said = await real("notes")
        said["deployment"] = {**said["deployment"], "uid": "dep-other"}
        return status, said

    use_address_resolver(other, address.make)
    refused = client.get(CURRENT, headers=elsewhere)
    assert refused.status_code == 403
    assert refused.json()["detail"] == visitors.NOT_SERVED_HERE
    chat = client.post(KEEPERS, headers=elsewhere, json=agui("thread-b2"))
    assert chat.status_code == 403
    # A token for an example of the catalogue, not an address: no agent's.
    example = client.get(
        CURRENT, headers=as_visitor("tab-ada-0001", "web-investigator")
    )
    assert example.status_code == 403 and example.json()["detail"] == OTHER_AGENT
    assert address.made == []


def test_a_runtime_that_serves_no_deployment_refuses_a_visitor(
    remote: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Somebody's own runtime, a sandbox: never a visitor's to reach."""
    made: List[str] = []

    async def make(name: str, body: Any) -> Tuple[int, str]:
        made.append(name)
        return 200, ""

    found = Address()
    use_address_resolver(found.resolve, make)
    try:
        monkeypatch.setattr(routes, "VERIFIER", Visitors())
        refused = remote.get(CURRENT, headers=as_visitor("tab-ada-0001"))
        assert refused.status_code == 403 and refused.json()["detail"] == NOT_HERE
        gone = remote.post(
            "/api/v1/agents/visitors/agent", headers=as_visitor("tab-ada-0001")
        )
        assert gone.status_code in (403, 404, 405)
    finally:
        use_address_resolver()
    assert made == [] and found.asked == 0


def test_the_owner_and_a_person_signed_in_are_answered_as_before(
    kept_runtime: Tuple[TestClient, Address],
) -> None:
    """Visitors change nothing for them: the keeper's agent answers, no visitor's
    agent is made, no turn of theirs is counted as a visitor's."""
    from agent_runtimes.agents import principal

    client, address = kept_runtime

    async def principal_of(deployment: str, bearer: str) -> Dict[str, Any]:
        return {
            "access_token": "p-token",
            "expires_in": 3600,
            "principal_uid": "principal-7",
        }

    async def opens(deployment: str, bearer: str) -> Tuple[int, str]:
        return 200, ""

    principal.use_asker(principal_of)
    opening.use_opener(opens)
    try:
        for person in ("u-owner", "u-ada"):
            headers = {"Authorization": f"Bearer {person}"}
            # More turns than a visitor has in a day (2 here): not a visitor's.
            for turn in range(3):
                answered = client.post(
                    KEEPERS, headers=headers, json=agui(f"thread-{person}-{turn}")
                )
                assert answered.status_code == 200, answered.text
                assert answer_of(events_of(answered))
            said = client.get(CURRENT, headers=headers)
            assert "agent" not in said.json()
    finally:
        principal.use_asker(None)
        opening.use_opener(None)
        principal.forget_principal_token("dep-1")
    assert address.made == [] and address.asked == 0


def test_a_visitors_token_is_verified_where_a_deployment_is_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A runtime serving a deployment asks ai-inference who the visitor is;
    one serving none refuses them."""
    from agent_runtimes.agents import principal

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
    token = _token(sub="anonymous:j", aud=visitors.ANONYMOUS_AUDIENCE)
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: True)
    assert _verify(token) == Caller(
        kind="visitor", uid="tab-ada-0001", agentspec_uid="at:notes"
    )
    monkeypatch.setattr(principal, "a_deployment_is_served", lambda: False)
    with pytest.raises(CallerRefused) as refused:
        _verify(_token(sub="anonymous:k", aud=visitors.ANONYMOUS_AUDIENCE))
    assert (refused.value.status, refused.value.reason) == (403, NOT_HERE)


def test_a_visitors_turn_on_a_deployment_calls_its_models_as_its_principal(
    monkeypatch,
) -> None:
    """Its owner pays for whoever they let reach it: a visitor's turn calls the
    models with the deployment's principal's token, as every other turn, and
    never with the visitor's own (which no model call is made with)."""
    from agent_runtimes.agents import principal
    from agent_runtimes.models import models

    asked: list = []

    def api_key_for(deployment):
        async def key() -> str:
            asked.append(deployment)
            return "principal-token"

        return key

    monkeypatch.setattr(principal, "api_key_for", api_key_for)
    monkeypatch.setattr(principal, "deployment_of", lambda instance: "dep-1")
    monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "https://inference.example")
    model = models.resolve_model_for_inference_provider(
        "bedrock:us.anthropic.claude-sonnet-4-6",
        "datalayer",
        agentspec_instance={"agentspec_uid": "app-1", "deployment_uid": "dep-1"},
    )
    # The provider the client asks its key of is private to it.
    client: Any = model.client

    async def a_visitor() -> str:
        use_turn_token("visitor-token")
        return await client._api_key_provider()

    assert asyncio.run(a_visitor()) == "principal-token"
    assert asked == ["dep-1"]
    assert not hasattr(visitors, "or_visitors_key")


def test_nothing_is_kept_of_the_agent_only_visitors_talk_to() -> None:
    from agent_runtimes.agents.record import ALWAYS_KEPT

    app = load_agent(ASSISTANT)
    for kind in sorted(ALWAYS_KEPT):
        # What any other agent of the runtime always keeps, this one does not.
        assert AgentRecorder(app=app).kept(kind)
        assert not AgentRecorder(app=app, visitors=True).kept(kind)
