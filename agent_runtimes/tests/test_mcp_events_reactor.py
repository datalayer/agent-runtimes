# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The events client against the reactor MCP server, in memory, counted.

A pushed subscription costs one ``events/list`` for the session and one
``events/stream`` for itself, and never an ``events/poll`` while its stream
is alive. Reading resumes from the cursor kept, an occurrence is told once,
a gap is said, an access withdrawn ends the subscription for good, and a
server that cannot push (or holds too many streams) is polled.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

import pytest
from mcp.client import Client
from mcp.server.auth.provider import AccessToken
from mcp.types.version import LATEST_MODERN_VERSION
from reactor import PluginManifest
from reactor_mcp_server import McpExtension, Principal, build_host
from reactor_mcp_server import oauth as reactor_oauth
from reactor_mcp_server.extensions import events as served

from agent_runtimes.mcp import events as read
from agent_runtimes.mcp.events import EventsClient, Occurrence, Subscription

pytestmark = pytest.mark.skipif(
    not hasattr(served.EventSettings(), "push"),
    reason="needs a reactor MCP server that pushes events",
)

ADA = Principal(subject="ada")

MESSAGE = served.EventType(
    name="session.message",
    description="A message was written in a session",
    input_schema={"type": "object", "properties": {"session": {"type": "string"}}},
    matches=lambda arguments, data: (
        "session" not in arguments or arguments["session"] == data.get("session")
    ),
)
STATUS = served.EventType(name="member.status", description="A member changed")


class Sessions(McpExtension):
    """Two events, and nothing else."""

    def manifest(self) -> PluginManifest:
        return PluginManifest(name="sessions", version="1.0.0")

    def contributions(self) -> Any:
        return ((served.EVENT_TYPES, MESSAGE), (served.EVENT_TYPES, STATUS))


def _made(settings: Any = None) -> tuple[Any, Any]:
    """A server that speaks events, and its protocol."""
    extension = served.extension(settings)
    protocol = extension.plugins[0][1].protocol
    return build_host([Sessions(), extension]).build().server, protocol


@pytest.fixture(autouse=True)
def ada(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every request is Ada's, and a stream is opened again at once."""
    token = AccessToken(token="ada", client_id="tests", scopes=[], subject="ada")
    monkeypatch.setattr(reactor_oauth, "get_access_token", lambda: token)
    monkeypatch.setattr(read, "REOPEN_SECONDS", (0.05, 0.05))
    monkeypatch.setattr(read, "MIN_POLL_SECONDS", 0.05)


def _counted(client: Client) -> list[tuple[str, dict[str, Any]]]:
    """Every request the client sends from now on: its method and parameters."""
    sent: list[tuple[str, dict[str, Any]]] = []
    dispatcher = client.session._dispatcher  # noqa: SLF001
    raw = dispatcher.send_raw_request

    async def send_raw_request(method: str, params: Any, opts: Any = None) -> Any:
        sent.append((method, dict(params or {})))
        return await raw(method, params, opts)

    dispatcher.send_raw_request = send_raw_request
    return sent


def _methods(sent: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [method for method, _ in sent]


async def _until(said: Callable[[], bool], within: float = 5.0) -> None:
    """Wait for something to be so, never longer than it takes."""
    for _ in range(int(within / 0.01)):
        if said():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("not so in time")


class Reading:
    """What a client was told, in the order it came."""

    def __init__(self, **more: Any) -> None:
        self.told: list[tuple[str, Any]] = []
        self.gaps: list[str] = []
        self.ended: list[tuple[str, dict[str, Any]]] = []
        self.client = EventsClient(
            on_event=self._event, on_gap=self._gap, on_end=self._end, **more
        )

    def _event(self, subscription: Subscription, occurrence: Occurrence) -> None:
        self.told.append((subscription.key, occurrence.data.get("n")))

    def _gap(self, subscription: Subscription) -> None:
        self.gaps.append(subscription.key)

    def _end(self, subscription: Subscription, error: Any) -> None:
        self.ended.append((subscription.key, dict(error)))

    def numbers(self) -> list[Any]:
        return [n for _, n in self.told]


def _following(
    reading: Reading, client: Client, subscriptions: list[Subscription]
) -> "asyncio.Task[None]":
    return asyncio.ensure_future(reading.client.follow(client.session, subscriptions))


async def _stopped(following: "asyncio.Task[None]") -> None:
    following.cancel()
    await asyncio.wait({following})


def _opened(server: Any, reading: Reading) -> Client:
    return Client(
        server, mode=LATEST_MODERN_VERSION, extensions=[reading.client], cache=None
    )


@pytest.mark.asyncio
async def test_pushed_subscriptions_are_one_list_and_one_stream_each_and_no_poll() -> (
    None
):
    server, protocol = _made(served.EventSettings(next_poll_ms=50))
    reading = Reading()
    everything = Subscription("session.message")
    status = Subscription("member.status")
    async with _opened(server, reading) as client:
        sent = _counted(client)
        following = _following(reading, client, [everything, status])
        await _until(lambda: everything.confirmed and status.confirmed)
        assert everything.delivery == status.delivery == "push"
        for n in range(3):
            await protocol.publish("session.message", {"n": n}, [ADA])
        await protocol.publish("member.status", {"n": 9}, [ADA])
        await _until(lambda: len(reading.told) == 4)
        # Longer than several polls at the server's pace would have taken.
        await asyncio.sleep(0.3)
        await _stopped(following)
        assert protocol.subscriptions() == 0
    assert sorted(_methods(sent)) == ["events/list", "events/stream", "events/stream"]
    assert reading.client.requests == {"events/list": 1, "events/stream": 2}
    assert [n for key, n in reading.told if key == "session.message"] == [0, 1, 2]
    assert ("member.status", 9) in reading.told
    # Where reading stands is kept for each.
    assert set(reading.client.cursors) == {"session.message", "member.status"}
    assert reading.gaps == [] and reading.ended == []


@pytest.mark.asyncio
async def test_reading_resumes_from_the_cursor_kept_and_tells_each_once() -> None:
    server, protocol = _made()
    cursors: dict[str, str] = {}
    first = Reading(cursors=cursors)
    wanted = Subscription("session.message", {"session": "s1"})
    async with _opened(server, first) as client:
        following = _following(first, client, [wanted])
        await _until(lambda: wanted.confirmed)
        await protocol.publish("session.message", {"n": 0, "session": "s1"}, [ADA])
        await protocol.publish("session.message", {"n": 1, "session": "s2"}, [ADA])
        await _until(lambda: first.numbers() == [0])
        await _stopped(following)
    kept = cursors[wanted.key]
    # Meanwhile, nobody listening.
    await protocol.publish("session.message", {"n": 2, "session": "s1"}, [ADA])
    again = Reading(cursors=cursors)
    again.client._seen = first.client._seen  # noqa: SLF001 - one reader, two sessions
    resumed = Subscription("session.message", {"session": "s1"})
    async with _opened(server, again) as client:
        sent = _counted(client)
        following = _following(again, client, [resumed])
        await _until(lambda: again.numbers() == [2])
        await protocol.publish("session.message", {"n": 3, "session": "s1"}, [ADA])
        await _until(lambda: again.numbers() == [2, 3])
        await _stopped(following)
    [stream] = [params for method, params in sent if method == "events/stream"]
    assert stream["cursor"] == kept
    assert stream["arguments"] == {"session": "s1"}
    assert again.gaps == []
    assert cursors[wanted.key] != kept


@pytest.mark.asyncio
async def test_a_gap_is_said_and_delivery_goes_on() -> None:
    server, protocol = _made()
    reading = Reading(cursors={"session.message": "another-log:7"})
    wanted = Subscription("session.message")
    await protocol.publish("session.message", {"n": 0}, [ADA])
    async with _opened(server, reading) as client:
        following = _following(reading, client, [wanted])
        await _until(lambda: reading.numbers() == [0])
        await _stopped(following)
    assert reading.gaps == ["session.message"]
    assert reading.client.cursors["session.message"] != "another-log:7"


@pytest.mark.asyncio
async def test_an_access_withdrawn_ends_the_subscription_for_good() -> None:
    server, protocol = _made()
    reading = Reading()
    wanted = Subscription("session.message")
    async with _opened(server, reading) as client:
        sent = _counted(client)
        following = _following(reading, client, [wanted])
        await _until(lambda: wanted.confirmed)
        protocol.end_subscriptions(ADA, reason="Left the team")
        await asyncio.wait_for(following, 5)
        await asyncio.sleep(0.2)
    assert reading.ended == [
        (
            "session.message",
            {
                "code": -32024,
                "message": "Forbidden",
                "data": {"reason": "Left the team"},
            },
        )
    ]
    # Neither opened again nor polled.
    assert _methods(sent) == ["events/list", "events/stream"]


@pytest.mark.asyncio
async def test_a_stream_the_server_closed_is_opened_again_from_its_cursor() -> None:
    server, protocol = _made()
    reading = Reading()
    wanted = Subscription("session.message")
    async with _opened(server, reading) as client:
        sent = _counted(client)
        following = _following(reading, client, [wanted])
        await _until(lambda: wanted.confirmed)
        await protocol.publish("session.message", {"n": 0}, [ADA])
        await _until(lambda: reading.numbers() == [0])
        kept = reading.client.cursors["session.message"]
        # The server ends every stream, as a restart does, without a word.
        for streams in protocol._streams.values():  # noqa: SLF001
            for stream in list(streams.values()):
                stream.close()
        await _until(lambda: _methods(sent).count("events/stream") == 2)
        await _until(lambda: wanted.confirmed)
        await protocol.publish("session.message", {"n": 1}, [ADA])
        await _until(lambda: reading.numbers() == [0, 1])
        await _stopped(following)
    assert _methods(sent) == ["events/list", "events/stream", "events/stream"]
    assert sent[-1][1]["cursor"] == kept
    assert reading.ended == []


@pytest.mark.asyncio
async def test_a_server_that_does_not_push_is_polled_at_its_pace() -> None:
    server, protocol = _made(served.EventSettings(push=False, next_poll_ms=50))
    reading = Reading()
    wanted = Subscription("session.message")
    async with _opened(server, reading) as client:
        sent = _counted(client)
        following = _following(reading, client, [wanted])
        await _until(lambda: "events/poll" in _methods(sent))
        await protocol.publish("session.message", {"n": 0}, [ADA])
        await protocol.publish("session.message", {"n": 1}, [ADA])
        await _until(lambda: reading.numbers() == [0, 1])
        await _stopped(following)
    methods = _methods(sent)
    assert methods[0] == "events/list"
    assert "events/stream" not in methods
    assert set(methods[1:]) == {"events/poll"}
    assert wanted.delivery == ""


@pytest.mark.asyncio
async def test_past_the_server_s_streams_a_subscription_is_polled() -> None:
    server, protocol = _made(
        served.EventSettings(max_subscriptions_per_principal=1, next_poll_ms=50)
    )
    reading = Reading()
    one = Subscription("session.message")
    other = Subscription("member.status")
    async with _opened(server, reading) as client:
        sent = _counted(client)
        following = _following(reading, client, [one, other])
        await _until(lambda: {one.delivery, other.delivery} == {"push", "poll"})
        pushed, polled = (one, other) if one.delivery == "push" else (other, one)
        await protocol.publish("session.message", {"n": 0}, [ADA])
        await protocol.publish("member.status", {"n": 1}, [ADA])
        await _until(lambda: sorted(reading.numbers()) == [0, 1])
        await _stopped(following)
    methods = _methods(sent)
    # One stream held, one refused, and only the refused one is polled.
    assert methods.count("events/stream") == 2
    assert {params["name"] for method, params in sent if method == "events/poll"} == {
        polled.name
    }
    assert pushed.name != polled.name
