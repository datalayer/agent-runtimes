# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's agent team end to end, in process: a person's ``@agent`` in a session,
through the team tools of an MCP server, back into the session.

The runtime app holds Bob's session S of *Notes Assistant*; Ada, the agent's
owner, follows S on its ui socket. The team tools stand in on a reactor MCP
server in memory, reached by the runtime's own MCP client (one session for
Bob, opened at his first message and kept): ``team_members`` answers who is
in S, ``team_ask`` is a task that ends with the member's answer, quoted
under its provenance as the Datalayer MCP server answers it. No hook of
`sessions.team_sends` is set: the runtime's own send runs.

Every wait is bounded: a socket read by ``anyio.fail_after`` in the socket's
own loop, a poll by a monotonic deadline, so a hang fails the test.
"""

from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable, Dict, Iterator, List, Optional

import anyio
import pytest
from agent_teams.mentions.contract import ONLY_FOR, WORKING_OP, agent_author
from agent_teams.mentions.envelope import quoted_post
from fastapi.testclient import TestClient
from mcp.client import Client
from mcp.server.auth.provider import AccessToken
from mcp.types import CallToolResult, TextContent
from mcp.types.version import LATEST_MODERN_VERSION
from reactor import PluginManifest
from reactor_mcp_server import McpExtension, build_host, tool
from reactor_mcp_server import oauth as reactor_oauth
from reactor_mcp_server.extensions import tasks as served
from reactor_mcp_server.extensions.tasks import TaskSettings

from agent_runtimes.sessions import team_sends
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    as_,
    remote,
    runtime,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    owned,
)
from agent_runtimes.tests.test_team_relay import (
    CRITIC,
    RESEARCHER,
    _agents_said,
    _held,
    _messages,
    _row,
)

pytestmark = pytest.mark.skipif(
    not hasattr(served.TaskSettings(), "notifications"),
    reason="needs a reactor MCP server that tells a task's changes",
)

#: A member Bob may not message: the team tools refuse it.
KEEPER = "01MKEEPER00000000000000000"
#: The longest one wait of a test lasts, in seconds.
WAIT_S = 20.0
#: What the team tools refuse a message to `KEEPER` with.
NOT_YOURS = "@keeper is not yours to run: ask its owner to share it with you to run."


def _answered(said: Dict[str, Any], error: bool = False) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(said))],
        structured_content=said,
        is_error=error,
    )


class TeamTools(McpExtension):
    """The team tools of the MCP server: who is in S, and a message to one of them."""

    def __init__(self) -> None:
        #: The row of S's own agent, when the team lists it.
        self.own: List[Dict[str, Any]] = []
        self.listed: List[str] = []
        self.asked: List[Dict[str, Any]] = []
        self.answers: Dict[str, str] = {
            RESEARCHER: "Found it.",
            CRITIC: "Looks fine.",
        }

    def members(self) -> List[Dict[str, Any]]:
        return [
            _row(RESEARCHER, "Researcher", "ada"),
            _row(CRITIC, "Critic", "zoe"),
            _row(KEEPER, "Keeper", "zoe"),
            *self.own,
        ]

    def manifest(self) -> PluginManifest:
        return PluginManifest(name="teams", version="1.0.0")

    @tool()
    async def team_members(self, session: str) -> CallToolResult:
        """Who is in the session."""
        self.listed.append(session)
        return _answered(
            {"session": session, "mode": "team", "members": self.members()}
        )

    @tool(task="optional")
    async def team_ask(self, session: str, to: str, text: str) -> CallToolResult:
        """Ask a member, and follow the message to its answer."""
        self.asked.append({"session": session, "to": to, "text": text})
        if to == KEEPER:
            return _answered({"refused": "not_yours", "sentence": NOT_YOURS}, True)
        [member] = [one for one in self.members() if one["agent_uid"] == to]
        author = agent_author(
            to,
            member["name"],
            "",
            member["session"],
            {"kind": "user", "handle": member["run_as"]},
        )
        return _answered(
            {
                "request_id": f"req-{len(self.asked)}",
                "state": "answered",
                "task": "completed",
                "answer": quoted_post(author, self.answers[to]),
                "refusal": "",
                "waits_for": "",
            }
        )


class Served:
    """The MCP server in memory, and what the runtime asked of it."""

    def __init__(self) -> None:
        self.tools = TeamTools()
        self.server = (
            build_host(
                [
                    self.tools,
                    served.extension(
                        TaskSettings(cancel_grace_seconds=0.2, inline_seconds=0)
                    ),
                ]
            )
            .build()
            .server
        )
        #: Each MCP session opened: the sign-in it was opened with.
        self.opened: List[str] = []
        #: Each request sent, by its method, but the first read of the tools.
        self.sent: List[str] = []

    @asynccontextmanager
    async def opening(self, tasks: Any, auth: Any) -> AsyncIterator[Any]:
        self.opened.append(str(auth.token))
        async with Client(
            self.server,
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
                    self.sent.append(method)
                return await raw(method, params, opts)

            dispatcher.send_raw_request = send_raw_request
            yield client

    def count(self, method: str) -> int:
        return self.sent.count(method)


@pytest.fixture()
def mcp(
    owned: Runtime,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Served]:
    """The runtime's own send asks the MCP server in memory, with no hook set.

    Yields
    ------
    Served
        The server, and what it was asked.
    """
    token = AccessToken(token="bob", client_id="tests", scopes=[], subject="bob")
    monkeypatch.setattr(reactor_oauth, "get_access_token", lambda: token)
    fake = Served()
    monkeypatch.setattr(team_sends, "_opened", fake.opening)
    team_sends.forget()
    team_sends._PEOPLE.clear()  # noqa: SLF001
    yield fake
    team_sends.forget()
    team_sends._PEOPLE.clear()  # noqa: SLF001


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
    """Every send done, within `WAIT_S`."""
    deadline = time.monotonic() + WAIT_S
    while team_sends._TASKS and time.monotonic() < deadline:  # noqa: SLF001
        time.sleep(0.02)
    assert not team_sends._TASKS  # noqa: SLF001


# --- the tests ------------------------------------------------------------------------------


def test_a_message_goes_through_the_team_tools_and_everybody_reads_the_answer(
    mcp: Served,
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
        # The message's task was told with who it was sent to.
        tasks = [body["mcp_task"] for body in seen if "mcp_task" in body]
        assert tasks and {task["to"] for task in tasks} == {RESEARCHER}
    [answer] = _agents_said(remote, at)
    author = answer["author"]
    assert (author["kind"], author["uid"], author["name"]) == (
        "agent",
        RESEARCHER,
        "Researcher",
    )
    assert author["runs_as"] == {"kind": "user", "handle": "ada"}
    assert author["session"] == f"{RESEARCHER}:01MOWNSESSION0000000000000"
    _settled()
    # One MCP session, opened with Bob's sign-in; the members read once; the
    # message is one call and one stream, and nothing is polled (a task that
    # ended before its stream said so is read once).
    assert mcp.opened == ["bob"]
    assert mcp.tools.listed == [live.address]
    assert mcp.tools.asked == [
        {
            "session": live.address,
            "to": RESEARCHER,
            "text": "@researcher what is a monad?",
        }
    ]
    assert mcp.count("tools/call") == 2 and mcp.count("subscriptions/listen") == 1
    assert mcp.count("tasks/get") <= 1
    assert set(mcp.sent) <= {"tools/call", "subscriptions/listen", "tasks/get"}


def test_a_message_for_another_agent_alone_runs_it_and_not_its_sessions_own(
    mcp: Served,
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    live, at = _held(remote, "e2e-others")
    model = owned.models["notes-assistant"]
    # The team lists S's own agent under a name of its own.
    mcp.tools.own = [_row(str(live.agent_uid), "Scribe", "ada")]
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
    # S's own agent ran for the opener only; one read of the members.
    assert len(model.prompts) == 1
    assert mcp.tools.listed == [live.address]
    assert [asked["to"] for asked in mcp.tools.asked] == [RESEARCHER]
    # Named as the team lists it, alone or with another: S's own agent answers.
    for text, asked_so_far in (("@scribe go on", 1), ("@scribe and @critic, go on", 2)):
        answered = remote.post(
            f"{at}/messages", headers=as_("bob"), json={"text": text}
        )
        assert "TEXT_MESSAGE_CONTENT" in answered.text
        _settled()
        assert len(mcp.tools.asked) == asked_so_far
    assert len(model.prompts) == 3
    # Remembered for the session's poster, on the one MCP session: the
    # members were read once for the three messages.
    assert len(mcp.tools.listed) == 1 and mcp.opened == ["bob"]


def test_an_answer_naming_an_agent_runs_nothing(
    mcp: Served,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    mcp.tools.answers[RESEARCHER] = "Ask @critic, it knows."
    live, at = _held(remote, "e2e-hops")
    remote.post(f"{at}/messages", headers=as_("bob"), json={"text": "@researcher ?"})
    [answer] = _agents_said(remote, at)
    assert answer["content"] == "Ask @critic, it knows."
    _settled()
    # One message sent: the agent's answer named @critic and nothing ran.
    assert len(mcp.tools.asked) == 1


def test_a_refusal_of_the_team_tools_reaches_only_the_poster(
    mcp: Served,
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
        assert refused["said"]["content"] == NOT_YOURS
        assert refused[ONLY_FOR] == "person:bob"
        # Ada reads Critic's answer, never the refusal: everything up to a
        # mark said after both reaches her.
        seen: List[Dict[str, Any]] = []
        _body_on(ada, _said_by("agent"), seen)
        live.show_op(MetaOp(scope=live.uid, id="mark", body={"mark": True}))
        _body_on(ada, lambda body: body.get("mark") is True, seen)
        assert not any("not yours" in json.dumps(body) for body in seen)
    _settled()
    # Each member named is asked on its own, side by side, on one MCP session.
    assert sorted(asked["to"] for asked in mcp.tools.asked) == sorted([CRITIC, KEEPER])
    assert mcp.opened == ["bob"] and mcp.count("tools/call") == 3
    # The refusal is told, never kept.
    assert all("not yours" not in str(m["content"]) for m in _messages(remote, at))
