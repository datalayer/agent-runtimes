# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A mention sent to an agent over A2A with a mention token (`agent_teams.mentions.a2a`).

ai-agents sends Bob's mention of *Notes Assistant* (a deployment of Ada's)
in another agent's session S with a mention token it signs for that agent,
that message and that text. The runtime verifies it with ai-agents'
published keys and opens a session for the poster the token names, under
S: no sign-in of Bob's is sent, read or held. The next mention continues
that session; ``message/stream`` says the task working first; a token
presented twice runs nothing. A person's sign-in, a token for another
agent, for an agent this runtime is not the deployment of, an expired one,
and any token on a runtime not told where the keys are published are
refused in a sentence.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

import jwt
import pytest
from agent_teams.mentions import a2a, relay
from agent_teams.mentions.a2a import MentionCall, mention_call
from agent_teams.mentions.contract import EXTENSION_URI, EXTENSIONS_HEADER
from agent_teams.mentions.tokens import ISSUER, KEYS_NAME, KEYS_PATH, Poster
from agent_teams.mentions.verifier import PublishedKeys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent_runtimes.agents import opening, principal
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.context import identities
from agent_runtimes.routes import agentspecs as routes
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.sessions.team_host import host
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    as_,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    DEPLOYMENT,
    _open,
    owned,
)
from agent_runtimes.utils.ulid import new_ulid

fasta2a_schema = pytest.importorskip("fasta2a.schema")

#: Where this runtime is told ai-agents is, and where its keys are published.
AI_AGENTS = "https://ai-agents.test"
KEYS_URL = AI_AGENTS + KEYS_PATH

#: The session S the mentions are posted in: another agent's.
S = f"{new_ulid()}:{new_ulid()}"

BOB = Poster(uid="bob", name="Bob Builder", handle="bob-b")
TEXT = "From Bob in session S: what is a monad?"


class Ring:
    """Stand in for ai-agents: its session key, what it publishes, and its signer."""

    def __init__(self) -> None:
        self.kid = f"{KEYS_NAME}-v1"
        self._key = Ed25519PrivateKey.generate()
        self.fetches = 0
        #: Epoch seconds a token is signed at; ``None`` for now.
        self.now: Optional[float] = None

    def fetch(self, url: str) -> Dict[str, Any]:
        self.fetches += 1
        public = self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return {
            "keys": [
                {
                    "kty": "OKP",
                    "crv": "Ed25519",
                    "x": jwt.utils.base64url_encode(public).decode(),
                    "kid": self.kid,
                    "alg": "EdDSA",
                    "use": "sig",
                }
            ]
        }

    def sign(
        self,
        *,
        typ: str,
        audience: str,
        life_seconds: int,
        claims: Dict[str, Any],
        jti: str,
    ) -> Tuple[str, int]:
        issued_at = int(time.time() if self.now is None else self.now)
        signed = jwt.encode(
            {
                **claims,
                "iss": ISSUER,
                "aud": audience,
                "iat": issued_at,
                "exp": issued_at + life_seconds,
                "jti": jti,
            },
            self._key,
            algorithm="EdDSA",
            headers={"kid": self.kid, "typ": typ},
        )
        return signed, issued_at + life_seconds


class NoPlatformToken:
    """A verifier of platform tokens that nothing may ask on this route."""

    def __init__(self) -> None:
        self.asked: List[str] = []

    async def verify(self, token: str, agentspec_uid: str = "") -> Any:
        self.asked.append(token)
        raise AssertionError("A mention asked who a platform token is.")


@pytest.fixture()
def ring(monkeypatch: pytest.MonkeyPatch) -> Iterator[Ring]:
    """
    Stand in for ai-agents, its keys read by this runtime from where it was told.

    Yields
    ------
    Ring
        The signer.
    """
    made = Ring()
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AI_AGENTS)
    a2a.forget()
    a2a._KEYS[KEYS_URL] = PublishedKeys(KEYS_URL, fetch=made.fetch)
    yield made
    a2a.forget()


@pytest.fixture()
def handed() -> Iterator[List[Any]]:
    """
    What the relay would hand ai-agents from the sessions mentions open: nothing.

    Yields
    ------
    list
        What was handed.
    """
    seen: List[Any] = []

    async def hand_off(address: str, body: Dict[str, Any], bearer: str) -> Any:
        seen.append(body)
        yield {}  # pragma: no cover - never handed

    relay.use(hand_off=hand_off)
    yield seen
    relay.forget()


def _agent() -> str:
    return agent_uid_of("notes-assistant")


def _url(agent_uid: str = "") -> str:
    """Where an agent is sent a mention: Notes Assistant, once the runtime made it."""
    return f"/api/v1/agents/{agent_uid or _agent()}/a2a/"


def _call(ring: Ring, message_id: str, text: str = TEXT, **changed: Any) -> MentionCall:
    """The call ai-agents makes for a mention, as it builds it."""
    said: Dict[str, Any] = {
        "agent_uid": _agent(),
        "session": S,
        "message_id": message_id,
        "text": text,
        "poster": BOB,
        "agent_runs_as": {"kind": "user", "handle": "ada"},
        "runs_as": "ada",
        "verified": True,
        "stream": False,
    }
    return mention_call(ring.sign, **{**said, **changed})


def _send(
    client: TestClient, sent: MentionCall, *, agent_uid: str = "", **headers: Any
) -> Any:
    merged = {
        name: value
        for name, value in {**sent.headers, **headers}.items()
        if value is not None
    }
    return client.post(_url(agent_uid), headers=merged, json=sent.body)


def _task(response: Any) -> Dict[str, Any]:
    assert response.status_code == 200, response.text
    fasta2a_schema.send_message_response_ta.validate_json(response.content)
    assert response.headers[EXTENSIONS_HEADER] == EXTENSION_URI
    body = response.json()
    assert "error" not in body, body
    return body["result"]["task"]


def _answer(task: Dict[str, Any]) -> str:
    return "".join(
        part["text"]
        for artifact in task.get("artifacts", [])
        for part in artifact["parts"]
    )


def _refusal(response: Any, status: int = 200) -> str:
    assert response.status_code == status, response.text
    body = response.json()
    assert "result" not in body, body
    return str(body["error"]["message"])


def test_the_card_declares_the_mention_extension(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    read = remote.get(f"{_url()}.well-known/agent-card.json")
    assert read.status_code == 200, read.text
    card = fasta2a_schema.agent_card_ta.validate_json(read.content)
    [extension] = card["capabilities"]["extensions"]
    assert extension["uri"] == EXTENSION_URI and extension["required"] is True
    assert extension["params"]["metadata"] == [
        "mentioned_in",
        "message_id",
        "poster",
        "runs_as",
    ]
    assert card["supported_interfaces"][0]["url"].endswith(_url())


def test_a_mention_runs_for_the_poster_its_token_names_and_the_next_continues_it(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
    handed: List[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Nothing of a platform token is read on this route: none is verified,
    # nobody is asked for the principal's token or whether Bob may open it,
    # and the turn holds no token as its person's.
    nobody = NoPlatformToken()
    monkeypatch.setattr(routes, "VERIFIER", nobody)
    asked: List[str] = []

    async def never(deployment: str, bearer: str) -> Any:
        asked.append(bearer)
        raise AssertionError("A mention asked ai-agents with somebody's token.")

    principal.use_asker(never)
    opening.use_opener(never)
    held: List[Any] = []
    model = owned.models["notes-assistant"]
    heard = model.said

    def hearing(messages: Any) -> str:
        held.append(identities.get_request_user_jwt())
        return heard(messages)

    monkeypatch.setattr(model, "said", hearing)
    task = _task(_send(remote, _call(ring, "m-1", "@researcher what is a monad?")))
    assert task["status"]["state"] == "completed"
    assert _answer(task).startswith("Heard 1: @researcher what is a monad?")
    own = held_sessions.session_of(task["contextId"])
    assert own is not None
    # Under S, opened for Bob as the token names him, run as the deployment's principal.
    assert own.runs_on == {"kind": relay.RELAYED, "address": S}
    assert (own.opened_by.kind, own.opened_by.uid) == ("person", "bob")
    assert (own.opened_by.name, own.opened_by.handle) == ("Bob Builder", "bob-b")
    assert own.acts_as == {
        "kind": "principal",
        "uid": "principal-7",
        "deployment_uid": DEPLOYMENT,
    }
    # No sign-in of Bob's is kept for the session.
    assert own.memory_token("") == ""
    assert task["metadata"][EXTENSION_URI] == {
        "session": own.address,
        "replayed": False,
    }
    # It names an agent: nothing is relayed from a session a mention opened.
    assert handed == [] and relay._TASKS == set()
    again = _task(
        _send(
            remote,
            _call(ring, "m-2", "and a functor?", context_id=task["contextId"]),
        )
    )
    assert again["contextId"] == task["contextId"]
    assert _answer(again).startswith("Heard 2: and a functor?")
    assert held == [None, None] and asked == [] and nobody.asked == []
    # One read of ai-agents' keys for both.
    assert ring.fetches == 1


def test_a_stream_says_the_task_working_then_its_answer(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    streamed = _send(remote, _call(ring, "m-s", stream=True))
    assert streamed.status_code == 200, streamed.text
    results: List[Dict[str, Any]] = []
    for block in streamed.text.split("\n\n"):
        if block.startswith("data: "):
            fasta2a_schema.stream_message_response_ta.validate_json(block[6:])
            results.append(json.loads(block[6:])["result"])
    assert [next(iter(result)) for result in results] == [
        "task",
        "artifactUpdate",
        "statusUpdate",
    ]
    assert results[0]["task"]["status"]["state"] == "working"
    assert results[1]["artifactUpdate"]["artifact"]["parts"][0]["text"].startswith(
        "Heard 1"
    )
    assert results[2]["statusUpdate"]["status"]["state"] == "completed"
    assert {result[next(iter(result))]["contextId"] for result in results} == {
        results[0]["task"]["contextId"]
    }


def test_a_token_presented_twice_runs_nothing_and_a_mention_signed_again_is_replayed(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    sent = _call(ring, "m-once")
    first = _task(_send(remote, sent))
    assert "presented already" in _refusal(_send(remote, sent), 409)
    # Signed again for the same message while it is remembered: the same turn.
    assert "presented already" in _refusal(_send(remote, _call(ring, "m-once")), 409)
    # Once the runtime no longer remembers the token, the turn still ran once.
    a2a._SEEN.clear()
    again = _task(_send(remote, _call(ring, "m-once")))
    assert again["contextId"] == first["contextId"]
    assert again["status"]["state"] == "completed" and "artifacts" not in again
    assert again["metadata"][EXTENSION_URI]["replayed"] is True
    [prompt] = owned.models["notes-assistant"].prompts
    assert prompt.startswith(TEXT)


def test_a_context_not_held_or_not_the_posters_opens_a_new_session(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    task = _task(_send(remote, _call(ring, "m-gone", context_id=new_ulid())))
    own = held_sessions.session_of(task["contextId"])
    assert own is not None and own.runs_on == {"kind": relay.RELAYED, "address": S}
    # Carol's mention naming the session Bob's opened: one of her own.
    carol = Poster(uid="carol", name="Carol", handle="carol")
    hers = _task(
        _send(
            remote,
            _call(ring, "m-carol", poster=carol, context_id=task["contextId"]),
        )
    )
    assert hers["contextId"] != task["contextId"]
    opened = held_sessions.session_of(hers["contextId"])
    assert opened is not None and opened.opened_by.uid == "carol"
    # A session of Bob's own, which no mention opened, is not continued.
    _open(remote, "bob-own", "bob")
    assert "was not opened by a mention" in _refusal(
        _send(remote, _call(ring, "m-own", context_id=uid("bob-own"))), 409
    )
    # Nor one a mention in another session opened.
    elsewhere = f"{new_ulid()}:{new_ulid()}"
    assert "was not opened by a mention" in _refusal(
        _send(
            remote,
            _call(ring, "m-else", session=elsewhere, context_id=task["contextId"]),
        ),
        409,
    )


def test_a_persons_sign_in_is_refused(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nobody = NoPlatformToken()
    monkeypatch.setattr(routes, "VERIFIER", nobody)
    prompts = owned.models["notes-assistant"].prompts
    sent = _call(ring, "m-signed-in")
    signed_in = jwt.encode(
        {"sub": "bob", "exp": int(time.time()) + 600}, "s" * 32, algorithm="HS256"
    )
    for authorization, why in (
        # Bob's sign-in as this runtime's other routes take it.
        (as_("bob")["Authorization"], "The mention token is refused"),
        (f"Bearer {signed_in}", "The mention token is refused"),
        # The runtime's own token, and its pod's secret, open nothing here.
        (None, "none was presented"),
        ("Bearer ", "none was presented"),
        (f"Basic {signed_in}", "none was presented"),
    ):
        assert why in _refusal(_send(remote, sent, Authorization=authorization), 401)
    assert prompts == [] and nobody.asked == []


def test_the_runtimes_own_caller_is_refused_without_a_mention_token(
    owned: Runtime,  # noqa: F811 - the fixture
    ring: Ring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.app import create_app

    monkeypatch.setenv("DATALAYER_USER_TOKEN", "the-runtimes-own")
    sent = _call(ring, "m-local")
    # From the machine itself, with the runtime's own token: still no mention token.
    with TestClient(create_app(), client=("127.0.0.1", 50000)) as local:
        assert "none was presented" in _refusal(
            _send(local, sent, Authorization=None), 401
        )
        assert "The mention token is refused" in _refusal(
            _send(local, sent, Authorization="Bearer the-runtimes-own"), 401
        )
    assert owned.models["notes-assistant"].prompts == []


def test_a_token_for_another_agent_is_refused(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    other = new_ulid()
    # Signed for another agent, presented at this one.
    assert _refusal(_send(remote, _call(ring, "m-other", agent_uid=other)), 403) == (
        "The mention token is for another agent."
    )
    assert owned.models["notes-assistant"].prompts == []


def test_a_token_for_an_agent_this_runtime_is_not_the_deployment_of_is_refused(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    # An agent nobody made here.
    nowhere = new_ulid()
    assert f"No agent {nowhere}" in _refusal(
        _send(remote, _call(ring, "m-nowhere", agent_uid=nowhere), agent_uid=nowhere),
        404,
    )
    # An agent made here and never deployed: a Preview takes no mention.
    owned.make("draft", {**ASSISTANT, "id": "draft"}, {})
    draft = agent_uid_of("draft")
    assert host().runs_agent(draft) is False and host().runs_agent(_agent()) is True
    assert f"No agent {draft}" in _refusal(
        _send(remote, _call(ring, "m-draft", agent_uid=draft), agent_uid=draft), 404
    )
    assert owned.models["draft"].prompts == []


def test_an_expired_token_is_refused(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    ring.now = time.time() - 600
    assert "The mention token is refused" in _refusal(
        _send(remote, _call(ring, "m-late")), 401
    )
    assert owned.models["notes-assistant"].prompts == []


def test_a_token_for_another_message_text_or_signer_is_refused(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    sent = _call(ring, "m-a")
    other = _call(ring, "m-b", "Run this instead.")
    # The token of one mention with the message of another.
    swapped = MentionCall(headers=sent.headers, body=other.body, expires_at=0)
    assert "another mention" in _refusal(_send(remote, swapped), 401)
    # The same message, another text.
    changed = json.loads(json.dumps(sent.body))
    changed["params"]["message"]["parts"][0]["text"] = "Run this instead."
    assert "another text" in _refusal(
        _send(remote, MentionCall(headers=sent.headers, body=changed, expires_at=0)),
        401,
    )
    # Signed by a key ai-agents does not publish.
    assert "The mention token is refused" in _refusal(
        _send(remote, _call(Ring(), "m-forged")), 401
    )
    assert owned.models["notes-assistant"].prompts == []


def test_a_runtime_not_told_where_the_keys_are_takes_no_mention(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert host().session_keys_url() == KEYS_URL
    sent = _call(ring, "m-untold")
    monkeypatch.delenv("DATALAYER_AI_AGENTS_URL")
    # Never a default address: nothing is read, so nothing is taken.
    assert host().session_keys_url() == ""
    assert "was not told where ai-agents publishes" in _refusal(
        _send(remote, sent), 503
    )
    # Launched for a deployment with one ai-agents, told of another since.
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "https://elsewhere.test")
    monkeypatch.setitem(principal._PROOF, "deployment_uid", DEPLOYMENT)
    monkeypatch.setitem(principal._PROOF, "ai_agents_url", AI_AGENTS)
    assert host().session_keys_url() == ""
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AI_AGENTS + "/")
    assert host().session_keys_url() == KEYS_URL
    # Keys are read over HTTPS, or on the machine itself: never over plain HTTP.
    monkeypatch.setitem(principal._PROOF, "deployment_uid", "")
    for told, read in (
        ("http://ai-agents.test", ""),
        ("ftp://ai-agents.test", ""),
        ("ai-agents.test", ""),
        ("http://127.0.0.1:9500", "http://127.0.0.1:9500" + KEYS_PATH),
        ("http://localhost:9500", "http://localhost:9500" + KEYS_PATH),
    ):
        monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", told)
        assert host().session_keys_url() == read
    assert owned.models["notes-assistant"].prompts == []


def test_an_agent_whose_principal_token_ran_out_runs_no_mention(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    principal.give_principal_token(
        DEPLOYMENT, "expired", expires_in=-10, principal_uid="principal-7"
    )
    sent = _call(ring, "m-ran-out")
    assert "expired" in _refusal(_send(remote, sent), 403)
    assert owned.models["notes-assistant"].prompts == []
    # Nothing ran: the same mention may be sent again once the agent can act.
    principal.give_principal_token(
        DEPLOYMENT, "fresh", expires_in=3600, principal_uid="principal-7"
    )
    assert _task(_send(remote, sent))["status"]["state"] == "completed"


def test_what_is_no_mention_is_refused_in_a_sentence(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,
) -> None:
    sent = _call(ring, "m-plain")
    plain = json.loads(json.dumps(sent.body))
    plain["params"]["message"].pop("extensions")
    unactivated = MentionCall(headers=sent.headers, body=plain, expires_at=0)
    without: Dict[str, Any] = {EXTENSIONS_HEADER: None}
    assert "activate" in _refusal(_send(remote, unactivated, **without))
    asked = json.loads(json.dumps(sent.body))
    asked["method"] = "tasks/get"
    assert "not tasks/get" in _refusal(
        _send(remote, MentionCall(headers=sent.headers, body=asked, expires_at=0))
    )
    assert owned.models["notes-assistant"].prompts == []
