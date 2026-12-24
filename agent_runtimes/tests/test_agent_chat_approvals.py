# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The terminal chat connected to a session is told what waits on an approval, and settles it.

Whoever is at the prompt of an agent on Datalayer — in a turn of their own, or
idle while another person talks in a session of the agent they own — is told,
live, of each call of that conversation that waits: asked when it is theirs to
settle (their own approvals, a deferral that names them, a call an
organization they own holds), told on whom it waits when it is not, and told
how the turn goes on once it is decided. Another agent's or conversation's is
never said as this one's. ai-agents and IAM are faked at their routes, read
with the real client.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
from typing import Any, Dict, List

import httpx
import pytest
from rich.console import Console
from typer.testing import CliRunner

from agent_runtimes.chat import tux as tux_module
from agent_runtimes.chat.commands import approvals as approvals_slash
from agent_runtimes.chat.commands import build_registry
from agent_runtimes.chat.tux import CliTux
from agent_runtimes.commands import tool_approvals as approvals_command
from agent_runtimes.commands.tool_approvals import ApprovalsClient

RUNTIME = "01m6y41j6zyr1bp48q2p2w6ewa"
SESSION = "01M6Y5SESSIONOFTHISCHAT0001"
SARAH, LEO = "uid-sarah", "uid-leo"
ORG = "org-1"
NOT_AN_OWNER = (
    "An organization's held calls are read, with a person's own token, by its owners."
)
OWN_CALL = "The person who asked never settles their own call."


def _jwt(sub: str) -> str:
    def part(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'RS256', 'typ': 'JWT'})}.{part({'sub': sub})}.c2ln"


def _sub(request: httpx.Request) -> str:
    payload = request.headers["Authorization"].split(".")[1]
    return str(json.loads(base64.urlsafe_b64decode(payload + "=="))["sub"])


def _approval(uid: str, **fields: Any) -> Dict[str, Any]:
    return {
        "id": uid,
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
    """A call of Leo's the organization holds for its owners."""
    return _hold(
        uid,
        userUid=ORG,
        orgUid=ORG,
        askerUid=LEO,
        resolvers=["organization_owner"],
        **fields,
    )


class Platform:
    """ai-agents and IAM, at the routes the terminal reads and settles through."""

    def __init__(self) -> None:
        self.approvals: List[Dict[str, Any]] = []
        #: The gateway's holds, read by level as ai-agents scopes them.
        self.holds: List[Dict[str, Any]] = []
        #: IAM: each person's organizations, and who owns which.
        self.memberships: Dict[str, List[str]] = {SARAH: [ORG], LEO: [ORG]}
        self.owners: Dict[str, str] = {ORG: SARAH}
        self.broken: set[str] = set()
        self.posted: List[str] = []
        self.asked_of: List[str] = []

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
            if self.owners.get(org) != who:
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

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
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
            self.posted.append(path)
            uid, verb = path.rsplit("/", 2)[-2:]
            for record in self.approvals:
                if record["id"] == uid:
                    record["status"] = "approved" if verb == "approve" else "rejected"
                    return httpx.Response(200, json={"approval": record})
            for hold in self.holds:
                if hold["id"] == uid:
                    # One door: a held call is settled by its id as an approval is.
                    if hold.get("askerUid") == _sub(request):
                        return httpx.Response(403, json={"detail": OWN_CALL})
                    outcome = "allow" if verb == "approve" else "deny"
                    hold.update(status="resolved", resolution={"outcome": outcome})
                    return httpx.Response(
                        200,
                        json={
                            "approval": {
                                "id": uid,
                                "status": "approved"
                                if verb == "approve"
                                else "rejected",
                                "tool_name": hold["tool"],
                                "agent_id": "",
                            }
                        },
                    )
            return httpx.Response(404, json={"detail": "Tool approval not found"})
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
        found = next((r for r in self.approvals if r["id"] == uid), None)
        if found is None:
            return httpx.Response(404, json={"detail": "Tool approval not found"})
        return httpx.Response(200, json=found)


@pytest.fixture(autouse=True)
def _addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        approvals_command, "_resolve_iam_url", lambda: "https://iam.test"
    )
    monkeypatch.setattr(
        approvals_command, "_resolve_base_url", lambda _: "https://ai-agents.test"
    )


def _client(platform: Platform, who: str) -> ApprovalsClient:
    return ApprovalsClient(
        "https://ai-agents.test", _jwt(who), transport=httpx.MockTransport(platform)
    )


def _tux(
    monkeypatch: pytest.MonkeyPatch,
    platform: Platform,
    who: str = SARAH,
    *,
    session: str = SESSION,
    cloud: bool = True,
) -> CliTux:
    token = _jwt(who)
    real = ApprovalsClient.__init__

    def init(self: Any, base_url: str, bearer: str, **_: Any) -> None:
        real(self, base_url, bearer, transport=httpx.MockTransport(platform))

    if getattr(ApprovalsClient.__init__, "__name__", "") != "init":
        monkeypatch.setattr(ApprovalsClient, "__init__", init)
    tux = CliTux(
        agent_url="http://runtime/api/v1/ag-ui/default/",
        server_url="http://runtime",
        agent_id="default",
        cloud_runtime=RUNTIME if cloud else None,
    )
    tux.session.session_uid = session
    tux.APPROVALS_POLL_SECONDS = 0.02
    tux.APPROVALS_IDLE_POLL_SECONDS = 0.02
    tux.console = Console(file=io.StringIO(), width=300, soft_wrap=True)
    tux._stderr_console = Console(file=io.StringIO(), width=300, soft_wrap=True)
    monkeypatch.setattr(tux, "_can_ask", lambda: True)
    # Each chat opens ai-agents with its own person's sign-in.
    tux._approvals_client = ApprovalsClient("https://ai-agents.test", token)
    tux._approvals_me = who

    async def above(lines: Any) -> None:
        tux.above.append([text for text, _ in lines])  # type: ignore[attr-defined]
        await tux._say_now(lines)

    tux.above = []  # type: ignore[attr-defined]
    monkeypatch.setattr(tux, "_say_above_prompt", above)
    return tux


def _answers(tux: CliTux, monkeypatch: pytest.MonkeyPatch, answer: bool) -> List[bool]:
    asked: List[bool] = []

    async def ask() -> bool:
        asked.append(answer)
        return answer

    monkeypatch.setattr(tux, "_ask_approve", ask)
    return asked


def _said(tux: CliTux) -> str:
    out = tux.status_console.file
    assert isinstance(out, io.StringIO)
    return out.getvalue()


async def _round(tux: CliTux, *, ask: bool = True) -> None:
    assert await tux._approvals_ready(tux._say_now)
    await tux._approvals_round(ask=ask, say=tux._say_now)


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

    by_id = {entry.id: entry for entry in found}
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

    assert [(entry.id, entry.settles, entry.level) for entry in found] == [
        ("H-LEO", False, "asked")
    ]
    assert unread == []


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


# -- (e) the owner, idle in a session another person talks in ----------------------


def test_the_owner_idle_in_a_session_is_told_above_the_prompt_and_approves_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    tux = _tux(monkeypatch, platform, SARAH)
    asked = _answers(tux, monkeypatch, True)

    async def play() -> None:
        tux.follow_approvals()
        await asyncio.sleep(0.05)
        assert tux.above == []  # type: ignore[attr-defined]
        # Leo's turn, in the session Sarah joined, asks: it waits on the agent's owner.
        platform.approvals.append(_approval("01M6YAPPROVALASKEDBYLEO"))
        await asyncio.sleep(0.1)
        told = "\n".join(line for lines in tux.above for line in lines)  # type: ignore[attr-defined]
        assert "post_invoice waits on your approval (01M6YAPPROVALASKEDBYLEO)" in told
        assert "/approve 01M6YAPPROVALASKEDBYLEO" in told
        # At the prompt nothing is asked into the line being typed.
        assert asked == []
        await tux.settle_waiting("01M6YAPP", approve=True)
        await tux._stop_following_approvals()

    asyncio.run(play())

    assert platform.posted == [
        "/api/ai-agents/v1/tool-approvals/01M6YAPPROVALASKEDBYLEO/approve"
    ]
    assert "✓ post_invoice approved" in _said(tux)
    assert tux._approvals_said == {}


def test_an_owner_settles_a_members_held_call_and_the_member_is_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leo's call waits on the organization's owners: Sarah, in the same session, is asked; Leo never is."""
    platform = Platform()
    platform.holds = [_leos_call("H-1")]
    leo = _tux(monkeypatch, platform, LEO)
    leo_asked = _answers(leo, monkeypatch, True)
    sarah = _tux(monkeypatch, platform, SARAH)
    sarah_asked = _answers(sarah, monkeypatch, True)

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
    assert "the turn that asked has ended" in said
    assert "is not yours to settle: it waits on an owner of the organization" in said
    assert leo_asked == []
    # A held call ends its turn: nothing keeps a run open for it.
    assert leo._approvals_waiting == set()
    assert "✓ odoo__post_invoice approved" in said
    assert "at your next message in this session" in said

    assert sarah_asked == [True]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/H-1/approve"]
    owner = _said(sarah)
    assert "odoo__post_invoice waits on your approval (H-1)" in owner
    assert "at the asker's next message in this session" in owner


def test_a_turn_stops_the_prompts_reader_and_asks_what_it_only_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [_approval("A-1")]
    tux = _tux(monkeypatch, platform)
    asked = _answers(tux, monkeypatch, False)

    async def play() -> None:
        tux.follow_approvals()
        await asyncio.sleep(0.08)
        follower = tux._approvals_follower
        await tux._stop_following_approvals()
        assert follower is not None and follower.done()
        assert asked == []
        stop = asyncio.Event()
        watch = asyncio.create_task(tux._watch_cloud_approvals(stop))
        await asyncio.sleep(0.08)
        stop.set()
        await watch

    asyncio.run(play())

    assert asked == [False]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/A-1/reject"]
    assert "✗ post_invoice rejected" in _said(tux)


def test_no_reader_at_the_prompt_of_a_local_agent_or_of_prompt_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    local = _tux(monkeypatch, Platform(), cloud=False)
    scripted = _tux(monkeypatch, Platform())
    scripted.scripted = True

    async def play() -> None:
        local.follow_approvals()
        scripted.follow_approvals()

    asyncio.run(play())

    assert local._approvals_follower is None and scripted._approvals_follower is None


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
    assert (
        "another session of this agent (01M6YANOTHERSESSION), not in this conversation"
        in said
    )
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
    assert "Its policy deferred the call: over 500 EUR" in said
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
    assert "✓ post_invoice approved" in _said(sarah)


# -- a step-up of the gateway (a changed tool) -------------------------------------


def test_a_step_up_is_asked_once_and_runs_at_the_next_message(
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

    async def play() -> None:
        await _round(tux)
        await _round(tux)

    asyncio.run(play())

    said = _said(tux)
    assert asked == [True]
    assert platform.posted == ["/api/ai-agents/v1/tool-approvals/A-FACE/approve"]
    assert said.count("waits on your approval") == 1 and "H-FACE" not in said
    assert "Datalayer holds the call and the turn that asked has ended" in said
    assert (
        "it runs once, with the same arguments, at your next message in this session"
        in said
    )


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
    assert (
        "H-1  odoo__post_invoice (step_up) waits on an owner of the organization"
        in said
    )
    assert "Decide: /approve <id> or /reject <id>" in said
    assert "2 calls wait on your approval: name one by the start of its id." in said
    assert "'nothing-like-it' names no call waiting on your approval" in said
    assert platform.posted == []


def test_the_commands_are_offered_on_datalayer_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cloud = _tux(monkeypatch, Platform())
    local = _tux(monkeypatch, Platform(), cloud=False)

    offered = {spec.name for spec in build_registry(cloud, discover=False)}
    assert {"approvals", "approve", "reject"} <= offered
    assert not {"approvals", "approve", "reject"} & {
        spec.name for spec in build_registry(local, discover=False)
    }
    assert {"approvals", "approve", "reject"} <= tux_module.RUNS_WITHOUT_RUNTIME

    asyncio.run(approvals_slash.execute(local))
    asyncio.run(local.settle_waiting("", approve=True))
    assert (
        _said(local).count(
            "On this machine an approval is asked as the run reaches it."
        )
        == 2
    )


# -- `agent approvals`, for an owner -----------------------------------------------


def test_agent_approvals_lists_and_settles_an_owned_organizations_held_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = Platform()
    platform.approvals = [_approval("A-TOOL")]
    platform.holds = [_leos_call("01HOLDOFLEO")]

    def client_of(who: str) -> Any:
        return lambda api_key, url: _client(platform, who)

    runner = CliRunner()
    monkeypatch.setattr(approvals_command, "_client", client_of(LEO))
    theirs = json.loads(runner.invoke(approvals_command.app, ["ls", "--json"]).output)
    refused = runner.invoke(approvals_command.app, ["approve", "01HOLD"])

    # The asker reads their held call, told whose it is to settle, and is refused it.
    assert [(r["id"], r["settles"]) for r in theirs if r.get("source") == "hold"] == [
        ("01HOLDOFLEO", False)
    ]
    assert refused.exit_code == 1 and OWN_CALL in refused.output

    monkeypatch.setattr(approvals_command, "_client", client_of(SARAH))
    listed = runner.invoke(approvals_command.app, ["ls"])
    owned = json.loads(runner.invoke(approvals_command.app, ["ls", "--json"]).output)
    approved = runner.invoke(approvals_command.app, ["approve", "01HOLD"])

    assert listed.exit_code == 0, listed.output
    assert "01HOLDOFLEO" in listed.output and "step_up" in listed.output
    assert [
        (r["id"], r["settles"], r["org_uid"], r["reason"])
        for r in owned
        if r.get("source") == "hold"
    ] == [
        (
            "01HOLDOFLEO",
            True,
            ORG,
            f"held for the organization {ORG}: yours to settle, as an owner",
        )
    ]
    assert approved.exit_code == 0, approved.output
    assert "Approved odoo__post_invoice (01HOLDOFLEO)" in approved.output
    assert platform.posted[-1] == "/api/ai-agents/v1/tool-approvals/01HOLDOFLEO/approve"
