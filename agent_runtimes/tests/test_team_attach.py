# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent attached to a session: invite, attach, wait.

ai-agents and the runtime are mocked: the invites' routes answer as
ai-agents does, the session's socket says its nonce and hands mentions, and
its messages route answers reads and posts presented with a proof by the
machine's key. An in-memory MCP client drives the bridge's tools.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from agent_teams.mentions import attach as attach_module
from agent_teams.mentions import invites
from agent_teams.mentions.attach import AttachRefused, Bridge, ask_waits
from agent_teams.mentions.attach_tools import AttachServer
from agent_teams.mentions.invites import Grant
from agent_teams.mentions.proofs import (
    MachineKey,
    verify_attach_assertion,
    verify_hello_proof,
    verify_http_proof,
)
from typer.testing import CliRunner

from agent_runtimes.tests.test_sessions_said_live import Socket, _op

AGENT = "01JLEAD000000000000000000A"
SESSION = "01JSESSION0000000000000000"
ADDRESS = f"{AGENT}:{SESSION}"
ATTACHED = "01JATTACHED000000000000000"
KEY = MachineKey.generate()


def _answer(token: str = "att-1", exp: float = 0.0) -> Dict[str, Any]:
    """Answer."""
    return {
        "access_token": token,
        "expires_in": 300,
        "exp": exp or time.time() + 300,
        "invite": {
            "uid": "01JINVITE00000000000000000",
            "session": ADDRESS,
            "sponsor": {"uid": "ann", "name": "Ann"},
            "client": "claude-code",
            "agent_uid": ATTACHED,
            "expires": "2030-01-01T00:00:00+00:00",
            "revoked": False,
            "approved": True,
        },
        "agent": {
            "uid": ATTACHED,
            "name": "Claude Code",
            "emoji": "🤖",
            "client": "claude-code",
        },
    }


def _mention(uid: str = "m1", to: str = ATTACHED, late: bool = False) -> Dict[str, Any]:
    """Mention."""
    when = datetime.now(timezone.utc) + timedelta(minutes=-1 if late else 10)
    return {
        "uid": uid,
        "to": to,
        "text": "From Ada in session …: look at the failing test",
        "by": "Ada",
        "session": ADDRESS,
        "deadline": when.isoformat(),
    }


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> Iterator[List[httpx.Request]]:
    """
    The invites' routes, as ai-agents answers them.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Points the calls at the stand-in.

    Yields
    ------
    list of httpx.Request
        The calls made.
    """
    calls: List[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        """Answer."""
        calls.append(request)
        path = request.url.path
        if path.endswith("/invites") and request.method == "POST":
            return httpx.Response(200, json={"invite": _answer()["invite"]})
        if path.endswith("/attach/token"):
            return httpx.Response(200, json=_answer("att-1"))
        if path.endswith("/attached/codex") and request.method == "PUT":
            return httpx.Response(403, json={"detail": "Not yours."})
        return httpx.Response(404, json={"detail": "No such invite."})

    monkeypatch.setattr(
        "agent_teams.mentions.service.ai_agents_url", lambda: "http://aa"
    )
    invites.use_transport(httpx.MockTransport(answer))
    yield calls
    invites.use_transport(None)


def test_an_invite_is_one_call_and_its_configs_are_paste_ready(ai_agents: Any) -> None:
    """An invite is one call, holds no code, and its configs are paste ready."""
    made = asyncio.run(invites.invite("tok", ADDRESS.lower(), client="codex", hours=2))
    assert set(made) == {"invite"}
    call = ai_agents[0]
    assert call.url.path == f"/api/ai-agents/v1/agents/sessions/{ADDRESS}/invites"
    assert json.loads(call.content) == {
        "client": "codex",
        "sponsor_uid": "",
        "hours": 2,
    }
    assert call.headers["Authorization"] == "Bearer tok"
    configs = invites.client_configs(ADDRESS.lower(), "codex", "agent")
    # The client invited first.
    assert list(configs)[0].startswith("Codex")
    assert (
        f'args = ["sessions", "attach", "{ADDRESS}", "--client", "codex"]'
        in configs["Codex (config.toml)"]
    )
    claude = configs["Claude Code"]
    assert (
        "claude mcp add --scope user --transport stdio datalayer-session -- "
        f"agent sessions attach {ADDRESS} --client claude-code" in claude
    )
    assert "--dangerously-load-development-channels server:datalayer-session" in claude
    vscode = json.loads(configs["VS Code (.vscode/mcp.json)"])
    assert vscode["servers"]["datalayer-session"] == {
        "type": "stdio",
        "command": "agent",
        "args": ["sessions", "attach", ADDRESS, "--client", "copilot"],
    }


def test_a_wrong_client_or_too_long_an_invite_is_refused_before_any_call(
    ai_agents: Any,
) -> None:
    """A wrong client or too long an invite is refused before any call."""
    with pytest.raises(invites.InvitesRefused, match="client is one of"):
        asyncio.run(invites.invite("tok", ADDRESS, client="cursor"))
    with pytest.raises(invites.InvitesRefused, match="168 hours"):
        asyncio.run(invites.invite("tok", ADDRESS, client="codex", hours=500))
    assert ai_agents == []
    with pytest.raises(invites.InvitesRefused, match="Not yours") as refused:
        asyncio.run(invites.set_attached("tok", "codex"))
    assert refused.value.status == 403


def test_the_token_is_asked_with_the_machines_key_and_nobodys_sign_in(
    ai_agents: Any,
) -> None:
    """The token is asked with an assertion by the machine's key: no bearer, no code."""
    session = "01M8P53TTBQCWPW690WYN6S5HM:01M8NTK3FQCP9VVBF92A2ZXVAH"
    grant = asyncio.run(invites.token(KEY, session.lower(), "claude-code"))
    assert grant.token == "att-1" and grant.address == ADDRESS
    call = ai_agents[-1]
    assert call.url.path == "/api/ai-agents/v1/agents/attach/token"
    assert "Authorization" not in call.headers
    said = json.loads(call.content)
    assert set(said) == {"assertion"}
    asserted = verify_attach_assertion(said["assertion"], action="token")
    assert (asserted.jkt, asserted.session, asserted.client) == (
        KEY.jkt,
        session,
        "claude-code",
    )
    # A session that is no address is refused before any call.
    with pytest.raises(invites.InvitesRefused, match="session"):
        asyncio.run(invites.token(KEY, "nowhere", "claude-code"))
    assert len(ai_agents) == 1


class Proved(Socket):
    """The session's ui socket, which says its nonce when asked before the hello."""

    NONCE = "nonce-of-this-connection"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.asked = 0

    async def send(self, text: str) -> None:
        if json.loads(text) == {"t": "nonce"}:
            self.asked += 1
            return
        await super().send(text)

    async def recv(self) -> str:
        if self.asked and not self.sent:
            return json.dumps({"t": "nonce", "nonce": self.NONCE})
        return await super().recv()


class Runtime:
    """The session's messages route, as the runtime answers an attached token."""

    def __init__(self) -> None:
        self.calls: List[httpx.Request] = []
        self.proofs: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        # The token with a proof by the machine's key, for this call: no bearer.
        assert request.headers["Authorization"].startswith("DPoP att-")
        proof = verify_http_proof(
            request.headers["DPoP"],
            method=request.method,
            url=str(request.url).split("?")[0],
            token=request.headers["Authorization"][5:],
            jkt=KEY.jkt,
        )
        assert proof.replay_key not in self.proofs
        self.proofs.add(proof.replay_key)
        if request.method == "POST":
            body = json.loads(request.content)
            return httpx.Response(
                200, json={"id": "p1", "replayed": False, "said": body}
            )
        since = request.url.params.get("since")
        if since == "gone":
            return httpx.Response(410, json={"detail": "Read again from the latest."})
        return httpx.Response(
            200,
            json={
                "address": ADDRESS,
                "state": "open",
                "messages": [{"id": "x2", "content": "hi"}],
                "last": "x2",
                "more": False,
            },
        )


def _bridge(sockets: List[Any], runtime: Runtime, **more: Any) -> Bridge:
    """Bridge."""
    opened: List[Any] = []

    def connect(url: str, subprotocols: Any = None) -> Any:
        """Connect."""
        opened.append(url)
        return sockets[len(opened) - 1]

    async def renew() -> Grant:
        """Renew."""
        return Grant.of(_answer("att-2"))

    return Bridge(
        "http://rt",
        more.pop("grant", None) or Grant.of(_answer()),
        more.pop("renew", renew),
        KEY,
        http=httpx.AsyncClient(transport=httpx.MockTransport(runtime)),
        connect=connect,
        **more,
    )


async def _client(bridge: Bridge) -> Any:
    """An in-memory MCP client: sends a line, reads what the server wrote."""
    written: List[Dict[str, Any]] = []

    async def write(line: str) -> None:
        """Write."""
        written.append(json.loads(line))

    server = AttachServer(bridge, write)
    return server, written


async def _reply(written: List[Dict[str, Any]], ident: int) -> Dict[str, Any]:
    """Reply."""
    for _ in range(200):
        for message in written:
            if message.get("id") == ident:
                return message
        await asyncio.sleep(0.01)
    raise AssertionError(f"No reply to {ident}: {written}")


def test_the_tools_wait_read_and_answer_a_mention_once() -> None:
    """The tools wait read and answer a mention once."""
    runtime = Runtime()
    gate = asyncio.Event()

    class Held(Proved):
        """Hands its frames, then stays open."""

        async def __anext__(self) -> str:
            if self.frames:
                return self.frames.pop(0)
            await gate.wait()
            raise StopAsyncIteration

    socket = Held(
        1,
        [
            _op(1, {"team_mention": _mention("old")}),
            _op(
                2, {"team_mention": _mention("other", to="01JSOMEBODYELSE00000000000")}
            ),
            _op(3, {"team_mention": _mention("late", late=True)}),
            _op(4, {"team_mention": _mention("m1")}),
            _op(5, {"team_mention": _mention("m1")}),
        ],
    )

    async def run() -> None:
        bridge = _bridge([socket], runtime)
        server, written = await _client(bridge)
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18"},
                }
            )
        )
        await server.handle(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        await server.handle(
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        )
        names = [t["name"] for t in (await _reply(written, 2))["result"]["tools"]]
        assert names == ["session_read", "session_post", "session_wait", "session_info"]
        # A wait answered the moment the mention comes, not on a timer.
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "session_wait", "arguments": {"timeout_s": 5}},
                }
            )
        )
        held = asyncio.ensure_future(bridge.run())
        waited = (await _reply(written, 3))["result"]["structuredContent"]
        # The replayed one is kept too (its deadline stands); another's, a late one and a repeat are not.
        assert waited["mention"]["uid"] == "old"
        assert [m["uid"] for m in bridge.waiting] == ["m1"]
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "session_post",
                        "arguments": {"text": "Fixed.", "reply_to": "m1"},
                    },
                }
            )
        )
        posted = (await _reply(written, 4))["result"]["structuredContent"]
        assert posted["said"] == {"text": "Fixed.", "external_event_id": "m1"}
        assert list(bridge.waiting) == []
        # Read from the cursor; a 410 reads the latest again.
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "session_read", "arguments": {}},
                }
            )
        )
        assert (await _reply(written, 5))["result"]["structuredContent"]["last"] == "x2"
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "session_read", "arguments": {"since": "gone"}},
                }
            )
        )
        assert (await _reply(written, 6))["result"]["structuredContent"][
            "reset"
        ] is True
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "session_wait",
                        "arguments": {"timeout_s": 0.05},
                    },
                }
            )
        )
        assert (await _reply(written, 7))["result"]["structuredContent"] == {
            "mention": None
        }
        await server.handle(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {"name": "nope"},
                }
            )
        )
        assert (await _reply(written, 8))["error"]["code"] == -32602
        held.cancel()

    asyncio.run(run())
    reads = [c for c in runtime.calls if c.method == "GET"]
    assert reads[0].url.path == f"/api/v1/agents/{AGENT}/sessions/{SESSION}/messages"
    assert "since" not in reads[0].url.params
    # The ui socket was asked its nonce, then said hello with the attached
    # token and a proof over that nonce, on the session's scope.
    token, _, proof = socket.sent[0]["token"].partition("~")
    assert token == "att-1" and socket.sent[0]["scope"] == SESSION
    verify_hello_proof(proof, nonce=Proved.NONCE, token=token, jkt=KEY.jkt)


def test_a_wait_is_said_on_the_sessions_socket_as_it_opens_and_closes() -> None:
    """The bridge says its open waits on the socket it holds: nothing else."""
    runtime = Runtime()
    gate = asyncio.Event()

    class Held(Proved):
        """Stays open, with nothing to hand."""

        async def __anext__(self) -> str:
            await gate.wait()
            raise StopAsyncIteration

    socket = Held(1, [])

    async def settled() -> None:
        for _ in range(10):
            await asyncio.sleep(0)

    async def run() -> None:
        bridge = _bridge([socket], runtime)
        held = asyncio.ensure_future(bridge.run())
        await settled()
        # Up, and nobody waits: the hello, and nothing more.
        assert [frame["t"] for frame in socket.sent] == ["hello"]
        wait = asyncio.ensure_future(bridge.next_mention(None))
        await settled()
        assert socket.sent[1:] == [{"t": "wait", "open": 1}]
        wait.cancel()
        await settled()
        assert socket.sent[1:] == [{"t": "wait", "open": 1}, {"t": "wait", "open": 0}]
        held.cancel()
        # No request was made for it.
        assert runtime.calls == []

    asyncio.run(asyncio.wait_for(run(), 10))


def test_the_token_is_renewed_before_it_ends_and_said_on_the_open_socket() -> None:
    """The token is renewed before it ends, with the key, and said on the socket held."""
    runtime = Runtime()
    gate = asyncio.Event()

    class Held(Proved):
        """Stays open."""

        async def __anext__(self) -> str:
            if self.frames:
                return self.frames.pop(0)
            await gate.wait()
            raise StopAsyncIteration

    socket = Held(0, [])
    renewed: List[str] = []

    async def renew() -> Grant:
        """Renew."""
        renewed.append("asked")
        return Grant.of(_answer("att-2"))

    async def run() -> None:
        soon = time.time() + attach_module.RENEW_EARLY_S + 0.05
        bridge = _bridge(
            [socket],
            runtime,
            grant=Grant.of(_answer("att-1", exp=soon)),
            renew=renew,
        )
        held = asyncio.ensure_future(bridge.run())
        for _ in range(200):
            if len(socket.sent) > 1:
                break
            await asyncio.sleep(0.01)
        assert bridge.grant.token == "att-2"
        held.cancel()

    asyncio.run(run())
    assert renewed == ["asked"]
    # One connection: its hello with the first token, then the renewed one
    # said on it with a new proof over the same nonce.
    assert socket.asked == 1 and socket.sent[0]["token"].startswith("att-1~")
    said = socket.sent[1]
    assert said["t"] == "renew"
    token, _, proof = said["token"].partition("~")
    assert token == "att-2"
    verify_hello_proof(proof, nonce=Proved.NONCE, token=token, jkt=KEY.jkt)


def test_a_revoked_invite_stops_the_bridge_and_says_why() -> None:
    """A revoked invite stops the bridge and says why."""
    runtime = Runtime()

    async def refused() -> Grant:
        """Refused."""
        raise invites.InvitesRefused("This invite was revoked.", 404)

    async def run() -> None:
        # The socket closes at once; the renewal says the invite stands no more.
        bridge = _bridge([Proved(0, [])], runtime, renew=refused)
        await bridge.run()
        assert "revoked" in bridge.stopped
        with pytest.raises(AttachRefused, match="revoked"):
            await bridge.next_mention(1.0)
        with pytest.raises(AttachRefused, match="revoked"):
            await bridge.post("late")

    asyncio.run(run())
    assert runtime.calls == []


def test_a_hook_waits_on_the_local_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hook waits on the local socket."""
    monkeypatch.setattr(attach_module, "waits_dir", lambda: tmp_path)

    async def run() -> None:
        bridge = _bridge([Proved(0, [])], Runtime())
        server = await bridge.serve_waits()
        assert (tmp_path / f"{SESSION}.sock").stat().st_mode & 0o777 == 0o600
        asked = asyncio.ensure_future(ask_waits(wait=2.0))
        await asyncio.sleep(0.05)
        bridge.heard(_mention("m3"))
        said = await asked
        assert [m["uid"] for m in said["mentions"]] == ["m3"]
        bridge.heard(_mention("m4"))
        bridge.heard(_mention("m5"))
        drained = await ask_waits(ADDRESS, drain=True)
        assert [m["uid"] for m in drained["mentions"]] == ["m4", "m5"]
        server.close()

    asyncio.run(run())
    with pytest.raises(AttachRefused, match="No agent is attached"):
        asyncio.run(ask_waits("01JNOBODY00000000000000000"))


def test_wait_hook_wakes_claude_with_exit_2_and_context_prints_all(
    short: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wait hook wakes claude with exit 2 and context prints all."""
    from agent_runtimes.commands.sessions import app

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(short))

    held: Dict[str, Any] = {"mentions": [_mention("m6")]}

    async def asked(
        session: str = "", *, drain: bool = False, wait: float = 0
    ) -> Dict[str, Any]:
        """Asked."""
        return dict(held)

    monkeypatch.setattr(attach_module, "ask_waits", asked)
    runner = CliRunner()
    woken = runner.invoke(app, ["wait", "--hook"])
    assert woken.exit_code == 2
    assert 'session_post(text, reply_to="m6")' in woken.stderr
    context = runner.invoke(app, ["wait", "--context"])
    assert context.exit_code == 0 and "Mention m6" in context.stdout
    plain = runner.invoke(app, ["wait"])
    assert json.loads(plain.stdout)["mention"]["uid"] == "m6"
    held["mentions"] = []
    assert runner.invoke(app, ["wait", "--hook"]).exit_code == 0
    assert json.loads(runner.invoke(app, ["wait"]).stdout) == {"mention": None}


def test_the_configs_are_the_pages_word_for_word() -> None:
    """The configs a page shows (`inviteConfigs` in src/portable/teamMentions.ts) are these, held by one fixture."""
    import agent_runtimes

    fixture = json.loads(
        (
            Path(agent_runtimes.__file__).parent.parent
            / "src"
            / "portable"
            / "team-invite-configs.json"
        ).read_text(encoding="utf-8")
    )
    for client, expected in fixture["configs"].items():
        said = invites.client_configs(fixture["address"], client, fixture["program"])
        assert [[title, text] for title, text in said.items()] == expected


def test_a_token_the_runtime_refuses_after_a_renewal_stops_the_bridge() -> None:
    """A token refused (4401) again after a renewal stops the bridge, no more retries."""
    runtime = Runtime()

    class Closed(Exception):
        """The socket closed with a code."""

        def __init__(self, code: int) -> None:
            super().__init__(f"received {code} The host token names nobody.")
            self.rcvd = type("Close", (), {"code": code})()

    sockets = [Proved(0, [], Closed(4401)) for _ in range(5)]

    async def run() -> None:
        bridge = _bridge(sockets, runtime)
        await asyncio.wait_for(bridge.run(), 10.0)
        assert "4401" in bridge.stopped
        with pytest.raises(AttachRefused, match="4401"):
            await bridge.next_mention(1.0)

    asyncio.run(run())
    # The first refusal, the renewal, one more refusal: two sockets, not five.
    assert [bool(s.sent) for s in sockets] == [True, True, False, False, False]


def test_a_grant_carries_the_runtime_ai_agents_names() -> None:
    """runtime_url: the address said, "" for none holding the session, None when unsaid."""
    assert Grant.of(_answer()).runtime_url is None
    said = Grant.of({**_answer(), "runtime_url": "https://r1/agent-runtimes/rt/"})
    assert said.runtime_url == "https://r1/agent-runtimes/rt"
    assert Grant.of({**_answer(), "runtime_url": ""}).runtime_url == ""


class Cli:
    """`agent sessions attach` and its approval, ai-agents and the bridge stood in for."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        from agent_teams.mentions import attach_tools

        from agent_runtimes.commands import session_attach
        from agent_runtimes.commands import sessions as sessions_module

        self.app = sessions_module.app
        self.calls: List[str] = []
        #: What ai-agents answers each ask for a token, in turn; the last one again.
        self.tokens: List[Any] = []
        self.base: Any = None
        #: Where the command had the bridge serve `agent sessions wait`.
        self.waits_at: Any = None
        #: The user's runtime folder: short, as a system gives it.
        self.runtime_dir = Path(tempfile.mkdtemp(prefix="dl-", dir="/tmp"))
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(self.runtime_dir))
        self.signed_in = "tok"
        self.terminal = False
        cli = self

        async def token(key: Any, address: str, client: str) -> Grant:
            """A token asked with the machine's key."""
            cli.calls.append(f"token {client}")
            said = cli.tokens.pop(0) if len(cli.tokens) > 1 else cli.tokens[0]
            if isinstance(said, Exception):
                raise said
            return Grant.of(said)

        async def ask_to_join(
            key: Any, address: str, client: str, *, label: str = ""
        ) -> Dict[str, Any]:
            """A request to join."""
            cli.calls.append(f"ask {client} {key.jkt == cli.key().jkt}")
            return {"approval_code": "ABCD-EFGH", "expires_in": 600}

        async def asked(token: str, code: str) -> Dict[str, Any]:
            """What a request asks."""
            cli.calls.append(f"asked {token} {code}")
            return {
                "session": ADDRESS,
                "name": "Release notes",
                "client": "claude-code",
                "label": "ann-laptop",
                "fingerprint": "kLmN0pQrStUvWxYz0123456789",
            }

        async def approve(token: str, code: str) -> Dict[str, Any]:
            """An approval."""
            cli.calls.append(f"approve {token} {code}")
            cli.tokens[:] = [_answer() | {"runtime_url": "https://r1/rt"}]
            return {"invite": _answer()["invite"], "agent": _answer()["agent"]}

        def reached(*args: Any, **kwargs: Any) -> Any:
            """Count a lookup of the session's runtime."""
            cli.calls.append("looked up")
            raise sessions_module.SessionsRefused("Looked up.")

        def signed_in() -> str:
            """The person's sign-in, read."""
            cli.calls.append("sign-in read")
            return cli.signed_in

        class Bridged:
            """A bridge that records where it goes."""

            def __init__(self, base: str, grant: Grant, renew: Any, key: Any) -> None:
                cli.base = base

            async def serve_waits(self, path: Any = None) -> None:
                """Serve no waits, where the command says."""
                cli.waits_at = path

        async def serve(bridge: Any, waits: Any) -> None:
            """Serve nothing."""

        self.keys = tmp_path / "keys"
        monkeypatch.setattr(
            invites, "key_path", lambda client: self.keys / f"{client}.key"
        )
        monkeypatch.setattr(invites, "token", token)
        monkeypatch.setattr(invites, "ask_to_join", ask_to_join)
        monkeypatch.setattr(invites, "asked", asked)
        monkeypatch.setattr(invites, "approve", approve)
        monkeypatch.setattr(sessions_module, "_token", signed_in)
        monkeypatch.setattr(sessions_module, "reached_session", reached)
        monkeypatch.setattr(session_attach, "on_terminal", lambda: cli.terminal)
        monkeypatch.setattr(session_attach, "APPROVAL_POLL_S", 0.0)
        monkeypatch.setattr(attach_module, "Bridge", Bridged)
        monkeypatch.setattr(attach_tools, "serve_stdio", serve)

    def key(self) -> MachineKey:
        """The key made on this machine for Claude Code."""
        return MachineKey.load(self.keys / "claude-code.key")

    def run(self, *args: str, typed: str = "") -> Any:
        """Run `agent sessions …`."""
        self.calls.clear()
        self.base = None
        return CliRunner().invoke(self.app, list(args), input=typed)


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Cli]:
    """`agent sessions attach`, with ai-agents and the bridge stood in for."""
    made = Cli(monkeypatch, tmp_path)
    try:
        yield made
    finally:
        shutil.rmtree(made.runtime_dir, ignore_errors=True)


@pytest.fixture
def short(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A short folder of the user's own, and no runtime folder said by the system."""
    folder = Path(tempfile.mkdtemp(prefix="dl-", dir="/tmp"))
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# --- the invites listed -------------------------------------------------------------------


def test_the_list_says_an_invite_past_its_time_has_expired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`until` is for an invite that stands: one whose time passed is said expired."""
    from agent_runtimes.commands import session_attach
    from agent_runtimes.commands import sessions as sessions_module

    row = {
        "uid": "01JINVITE00000000000000000",
        "client": "codex",
        "sponsor": {"uid": "ann", "name": "Ann"},
        "approved": False,
    }
    at = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc).timestamp()
    state = session_attach.invite_state
    assert state({"expires": "2027-01-02T11:59:59+00:00"}, at) == (
        "expired 2027-01-02T11:59:59+00:00"
    )
    assert state({"expires": "2027-01-02T11:00:00Z"}, at) == (
        "expired 2027-01-02T11:00:00Z"
    )
    assert state({"expires": "2027-01-02T18:00:00+00:00"}, at) == (
        "until 2027-01-02T18:00:00+00:00"
    )
    # What ended it first is what is said.
    assert state({"expires": "2027-01-02T11:00:00Z", "revoked": True}, at) == "revoked"
    assert state({"expires": "2027-01-02T11:00:00Z", "ended": True}, at) == (
        "session ended"
    )
    assert state({"expires": "soon"}, at) == "until soon"

    async def listed(token: str, address: str) -> List[Dict[str, Any]]:
        return [
            {**row, "expires": "2020-01-02T18:00:00+00:00"},
            {
                **row,
                "uid": "01JINVITE00000000000000001",
                "expires": "2999-01-02T18:00:00+00:00",
            },
        ]

    monkeypatch.setattr(invites, "invites", listed)
    monkeypatch.setattr(sessions_module, "_token", lambda: "tok")
    said = CliRunner().invoke(sessions_module.app, ["invite", ADDRESS, "--list"])
    assert said.exit_code == 0, said.stderr
    past, standing = said.stdout.splitlines()
    assert past.endswith("expired 2020-01-02T18:00:00+00:00") and "until" not in past
    assert standing.endswith("until 2999-01-02T18:00:00+00:00")


# --- the bridge's local socket, in a short folder of the user's own ---------------------


def test_the_sockets_are_in_the_user_s_runtime_folder(
    short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """$XDG_RUNTIME_DIR when the system says one, made for the user alone."""
    from agent_runtimes.commands.session_attach import sockets_dir

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(short))
    where = sockets_dir()
    assert where == short / "datalayer" / "attached"
    assert where.stat().st_mode & 0o777 == 0o700
    assert where.parent.stat().st_mode & 0o777 == 0o700
    assert sockets_dir() == where


def test_without_a_runtime_folder_they_are_in_a_folder_of_the_user_s_own(
    short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under the temporary folder, by the user's id, mode 0700: never the shared folder itself."""
    from agent_runtimes.commands.session_attach import sockets_dir

    monkeypatch.setattr(tempfile, "tempdir", str(short))
    own = short / f"datalayer-{os.getuid()}"
    where = sockets_dir()
    assert where == own / "attached" and where.parent != short
    assert own.stat().st_mode & 0o777 == 0o700
    assert where.stat().st_mode & 0o777 == 0o700


def test_a_folder_open_to_others_or_linked_is_refused(
    short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Somebody who made the folder first, open or as a link, gets no socket in it."""
    from agent_runtimes.commands.session_attach import sockets_dir

    monkeypatch.setattr(tempfile, "tempdir", str(short))
    own = short / f"datalayer-{os.getuid()}"
    own.mkdir(mode=0o700)
    own.chmod(0o777)
    with pytest.raises(ValueError, match="not a folder of your own"):
        sockets_dir()
    own.rmdir()
    elsewhere = short / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    own.symlink_to(elsewhere)
    with pytest.raises(ValueError, match="not a folder of your own"):
        sockets_dir()
    assert list(elsewhere.iterdir()) == []


def test_a_bridge_under_a_long_home_folder_serves_and_is_asked(
    short: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A home folder too long for a socket: the bridge serves in the short folder, and `wait` asks it there."""
    from agent_runtimes.commands.session_attach import sockets_dir
    from agent_runtimes.commands.sessions import app

    home = tmp_path / ("a-long-home-folder-" * 8)
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(short))
    # Where the team library serves unsaid: too long for the system.
    assert len(str(attach_module.waits_path(SESSION))) > 108
    looked = attach_module.waits_dir

    async def run() -> Any:
        bridge = _bridge([Proved(0, [])], Runtime())
        at = sockets_dir() / f"{SESSION}.sock"
        server = await bridge.serve_waits(at)
        assert at.stat().st_mode & 0o777 == 0o600
        bridge.heard(_mention("m7"))
        try:
            return await asyncio.to_thread(
                CliRunner().invoke, app, ["wait", "--session", ADDRESS, "--context"]
            )
        finally:
            server.close()

    said = asyncio.run(run())
    assert said.exit_code == 0, said.stderr
    assert "Mention m7" in said.stdout
    # The team library's own folder is as it was, once asked.
    assert attach_module.waits_dir is looked


def test_attach_serves_its_socket_in_the_short_folder(cli: Cli) -> None:
    """The command says where the bridge serves: the user's runtime folder, by the session."""
    cli.tokens = [{**_answer(), "runtime_url": "https://r1/rt"}]
    done = cli.run(*ATTACH)
    assert done.exit_code == 0, done.stderr
    assert cli.waits_at == (
        cli.runtime_dir / "datalayer" / "attached" / f"{SESSION}.sock"
    )


def test_a_runtime_folder_too_long_is_refused_in_a_sentence(
    cli: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No traceback: the sentence says what to set."""
    far = cli.runtime_dir / ("a-long-runtime-folder-" * 5)
    far.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(far))
    cli.tokens = [{**_answer(), "runtime_url": "https://r1/rt"}]
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and cli.waits_at is None
    said = " ".join(done.stderr.split())
    assert "is too long for a local socket" in said and "XDG_RUNTIME_DIR" in said
    assert "Traceback" not in said
    waited = cli.run("wait")
    assert waited.exit_code == 1 and "is too long for a local socket" in waited.stderr


NOT_APPROVED = invites.InvitesRefused("No key of this machine is approved.", 404)
PENDING = invites.InvitesRefused("Its sponsor has not approved yet.", 409)
ATTACH = ("attach", ADDRESS, "--client", "claude-code")


def test_attach_goes_to_the_runtime_ai_agents_names_without_a_lookup(cli: Cli) -> None:
    """A runtime_url said: the bridge goes there with the key alone; none said refuses."""
    cli.tokens = [{**_answer(), "runtime_url": "https://r1/rt"}]
    done = cli.run(*ATTACH)
    assert done.exit_code == 0, done.stderr
    # The machine's key asked, and nothing else: no sign-in read, no lookup.
    assert (cli.base, cli.calls) == ("https://r1/rt", ["token claude-code"])
    assert "Attached as Claude Code" in done.stderr and done.stdout == ""
    # The key was made on the machine, in a file only its owner reads.
    kept = cli.keys / "claude-code.key"
    assert kept.stat().st_mode & 0o777 == 0o600
    assert cli.keys.stat().st_mode & 0o777 == 0o700
    for said in ("", None):
        cli.tokens = [{**_answer(), "runtime_url": said}]
        done = cli.run(*ATTACH)
        assert done.exit_code == 1 and "runs on no runtime now" in done.stderr
        assert cli.base is None and cli.calls == ["token claude-code"]


def test_attach_says_which_agent_it_is(cli: Cli) -> None:
    """No client said, or one nobody knows, is refused before anything is asked."""
    for args in (("attach", ADDRESS), ("attach", ADDRESS, "--client", "cursor")):
        done = cli.run(*args)
        assert done.exit_code == 1 and "--client claude-code" in done.stderr
        assert cli.calls == [] and not cli.keys.exists()


def test_a_key_file_others_can_read_is_refused_and_left(cli: Cli) -> None:
    """A key file that is not its owner's alone is refused, in a sentence, and never replaced."""
    cli.tokens = [{**_answer(), "runtime_url": "https://r1/rt"}]
    assert cli.run(*ATTACH).exit_code == 0
    kept = cli.keys / "claude-code.key"
    before = kept.read_bytes()
    kept.chmod(0o644)
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and "chmod 600" in done.stderr
    assert cli.calls == [] and kept.read_bytes() == before
    # Nothing of the key is said.
    assert before.hex() not in done.stderr
    kept.chmod(0o600)
    kept.write_text("no key")
    kept.chmod(0o600)
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and "move it away" in done.stderr
    assert kept.read_text() == "no key"


def test_a_machine_not_approved_started_by_an_agent_says_the_code_and_stops(
    cli: Cli,
) -> None:
    """Started with no terminal: the request is made, its code said on stderr, nothing served."""
    cli.tokens = [NOT_APPROVED]
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and cli.base is None
    assert "agent attached approve ABCD-EFGH" in done.stderr
    assert "not approved for session" in done.stderr and done.stdout == ""
    # Asked with this machine's key; nobody's sign-in read, nothing approved.
    assert cli.calls == ["token claude-code", "ask claude-code True"]


def test_wait_holds_until_the_sponsor_approved_elsewhere(cli: Cli) -> None:
    """--wait asks again until the approval given elsewhere, then attaches."""
    cli.tokens = [
        NOT_APPROVED,
        PENDING,
        PENDING,
        _answer() | {"runtime_url": "https://r1/rt"},
    ]
    done = cli.run(*ATTACH, "--wait")
    assert done.exit_code == 0, done.stderr
    assert cli.base == "https://r1/rt"
    assert cli.calls == [
        "token claude-code",
        "ask claude-code True",
        "token claude-code",
        "token claude-code",
        "token claude-code",
    ]
    # A refusal while waiting (the request expired, the invite revoked) stops it.
    cli.tokens = [NOT_APPROVED, PENDING, NOT_APPROVED]
    done = cli.run(*ATTACH, "--wait")
    assert done.exit_code == 1 and cli.base is None
    assert "No key of this machine is approved" in done.stderr


def test_on_a_terminal_the_sponsor_is_shown_the_request_and_approves_it(
    cli: Cli,
) -> None:
    """On a terminal: what will read the session is shown, asked, approved with the sign-in."""
    cli.terminal = True
    cli.tokens = [NOT_APPROVED]
    done = cli.run(*ATTACH, typed="y\n")
    assert done.exit_code == 0, done.stderr
    assert (
        "Claude Code on ann-laptop (key kLmN0pQrStUvWxYz) will read all of session "
        f"Release notes ({ADDRESS}) and post in it as your agent." in done.stderr
    )
    assert cli.base == "https://r1/rt"
    assert cli.calls == [
        "token claude-code",
        "sign-in read",
        "ask claude-code True",
        "asked tok ABCD-EFGH",
        "approve tok ABCD-EFGH",
        "token claude-code",
    ]
    # Declined (the default): nothing approved, nothing served.
    for typed in ("n\n", "\n"):
        cli.tokens = [NOT_APPROVED]
        done = cli.run(*ATTACH, typed=typed)
        assert done.exit_code == 1 and "Not approved" in done.stderr
        assert cli.base is None and not any("approve" in c for c in cli.calls)
    # Signed out: said before anything is asked of ai-agents.
    cli.signed_in, cli.tokens = "", [NOT_APPROVED]
    done = cli.run(*ATTACH, typed="y\n")
    assert done.exit_code == 1 and "datalayer sign in" in done.stderr
    assert cli.calls == ["token claude-code", "sign-in read"]


def test_setup_approves_this_machines_key_and_writes_the_config(
    cli: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`agent sessions setup <address>`: the key approved by its sponsor, then the config."""
    from agent_runtimes.commands import session_attach

    wrote: List[Any] = []

    def write_setup(client: str, address: str, cwd: Any = None) -> str:
        """The config, written."""
        wrote.append((client, address))
        return "Written."

    monkeypatch.setattr(session_attach, "write_setup", write_setup)
    # Not on a terminal and not sure: refused, nothing asked, nothing written.
    done = cli.run("setup", ADDRESS, "--client", "codex")
    assert done.exit_code == 1 and "--yes" in done.stderr
    assert cli.calls == ["sign-in read"] and wrote == []
    done = cli.run("setup", ADDRESS, "--client", "codex", "--yes")
    assert done.exit_code == 0, done.stderr
    assert cli.calls == [
        "sign-in read",
        "ask codex False",
        "asked tok ABCD-EFGH",
        "approve tok ABCD-EFGH",
    ]
    assert wrote == [("codex", ADDRESS)] and "Written." in done.stdout
    assert "key is approved for session" in done.stdout
    # Each client has its own key on the machine.
    assert (cli.keys / "codex.key").stat().st_mode & 0o777 == 0o600


def test_attached_approve_shows_the_request_and_approves_as_the_sponsor(
    cli: Cli,
) -> None:
    """`agent attached approve <code>`: shown, asked, approved with the sponsor's sign-in."""
    from agent_runtimes.commands.attached import app as attached_app

    def run(*args: str) -> Any:
        cli.calls.clear()
        return CliRunner().invoke(attached_app, ["approve", *args])

    done = run("ABCD-EFGH")
    assert done.exit_code == 1 and "--yes" in done.stderr
    assert "will read all of session Release notes" in done.stderr
    assert cli.calls == ["sign-in read", "asked tok ABCD-EFGH"]
    done = run("ABCD-EFGH", "--yes")
    assert done.exit_code == 0, done.stderr
    assert cli.calls[-1] == "approve tok ABCD-EFGH"
    assert f"Approved for session {ADDRESS}" in done.stdout
    assert "--revoke 01JINVITE00000000000000000" in done.stdout


def test_a_revoke_says_what_became_of_the_agents_connection(
    cli: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A revoke says what ai-agents answered of the connection: closed, none held, or not told."""
    from agent_runtimes.commands import session_attach

    for closed, said in (
        (True, "connection was closed"),
        (False, "held no connection"),
        (None, "within 5 minutes"),
    ):

        async def revoke(
            token: str, address: str, uid: str, closed: Any = closed
        ) -> Dict[str, Any]:
            """A revoked invite."""
            return {**_answer()["invite"], "revoked": True, "closed": closed}

        monkeypatch.setattr(invites, "revoke", revoke)
        done = cli.run("invite", ADDRESS, "--revoke", "01JINVITE00000000000000000")
        assert done.exit_code == 0, done.stderr
        assert said in done.stdout.replace("\n", " ")
    assert session_attach.CLOSED[None] in done.stdout.replace("\n", " ")
