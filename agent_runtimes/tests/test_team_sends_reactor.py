# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A person's message to the members it names, against the reactor MCP server, counted.

The team tools stand in on a reactor MCP server in memory: ``team_members``
answers at once, ``team_ask`` becomes a task that ends when the member
answers. One MCP session is opened for the person and kept; the members are
read once and remembered; each member named costs one ``tools/call`` and
one ``subscriptions/listen``, and nothing is polled.

A refusal the server answers the request with (a scope it asks for) is its
sentence, on the session kept, and runs nobody: no model turn, no call to a
member. Only a request that was not answered drops the session.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager, contextmanager
from typing import Any, AsyncIterator, Dict, Iterator, List, Optional

import pytest
from agent_teams.mentions.contract import agent_author
from agent_teams.mentions.envelope import quoted_post
from mcp.client import Client
from mcp.server.auth.provider import AccessToken
from mcp.shared.exceptions import ConnectionClosedError, MCPError
from mcp.types import CONNECTION_CLOSED, INVALID_REQUEST, CallToolResult, TextContent
from mcp.types.version import LATEST_MODERN_VERSION
from reactor import PluginManifest
from reactor_mcp_server import McpExtension, build_host, tool
from reactor_mcp_server import oauth as reactor_oauth
from reactor_mcp_server.extensions import tasks as served
from reactor_mcp_server.extensions.tasks import TaskSettings

from agent_runtimes.mcp.team_client import TeamRefusal, TeamUnreachable
from agent_runtimes.sessions import team_sends
from agent_runtimes.sessions.team_sends import Addressed, PersonTeam

pytestmark = pytest.mark.skipif(
    not hasattr(served.TaskSettings(), "notifications"),
    reason="needs a reactor MCP server that tells a task's changes",
)

OWN = "01MNOTESASSISTANT000000000"
RESEARCHER = "01MRESEARCHER0000000000000"
CRITIC = "01MCR1T1C00000000000000000"
SESSION = f"{OWN}:01MSESSION0000000000000000"


def _member(agent_uid: str, name: str, may: bool = True) -> Dict[str, Any]:
    return {
        "agent_uid": agent_uid,
        "name": name,
        "mention": f"@{name.lower()}",
        "reach": "runtime",
        "present": True,
        "status": None,
        "may_message": may,
        "session": f"{agent_uid}:01MOWNSESSION0000000000000",
        "client": None,
        "run_as": "ada",
        "emoji": "",
        "same_account": True,
    }


MEMBERS = [
    _member(OWN, "Notes-Assistant"),
    _member(RESEARCHER, "Researcher"),
    _member(CRITIC, "Critic"),
]


def _answered(said: Dict[str, Any], error: bool = False) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(said))],
        structured_content=said,
        is_error=error,
    )


class TeamTools(McpExtension):
    """The team tools a session's send calls, standing in."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.asked: List[Dict[str, Any]] = []
        #: Whether the team tools know no such session.
        self.unknown = False

    def manifest(self) -> PluginManifest:
        return PluginManifest(name="teams", version="1.0.0")

    @tool()
    async def team_members(self, session: str) -> CallToolResult:
        """Who is in the session."""
        if self.unknown:
            return _answered(
                {"refused": "no_session", "sentence": "No such session."}, error=True
            )
        return _answered({"session": session, "mode": "team", "members": MEMBERS})

    @tool(task="optional")
    async def team_ask(self, session: str, to: str, text: str) -> CallToolResult:
        """Ask a member, and follow the message to its answer."""
        self.asked.append({"session": session, "to": to, "text": text})
        if to == CRITIC:
            return _answered(
                {"refused": "not_running", "sentence": "@critic is not running."},
                error=True,
            )
        await self.gate.wait()
        [member] = [one for one in MEMBERS if one["agent_uid"] == to]
        author = agent_author(
            to, member["name"], "", member["session"], {"kind": "user", "handle": "ada"}
        )
        return _answered(
            {
                "request_id": f"req-{len(self.asked)}",
                "state": "answered",
                "task": "completed",
                "answer": quoted_post(author, "Found it."),
                "refusal": "",
                "waits_for": "",
            }
        )


class Host:
    """This runtime, as a send reads it."""

    said_key = "said"

    def __init__(self) -> None:
        self.working: List[Optional[Dict[str, Any]]] = []
        self._ids = 0

    def redact(self, text: str) -> str:
        return text

    def new_id(self) -> str:
        self._ids += 1
        return f"told-{self._ids}"

    def runs_mentions(self, caller: Any) -> bool:
        return getattr(caller, "kind", "") == "person"

    def bearer_of(self, caller: Any) -> str:
        return "bob-token"

    @contextmanager
    def posting_as(self, author: Dict[str, Any]) -> Iterator[None]:
        self.author = author
        yield

    def tell_working(self, live: Any, working: Any, *, uid: str = "") -> None:
        self.working.append(dict(working) if working is not None else None)


class Live:
    """S, as a send meets it."""

    def __init__(self) -> None:
        self.uid = "01MSESSION0000000000000000"
        self.address = SESSION
        self.agent_uid = OWN
        self.agent_id = "notes-assistant"
        self.agent_name = "Notes Assistant"
        self.runs_on: Dict[str, Any] = {}
        self.state = "open"
        self.said: List[str] = []
        self.ops: List[Any] = []
        self._task = None
        self._chat_runs: Dict[str, Any] = {}

    def show_op(self, op: Any) -> None:
        self.ops.append(op)

    def said_ids(self) -> set[str]:
        return set()

    def _said_by_person(self, text: str) -> None:
        self.said.append(text)

    async def _sync(self) -> None:
        await asyncio.sleep(0)

    def tell_said(self, before: Any, author: Any) -> None:
        return None


class Bob:
    kind = "person"
    uid = "bob"
    name = "Bob"


@pytest.fixture()
def team(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    """Open Bob's MCP session to the stand-in team tools, its requests counted.

    Yields
    ------
    dict
        The tools, the requests sent, the session held, the host and S.
    """
    token = AccessToken(token="bob", client_id="tests", scopes=[], subject="bob")
    monkeypatch.setattr(reactor_oauth, "get_access_token", lambda: token)
    tools = TeamTools()
    server = (
        build_host(
            [
                tools,
                served.extension(
                    TaskSettings(cancel_grace_seconds=0.2, inline_seconds=0)
                ),
            ]
        )
        .build()
        .server
    )
    sent: List[str] = []
    answers: List[Exception] = []

    @asynccontextmanager
    async def opening(tasks: Any, auth: Any) -> AsyncIterator[Any]:
        async with Client(
            server,
            mode=LATEST_MODERN_VERSION,
            extensions=[tasks],
            cache=None,
            validate_tool_results=False,
        ) as client:
            dispatcher = client.session._dispatcher  # noqa: SLF001
            raw = dispatcher.send_raw_request

            async def send_raw_request(
                method: str, params: Any, opts: Any = None
            ) -> Any:
                if method != "tools/list":
                    sent.append(method)
                if method == "tools/call" and answers:
                    # What the server answers the request with, or does not.
                    raise answers.pop(0)
                return await raw(method, params, opts)

            dispatcher.send_raw_request = send_raw_request
            yield client

    held = PersonTeam("bob-token", opening=opening)
    host = Host()
    live = Live()
    monkeypatch.setattr(team_sends, "_team_of", lambda caller: held)
    monkeypatch.setattr(team_sends, "_host", lambda: host)
    monkeypatch.setattr(
        "agent_runtimes.agents.sessions.session_of",
        lambda uid: live if uid == live.uid else None,
    )
    team_sends.forget()
    yield {
        "tools": tools,
        "sent": sent,
        "held": held,
        "host": host,
        "live": live,
        "answers": answers,
    }
    team_sends.forget()


async def _settled() -> None:
    await asyncio.wait_for(asyncio.gather(*list(team_sends._TASKS)), 10)  # noqa: SLF001


def _tasks_told(live: Live) -> List[Dict[str, Any]]:
    return [op.body["mcp_task"] for op in live.ops if "mcp_task" in op.body]


def _refusals(live: Live) -> List[str]:
    return [op.body["said"]["content"] for op in live.ops if "said" in op.body]


@pytest.mark.asyncio
async def test_two_messages_are_one_session_one_read_and_two_requests_each(
    team: Dict[str, Any],
) -> None:
    live, sent, held = team["live"], team["sent"], team["held"]
    bob = Bob()
    # A text that names nobody, or S's own agent, asks nothing.
    assert (await team_sends.addressed(live, "Hello", bob)).elsewhere is False
    own = await team_sends.addressed(live, "@notes-assistant hi", bob)
    assert own.elsewhere is False and own.members is None
    assert sent == [] and held.opened == 0
    # For @researcher alone: the members are read, once.
    read = await team_sends.addressed(live, "@researcher what is a monad?", bob)
    assert read.elsewhere is True and read.members is not None
    assert sent == ["tools/call"] and held.opened == 1
    team_sends.send(live, "@researcher what is a monad?", bob, "m1", read=read)
    for _ in range(300):
        await asyncio.sleep(0.01)
        if "subscriptions/listen" in sent:
            break
    # Long enough for a poll to have been made: none is.
    await asyncio.sleep(0.3)
    assert sent == ["tools/call", "tools/call", "subscriptions/listen"]
    assert live.said == []
    # The member is seen at work, and its task is told with who it was sent to.
    assert [w["uid"] for w in team["host"].working if w] == [RESEARCHER]
    assert {told["to"] for told in _tasks_told(live)} == {RESEARCHER}
    assert _tasks_told(live)[0]["status"] == "working"
    team["tools"].gate.set()
    await _settled()
    # Its answer is kept quoted, as the server said it, under its author.
    [kept] = live.said
    assert kept.endswith("<agent-post>\nFound it.\n</agent-post>")
    assert team["host"].author["uid"] == RESEARCHER
    assert team["host"].working[-1] is None
    assert _tasks_told(live)[-1]["status"] == "completed"
    # A second message: the members are remembered, the session is the same.
    team["tools"].gate.clear()
    again = await team_sends.addressed(live, "@researcher and now?", bob)
    team_sends.send(live, "@researcher and now?", bob, "m2", read=again)
    for _ in range(300):
        await asyncio.sleep(0.01)
        if sent.count("subscriptions/listen") == 2:
            break
    team["tools"].gate.set()
    await _settled()
    assert sent == [
        "tools/call",
        "tools/call",
        "subscriptions/listen",
        "tools/call",
        "subscriptions/listen",
    ]
    assert held.opened == 1 and held.calls == 3
    assert [asked["to"] for asked in team["tools"].asked] == [RESEARCHER, RESEARCHER]
    assert [asked["session"] for asked in team["tools"].asked] == [SESSION, SESSION]
    assert len(live.said) == 2 and _refusals(live) == []
    await held.close()


@pytest.mark.asyncio
async def test_a_refusal_is_the_servers_sentence_to_the_poster_alone(
    team: Dict[str, Any],
) -> None:
    live, sent = team["live"], team["sent"]
    bob = Bob()
    read = await team_sends.addressed(live, "@critic and @researcher, thoughts?", bob)
    assert read.elsewhere is True
    team_sends.send(live, "@critic and @researcher, thoughts?", bob, "m1", read=read)
    for _ in range(300):
        await asyncio.sleep(0.01)
        if _refusals(live):
            break
    team["tools"].gate.set()
    await _settled()
    # Side by side: one call and one stream each. The message refused at once
    # ended before its stream said so: it is read once, and nothing is polled.
    assert sent.count("tools/call") == 3 and sent.count("subscriptions/listen") == 2
    assert sent.count("tasks/get") == 1
    assert _refusals(live) == ["@critic is not running."]
    [refusal] = [op for op in live.ops if "said" in op.body]
    assert refusal.body["only_for"] and refusal.body["by"] == "bob"
    assert len(live.said) == 1
    await team["held"].close()


@pytest.mark.asyncio
async def test_the_members_are_read_again_once_the_team_says_they_changed(
    team: Dict[str, Any],
) -> None:
    live, sent = team["live"], team["sent"]
    bob = Bob()
    rows = await team_sends.mentionable(live, bob)
    # The session's own agent is not one to name; each says where it is.
    assert [row["mention"] for row in rows] == ["@researcher", "@critic"]
    assert rows[0]["present"] is True and rows[0]["same_account"] is True
    assert rows[0]["runs_as"] == {"kind": "user", "handle": "ada"}
    await team_sends.mentionable(live, bob)
    assert sent == ["tools/call"]
    # A member joined or left: told by the team's events, read again once.
    from agent_runtimes.sessions.team_events import tell

    tell("team.member_status", {"session": SESSION}, held=lambda: [live])
    await team_sends.mentionable(live, bob)
    await team_sends.mentionable(live, bob)
    assert sent == ["tools/call", "tools/call"]
    # An event of another session forgets nothing of this one.
    tell("team.member_status", {"session": f"{OWN}:01MOTHER"}, held=lambda: [live])
    await team_sends.mentionable(live, bob)
    assert sent == ["tools/call", "tools/call"]
    await team["held"].close()


@pytest.mark.asyncio
async def test_only_a_persons_message_outside_a_teams_turn_is_sent(
    team: Dict[str, Any],
) -> None:
    live, sent = team["live"], team["sent"]
    agent = type("Agent", (), {"kind": "agent", "uid": RESEARCHER})()
    assert await team_sends.addressed(live, "@critic loop", agent) is (
        team_sends.OWN_AGENT
    )
    team_sends.send(live, "@critic loop", agent, "m1")
    # A session a team's turn runs in sends nothing either.
    live.runs_on = {"kind": "session", "address": SESSION}
    assert await team_sends.addressed(live, "@critic loop", Bob()) is (
        team_sends.OWN_AGENT
    )
    team_sends.send(live, "@critic loop", Bob(), "m2")
    # A message with no id is sent to nobody.
    live.runs_on = {}
    team_sends.send(live, "@critic x", Bob(), "", read=Addressed(True, MEMBERS))
    await asyncio.sleep(0.05)
    assert sent == [] and team["held"].opened == 0


SCOPE = "team_members needs the scope teams:read, which this sign-in does not carry."


@pytest.mark.asyncio
async def test_a_refusal_the_server_answers_runs_nobody_and_keeps_the_session(
    team: Dict[str, Any],
) -> None:
    live, sent, held = team["live"], team["sent"], team["held"]
    bob = Bob()
    team["answers"].append(MCPError(INVALID_REQUEST, SCOPE))
    read = await team_sends.addressed(live, "@researcher normalize this", bob)
    # Not read: nobody is run, the session's own agent no more than another.
    assert read.elsewhere is True and read.members is None
    assert isinstance(read.failed, team_sends.TeamNotRead)
    assert (read.failed.status, read.failed.reason) == (403, SCOPE)
    team_sends.send(live, "@researcher normalize this", bob, "m1", read=read)
    await _settled()
    # One sentence to the poster alone, as the server said it; nobody asked.
    assert _refusals(live) == [f"The agents you mention were not run: {SCOPE}"]
    [refusal] = [op for op in live.ops if "said" in op.body]
    assert refusal.body["only_for"] and refusal.body["by"] == "bob"
    assert team["tools"].asked == [] and live.said == []
    assert sent == ["tools/call"]
    # The MCP session is kept: the next read is one request on it.
    rows = await team_sends.mentionable(live, bob)
    assert [row["mention"] for row in rows] == ["@researcher", "@critic"]
    assert held.opened == 1 and sent == ["tools/call", "tools/call"]
    await held.close()


@pytest.mark.asyncio
async def test_a_request_not_answered_is_unreachable_and_drops_the_session(
    team: Dict[str, Any],
) -> None:
    held = team["held"]
    team["answers"].append(ConnectionClosedError(CONNECTION_CLOSED, "closed"))
    with pytest.raises(TeamUnreachable) as away:
        await held.call("team_members", {"session": SESSION})
    assert "did not answer team_members" in str(away.value)
    team["answers"].append(MCPError(INVALID_REQUEST, SCOPE))
    with pytest.raises(TeamRefusal) as refused:
        await held.call("team_members", {"session": SESSION})
    assert refused.value.sentence == SCOPE
    # Dropped once, by the request that was not answered; kept by the refusal.
    assert held.opened == 2
    answered = await held.call("team_members", {"session": SESSION})
    assert len(answered["members"]) == 3 and held.opened == 2
    await held.close()


@pytest.mark.asyncio
async def test_a_message_that_names_nobody_reads_nothing_whatever_the_server_says(
    team: Dict[str, Any],
) -> None:
    live = team["live"]
    team["answers"].append(MCPError(INVALID_REQUEST, SCOPE))
    read = await team_sends.addressed(live, "Nobody is named here", Bob())
    assert read.elsewhere is False and read.failed is None
    assert team["sent"] == [] and team["held"].opened == 0


@pytest.mark.asyncio
async def test_no_team_to_read_leaves_the_sessions_own_agent_to_answer(
    team: Dict[str, Any],
) -> None:
    live = team["live"]
    team["tools"].unknown = True
    read = await team_sends.addressed(live, "What is @dataclass?", Bob())
    assert isinstance(read.failed, team_sends.TeamNotRead)
    assert (read.failed.status, read.failed.why) == (403, "no_session")
    assert read.elsewhere is False
    await team["held"].close()
