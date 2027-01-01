# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The terminal chat connected to a session is told what waits on an approval, and settles it.

Whoever is at the prompt of an agent — in a turn of their own, or idle while
another person talks in a session of the agent they own — is told, live, of
each call of that conversation that waits: asked when it is theirs to settle
(their own approvals, a deferral that names them, a call an organization they
own holds), told on whom it waits when it is not, and told how the turn goes
on once it is decided. They hear it over ai-agents' live line, which is said
when lost and when back; their own held call, once approved, goes on by
itself. Another agent's or conversation's is never said as this one's.
ai-agents (its routes and its websocket) and IAM are faked, read with the
real client.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple, cast

import httpx
import pytest
from rich.console import Console
from typer.testing import CliRunner

from agent_runtimes.agent.session import SESSION_AGUI_PATH
from agent_runtimes.chat import tux as tux_module
from agent_runtimes.chat.commands import approvals as approvals_slash
from agent_runtimes.chat.commands import build_registry
from agent_runtimes.chat.commands import reject as reject_slash
from agent_runtimes.chat.tux import GO_ON_LINE, GO_ON_MESSAGE, CliTux
from agent_runtimes.commands import approvals_feed
from agent_runtimes.commands import tool_approvals as approvals_command
from agent_runtimes.commands.approvals_feed import (
    ApprovalsFeed,
    follow,
    organization_channel,
    ws_url,
)
from agent_runtimes.commands.tool_approvals import (
    ApprovalsClient,
    Became,
    argument_lines,
    relative,
    stands_line,
    stands_of,
)

RUNTIME = "01m6y41j6zyr1bp48q2p2w6ewa"
SESSION = "01M6Y5SESSIONOFTHISCHAT0001"
SARAH, LEO, AUDREY = "uid-sarah", "uid-leo", "uid-audrey"
ORG = "org-1"
#: A key that says nobody by itself: IAM says whose it is.
OPAQUE = "dla_an_opaque_key_of_sarah"
NOT_AN_OWNER = (
    "An organization's held calls are read, with a person's own token, by its owners."
)
OWN_CALL = "The person who asked never settles their own call."
AUDITOR = "A security auditor reads an organization's held calls and settles none."
IAM_DOWN = "IAM did not answer: who owns the organization is not known for now."


def _jwt(sub: str) -> str:
    def part(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'RS256', 'typ': 'JWT'})}.{part({'sub': sub})}.c2ln"


def _sub(request: httpx.Request) -> str:
    bearer = request.headers["Authorization"].removeprefix("Bearer ")
    if bearer == OPAQUE:
        return SARAH
    payload = bearer.split(".")[1]
    return str(json.loads(base64.urlsafe_b64decode(payload + "=="))["sub"])


def _in(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _approval(uid: str, **fields: Any) -> Dict[str, Any]:
    return {
        "uid": uid,
        "status": "pending",
        "kind": "tool",
        "tool_name": "post_invoice",
        "tool_args": {"invoice": "INV-7"},
        "agent_id": "accountant",
        "runtime_name": RUNTIME,
        "session_uid": SESSION,
        "requester_uid": SARAH,
        "resolvers": [],
        **fields,
    }


def _hold(uid: str, **fields: Any) -> Dict[str, Any]:
    return {
        "id": uid,
        "kind": "step_up",
        "status": "pending",
        "tool": "odoo__post_invoice",
        "session": f"agent:{LEO}:{SESSION}",
        "userUid": LEO,
        "resolvers": [],
        **fields,
    }


def _leos_call(uid: str = "H-1", **fields: Any) -> Dict[str, Any]:
    """Build a call of Leo's the organization holds for its owners."""
    return _hold(
        uid,
        userUid=ORG,
        orgUid=ORG,
        askerUid=LEO,
        resolvers=["organization_owner"],
        **fields,
    )


class Platform:
    """Fake ai-agents and IAM, at the routes the terminal reads and settles through."""

    def __init__(self) -> None:
        self.approvals: List[Dict[str, Any]] = []
        #: The gateway's holds, read by level as ai-agents scopes them.
        self.holds: List[Dict[str, Any]] = []
        #: IAM: each person's organizations, who owns which, and who audits it.
        self.memberships: Dict[str, List[str]] = {
            SARAH: [ORG],
            LEO: [ORG],
            AUDREY: [ORG],
        }
        self.owners: Dict[str, str] = {ORG: SARAH}
        self.auditors: Dict[str, str] = {ORG: AUDREY}
        self.broken: set[str] = set()
        self.posted: List[str] = []
        self.notes: List[str] = []
        self.asked_of: List[str] = []
        self.whoami_asked = 0

    def _scoped(self, request: httpx.Request) -> httpx.Response:
        who, level = _sub(request), request.url.params.get("level", "")
        org = request.url.params.get("org", "")
        self.asked_of.append(f"{level}:{org}" if org else level)
        if level in self.broken:
            return httpx.Response(503, json={"detail": "IAM did not answer."})
        if level == "organization":
            if not org:
                return httpx.Response(
                    403,
                    json={
                        "detail": "This token acts for no organization: name the one you own (?org=)."
                    },
                )
            if who not in (self.owners.get(org), self.auditors.get(org)):
                return httpx.Response(403, json={"detail": NOT_AN_OWNER})
            found = [h for h in self.holds if h.get("orgUid") == org]
        elif level == "asked":
            found = [h for h in self.holds if h.get("askerUid") == who]
        else:
            found = [h for h in self.holds if h.get("userUid") == who]
        status = request.url.params.get("status")
        return httpx.Response(
            200,
            json={"items": [h for h in found if not status or h["status"] == status]},
        )

    def _settle(self, request: httpx.Request) -> httpx.Response:
        path, who = request.url.path, _sub(request)
        self.posted.append(path)
        note = str(json.loads(request.content or b"{}").get("note") or "")
        self.notes.append(note)
        uid, verb = path.rsplit("/", 2)[-2:]
        status = "approved" if verb == "approve" else "rejected"
        for record in self.approvals:
            if record["uid"] == uid:
                record.update(status=status, resolved_by=who, note=note)
                return httpx.Response(200, json={"approval": record})
        for hold in self.holds:
            if hold["id"] == uid:
                # One door: a held call is settled by its id as an approval is.
                if hold.get("askerUid") == who:
                    return httpx.Response(403, json={"detail": OWN_CALL})
                if who == self.auditors.get(str(hold.get("orgUid"))):
                    return httpx.Response(403, json={"detail": AUDITOR})
                hold.update(
                    status="resolved",
                    resolution={
                        "outcome": "allow" if verb == "approve" else "deny",
                        "by": f"organization_owner:{who}",
                        "note": note,
                    },
                )
                return httpx.Response(
                    200,
                    json={
                        "approval": {
                            "uid": uid,
                            "status": status,
                            "tool_name": hold["tool"],
                            "agent_id": "",
                        }
                    },
                )
        return httpx.Response(404, json={"detail": "Tool approval not found"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/iam/v1/whoami":
            self.whoami_asked += 1
            if "whoami" in self.broken:
                return httpx.Response(503, text="unavailable")
            return httpx.Response(200, json={"profile": {"uid": _sub(request)}})
        if path == "/api/iam/v1/memberships":
            if "iam" in self.broken:
                return httpx.Response(503, text="unavailable")
            return httpx.Response(
                200,
                json={
                    "memberships": [
                        *(
                            {"uid": org, "type": "organization"}
                            for org in self.memberships[_sub(request)]
                        ),
                        {"uid": "team-1", "type": "team"},
                    ]
                },
            )
        if request.method == "POST":
            return self._settle(request)
        if path.endswith("/server/approvals"):
            return self._scoped(request)
        if path.endswith("/tool-approvals"):
            status = request.url.params.get("status")
            return httpx.Response(
                200,
                json={
                    "approvals": [
                        record
                        for record in self.approvals
                        if not status or record["status"] == status
                    ]
                },
            )
        uid = path.rsplit("/", 1)[-1]
        found = next((r for r in self.approvals if r["uid"] == uid), None)
        if found is None:
            return httpx.Response(404, json={"detail": "Tool approval not found"})
        return httpx.Response(200, json=found)


class _Socket:
    def __init__(self, line: "Line") -> None:
        self.line = line
        self.said: "asyncio.Queue[Any]" = asyncio.Queue()

    async def __aenter__(self) -> "_Socket":
        if self.line.down:
            raise OSError("no route to ai-agents")
        self.line.sockets.append(self)
        self.line.opened += 1
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self in self.line.sockets:
            self.line.sockets.remove(self)

    async def send(self, raw: str) -> None:
        message = json.loads(raw)
        self.line.sent.append(message)
        for channel in (message.get("subscribe") or {}).get("channels") or []:
            if channel in self.line.refuses:
                status, error = self.line.refuses[channel]
                self.said.put_nowait(
                    {
                        "type": "subscribe_refused",
                        "channel": channel,
                        "error": error,
                        "status": status,
                    }
                )

    async def recv(self) -> str:
        said = await self.said.get()
        if isinstance(said, Exception):
            raise said
        return json.dumps(said)


class Line:
    """Fake ai-agents' websocket: what was sent to it, and what it tells."""

    def __init__(self) -> None:
        self.sockets: List[_Socket] = []
        self.sent: List[Dict[str, Any]] = []
        self.opened = 0
        self.down = False
        #: The channels it refuses, each with the status and the sentence it says.
        self.refuses: Dict[str, Tuple[int, str]] = {}
        self.addresses: List[Tuple[str, str]] = []

    def opener(self, url: str, token: str) -> _Socket:
        """Open a socket, as the feed asks for one."""
        self.addresses.append((url, token))
        return _Socket(self)

    def tell(self, event: str, record: Optional[Dict[str, Any]] = None) -> None:
        """Tell every open socket an approval event, as ai-agents does."""
        for socket in self.sockets:
            socket.said.put_nowait(
                {"channel": "user:someone", "event": event, "data": record or {}}
            )

    def cut(self) -> None:
        """Drop every socket, and refuse new ones until it is up again."""
        self.down = True
        for socket in self.sockets:
            socket.said.put_nowait(ConnectionError("the line dropped"))

    def subscribed(self) -> List[str]:
        """Give every channel asked for, in order."""
        return [
            channel
            for message in self.sent
            for channel in (message.get("subscribe") or {}).get("channels") or []
        ]


@pytest.fixture(autouse=True)
def _addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        approvals_command, "_resolve_iam_url", lambda: "https://iam.test"
    )
    monkeypatch.setattr(
        approvals_command, "_resolve_base_url", lambda _: "https://ai-agents.test"
    )
    monkeypatch.setattr(approvals_feed, "BACKOFF_FIRST", 0.02)


def _client(platform: Platform, who: str) -> ApprovalsClient:
    return ApprovalsClient(
        "https://ai-agents.test",
        who if who == OPAQUE else _jwt(who),
        transport=httpx.MockTransport(platform),
    )


def _tux(
    monkeypatch: pytest.MonkeyPatch,
    platform: Platform,
    who: str = SARAH,
    *,
    session: str = SESSION,
    cloud: bool = True,
    line: Optional[Line] = None,
    reread: float = 0.02,
    signed_in: bool = True,
    opened: bool = True,
) -> CliTux:
    """Build a chat of ``who``: on Datalayer, or with an agent on this machine (``cloud=False``)."""
    token = who if who == OPAQUE else _jwt(who)
    real = ApprovalsClient.__init__

    def init(self: Any, base_url: str, bearer: str, **_: Any) -> None:
        real(self, base_url, bearer, transport=httpx.MockTransport(platform))

    if getattr(ApprovalsClient.__init__, "__name__", "") != "init":
        monkeypatch.setattr(ApprovalsClient, "__init__", init)
    monkeypatch.setattr(
        approvals_command, "_resolve_token", lambda _: token if signed_in else ""
    )
    tux = CliTux(
        agent_url=f"http://runtime{SESSION_AGUI_PATH}default/",
        server_url="http://runtime",
        agent_id="default",
        cloud_runtime=RUNTIME if cloud else None,
    )
    tux.session.session_uid = session
    tux.APPROVALS_POLL_SECONDS = 0.02
    tux.APPROVALS_IDLE_POLL_SECONDS = 0.02
    tux.APPROVALS_REREAD_SECONDS = reread
    tux.console = Console(file=io.StringIO(), width=300, soft_wrap=True)
    tux._stderr_console = Console(file=io.StringIO(), width=300, soft_wrap=True)
    monkeypatch.setattr(tux, "_can_ask", lambda: True)
    wire = line or Line()
    tux._approvals_feed = ApprovalsFeed(
        "https://ai-agents.test",
        token,
        channels=lambda: [
            organization_channel(org)
            for org in tux._approvals_client.owned_organizations()
        ],
        opener=wire.opener,
    )
    if opened:
        # Each chat opens ai-agents with its own person's sign-in.
        tux._approvals_client = ApprovalsClient("https://ai-agents.test", token)
        tux._approvals_me = _sub_of(token)
    return tux


def _sub_of(token: str) -> str:
    return SARAH if token == OPAQUE else approvals_command._uid_of(token)


def _above(tux: CliTux, monkeypatch: pytest.MonkeyPatch) -> List[str]:
    """Collect what the chat says above the prompt, line by line."""
    told: List[str] = []

    async def above(lines: Any) -> None:
        told.extend(text for text, _ in lines)
        await tux._say_now(lines)

    monkeypatch.setattr(tux, "_say_above_prompt", above)
    return told


def _answers(tux: CliTux, monkeypatch: pytest.MonkeyPatch, answer: bool) -> List[bool]:
    asked: List[bool] = []

    async def ask(*, for_conversation: bool = False) -> bool:
        del for_conversation
        asked.append(answer)
        return answer

    monkeypatch.setattr(tux, "_ask_approve", ask)
    return asked


def _turns(tux: CliTux, monkeypatch: pytest.MonkeyPatch) -> List[str]:
    """Collect the lines the chat sends as turns."""
    sent: List[str] = []

    async def run_turn(line: str) -> bool:
        sent.append(line)
        return True

    monkeypatch.setattr(tux, "run_turn", run_turn)
    return sent


def _said(tux: CliTux) -> str:
    out = tux.status_console.file
    assert isinstance(out, io.StringIO)
    return out.getvalue()


async def _round(tux: CliTux, *, ask: bool = True) -> None:
    assert await tux._approvals_ready(tux._say_now)
    await tux._approvals_round(ask=ask, say=tux._say_now)


async def _until(done: Any, seconds: float = 2.0) -> None:
    """Wait until ``done()`` holds, for at most ``seconds``."""
    for _ in range(int(seconds / 0.01)):
        if done():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not happen in time")


# -- what a sign-in reads ---------------------------------------------------------


def test_everything_a_sign_in_reads_is_one_list_and_says_who_settles() -> None:
    platform = Platform()
    platform.memberships[SARAH] = [ORG, "org-2"]
    platform.owners["org-2"] = "somebody-else"
    platform.approvals = [
        _approval("A-TOOL"),
        _approval(
            "A-NAMED", kind="deferral", resolvers=[f"user:{SARAH}"], reason="over 500"
        ),
        _approval("A-THEIRS", kind="deferral", resolvers=[f"user:{LEO}"]),
        _approval("A-FACE", task_id="tsk_1", session_uid="", runtime_name=""),
    ]
    platform.holds = [
        _hold(
            "H-FACE", taskId="tsk_1", userUid=SARAH, session=f"agent:{SARAH}:{SESSION}"
        ),
        _hold("H-DEFER", kind="defer", userUid=SARAH, reason="a new supplier"),
        _leos_call("H-LEO"),
        # Sarah's own call, in the organization she owns: read, never hers to settle.
        _hold(
            "H-OWN",
            userUid=ORG,
            orgUid=ORG,
            askerUid=SARAH,
            resolvers=["organization_owner"],
        ),
    ]
    client = _client(platform, SARAH)

    found, unread = client.waiting(SARAH)
    client.waiting(SARAH)

    by_id = {entry.uid: entry for entry in found}
    # A step-up of the person's own is its tool approval, once: never its hold too.
    assert sorted(by_id) == [
        "A-FACE",
        "A-NAMED",
        "A-THEIRS",
        "A-TOOL",
        "H-DEFER",
        "H-LEO",
        "H-OWN",
    ]
    assert by_id["A-TOOL"].settles and not by_id["A-TOOL"].held
    assert by_id["A-NAMED"].settles and by_id["A-NAMED"].reason == "over 500"
    assert not by_id["A-THEIRS"].settles
    assert by_id["A-THEIRS"].waits_on == f"user:{LEO}"
    # The face of a step-up knows its session by its hold, and that the turn ended.
    assert by_id["A-FACE"].session == SESSION and by_id["A-FACE"].held
    assert by_id["H-DEFER"].settles and by_id["H-DEFER"].kind == "deferral"
    # An owner settles a member's call the organization holds, with their own sign-in.
    assert by_id["H-LEO"].settles and by_id["H-LEO"].org == ORG
    assert by_id["H-LEO"].session == SESSION
    assert not by_id["H-OWN"].settles
    assert by_id["H-OWN"].waits_on == "an owner of the organization"
    # An organization they do not own answers 403: skipped, said nowhere, not asked again.
    assert unread == []
    assert platform.asked_of.count("organization:org-2") == 1
    assert platform.asked_of.count(f"organization:{ORG}") == 2


def test_a_member_reads_their_own_held_call_and_no_organizations() -> None:
    platform = Platform()
    platform.holds = [_leos_call("H-LEO")]

    found, unread = _client(platform, LEO).waiting(LEO)

    assert [(entry.uid, entry.settles, entry.level) for entry in found] == [
        ("H-LEO", False, "asked")
    ]
    assert unread == []


def test_a_person_made_an_owner_meanwhile_is_asked_again_after_a_while(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.memberships[SARAH] = ["org-2"]
    platform.owners["org-2"] = "somebody-else"
    platform.holds = [{**_leos_call("H-2"), "orgUid": "org-2", "userUid": "org-2"}]
    client = _client(platform, SARAH)

    assert client.waiting(SARAH)[0] == []
    platform.owners["org-2"] = SARAH
    # Refused a moment ago: not asked at every read.
    assert client.waiting(SARAH)[0] == []
    assert platform.asked_of.count("organization:org-2") == 1
    assert client.owned_organizations() == []
    monkeypatch.setattr(approvals_command, "NOT_OWNED_RETRY_SECONDS", 0.0)
    found, _ = client.waiting(SARAH)

    assert [(entry.uid, entry.settles) for entry in found] == [("H-2", True)]
    assert client.owned_organizations() == ["org-2"]


def test_who_reads_is_what_iam_says_asked_once_for_the_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An opaque key names nobody by itself: IAM says whose it is, and a deferral that names them is theirs."""
    platform = Platform()
    platform.approvals = [
        _approval("D-1", kind="deferral", resolvers=[f"user:{SARAH}"])
    ]
    tux = _tux(monkeypatch, platform, OPAQUE, opened=False)
    asked = _answers(tux, monkeypatch, True)

    async def play() -> None:
        await _round(tux)
        await _round(tux)

    asyncio.run(play())

    assert tux._approvals_me == SARAH
    assert platform.whoami_asked == 1
    assert asked == [True]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/D-1/approve"]

    # IAM not answering: what the token says of itself, when it says somebody.
    platform.broken.add("whoami")
    assert _client(platform, LEO).me == LEO
    assert _client(platform, OPAQUE).me == ""


def test_what_cannot_be_read_is_said_and_never_taken_for_decided(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [_approval("A-TOOL")]
    platform.holds = [_leos_call("H-1")]
    tux = _tux(monkeypatch, platform, SARAH)

    async def play() -> None:
        await _round(tux, ask=False)
        platform.broken.add("organization")
        await _round(tux, ask=False)
        await _round(tux, ask=False)
        platform.broken.discard("organization")
        platform.broken.add("iam")
        tux._approvals_client._organizations = None
        await _round(tux, ask=False)

    asyncio.run(play())

    said = _said(tux)
    # Said when it starts, with the service's sentence; not at every read.
    assert (
        said.count(
            f"The calls the organization {ORG} holds could not be read: ai-agents answered 503: IAM did not answer."
        )
        == 1
    )
    assert "The organizations you own could not be read (IAM answered 503)" in said
    # Unread is not decided: the held call is still what it was.
    assert "H-1" in tux._approvals_said
    assert "✓" not in said and "✗" not in said


# -- the live line -----------------------------------------------------------------


def test_the_line_is_ai_agents_websocket_signed_by_a_header() -> None:
    assert (
        ws_url("https://run.datalayer.test/api/ai-agents/v1")
        == "wss://run.datalayer.test/api/ai-agents/v1/ws"
    )
    assert ws_url("http://localhost:4400") == "ws://localhost:4400/api/ai-agents/v1/ws"


def test_the_owner_idle_in_a_session_is_pushed_what_waits_and_approves_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, line = Platform(), Line()
    # Nothing is read again by the clock in this test: only what the line pushes.
    tux = _tux(monkeypatch, platform, SARAH, line=line, reread=30.0)
    told = _above(tux, monkeypatch)
    asked = _answers(tux, monkeypatch, True)

    async def play() -> None:
        tux.follow_approvals()
        await _until(lambda: line.opened == 1)
        await asyncio.sleep(0.05)
        assert told == []
        # Leo's turn, in the session Sarah joined, asks: it waits on the agent's owner.
        record = _approval("01M6YAPPROVALASKEDBYLEO", expires_at=_in(5))
        platform.approvals.append(record)
        line.tell("tool_approval_created", record)
        await _until(lambda: any("waits on your approval" in text for text in told))
        # At the prompt nothing is asked into the line being typed.
        assert asked == []
        await tux.settle_waiting("01M6YAPP", approve=True)
        await tux._stop_following_approvals()

    asyncio.run(play())

    said = "\n".join(told)
    assert "post_invoice waits on your approval (01M6YAPPROVALASKEDBYLEO)" in said
    assert "    invoice: INV-7" in said
    assert "    Asked by: the agent accountant" in said
    assert f"    Session: {SESSION} (this conversation)" in said
    assert "    Held by: the agent's own policy" in said
    assert "    Expires: in 5 min" in said
    assert "/approve 01M6YAPPROVALASKEDBYLEO" in said
    # The socket is the person's own, and asks for the organizations they own.
    assert line.addresses == [("wss://ai-agents.test/api/ai-agents/v1/ws", _jwt(SARAH))]
    assert line.subscribed() == [f"approvals:organization:{ORG}"]
    assert platform.posted == [
        "/api/ai-agents/v1/tool-approvals/01M6YAPPROVALASKEDBYLEO/approve"
    ]
    assert "✓ post_invoice approved by you" in _said(tux)
    assert tux._approvals_said == {}


def test_a_lost_line_is_said_once_read_by_the_clock_and_said_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, line = Platform(), Line()
    tux = _tux(monkeypatch, platform, SARAH, line=line, reread=30.0)
    told = _above(tux, monkeypatch)

    async def play() -> None:
        tux.follow_approvals()
        await _until(lambda: line.opened == 1)
        line.cut()
        await _until(lambda: any("is lost" in text for text in told))
        # Nothing is pushed any more: what comes to wait is read by the clock.
        platform.approvals.append(_approval("A-WHILE-LOST"))
        await _until(lambda: any("A-WHILE-LOST" in text for text in told))
        await asyncio.sleep(0.1)
        line.down = False
        await _until(lambda: any("approvals is back" in text for text in told))
        # Back: what happened meanwhile was read at the connection, and pushes are heard.
        platform.approvals.append(_approval("A-AFTER"))
        line.tell("tool_approval_created")
        await _until(lambda: any("A-AFTER" in text for text in told))
        await tux._stop_following_approvals()

    asyncio.run(play())

    said = "\n".join(told)
    assert (
        said.count(
            "The live line to Datalayer's approvals is lost (ConnectionError: the line dropped): "
            "they are read every 0.02 s until it is back."
        )
        == 1
    )
    assert said.count("The live line to Datalayer's approvals is back.") == 1
    # Asked for again on the new connection.
    assert line.subscribed() == [f"approvals:organization:{ORG}"] * 2


def test_a_channel_refused_for_now_is_said_in_the_services_words_and_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, line = Platform(), Line()
    channel = organization_channel(ORG)
    line.refuses[channel] = (503, IAM_DOWN)
    tux = _tux(monkeypatch, platform, SARAH, line=line)
    told = _above(tux, monkeypatch)

    async def play() -> None:
        tux.follow_approvals()
        await _until(lambda: len(line.subscribed()) >= 3)
        del line.refuses[channel]
        asked = len(line.subscribed())
        await _until(lambda: len(line.subscribed()) > asked)
        granted = len(line.subscribed())
        await asyncio.sleep(0.1)
        # Granted (the service says nothing then): not asked for again.
        assert len(line.subscribed()) == granted
        await tux._stop_following_approvals()

    asyncio.run(play())

    assert told.count(f"  {IAM_DOWN}") == 1


def test_a_channel_refused_to_who_may_not_read_it_is_left_and_said_nowhere() -> None:
    line = Line()
    line.refuses[organization_channel("org-9")] = (403, NOT_AN_OWNER)
    line.refuses["approvals:team:org-9:team-1"] = (403, NOT_AN_OWNER)
    wanted = [organization_channel("org-9"), "approvals:team:org-9:team-1"]
    feed = ApprovalsFeed(
        "https://ai-agents.test", "TOKEN", channels=lambda: wanted, opener=line.opener
    )
    said: List[str] = []
    refused: List[str] = []
    reads: List[int] = []

    async def read() -> None:
        reads.append(1)

    async def say(sentence: str) -> None:
        said.append(sentence)

    def refuse(org: str) -> None:
        # What the client does of it: the organization is no longer wanted.
        refused.append(org)
        if organization_channel(org) in wanted:
            wanted.remove(organization_channel(org))

    async def play() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(
            follow(
                feed,
                read,
                say,
                live_every=0.02,
                lost_every=0.02,
                stop=stop,
                refused=refuse,
            )
        )
        await _until(lambda: bool(refused) and len(reads) > 3)
        stop.set()
        await task
        await feed.close()

    asyncio.run(play())

    assert said == []
    # Only an organization's channel names an organization to leave.
    assert set(refused) == {"org-9"}
    assert wanted == ["approvals:team:org-9:team-1"]


# -- an organization's hold: its owner, its asker, its auditor ----------------------


def _held_for_owners(**fields: Any) -> Dict[str, Any]:
    """Build Leo's call as the gateway keeps it now: its arguments, its rule, who settles it."""
    return _leos_call(
        "H-1",
        arguments={"amount": 900, "supplier": "ACME"},
        layer="organization",
        rule="spend-limit",
        sentence="Over 500 EUR needs an owner.",
        askerHandle="leo",
        settledBy="An owner of the organization, never the person who asked.",
        agentName="accountant",
        expiresAt=_in(30),
        **fields,
    )


def test_an_owner_settles_a_members_held_call_and_the_member_is_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leo's call waits on the organization's owners: Sarah, in the same session, is asked; Leo never is."""
    platform = Platform()
    platform.holds = [_held_for_owners()]
    leo = _tux(monkeypatch, platform, LEO)
    leo_asked = _answers(leo, monkeypatch, True)
    sarah = _tux(monkeypatch, platform, SARAH)
    sarah_asked = _answers(sarah, monkeypatch, True)
    # Sarah's chat could go on by itself, were the call hers: it is not.
    sarah.goes_on = True

    async def play() -> None:
        await _round(leo)
        await leo.settle_waiting("", approve=True)
        assert platform.posted == []
        await _round(sarah)
        await _round(leo)

    asyncio.run(play())

    said = _said(leo)
    assert (
        "odoo__post_invoice waits on an approval that is not yours to give (H-1)"
        in said
    )
    assert "It waits on an owner of the organization." in said
    assert "    amount: 900" in said and "    supplier: ACME" in said
    assert "    Asked by: the agent accountant, for you" in said
    assert (
        "    Held by: the organization's rules (rule spend-limit): Over 500 EUR needs an owner."
        in said
    )
    assert (
        "    Settled by: An owner of the organization, never the person who asked."
        in said
    )
    assert "    Expires: in 30 min" in said
    assert "the turn that asked has ended" in said
    assert "is not yours to settle: it waits on an owner of the organization" in said
    assert leo_asked == []
    # A held call ends its turn: nothing keeps a run open for it.
    assert leo._approvals_waiting == set()
    assert "✓ odoo__post_invoice approved by an owner of the organization" in said
    # On prompt lines the next line is the person's to write.
    assert "at your next message in this session" in said
    assert leo._go_on == []

    assert sarah_asked == [True]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/H-1/approve"]
    owner = _said(sarah)
    assert "odoo__post_invoice waits on your approval (H-1)" in owner
    assert f"    Asked by: the agent accountant, for leo ({LEO})" in owner
    assert "✓ odoo__post_invoice approved by you" in owner
    assert "at the asker's next message in this session" in owner
    # Nobody sends a message in another person's name.
    assert sarah._go_on == []


def test_the_askers_chat_goes_on_by_itself_once_an_owner_approves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform, line = Platform(), Line()
    platform.holds = [_held_for_owners()]
    # The line opens while the list is first read: a member's own may ask for the
    # organization's channel before the read says they are no owner, and is refused.
    channel = approvals_feed.organization_channel(ORG)
    line.refuses = {channel: (403, "Only an owner reads these.")}
    leo = _tux(monkeypatch, platform, LEO, line=line, reread=30.0)
    leo.goes_on = True
    told = _above(leo, monkeypatch)
    sent = _turns(leo, monkeypatch)
    exits: List[str] = []
    typed = SimpleNamespace(text="half a li")
    app = SimpleNamespace(
        is_running=True,
        current_buffer=typed,
        exit=lambda result: exits.append(result),
    )
    monkeypatch.setattr(leo, "prompt_session", SimpleNamespace(app=app))
    sarah = _client(platform, SARAH)

    async def play() -> None:
        leo.follow_approvals()
        await _until(lambda: any("H-1" in text for text in told))
        sarah.settle(sarah.waiting(SARAH)[0][0], approve=True, note="fine")
        # The asker hears it on their own line, with no channel of the organization.
        line.tell("tool_approval_approved")
        await _until(lambda: bool(leo._go_on))
        # A line is being typed: it is left alone, and what waits to go on waits.
        assert exits == []
        typed.text = ""
        line.tell("tool_approval_approved")
        await _until(lambda: bool(exits))
        assert leo._approvals_feed.asked == []
        await leo._stop_following_approvals()
        await leo._go_on_now()

    asyncio.run(play())

    assert set(line.subscribed()) <= {channel}
    assert not any("Only an owner" in text for text in told)
    assert exits == [GO_ON_LINE]
    said = "\n".join(told)
    assert "✓ odoo__post_invoice approved by an owner of the organization" in said
    assert "next message" not in said
    assert (
        "● Approved by an owner of the organization: going on. (odoo__post_invoice)"
        in _said(leo)
    )
    # Sent once, in the asker's own session, by their own terminal.
    assert sent == [GO_ON_MESSAGE]
    assert leo._go_on == []


def test_a_rejected_call_is_said_with_its_note_and_nothing_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.holds = [_held_for_owners()]
    leo = _tux(monkeypatch, platform, LEO)
    leo.goes_on = True
    sarah = _tux(monkeypatch, platform, SARAH)

    async def play() -> None:
        await _round(leo)
        await _round(sarah, ask=False)
        await reject_slash.execute(sarah, "H-1 not this supplier")
        await _round(leo)

    asyncio.run(play())

    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/H-1/reject"]
    assert platform.notes == ["not this supplier"]
    assert "✗ odoo__post_invoice rejected by you: not this supplier" in _said(sarah)
    said = _said(leo)
    assert (
        "✗ odoo__post_invoice rejected by an owner of the organization: not this supplier"
        in said
    )
    assert "It did not run, and nothing was changed." in said
    assert leo._go_on == []


def test_an_auditor_reads_an_organizations_held_calls_and_is_refused_to_settle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.holds = [_held_for_owners()]
    audrey = _tux(monkeypatch, platform, AUDREY)
    asked = _answers(audrey, monkeypatch, True)

    async def play() -> None:
        await _round(audrey)
        await _round(audrey)

    asyncio.run(play())

    said = _said(audrey)
    assert "(H-1)" in said
    # The service says who may: its sentence is said, and the question is not asked twice.
    assert f"ai-agents answered 403: {AUDITOR}" in said
    assert asked == [True]
    assert platform.holds[0]["status"] == "pending"
    assert "✓" not in said


def test_a_turn_stops_the_prompts_reader_and_asks_what_it_only_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [_approval("A-1")]
    tux = _tux(monkeypatch, platform)
    _above(tux, monkeypatch)
    asked = _answers(tux, monkeypatch, False)

    async def play() -> None:
        tux.follow_approvals()
        await _until(lambda: "A-1" in tux._approvals_said)
        follower = tux._approvals_follower
        await tux._stop_following_approvals()
        assert follower is not None and follower.done()
        assert asked == []
        stop = asyncio.Event()
        watch = asyncio.create_task(tux._watch_cloud_approvals(stop))
        await _until(lambda: bool(platform.posted))
        stop.set()
        await watch

    asyncio.run(play())

    assert asked == [False]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/A-1/reject"]
    assert "✗ post_invoice rejected by you" in _said(tux)


def test_no_reader_at_the_prompt_of_prompt_lines_or_of_a_local_agent_not_signed_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scripted = _tux(monkeypatch, Platform())
    scripted.scripted = True
    local = _tux(monkeypatch, Platform(), cloud=False, signed_in=False, opened=False)

    async def play() -> None:
        local.follow_approvals()
        scripted.follow_approvals()

    asyncio.run(play())

    assert local._approvals_follower is None and scripted._approvals_follower is None
    assert not local.reads_approvals()


# -- an agent on this machine ------------------------------------------------------


def test_a_local_chat_signed_in_reads_what_datalayer_holds_for_its_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    # Its own tool approvals are asked by the runtime as the run reaches them: not twice.
    platform.approvals = [
        _approval("A-OF-THE-RUN", runtime_name=""),
        _approval(
            "A-FACE",
            task_id="tsk_1",
            session_uid="",
            runtime_name="",
            tool_name="odoo__post_invoice",
        ),
    ]
    platform.holds = [
        _hold(
            "H-FACE",
            taskId="tsk_1",
            userUid=SARAH,
            session=f"agent:{SARAH}:{SESSION}",
            rule="definitionChanged",
            sentence="The tool's description changed since you approved it.",
        ),
        _hold(
            "H-ORG",
            userUid=ORG,
            orgUid=ORG,
            askerUid=SARAH,
            resolvers=["organization_owner"],
            session=f"agent:{SARAH}:{SESSION}",
        ),
    ]
    tux = _tux(monkeypatch, platform, cloud=False, opened=False)
    asked = _answers(tux, monkeypatch, True)

    assert tux.reads_approvals()
    offered = {spec.name for spec in build_registry(tux, discover=False)}
    assert {"approvals", "approve", "reject"} <= offered

    asyncio.run(_round(tux))

    said = _said(tux)
    assert "A-OF-THE-RUN" not in said
    assert "odoo__post_invoice waits on your approval (A-FACE)" in said
    assert (
        "    Held by: the tool changed since it was approved: "
        "The tool's description changed since you approved it." in said
    )
    assert "waits on an approval that is not yours to give (H-ORG)" in said
    assert asked == [True]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/A-FACE/approve"]


def test_a_local_chat_that_is_no_session_reads_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tux = _tux(monkeypatch, Platform(), cloud=False, opened=False)
    tux.agent_url = "http://runtime/api/v1/ag-ui/default/"

    assert not tux.reads_approvals()


# -- which conversation ------------------------------------------------------------


def test_another_session_is_said_as_such_and_another_agent_is_only_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [
        _approval("A-OTHER-SESSION", session_uid="01M6YANOTHERSESSION"),
        _approval("A-OTHER-AGENT", runtime_name="another-runtime", session_uid="S-9"),
        _approval("A-NO-PLACE", runtime_name="", session_uid=""),
    ]
    platform.holds = [
        _leos_call("H-OTHER-CHAT", session=f"agent:{LEO}:S-OF-ANOTHER-AGENT")
    ]
    tux = _tux(monkeypatch, platform)

    asyncio.run(_round(tux, ask=False))

    said = _said(tux)
    assert "post_invoice waits on your approval (A-OTHER-SESSION)" in said
    assert "    Session: 01M6YANOTHERSESSION\n" in said
    assert "That is another session of this agent, not this conversation." in said
    for elsewhere in ("A-OTHER-AGENT", "A-NO-PLACE", "H-OTHER-CHAT"):
        assert elsewhere not in said
    assert "3 more calls wait on your approval elsewhere" in said
    # Another session's approval does not keep this conversation's run open.
    assert tux._approvals_waiting == set()


# -- a deferral --------------------------------------------------------------------


def test_a_deferral_asks_its_resolver_and_tells_its_asker_it_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [
        _approval(
            "D-1",
            kind="deferral",
            resolvers=[f"user:{SARAH}"],
            reason="over 500 EUR",
            tool_args={},
        )
    ]
    leo = _tux(monkeypatch, platform, LEO)
    leo_asked = _answers(leo, monkeypatch, True)
    asyncio.run(_round(leo))

    said = _said(leo)
    assert "post_invoice waits on an approval that is not yours to give (D-1)" in said
    assert f"It waits on user:{SARAH}." in said
    assert "    Held by: the agent's own policy: over 500 EUR" in said
    assert "Waiting for their decision…" in said
    assert leo_asked == [] and platform.posted == []
    # The run of this conversation waits on it: it is kept open.
    assert leo._approvals_waiting == {"D-1"}

    sarah = _tux(monkeypatch, platform, SARAH)
    sarah_asked = _answers(sarah, monkeypatch, True)
    asyncio.run(_round(sarah))

    assert sarah_asked == [True]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/D-1/approve"]
    assert "post_invoice waits on your approval (D-1)" in _said(sarah)
    assert "✓ post_invoice approved by you" in _said(sarah)

    # Leo's run goes on by itself: the runtime waited, and nothing is sent for it.
    leo.goes_on = True
    asyncio.run(_round(leo))
    assert f"✓ post_invoice approved by {SARAH}" in _said(leo)
    assert leo._go_on == [] and leo._approvals_waiting == set()


# -- a step-up of the gateway (a changed tool) -------------------------------------


def test_a_step_up_of_ones_own_is_asked_once_and_goes_on_by_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [
        _approval(
            "A-FACE",
            task_id="tsk_1",
            session_uid="",
            runtime_name="",
            tool_name="odoo__post_invoice",
        )
    ]
    # Its hold still reads pending once answered, until the call is made again.
    platform.holds = [
        _hold(
            "H-FACE", taskId="tsk_1", userUid=SARAH, session=f"agent:{SARAH}:{SESSION}"
        )
    ]
    tux = _tux(monkeypatch, platform)
    asked = _answers(tux, monkeypatch, True)
    sent = _turns(tux, monkeypatch)

    async def play() -> None:
        await _round(tux)
        await _round(tux)

    asyncio.run(play())

    said = _said(tux)
    assert asked == [True]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/A-FACE/approve"]
    assert said.count("waits on your approval") == 1 and "H-FACE" not in said
    assert "    Asked by: the agent accountant, for you" in said
    assert "Datalayer holds the call and the turn that asked has ended" in said
    # On prompt lines it runs at the person's next line.
    assert (
        "it runs once, with the same arguments, at your next message in this session"
        in said
    )
    assert sent == [] and tux._go_on == []

    # In the chat, the same call approved goes on by itself, and is said as such.
    platform.approvals[0]["status"] = "pending"
    again = _tux(monkeypatch, platform)
    again.goes_on = True
    _answers(again, monkeypatch, True)
    sent = _turns(again, monkeypatch)

    async def chat() -> None:
        await _round(again)
        await again._go_on_now()

    asyncio.run(chat())

    assert "next message" not in _said(again)
    assert "● Approved by you: going on. (odoo__post_invoice)" in _said(again)
    assert sent == [GO_ON_MESSAGE]


# -- the slash commands ------------------------------------------------------------


def test_approvals_lists_this_conversation_and_who_settles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [_approval("A-1"), _approval("A-2")]
    platform.holds = [_hold("H-1", askerUid=SARAH, orgUid=ORG, userUid=ORG)]
    tux = _tux(monkeypatch, platform)

    async def play() -> None:
        await approvals_slash.execute(tux)
        # Two wait: one must be named.
        await tux.settle_waiting("", approve=True)
        await tux.settle_waiting("nothing-like-it", approve=True)

    asyncio.run(play())

    said = _said(tux)
    assert "A-1  post_invoice (tool) waits on you" in said
    assert "    invoice: INV-7" in said
    assert (
        "H-1  odoo__post_invoice (step_up) waits on an owner of the organization"
        in said
    )
    assert "Decide: /approve <id> or /reject <id>" in said
    # Read now: its live line is opened by the prompt's reader, not by a command.
    assert (
        "The live line to Datalayer's approvals is not up: this was read now." in said
    )
    assert "2 calls wait on your approval: name one by the start of its id." in said
    assert "'nothing-like-it' names no call waiting on your approval" in said
    assert platform.posted == []


def test_approvals_says_the_messages_to_agents_that_wait_and_asks_nothing_for_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def task(task_id: str, status: str, waits_for: str = "") -> Dict[str, Any]:
        return {
            "mcp_task": {
                "task_id": task_id,
                "server": "datalayer-teams",
                "status": status,
                "message": "",
                "waits_for": waits_for,
                "to": "01MRESEARCHER0000000000000",
            }
        }

    # One platform for the three chats: `_tux` wires the first it is given.
    platform = Platform()
    # No agent team, nothing waiting: said in a sentence each.
    alone = _tux(monkeypatch, platform)
    asyncio.run(approvals_slash.execute(alone))
    assert "Nothing waits for an answer or an approval." in _said(alone)
    assert "This conversation has no agent team" in _said(alone)

    # A team where nothing waits says so in one sentence, and no more of the team.
    quiet = _tux(monkeypatch, platform)
    quiet.roster.mentionable = [
        cast(
            Any,
            {
                "agent_uid": "01MRESEARCHER0000000000000",
                "name": "Researcher",
                "mention": "researcher",
            },
        )
    ]
    asyncio.run(approvals_slash.execute(quiet))
    assert "Nothing waits for an answer or an approval." in _said(quiet)
    assert "no agent team" not in _said(quiet)

    platform.approvals = [_approval("A-1")]
    tux = _tux(monkeypatch, platform)
    tux.roster.mentionable = list(quiet.roster.mentionable)
    # As the session's socket told them: one waits, one answered meanwhile.
    tux.roster.heard(task("T1", "input_required", "Ann"))
    tux.roster.heard(task("T2", "input_required", "Bob"))
    tux.roster.heard(task("T2", "completed"))
    before = len(platform.asked_of)
    asyncio.run(approvals_slash.execute(tux))
    asked = len(platform.asked_of) - before
    said = _said(tux)
    assert (
        "  @researcher waits for Ann to answer an approval (input_required): "
        "its time to answer does not run meanwhile." in said
    )
    assert "Bob" not in said
    assert "A-1  post_invoice (tool) waits on you" in said
    assert (
        "A message's approval is decided in Datalayer, by the person its agent "
        "is run as: /approvals web opens the page" in said
    )
    assert "Nothing waits" not in said and "no agent team" not in said

    # The messages cost no read: a second `/approvals` reads at ai-agents
    # what the first read for the calls, and nothing else.
    asyncio.run(approvals_slash.execute(tux))
    assert asked and len(platform.asked_of) == before + 2 * asked


def test_approvals_web_opens_the_page_where_approvals_are_decided_and_prints_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    tux = _tux(monkeypatch, platform)
    opened: List[str] = []
    monkeypatch.setattr(approvals_slash.webbrowser, "open", opened.append)
    monkeypatch.delenv("DATALAYER_UI_URL", raising=False)

    AGENT = "01M6Y5AGENTOFTHISCHAT00001"
    # Before the chat knows its agent: the whole page.
    tux.session.session_uid = ""
    asyncio.run(approvals_slash.execute(tux, "web"))
    assert opened == ["https://datalayer.ai/agent-server/approvals"]
    assert "Approvals in Datalayer: https://datalayer.ai/agent-server/approvals" in (
        _said(tux)
    )
    # Before its first message: the agent's approvals.
    tux.session.agent_uid = AGENT
    asyncio.run(approvals_slash.execute(tux, "web"))
    assert opened[1:] == [f"https://datalayer.ai/agent-server/approvals?agent={AGENT}"]
    assert "Approvals of this agent in Datalayer: " in _said(tux)
    # In a session: its own, by its address, on the site the terminal is told of.
    tux.session.session_uid = SESSION
    monkeypatch.setenv("DATALAYER_UI_URL", "https://site.test/")
    asyncio.run(approvals_slash.execute(tux, " Web "))
    assert opened[2:] == [
        f"https://site.test/agent-server/approvals?session={AGENT}%3A{SESSION}"
    ]
    assert "Approvals of this session in Datalayer: " in _said(tux)
    # It reads nothing: no list, no request.
    assert "● Approvals" not in _said(tux) and platform.asked_of == []

    # Anything else is said in a sentence, and opens nothing.
    asyncio.run(approvals_slash.execute(tux, "elsewhere"))
    assert len(opened) == 3
    assert (
        "Unknown argument 'elsewhere': /approvals lists what waits, "
        "/approvals web opens the page where approvals are decided." in _said(tux)
    )
    # Offered by completion.
    [spec] = [s for s in build_registry(tux, discover=False) if s.name == "approvals"]
    assert [list(arg.choices) for arg in spec.args] == [["web"]]


def test_the_commands_say_why_a_chat_that_reads_nothing_has_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cloud = _tux(monkeypatch, Platform())
    offered = {spec.name for spec in build_registry(cloud, discover=False)}
    assert {"approvals", "approve", "reject"} <= offered
    assert {"approvals", "approve", "reject"} <= tux_module.RUNS_WITHOUT_RUNTIME

    local = _tux(monkeypatch, Platform(), cloud=False, signed_in=False, opened=False)
    assert not {"approvals", "approve", "reject"} & {
        spec.name for spec in build_registry(local, discover=False)
    }
    asyncio.run(approvals_slash.execute(local))
    asyncio.run(local.settle_waiting("", approve=True))
    assert (
        _said(local).count(
            "On this machine an approval is asked as the run reaches it; sign in"
        )
        == 2
    )


# -- `agent approvals` --------------------------------------------------------------


def _cli(monkeypatch: pytest.MonkeyPatch, platform: Platform, who: str) -> Any:
    monkeypatch.setattr(
        approvals_command, "_client", lambda api_key, url: _client(platform, who)
    )
    runner = CliRunner()
    return lambda *args: runner.invoke(approvals_command.app, list(args))


def test_agent_approvals_lists_and_settles_an_owned_organizations_held_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [_approval("A-TOOL")]
    platform.holds = [_leos_call("01HOLDOFLEO")]

    run = _cli(monkeypatch, platform, LEO)
    theirs = json.loads(run("ls", "--json").output)
    refused = run("approve", "01HOLD")

    # The asker reads their held call, told whose it is to settle, and is refused it.
    assert [(r["uid"], r["settles"]) for r in theirs if r.get("source") == "hold"] == [
        ("01HOLDOFLEO", False)
    ]
    assert refused.exit_code == 1 and OWN_CALL in refused.output

    run = _cli(monkeypatch, platform, SARAH)
    listed = run("ls")
    owned = json.loads(run("ls", "--json").output)
    approved = run("approve", "01HOLD", "--note", "fine")

    assert listed.exit_code == 0, listed.output
    assert "01HOLDOFLEO" in listed.output and "step_up" in listed.output
    assert [
        (r["uid"], r["settles"], r["org_uid"], r["asker_uid"], r["reason"])
        for r in owned
        if r.get("source") == "hold"
    ] == [
        (
            "01HOLDOFLEO",
            True,
            ORG,
            LEO,
            f"held for the organization {ORG}: yours to settle, as an owner",
        )
    ]
    assert approved.exit_code == 0, approved.output
    assert "Approved odoo__post_invoice (01HOLDOFLEO)" in approved.output
    assert platform.posted[-1] == "/api/ai-agents/v1/tool-approvals/01HOLDOFLEO/approve"

    # Decided ones too, with who decided; filtered by session and by agent.
    everything = json.loads(run("ls", "--all", "--json").output)
    assert [
        (r["uid"], r["status"], r["resolved_by"], r["note"])
        for r in everything
        if r.get("source") == "hold"
    ] == [("01HOLDOFLEO", "approved", f"organization_owner:{SARAH}", "fine")]
    table = run("ls", "--all")
    assert "By" in table.output and "approved" in table.output
    assert [
        r["uid"] for r in json.loads(run("ls", "--session", SESSION, "--json").output)
    ] == ["A-TOOL"]
    assert json.loads(run("ls", "--session", "another", "--json").output) == []
    assert [
        r["uid"]
        for r in json.loads(run("ls", "--agent", "accountant", "--json").output)
    ] == ["A-TOOL"]
    assert json.loads(run("ls", "--agent", "another", "--json").output) == []


def test_agent_approvals_show_says_one_call_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.holds = [_held_for_owners()]
    # A hold made before the gateway kept the rest: what is there is shown.
    platform.holds.append(_leos_call("H-OLD", arguments=None, layer=None, rule=None))

    run = _cli(monkeypatch, platform, LEO)
    shown = run("show", "H-1")

    assert shown.exit_code == 0, shown.output
    whole = " ".join(shown.output.split())
    for line in (
        "odoo__post_invoice (H-1)",
        "Waits on an owner of the organization: not yours to settle.",
        "Kind: step_up",
        "amount: 900",
        "Asked by: the agent accountant, for you",
        f"Session: {SESSION}",
        "Held by: the organization's rules (rule spend-limit): Over 500 EUR needs an owner.",
        "Settled by: An owner of the organization, never the person who asked.",
        "Expires: in 30 min",
    ):
        assert line in whole, line
    old = run("show", "H-OLD")
    assert "Held by: the organization's rules" in [
        line.strip() for line in old.output.splitlines()
    ]
    assert "Settled by" not in old.output

    record = json.loads(run("show", "H-1", "--json").output)
    assert record["args"] == {"amount": 900, "supplier": "ACME"}
    assert record["asked_by_you"] and not record["settles"]
    assert record["waits_on"] == "an owner of the organization"
    assert record["rule"] == "spend-limit" and record["layer"] == "organization"

    # As its owner: who asked, by handle; once decided, who decided and the note.
    run = _cli(monkeypatch, platform, SARAH)
    assert f"for leo ({LEO})" in run("show", "H-1").output
    assert run("reject", "H-1", "--note", "not this supplier").exit_code == 0
    decided = run("show", "H-1")
    assert "Rejected by you: not this supplier" in decided.output
    missing = run("show", "nothing-like-it")
    assert missing.exit_code == 1
    assert "No call 'nothing-like-it' among those you read." in missing.output
    platform.holds.append(_leos_call("H-OTHER"))
    twice = run("show", "H-O")
    assert twice.exit_code == 1 and "give more of its id" in twice.output


def test_agent_approvals_watch_says_what_comes_to_wait_and_what_it_becomes() -> None:
    platform, line = Platform(), Line()
    platform.approvals = [
        _approval("A-OTHER-SESSION", session_uid="another"),
    ]
    client = _client(platform, SARAH)
    feed = ApprovalsFeed(
        "https://ai-agents.test",
        client.token,
        channels=lambda: [
            organization_channel(org) for org in client.owned_organizations()
        ],
        opener=line.opener,
    )
    events: List[Tuple[str, Any, Optional[Became]]] = []

    def emit(event: str, what: Any, became: Optional[Became]) -> None:
        events.append((event, what, became))

    async def play() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(
            approvals_command.watch(
                client,
                feed,
                emit,
                session=SESSION,
                stop=stop,
                live_every=30.0,
                lost_every=0.02,
            )
        )
        await _until(lambda: line.opened == 1)
        hold = _leos_call("H-1")
        platform.holds.append(hold)
        line.tell("tool_approval_created")
        await _until(lambda: len(events) == 1)
        _client(platform, SARAH).decide("H-1", approve=False, note="no")
        line.tell("tool_approval_rejected")
        await _until(lambda: len(events) == 2)
        line.cut()
        await _until(lambda: len(events) == 3)
        stop.set()
        await task
        await feed.close()

    asyncio.run(play())

    assert line.subscribed() == [f"approvals:organization:{ORG}"]
    # Only the session asked for; each call once, then what it became and by whom.
    assert [(event, getattr(what, "uid", what)) for event, what, _ in events[:2]] == [
        ("waiting", "H-1"),
        ("rejected", "H-1"),
    ]
    became = events[1][2]
    assert became is not None
    assert (became.by_words(SARAH), became.note) == ("you", "no")
    assert events[2][0] == "note" and "is lost" in events[2][1]


# -- the card ----------------------------------------------------------------------


def test_arguments_read_whole_when_short_and_say_what_is_left_out() -> None:
    lines = argument_lines(
        {"invoice": "INV-7", "lines": [{"sku": "A", "qty": 2}], "memo": "x" * 200}
    )

    assert lines[0] == "invoice: INV-7"
    assert lines[1] == 'lines: [{"sku": "A", "qty": 2}]'
    assert lines[2] == f"memo: {'x' * 160}… (+40 characters)"
    assert (
        argument_lines({f"a{i}": i for i in range(14)})[-1] == "… and 2 more arguments"
    )
    assert argument_lines({}) == [] and argument_lines(None) == []


def test_an_approval_that_stands_says_so_apart_from_the_arguments() -> None:
    args = {"to": "ada@example.com", "_stands": "google-workspace__send_gmail_message"}

    assert stands_of(args) == "google-workspace__send_gmail_message"
    assert stands_line(args) == (
        "Approving approves google-workspace__send_gmail_message for this "
        "conversation: it runs without asking again there."
    )
    # Never among the arguments: it is no argument of the call.
    assert argument_lines(args) == ["to: ada@example.com"]
    assert CliTux._approval_preview(args) == "to=ada@example.com"
    # A call whose approval covers it alone says nothing more.
    assert stands_of({"to": "ada@example.com"}) == "" and stands_of(None) == ""
    assert stands_line({"to": "ada@example.com"}) == ""


def test_a_deadline_is_said_as_a_time_from_now() -> None:
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)

    assert relative("2026-12-24T12:00:45Z", now=now) == "in 45 s"
    assert relative("2026-12-24T12:04:00+00:00", now=now) == "in 4 min"
    assert relative("2026-12-24T15:00:00", now=now) == "in 3 h"
    assert relative("2026-12-21T12:00:00Z", now=now) == "3 days ago"
    assert relative("not a time") == ""
