# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An attached agent is let in by its token and a proof by its machine's key,
checked on the runtime with ai-agents' published keys: on the session's
messages routes and on its socket, where the token is renewed and where it
ends. Nobody is asked per call.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from agent_teams.mentions import presented
from agent_teams.mentions.proofs import MachineKey, hello_proof, http_proof
from agent_teams.mentions.tokens import AttachedToken, RunsAs, Sponsor
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agent_runtimes.agents.callers import (
    SESSION_TOKEN_AS_BEARER,
    Caller,
    CallerRefused,
    CallerVerifier,
)
from agent_runtimes.routes import agentspecs
from agent_runtimes.sessions import agent_uid_of, attached
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    S,
    as_,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_joins import (  # noqa: F401 - fixtures
    NAMES,
    _users,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    _open,
    owned,
)
from agent_runtimes.tests.test_team_e2e import _hello, _receive
from agent_runtimes.tests.test_team_turns import Ring, ring  # noqa: F401 - fixture
from agent_runtimes.utils.ulid import new_ulid

CLAUDE = new_ulid()
INVITE = new_ulid()
KEY = MachineKey.generate()
OTHER_KEY = MachineKey.generate()
ORIGIN = "http://testserver"


class People:
    """Every bearer token is the person it names; what it was asked is kept."""

    def __init__(self) -> None:
        self.asked: List[str] = []

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        self.asked.append(token)
        return Caller(kind="person", uid=token, name=NAMES.get(token, ""), handle=token)


@pytest.fixture()
def people(
    owned: Any,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[People]:
    verifier = People()
    monkeypatch.setattr(agentspecs, "VERIFIER", verifier)
    yield verifier
    attached.forget()


def _session(client: TestClient, name: str) -> Tuple[str, str]:
    """A session Bob opened: its address, and where its routes are."""
    _open(client, name, "bob")
    return f"{agent_uid_of('notes-assistant')}:{uid(name)}", f"{S()}/{uid(name)}"


def _token(
    ring: Ring,  # noqa: F811 - the fixture's value
    address: str,
    *,
    key: MachineKey = KEY,
    agent: str = CLAUDE,
    invite: str = INVITE,
    signed_at: float = 0.0,
) -> str:
    """The attached token ai-agents signs for a key its sponsor approved."""
    shape = AttachedToken(
        session=address.upper(),
        agent_uid=agent,
        jkt=key.jkt,
        invite=invite,
        client="claude-code",
        name="Claude Code",
        emoji="",
        sponsor=Sponsor("bob", "Bob"),
        runs_as=RunsAs("user", "bob"),
        own_account=True,
        invite_expires="2100-01-01T00:00:00Z",
    )
    ring.now = signed_at or None
    try:
        signed, _ = ring.sign(
            typ=AttachedToken.TYP,
            audience=shape.audience,
            life_seconds=AttachedToken.LIFE_S,
            claims=shape.claims(),
            jti=new_ulid(),
        )
    finally:
        ring.now = None
    return signed


def _presented(
    token: str, method: str, path: str, *, key: MachineKey = KEY
) -> Dict[str, str]:
    """The headers an attached agent's bridge sends: the token and a proof for this call."""
    return {
        "Authorization": f"DPoP {token}",
        "DPoP": http_proof(key, method=method, url=f"{ORIGIN}{path}", token=token),
    }


def _mentioned(name: str, address: str, token_agent: str = CLAUDE) -> None:
    """Stand in for a mention handed to the attached agent: it may post on it."""
    from agent_runtimes.agents import sessions as held

    live = held.session_of(uid(name))
    caller = Caller(
        kind="attached",
        uid=token_agent,
        name="Claude Code",
        handle="bob",
        visit=INVITE,
        session=address,
        client="claude-code",
        sponsor=("bob", "Bob"),
        expires_at=time.time() + 300,
    )
    attached._entry(live, caller).guard.mention_opened("m1")


# --- the messages routes ---------------------------------------------------------------------


def test_a_token_with_its_proof_reads_and_posts_and_nobody_is_asked(
    people: People,
    ring: Ring,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    address, at = _session(remote, "key-reads")
    token = _token(ring, address)
    people.asked.clear()
    path = f"{at}/messages"
    read = remote.get(path, headers=_presented(token, "GET", path))
    assert read.status_code == 200, read.text
    _mentioned("key-reads", address)
    posted = remote.post(
        path,
        headers=_presented(token, "POST", path),
        json={"text": "Done.", "external_event_id": "m1"},
    )
    assert posted.status_code == 200, posted.text
    again = remote.get(path, headers=_presented(token, "GET", path))
    said = again.json()["messages"][-1]
    assert "Done." in json.dumps(said)
    # Checked here: no platform token was verified, and ai-agents' keys were
    # read once for the three calls.
    assert people.asked == [] and ring.fetches == 1


def test_a_token_without_its_keys_proof_is_refused(
    people: People,
    ring: Ring,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    address, at = _session(remote, "key-refused")
    other, other_at = _session(remote, "key-other")
    token = _token(ring, address)
    people.asked.clear()
    path = f"{at}/messages"
    good = _presented(token, "GET", path)

    def refused(headers: Dict[str, str], method: str = "GET", where: str = path) -> Any:
        return remote.request(method, where, headers=headers, json={"text": "Hi"})

    # A copied token, with no proof, or with a proof by another key.
    assert refused({"Authorization": good["Authorization"]}).status_code == 401
    stolen = refused(_presented(token, "GET", path, key=OTHER_KEY))
    assert stolen.status_code == 401 and "proof" in stolen.json()["detail"]
    # A proof presented once is good once.
    assert refused(good).status_code == 200
    replayed = refused(good)
    assert replayed.status_code == 401
    assert "presented already" in replayed.json()["detail"]
    # A proof for a read posts nothing, and one for a route opens no other.
    assert refused(_presented(token, "GET", path), "POST").status_code == 401
    assert refused(_presented(token, "GET", f"{other_at}/messages")).status_code == 401
    # The token of a session is refused on another, and on any other route.
    elsewhere = refused(
        _presented(token, "GET", f"{other_at}/messages"),
        where=f"{other_at}/messages",
    )
    assert elsewhere.status_code == 403
    assert "another session" in elsewhere.json()["detail"]
    for method, where in (
        ("DELETE", at),
        ("POST", f"{at}/stop"),
        ("GET", f"{at}/rules"),
    ):
        answer = remote.request(method, where, headers=_presented(token, method, where))
        assert answer.status_code == 403, (method, where, answer.text)
    # Expired: refused in a sentence that says what renews it.
    old = _token(ring, address, signed_at=time.time() - 400)
    expired = refused(_presented(old, "GET", path))
    assert expired.status_code == 401 and "expired" in expired.json()["detail"]
    assert expired.headers["www-authenticate"] == "DPoP"
    # Forged: signed by a key ai-agents does not publish.
    forged = _token(Ring(), address)
    assert refused(_presented(forged, "GET", path)).status_code == 401
    assert people.asked == []


def test_an_attached_token_is_no_bearer_token(
    ring: Ring,  # noqa: F811 - the fixture
) -> None:
    address = f"{new_ulid()}:{new_ulid()}"
    token = _token(ring, address)
    with pytest.raises(CallerRefused) as refused:
        asyncio.run(CallerVerifier().verify(token, "app-1"))
    # Said before ai-agents is asked anything.
    assert refused.value.status == 401
    assert refused.value.reason == SESSION_TOKEN_AS_BEARER


def test_with_no_keys_to_read_no_attached_agent_is_let_in(
    people: People,
    ring: Ring,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    address, at = _session(remote, "key-nowhere")
    token = _token(ring, address)
    monkeypatch.delenv("DATALAYER_AI_AGENTS_URL")
    presented.forget()
    path = f"{at}/messages"
    answer = remote.get(path, headers=_presented(token, "GET", path))
    assert answer.status_code == 503 and "session keys" in answer.json()["detail"]


# --- the socket --------------------------------------------------------------------------------


def _nonce(socket: Any) -> str:
    socket.send_text(json.dumps({"t": "nonce"}))
    said = _receive(socket)
    assert said["t"] == "nonce" and len(said["nonce"]) >= 32
    return str(said["nonce"])


def _joined(token: str, nonce: str, key: MachineKey = KEY) -> str:
    return presented.joined(token, hello_proof(key, nonce=nonce, token=token))


def _pong(socket: Any) -> None:
    """Read the socket until its next pong: it is open, and heard the frame."""
    for _ in range(50):
        if _receive(socket)["t"] == "pong":
            return
    raise AssertionError("The socket answered no pong.")


def _closed(socket: Any) -> int:
    """The code the socket closes with, reading what it still says."""
    with pytest.raises(WebSocketDisconnect) as closed:
        for _ in range(50):
            _receive(socket)
    return int(closed.value.code)


def test_the_socket_says_a_nonce_and_takes_a_hello_proved_over_it(
    people: People,
    ring: Ring,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    address, _ = _session(remote, "key-socket")
    token = _token(ring, address)
    people.asked.clear()
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
        nonce = _nonce(socket)
        welcome = _hello(socket, _joined(token, nonce), uid("key-socket"))
        assert welcome["t"] == "welcome"
        assert CLAUDE in attached.LEDGER[uid("key-socket")]
    assert people.asked == []
    # No nonce asked on the connection: no hello of an attached agent is taken.
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            _hello(socket, _joined(token, nonce), uid("key-socket"))
        assert closed.value.code == 4401
    # A hello proved over another connection's nonce, or by another key.
    for key, over in ((KEY, nonce), (OTHER_KEY, "")):
        with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
            fresh = _nonce(socket)
            assert fresh != nonce
            with pytest.raises(WebSocketDisconnect) as closed:
                _hello(socket, _joined(token, over or fresh, key), uid("key-socket"))
            assert closed.value.code == 4401
    # The token of another session.
    elsewhere, _ = _session(remote, "key-socket-other")
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
        fresh = _nonce(socket)
        with pytest.raises(WebSocketDisconnect) as closed:
            _hello(socket, _joined(_token(ring, elsewhere), fresh), uid("key-socket"))
        assert closed.value.code == 4403


def test_a_socket_closes_when_its_token_ends_unless_renewed_on_it(
    people: People,
    ring: Ring,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    address, _ = _session(remote, "key-renew")
    life = AttachedToken.LIFE_S
    # A token with two seconds left.
    short = _token(ring, address, signed_at=time.time() - life + 2)
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
        nonce = _nonce(socket)
        assert _hello(socket, _joined(short, nonce), uid("key-renew"))["t"] == "welcome"
        time.sleep(2.1)
        socket.send_text(json.dumps({"t": "ping"}))
        assert _closed(socket) == 4401
    # Renewed on the socket, with a new proof over its nonce: it stays open.
    short = _token(ring, address, signed_at=time.time() - life + 2)
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
        nonce = _nonce(socket)
        _hello(socket, _joined(short, nonce), uid("key-renew"))
        renewed = _token(ring, address)
        frame = presented.renew_frame(
            renewed, hello_proof(KEY, nonce=nonce, token=renewed)
        )
        socket.send_text(frame)
        time.sleep(2.1)
        socket.send_text(json.dumps({"t": "ping"}))
        _pong(socket)
        # The same renewal said again is a proof presented twice.
        socket.send_text(frame)
        assert _closed(socket) == 4401


def test_a_renewal_is_of_the_same_agent_invite_and_key(
    people: People,
    ring: Ring,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    address, _ = _session(remote, "key-renew-other")
    token = _token(ring, address)
    others: List[Dict[str, Any]] = [
        {"key": OTHER_KEY},
        {"agent": new_ulid()},
        {"invite": new_ulid()},
    ]
    for changed in others:
        with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
            nonce = _nonce(socket)
            _hello(socket, _joined(token, nonce), uid("key-renew-other"))
            other = _token(ring, address, **changed)
            key = changed.get("key", KEY)
            assert isinstance(key, MachineKey)
            socket.send_text(
                presented.renew_frame(other, hello_proof(key, nonce=nonce, token=other))
            )
            assert _closed(socket) == 4403


def test_an_agent_taken_out_is_refused_at_once_whatever_its_token_says(
    people: People,
    ring: Ring,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    address, at = _session(remote, "key-out")
    token = _token(ring, address)
    path = f"{at}/messages"
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
        nonce = _nonce(socket)
        _hello(socket, _joined(token, nonce), uid("key-out"))
        out = remote.delete(f"{at}/attached/{CLAUDE}", headers=as_("bob"))
        assert out.json() == {"success": True, "removed": True}
        assert _closed(socket) == 4403
    # Its token has minutes left: refused all the same, on every way in.
    read = remote.get(path, headers=_presented(token, "GET", path))
    assert read.status_code == 403 and "taken out" in read.json()["detail"]
    with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as socket:
        nonce = _nonce(socket)
        with pytest.raises(WebSocketDisconnect) as closed:
            _hello(socket, _joined(token, nonce), uid("key-out"))
        assert closed.value.code == 4403
    # An agent never connected is refused the same once taken out.
    codex = new_ulid()
    quiet = _token(ring, address, agent=codex, invite=new_ulid())
    assert remote.get(path, headers=_presented(quiet, "GET", path)).status_code == 200
    remote.delete(f"{at}/attached/{codex}", headers=as_("bob"))
    assert remote.get(path, headers=_presented(quiet, "GET", path)).status_code == 403


def test_a_token_signed_after_another_approval_stands_again() -> None:
    session = f"{new_ulid()}:{new_ulid()}"

    def caller(expires_at: float, invite: str = INVITE) -> Caller:
        return Caller(
            kind="attached",
            uid=CLAUDE,
            session=session,
            visit=invite,
            client="claude-code",
            expires_at=expires_at,
        )

    now = time.time()
    try:
        assert attached.ended(caller(now + 200)) == ""
        assert attached.ended(caller(now - 1)) == attached.TOKEN_ENDED
        attached.revoke(session, CLAUDE.lower(), INVITE)
        # Every token that may have been signed before, whatever its invite.
        assert attached.ended(caller(now + 200)) == attached.TAKEN_OUT
        assert attached.ended(caller(now + 299, new_ulid())) == attached.TAKEN_OUT
        # One signed well after, on another invite, stands; the revoked invite never.
        later = now + AttachedToken.LIFE_S + 120
        assert attached.ended(caller(later, new_ulid())) == ""
        assert attached.ended(caller(later)) == attached.TAKEN_OUT
        assert not attached.posts_in(caller(now + 200), session)
    finally:
        attached.forget()
