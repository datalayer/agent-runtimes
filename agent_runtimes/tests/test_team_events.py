# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent team's events, from the MCP server to the pages of this runtime.

Against the reactor MCP server in memory: an event of a session this runtime
holds is one ``team_event`` op on that session's ui socket, for one
``events/list`` and one ``events/stream`` per event followed and no poll;
the streams are closed when no session is held and opened again from their
cursors when one is.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

import pytest
from agent_teams.mentions.contract import (
    EVENT_ITEM_READY,
    EVENT_MEMBER_STATUS,
    EVENT_MESSAGE,
)
from mcp.client import Client
from mcp.server.auth.provider import AccessToken
from mcp.types.version import LATEST_MODERN_VERSION
from reactor import PluginManifest
from reactor_mcp_server import McpExtension, Principal, build_host
from reactor_mcp_server import oauth as reactor_oauth
from reactor_mcp_server.extensions import events as served

from agent_runtimes.mcp import events as read
from agent_runtimes.sessions import team_events
from agent_runtimes.sessions.team_events import (
    FOLLOWED,
    TEAM_EVENT_OP,
    TeamEvents,
    changes_of,
    tell,
)

needs_push = pytest.mark.skipif(
    not hasattr(served.EventSettings(), "push"),
    reason="needs a reactor MCP server that pushes events",
)

AGENT = Principal(subject="agent")
HOME = "01AGENT0000000000000000000:01SESSION00000000000000000"
OTHER = "01AGENT0000000000000000000:01OTHER0000000000000000000"


class Live:
    """A session, as much as telling it an op needs."""

    def __init__(self, uid: str, address: str, runs_in: str = "") -> None:
        self.uid = uid
        self.address = address
        self.runs_on = {"kind": "relayed", "address": runs_in} if runs_in else {}
        self.ops: list[Any] = []

    def show_op(self, op: Any) -> None:
        self.ops.append(op)

    def said(self) -> list[dict[str, Any]]:
        return [op.body[TEAM_EVENT_OP] for op in self.ops]


class Teams(McpExtension):
    """The events of a team, as the Datalayer MCP server names them."""

    def manifest(self) -> PluginManifest:
        return PluginManifest(name="teams", version="1.0.0")

    def contributions(self) -> Any:
        return tuple(
            (served.EVENT_TYPES, served.EventType(name=name, description=name))
            for name in (*FOLLOWED, EVENT_MESSAGE)
        )


async def _until(said: Callable[[], bool], within: float = 5.0) -> None:
    for _ in range(int(within / 0.01)):
        if said():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("not so in time")


def test_what_an_event_changes_for_a_page() -> None:
    assert changes_of(EVENT_MEMBER_STATUS) == ["members"]
    assert changes_of(EVENT_ITEM_READY) == ["board"]
    # A message is read on the session's own stream, not here.
    assert changes_of(EVENT_MESSAGE) == []
    assert EVENT_MESSAGE not in FOLLOWED


def test_an_event_is_told_to_the_sessions_it_is_of_and_no_other() -> None:
    home = Live("S1", HOME)
    member = Live("S2", "01AGENT0000000000000000000:01MEMBER000000000000000000", HOME)
    other = Live("S3", OTHER)
    data = {"session": HOME, "agent_uid": "A2", "status": "away", "present": False}
    told = tell(
        EVENT_MEMBER_STATUS,
        data,
        event_id="e1",
        held=lambda: [home, member, other],
    )
    assert told == 2 and other.ops == []
    [op] = home.ops
    assert op.scope == "S1" and op.id == f"{TEAM_EVENT_OP}:{EVENT_MEMBER_STATUS}"
    assert op.body == {
        TEAM_EVENT_OP: {
            "name": EVENT_MEMBER_STATUS,
            "session": HOME,
            "event_id": "e1",
            "changes": ["members"],
            "gap": False,
            "data": data,
        }
    }
    assert member.ops[0].scope == "S2"


def test_an_event_a_page_reads_nothing_for_is_not_told() -> None:
    home = Live("S1", HOME)
    assert tell(EVENT_MESSAGE, {"session": HOME}, held=lambda: [home]) == 0
    assert home.ops == []


def test_a_gap_is_told_to_every_session_held() -> None:
    home, other = Live("S1", HOME), Live("S3", OTHER)
    assert tell(EVENT_ITEM_READY, {}, gap=True, held=lambda: [home, other]) == 2
    assert home.said()[0]["gap"] is True and home.said()[0]["changes"] == ["board"]


def test_a_session_that_cannot_be_told_stops_no_other() -> None:
    class Broken(Live):
        def show_op(self, op: Any) -> None:
            raise RuntimeError("closed")

    home = Live("S1", HOME)
    assert (
        tell(
            EVENT_ITEM_READY, {"session": HOME}, held=lambda: [Broken("S0", HOME), home]
        )
        == 1
    )


@pytest.mark.asyncio
async def test_nothing_is_read_on_a_runtime_that_runs_no_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "agent_runtimes.mcp.auth.agent_key.sign_in_of_this_runtime", lambda: None
    )
    assert team_events.start() is False
    assert "task" not in team_events._RUNNING  # noqa: SLF001


@needs_push
@pytest.mark.asyncio
async def test_events_reach_the_page_for_one_list_and_one_stream_each(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = AccessToken(token="agent", client_id="tests", scopes=[], subject="agent")
    monkeypatch.setattr(reactor_oauth, "get_access_token", lambda: token)
    monkeypatch.setattr(team_events, "IDLE_SECONDS", 0.05)
    monkeypatch.setattr(read, "REOPEN_SECONDS", (0.05, 0.05))
    extension = served.extension(served.EventSettings(next_poll_ms=50))
    protocol = extension.plugins[0][1].protocol
    server = build_host([Teams(), extension]).build().server
    sent: list[tuple[str, dict[str, Any]]] = []

    def opening(events: Any) -> Any:
        client = Client(
            server, mode=LATEST_MODERN_VERSION, extensions=[events], cache=None
        )

        class Counted:
            async def __aenter__(self) -> Client:
                await client.__aenter__()
                dispatcher = client.session._dispatcher  # noqa: SLF001
                raw = dispatcher.send_raw_request

                async def send_raw_request(method: str, params: Any, opts: Any) -> Any:
                    sent.append((method, dict(params or {})))
                    return await raw(method, params, opts)

                dispatcher.send_raw_request = send_raw_request
                return client

            async def __aexit__(self, *error: Any) -> Any:
                return await client.__aexit__(*error)

        return Counted()

    home = Live("S1", HOME)
    held: list[Live] = []
    reader = TeamEvents(opening=opening, held=lambda: list(held))
    running = asyncio.ensure_future(reader.run())
    try:
        # No session held: nothing is asked of the server.
        await asyncio.sleep(0.2)
        assert sent == [] and reader.opened == 0

        held.append(home)
        await _until(lambda: protocol.subscriptions() == len(FOLLOWED))
        await protocol.publish(
            EVENT_MEMBER_STATUS, {"session": HOME, "status": "away"}, [AGENT]
        )
        await protocol.publish(
            EVENT_ITEM_READY, {"session": HOME, "item_id": "I1"}, [AGENT]
        )
        await protocol.publish(
            EVENT_ITEM_READY, {"session": OTHER, "item_id": "I2"}, [AGENT]
        )
        await protocol.publish(EVENT_MESSAGE, {"session": HOME}, [AGENT])
        await _until(lambda: len(home.ops) == 2)
        # Longer than several polls at the server's pace would have taken.
        await asyncio.sleep(0.3)
        assert sorted(method for method, _ in sent) == ["events/list"] + [
            "events/stream"
        ] * len(FOLLOWED)
        assert sorted(
            params["name"] for method, params in sent if method != "events/list"
        ) == sorted(FOLLOWED)
        assert {said["name"]: said["changes"] for said in home.said()} == {
            EVENT_MEMBER_STATUS: ["members"],
            EVENT_ITEM_READY: ["board"],
        }
        assert home.said()[1]["data"] == {"session": HOME, "item_id": "I1"}

        # The session ends: the streams are closed, and nothing more is asked.
        held.clear()
        await _until(lambda: protocol.subscriptions() == 0)
        asked = len(sent)
        await protocol.publish(
            EVENT_ITEM_READY, {"session": HOME, "item_id": "I3"}, [AGENT]
        )
        await asyncio.sleep(0.2)
        assert len(sent) == asked

        # Held again: opened again from the cursors kept, the missed one told.
        held.append(home)
        await _until(lambda: len(home.ops) == 3)
        assert home.said()[2]["data"]["item_id"] == "I3"
        assert reader.opened == 2
        again = [params for method, params in sent[asked:] if method == "events/stream"]
        assert len(again) == len(FOLLOWED) and all(
            "cursor" in params for params in again
        )
        assert not any(method == "events/poll" for method, _ in sent)
    finally:
        running.cancel()
        await asyncio.wait({running})


@pytest.mark.asyncio
async def test_the_reader_starts_once_and_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "agent_runtimes.mcp.auth.agent_key.sign_in_of_this_runtime", lambda: object()
    )
    monkeypatch.setattr(team_events, "_held_sessions", lambda: [])
    try:
        assert team_events.start() is True
        task = team_events._RUNNING["task"]  # noqa: SLF001
        assert team_events.start() is True
        assert team_events._RUNNING["task"] is task  # noqa: SLF001
    finally:
        team_events.stop()
    await asyncio.wait({task})
    assert task.cancelled() and "task" not in team_events._RUNNING  # noqa: SLF001
