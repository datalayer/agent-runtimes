# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A turn whose poster asked so goes on when the request that reads it closes."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from agent_runtimes.agents.sessions import LiveSession


def _session(kind: str) -> Any:
    return SimpleNamespace(
        opened_by=SimpleNamespace(kind=kind),
        _queue=None,
        _task=None,
        _goes_on=False,
        _run_id="",
    )


async def _left_midway(kind: str, goes_on: bool) -> Any:
    """A turn started, one event read, then its reader gone: the session after."""
    live = _session(kind)
    queue = LiveSession._open_stream(live)
    live._task = asyncio.get_running_loop().create_task(asyncio.sleep(30))
    if goes_on:
        LiveSession.turn_goes_on(live)
    stream = LiveSession._drain(live, queue, "head")
    assert await stream.__anext__() == "head"
    await stream.aclose()
    await asyncio.sleep(0)
    return live


def test_a_reader_gone_stops_the_turn() -> None:
    live = asyncio.run(_left_midway("user", False))
    assert live._task.cancelled()


def test_a_turn_asked_to_go_on_outlives_its_reader() -> None:
    async def run() -> None:
        live = await _left_midway("user", True)
        # It runs on with nobody reading: its events are dropped, never queued.
        assert not live._task.done() and live._queue is None
        LiveSession._emit(live, "dropped")
        LiveSession._end_stream(live)
        live._task.cancel()

    asyncio.run(run())


def test_a_visitor_gone_stops_the_turn_whatever_was_asked() -> None:
    live = asyncio.run(_left_midway("visitor", True))
    assert live._task.cancelled()


def test_the_next_turn_does_not_inherit_it() -> None:
    async def run() -> None:
        live = await _left_midway("user", True)
        live._task.cancel()
        LiveSession._open_stream(live)
        assert live._goes_on is False

    asyncio.run(run())


def test_a_command_that_posts_one_line_asks_its_turn_to_go_on() -> None:
    from agent_runtimes.routes.agentspecs import SessionMessageRequest

    assert SessionMessageRequest(text="x").goes_on is False
    assert SessionMessageRequest(text="x", goes_on=True).goes_on is True


def test_a_line_posted_says_the_call_that_comes_to_wait(
    monkeypatch: Any, capsys: Any
) -> None:
    """While the turn runs, the call it holds is said with what decides it."""
    from agent_runtimes.commands import sessions, tool_approvals
    from agent_runtimes.sessions.places import RuntimePlace

    class Place(RuntimePlace):
        def __init__(self) -> None:
            pass

        def address_of(self, session_uid: str) -> str:
            return f"01AGENT:{session_uid}"

        async def say(self, text: str, *, session_uid: str = "", **_: Any) -> Any:
            await asyncio.sleep(0.05)
            return {"status": "completed", "answer": "Done."}

    def entry(uid: str, session: str, settles: bool = True) -> Any:
        return SimpleNamespace(
            uid=uid, session=session, tool="odoo_write", settles=settles, waits_on="ana"
        )

    async def watch(client: Any, feed: Any, emit: Any, **_: Any) -> None:
        emit("waiting", entry("01HOLD", "01SESSION"), None)
        emit("waiting", entry("01HOLD", "01SESSION"), None)
        emit("waiting", entry("01OTHER", "01ELSEWHERE"), None)
        emit("waiting", entry("01THEIRS", "01AGENT:01SESSION", settles=False), None)
        await asyncio.sleep(30)

    class Feed:
        closed = False

        async def close(self) -> None:
            Feed.closed = True

    monkeypatch.setattr(tool_approvals, "watch", watch)
    monkeypatch.setattr(sessions, "holds_line", lambda token: (object(), Feed()))
    answered = asyncio.run(sessions.say_hearing_holds(Place(), "Go", "01SESSION", "t"))
    assert answered["answer"] == "Done." and Feed.closed
    said = capsys.readouterr().err.splitlines()
    assert said == [
        "odoo_write waits on your approval: agent approvals approve 01HOLD",
        "odoo_write waits on ana: agent approvals show 01THEIRS",
    ]
