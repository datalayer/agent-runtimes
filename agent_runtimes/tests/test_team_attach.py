# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent attached to a session: invite, attach, wait.

ai-agents and the runtime are mocked: the invites' routes answer as
ai-agents does, the session's socket hands mentions, and its messages route
answers reads and posts. An in-memory MCP client drives the bridge's tools.
"""

from __future__ import annotations

import asyncio
import json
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
from typer.testing import CliRunner

from agent_runtimes.tests.test_sessions_said_live import Socket, _op

AGENT = "01JLEAD000000000000000000A"
SESSION = "01JSESSION0000000000000000"
ADDRESS = f"{AGENT}:{SESSION}"
ATTACHED = "01JATTACHED000000000000000"


def _answer(token: str = "att-1", exp: float = 0.0) -> Dict[str, Any]:
    """Answer."""
    return {
        "access_token": token,
        "expires_in": 900,
        "exp": exp or time.time() + 900,
        "invite": {
            "uid": "01JINVITE00000000000000000",
            "session": ADDRESS,
            "sponsor": {"uid": "ann", "name": "Ann"},
            "client": "claude-code",
            "agent_uid": ATTACHED,
            "expires": "2030-01-01T00:00:00+00:00",
            "revoked": False,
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
            return httpx.Response(
                200, json={"invite": _answer()["invite"], "code": "dlai_x"}
            )
        if path.endswith("/invites/redeem"):
            return httpx.Response(200, json=_answer("att-1"))
        if path.endswith("/token"):
            return httpx.Response(200, json=_answer("att-2"))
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
    """An invite is one call and its configs are paste ready."""
    made = asyncio.run(invites.invite("tok", ADDRESS.lower(), client="codex", hours=2))
    assert made["code"] == "dlai_x"
    call = ai_agents[0]
    assert call.url.path == f"/api/ai-agents/v1/agents/sessions/{ADDRESS}/invites"
    assert json.loads(call.content) == {
        "client": "codex",
        "sponsor_uid": "",
        "hours": 2,
    }
    assert call.headers["Authorization"] == "Bearer tok"
    configs = invites.client_configs("dlai_x", "codex", "agent")
    # The client invited first.
    assert list(configs)[0].startswith("Codex")
    assert 'args = ["sessions", "attach", "dlai_x"]' in configs["Codex (config.toml)"]
    claude = configs["Claude Code"]
    assert (
        "claude mcp add --scope user --transport stdio datalayer-session -- agent sessions attach dlai_x"
        in claude
    )
    assert "--dangerously-load-development-channels server:datalayer-session" in claude
    vscode = json.loads(configs["VS Code (.vscode/mcp.json)"])
    assert vscode["servers"]["datalayer-session"] == {
        "type": "stdio",
        "command": "agent",
        "args": ["sessions", "attach", "dlai_x"],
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


def test_a_code_redeemed_here_is_remembered_by_its_hash_only(
    ai_agents: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A code redeemed here is remembered by its hash only."""
    kept = tmp_path / "attached" / "invites.json"
    monkeypatch.setattr(invites, "remembered_path", lambda: kept)
    assert invites.remembered("dlai_x") == ""
    grant = asyncio.run(invites.redeem("tok", "dlai_x"))
    assert grant.token == "att-1" and grant.address == ADDRESS
    invites.remember("dlai_x", grant)
    assert invites.remembered("dlai_x") == grant.invite["uid"]
    text = kept.read_text()
    assert "dlai_x" not in text and "att-1" not in text
    assert kept.stat().st_mode & 0o777 == 0o600
    renewed = asyncio.run(invites.renew("tok", grant.invite["uid"]))
    assert renewed.token == "att-2"
    assert ai_agents[-1].url.path.endswith(f"/invites/{grant.invite['uid']}/token")


class Runtime:
    """The session's messages route, as the runtime answers an attached token."""

    def __init__(self) -> None:
        self.calls: List[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.headers["Authorization"].startswith("Bearer att-")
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

    async def renew(uid: str) -> Grant:
        """Renew."""
        return Grant.of(_answer("att-2"))

    return Bridge(
        "http://rt",
        more.pop("grant", None) or Grant.of(_answer()),
        more.pop("renew", renew),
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

    class Held(Socket):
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
    # The ui socket was said hello with the attached token, on the session's scope.
    assert socket.sent[0]["token"] == "att-1" and socket.sent[0]["scope"] == SESSION


def test_a_wait_is_said_on_the_sessions_socket_as_it_opens_and_closes() -> None:
    """The bridge says its open waits on the socket it holds: nothing else."""
    runtime = Runtime()
    gate = asyncio.Event()

    class Held(Socket):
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


def test_the_token_is_renewed_before_it_ends_and_the_socket_connected_again() -> None:
    """The token is renewed before it ends and the socket connected again."""
    runtime = Runtime()
    gate = asyncio.Event()

    class Held(Socket):
        """Stays open."""

        async def __anext__(self) -> str:
            if self.frames:
                return self.frames.pop(0)
            await gate.wait()
            raise StopAsyncIteration

    first, second = Held(0, []), Held(0, [_op(1, {"team_mention": _mention("m2")})])
    renewed: List[str] = []

    async def renew(uid: str) -> Grant:
        """Renew."""
        renewed.append(uid)
        return Grant.of(_answer("att-2"))

    async def run() -> None:
        soon = time.time() + attach_module.RENEW_EARLY_S + 0.05
        bridge = _bridge(
            [first, second],
            runtime,
            grant=Grant.of(_answer("att-1", exp=soon)),
            renew=renew,
        )
        held = asyncio.ensure_future(bridge.run())
        mention = await bridge.next_mention(2.0)
        assert mention is not None and mention["uid"] == "m2"
        assert bridge.grant.token == "att-2"
        held.cancel()

    asyncio.run(run())
    assert renewed == ["01JINVITE00000000000000000"]
    assert first.sent[0]["token"] == "att-1" and second.sent[0]["token"] == "att-2"


def test_a_revoked_invite_stops_the_bridge_and_says_why() -> None:
    """A revoked invite stops the bridge and says why."""
    runtime = Runtime()

    async def refused(uid: str) -> Grant:
        """Refused."""
        raise invites.InvitesRefused("This invite was revoked.", 404)

    async def run() -> None:
        # The socket closes at once; the renewal says the invite stands no more.
        bridge = _bridge([Socket(0, [])], runtime, renew=refused)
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
        bridge = _bridge([Socket(0, [])], Runtime())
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wait hook wakes claude with exit 2 and context prints all."""
    from agent_runtimes.commands.sessions import app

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
        said = invites.client_configs(fixture["code"], client, fixture["program"])
        assert [[title, text] for title, text in said.items()] == expected


def test_a_token_the_runtime_refuses_after_a_renewal_stops_the_bridge() -> None:
    """A token refused (4401) again after a renewal stops the bridge, no more retries."""
    runtime = Runtime()

    class Closed(Exception):
        """The socket closed with a code."""

        def __init__(self, code: int) -> None:
            super().__init__(f"received {code} The host token names nobody.")
            self.rcvd = type("Close", (), {"code": code})()

    sockets = [Socket(0, [], Closed(4401)) for _ in range(5)]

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


def _attach_cli(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answered: Dict[str, Any]
) -> Dict[str, Any]:
    """`agent sessions attach` with ai-agents answering `answered` to the redeem; what the bridge got."""
    from agent_teams.mentions import attach_tools

    from agent_runtimes.commands import sessions as sessions_module

    got: Dict[str, Any] = {"looked_up": 0}

    async def redeem(token: str, code: str) -> Grant:
        """Redeem."""
        return Grant.of(answered)

    def reached(*args: Any, **kwargs: Any) -> Any:
        """Count a lookup of the session's runtime."""
        got["looked_up"] += 1
        raise sessions_module.SessionsRefused("Looked up.")

    class Bridged:
        """A bridge that records where it goes."""

        def __init__(self, base: str, grant: Grant, renew: Any) -> None:
            got["base"] = base

        async def serve_waits(self) -> None:
            """Serve no waits."""

    async def serve(bridge: Any, waits: Any) -> None:
        """Serve nothing."""

    monkeypatch.setattr(sessions_module, "_token", lambda: "tok")
    monkeypatch.setattr(sessions_module, "reached_session", reached)
    monkeypatch.setattr(invites, "redeem", redeem)
    # A code never redeemed here: each run redeems.
    kept = tmp_path / f"{len(list(tmp_path.iterdir()))}" / "i.json"
    monkeypatch.setattr(invites, "remembered_path", lambda: kept)
    monkeypatch.setattr(attach_module, "Bridge", Bridged)
    monkeypatch.setattr(attach_tools, "serve_stdio", serve)
    got["result"] = CliRunner().invoke(sessions_module.app, ["attach", "dlai_x"])
    return got


def test_attach_goes_to_the_runtime_ai_agents_names_without_a_lookup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A runtime_url said: the bridge goes there, nothing looked up; "" refuses; unsaid, looked up."""
    got = _attach_cli(
        monkeypatch, tmp_path, {**_answer(), "runtime_url": "https://r1/rt"}
    )
    assert got["result"].exit_code == 0, got["result"].stderr
    assert (got["base"], got["looked_up"]) == ("https://r1/rt", 0)
    got = _attach_cli(monkeypatch, tmp_path, {**_answer(), "runtime_url": ""})
    assert (
        got["result"].exit_code == 1
        and "runs on no runtime now" in got["result"].stderr
    )
    assert got["looked_up"] == 0 and "base" not in got
    got = _attach_cli(monkeypatch, tmp_path, _answer())
    assert got["result"].exit_code == 1 and got["looked_up"] == 1


def test_a_revoke_says_a_404_closed_nothing_and_counts_a_2xx_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_kick: 2xx closed (nothing said), 404 no such connection, anything else later."""
    from agent_runtimes.commands import session_attach
    from agent_runtimes.commands import sessions as sessions_module
    from agent_runtimes.sessions.places import RuntimePlace

    place = RuntimePlace(base="https://r1/rt", agent_uid=AGENT, headers={})
    monkeypatch.setattr(
        sessions_module, "reached_session", lambda *a, **k: (place, None)
    )
    for status, said in (
        (200, ""),
        (204, ""),
        (404, session_attach.NO_CONNECTION),
        (302, f"{session_attach.LATER}: the runtime answered 302."),
        (500, f"{session_attach.LATER}: the runtime answered 500."),
    ):
        monkeypatch.setattr(
            httpx,
            "delete",
            lambda url, status=status, **k: httpx.Response(status),
        )
        assert session_attach._kick(ADDRESS, ATTACHED, "tok") == said
