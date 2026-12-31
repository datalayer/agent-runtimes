# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The events client, on a session that answers as a test says.

What a server in memory cannot be made to do: a stream that goes silent, an
endpoint that answers JSON alone, the same occurrence sent twice, a refusal
that asking again does not change, and a stream asked for again after the
server held too many.
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

import pytest
from mcp.shared.exceptions import MCPError

from agent_runtimes.mcp import events as read
from agent_runtimes.mcp.events import (
    JSON_ONLY,
    SUBSCRIPTION_META,
    TOO_MANY_STREAMS,
    EventsClient,
    Occurrence,
    Subscription,
    _Told,
)

Answer = Callable[[str, dict[str, Any], dict[str, Any]], Awaitable[Any]]

PUSHED = {"events": [{"name": "team.member_status", "delivery": ["poll", "push"]}]}


class Session:
    """A session whose requests a test answers, each one kept."""

    def __init__(self, answer: Answer) -> None:
        self.sent: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        self.cancelled = 0
        self._answer = answer
        self._dispatcher = self

    def _stamp(self, data: dict[str, Any], opts: dict[str, Any]) -> None:
        return None

    async def send_raw_request(
        self, method: str, params: dict[str, Any], opts: dict[str, Any]
    ) -> Any:
        self.sent.append((method, dict(params), dict(opts)))
        try:
            return await self._answer(method, params, opts)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise

    def count(self, method: str) -> int:
        return sum(1 for sent, _, _ in self.sent if sent == method)


async def _forever() -> Any:
    await asyncio.Event().wait()


async def _until(said: Callable[[], bool], within: float = 5.0) -> None:
    for _ in range(int(within / 0.005)):
        if said():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("not so in time")


async def _stopped(following: "asyncio.Task[None]") -> None:
    following.cancel()
    await asyncio.wait({following})


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(read, "REOPEN_SECONDS", (0.01, 0.01))
    monkeypatch.setattr(read, "MIN_POLL_SECONDS", 0.01)


def _status() -> Subscription:
    return Subscription("team.member_status")


@pytest.mark.asyncio
async def test_three_missed_heartbeats_open_the_stream_again_without_a_poll() -> None:
    async def answer(method: str, params: Any, opts: Any) -> Any:
        return PUSHED if method == "events/list" else await _forever()

    session = Session(answer)
    client = EventsClient(on_event=lambda *_: None, heartbeat_ms=20)
    following = asyncio.ensure_future(client.follow(session, [_status()]))
    await _until(lambda: session.count("events/stream") >= 2)
    await _stopped(following)
    # The silent stream was closed before the next was asked for.
    assert session.cancelled >= 2
    assert session.count("events/poll") == 0
    assert session.count("events/list") == 1
    assert all(
        params.get("heartbeatMs") == 20
        for method, params, _ in session.sent
        if method == "events/stream"
    )


@pytest.mark.asyncio
async def test_a_stream_that_beats_is_kept() -> None:
    async def answer(method: str, params: Any, opts: Any) -> Any:
        return PUSHED if method == "events/list" else await _forever()

    session = Session(answer)
    client = EventsClient(on_event=lambda *_: None, heartbeat_ms=20)
    wanted = _status()
    following = asyncio.ensure_future(client.follow(session, [wanted]))
    await _until(lambda: session.count("events/stream") == 1)
    stream = session.sent[-1][2]["request_id"]
    meta = {"_meta": {SUBSCRIPTION_META: stream}}
    await client._active(_Told(cursor="c0", truncated=False, heartbeatMs=20, **meta))
    for beat in range(10):
        await asyncio.sleep(0.02)
        await client._heartbeat(_Told(cursor=f"c{beat + 1}", **meta))
    assert session.count("events/stream") == 1
    assert wanted.delivery == "push"
    # The place a heartbeat carries is kept.
    assert client.cursors[wanted.key] == "c10"
    await _stopped(following)


@pytest.mark.asyncio
async def test_an_endpoint_that_answers_json_alone_is_polled_and_never_streamed_again() -> (
    None
):
    async def answer(method: str, params: Any, opts: Any) -> Any:
        if method == "events/list":
            return PUSHED
        if method == "events/stream":
            raise MCPError(code=JSON_ONLY, message="This endpoint cannot push: poll")
        return {"events": [], "cursor": "c1", "nextPollMs": 10}

    session = Session(answer)
    client = EventsClient(on_event=lambda *_: None)
    wanted = _status()
    following = asyncio.ensure_future(client.follow(session, [wanted]))
    await _until(lambda: session.count("events/poll") >= 3)
    await _stopped(following)
    assert session.count("events/stream") == 1
    assert [method for method, _, _ in session.sent[:3]] == [
        "events/list",
        "events/stream",
        "events/poll",
    ]
    # Each poll after the first goes on from where the last one stood.
    polls = [params for method, params, _ in session.sent if method == "events/poll"]
    assert "cursor" not in polls[0] and polls[1]["cursor"] == "c1"


@pytest.mark.asyncio
async def test_past_too_many_streams_a_stream_is_asked_for_again_later() -> None:
    now = [0.0]
    refused = [True]

    async def answer(method: str, params: Any, opts: Any) -> Any:
        if method == "events/list":
            return PUSHED
        if method == "events/stream":
            if refused[0]:
                raise MCPError(code=TOO_MANY_STREAMS, message="16 streams are open")
            return await _forever()
        return {"events": [], "cursor": "c1", "nextPollMs": 10}

    session = Session(answer)
    client = EventsClient(on_event=lambda *_: None, clock=lambda: now[0])
    wanted = _status()
    following = asyncio.ensure_future(client.follow(session, [wanted]))
    await _until(lambda: session.count("events/poll") >= 2)
    assert session.count("events/stream") == 1
    refused[0] = False
    now[0] += read.PUSH_AGAIN_SECONDS + 1
    await _until(lambda: session.count("events/stream") == 2)
    polls = session.count("events/poll")
    await asyncio.sleep(0.1)
    # Polled no more once a stream is held.
    assert session.count("events/poll") == polls
    assert session.sent[-1][1]["cursor"] == "c1"
    await _stopped(following)


@pytest.mark.asyncio
async def test_an_occurrence_sent_twice_is_told_once() -> None:
    told: list[Occurrence] = []
    page = {
        "events": [
            {"eventId": "e1", "name": "team.member_status", "data": {"n": 1}},
            {"eventId": "e1", "name": "team.member_status", "data": {"n": 1}},
            {"eventId": "e2", "name": "team.member_status", "data": {"n": 2}},
        ],
        "cursor": "c2",
        "truncated": True,
        "nextPollMs": 10,
    }

    async def answer(method: str, params: Any, opts: Any) -> Any:
        return (
            {"events": [{"name": "team.member_status"}]}
            if method == "events/list"
            else page
        )

    gaps: list[str] = []
    session = Session(answer)
    client = EventsClient(
        on_event=lambda _, occurrence: told.append(occurrence),
        on_gap=lambda subscription: gaps.append(subscription.key),
    )
    following = asyncio.ensure_future(client.follow(session, [_status()]))
    await _until(lambda: session.count("events/poll") >= 2)
    await _stopped(following)
    assert [occurrence.event_id for occurrence in told] == ["e1", "e2"]
    # An event the server lists without `push` is never streamed.
    assert session.count("events/stream") == 0
    assert gaps and set(gaps) == {"team.member_status"}


@pytest.mark.asyncio
async def test_a_refusal_that_does_not_change_ends_the_subscription() -> None:
    async def answer(method: str, params: Any, opts: Any) -> Any:
        if method == "events/list":
            return PUSHED
        raise MCPError(code=-32024, message="Not permitted to read team.member_status")

    ended: list[Any] = []
    session = Session(answer)
    client = EventsClient(
        on_event=lambda *_: None, on_end=lambda _, error: ended.append(error["code"])
    )
    await asyncio.wait_for(client.follow(session, [_status()]), 5)
    assert ended == [-32024]
    assert [method for method, _, _ in session.sent] == ["events/list", "events/stream"]


@pytest.mark.asyncio
async def test_a_reader_that_fails_ends_no_reading() -> None:
    def broken(*_: Any) -> None:
        raise RuntimeError("no page")

    client = EventsClient(on_event=broken)
    wanted = _status()
    client._streams["s1"] = wanted
    await client._event(
        _Told(
            eventId="e1", name=wanted.name, cursor="c5", _meta={SUBSCRIPTION_META: "s1"}
        )
    )
    assert client.cursors[wanted.key] == "c5"
