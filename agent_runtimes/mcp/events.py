# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""MCP events, as a client: told at once what happened on a server.

A server that speaks the Events extension (`io.modelcontextprotocol/events`)
says what happens on it as named events (the Datalayer MCP server:
``team.member_status``, ``board.item_ready``…). A client reads them in one of
two ways, and this one takes the first the server offers:

- **pushed**: one ``events/stream`` request per subscription stays open and
  the server writes each occurrence on it as it happens;
- **polled**: ``events/poll`` asked again at the pace the server says.

`EventsClient` is the extension a `mcp.client.Client` declares, and
`EventsClient.follow` reads a set of subscriptions on its session until each
has ended::

    events = EventsClient(on_event=told)
    async with Client(url, extensions=[events], cache=None) as client:
        await events.follow(client.session, [Subscription("team.member_status")])

**What is asked of the server, and no more.** ``events/list`` once per
session says which events are pushed (their ``delivery``). Then one
``events/stream`` per subscription, with the cursor last read. While a stream
is alive its subscription is never polled. A subscription is polled only when
its event is not pushed, when the server holds too many streams (-32025,
tried again later) or when the endpoint answers JSON alone (-32026).

**Where reading resumes.** The place read up to (the ``cursor``) is kept from
each occurrence, each heartbeat and the stream's confirmation, in the
``cursors`` mapping given (in memory when none is), so a stream opened again
goes on from there. An occurrence is told once: its ``eventId`` is
remembered. When the server says it skipped occurrences (``truncated``),
``on_gap`` is told: the caller reads the state again, since what happened
in between will not be told.

**When a stream ends.** ``notifications/events/terminated`` ends its
subscription for good (the access was withdrawn): ``on_end`` is told and
nothing is asked again. Any other end (the server restarted, a token ended,
three heartbeats were missed) opens it again after a wait drawn at random,
longer each time in a row.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import random
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Mapping, MutableMapping, Optional, Sequence

from mcp.client.extension import ClientExtension, NotificationBinding
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel, ConfigDict

__all__ = [
    "EVENTS_EXTENSION",
    "EventsClient",
    "Occurrence",
    "Subscription",
]

logger = logging.getLogger(__name__)

#: The identifier a client declares to be told events.
EVENTS_EXTENSION = "io.modelcontextprotocol/events"
#: The ``_meta`` key of a stream's notifications: the id of its request.
SUBSCRIPTION_META = "io.modelcontextprotocol/subscriptionId"

LIST_METHOD = "events/list"
POLL_METHOD = "events/poll"
STREAM_METHOD = "events/stream"
ACTIVE = "notifications/events/active"
EVENT = "notifications/events/event"
HEARTBEAT = "notifications/events/heartbeat"
TERMINATED = "notifications/events/terminated"

#: The ``delivery`` of an event the server writes on a stream.
PUSH = "push"

#: The server holds as many streams as it allows this caller: poll.
TOO_MANY_STREAMS = -32025
#: The endpoint answers JSON alone and cannot push: poll.
JSON_ONLY = -32026
#: Refusals that asking again does not change: an unknown event, one this
#: caller may not read, a client that did not declare the extension, a
#: method the server does not have, parameters it does not take.
FINAL_REFUSALS = frozenset({-32023, -32024, -32021, -32601, -32602})

#: The heartbeat of a stream whose server did not say its own, in ms.
DEFAULT_HEARTBEAT_MS = 30_000
#: How many heartbeats in a row may be missed before a stream is taken for dead.
MISSED_HEARTBEATS = 3
#: The first wait before a stream is opened again, drawn between the two
#: (seconds); doubled at each end in a row, up to `MAX_REOPEN_SECONDS`.
REOPEN_SECONDS = (0.5, 2.0)
MAX_REOPEN_SECONDS = 30.0
#: A stream that lived this long was a working one: the wait starts over.
SETTLED_SECONDS = 60.0
#: The pace of a poll whose server did not say one, and the fastest kept.
DEFAULT_POLL_SECONDS = 5.0
MIN_POLL_SECONDS = 1.0
#: How long a subscription refused for too many streams is polled before a
#: stream is asked for again.
PUSH_AGAIN_SECONDS = 300.0
#: How many occurrences' ids are remembered, to tell each once.
SEEN_EVENTS = 2048

_STREAM_IDS = itertools.count(1)


@dataclass(frozen=True)
class Occurrence:
    """One thing that happened, as the server wrote it."""

    event_id: str
    name: str
    timestamp: str = ""
    data: Mapping[str, Any] = field(default_factory=dict)
    #: The place after it: where reading goes on.
    cursor: Optional[str] = None


@dataclass
class Subscription:
    """
    One event read from a server, and where its reading stands.

    Parameters
    ----------
    name : str
        The event's name.
    arguments : Mapping[str, Any]
        What narrows it, by the event's input schema; none for every
        occurrence the caller may read.
    """

    name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    #: How it is read now: ``push``, ``poll``, or ``""`` between the two.
    delivery: str = ""
    #: Why the server ended it for good; None while it is read.
    ended: Optional[Mapping[str, Any]] = None
    #: The heartbeat the server confirmed for its stream, in ms.
    heartbeat_ms: int = DEFAULT_HEARTBEAT_MS
    #: When its stream was last heard (the client's clock).
    heard_at: float = 0.0
    #: Whether its stream was confirmed since it was last opened.
    confirmed: bool = False
    #: Until when it is polled before a stream is asked for again.
    poll_until: Optional[float] = None

    @property
    def key(self) -> str:
        """The name its cursor is kept under: the event and what narrows it."""
        if not self.arguments:
            return self.name
        narrowed = json.dumps(dict(self.arguments), sort_keys=True, default=str)
        return f"{self.name}?{narrowed}"


class _Told(BaseModel):
    """A notification of a stream, kept as the wire carried it."""

    model_config = ConfigDict(extra="allow")


OnEvent = Callable[[Subscription, Occurrence], Optional[Awaitable[None]]]
OnGap = Callable[[Subscription], Optional[Awaitable[None]]]
OnEnd = Callable[[Subscription, Mapping[str, Any]], Optional[Awaitable[None]]]


class EventsClient(ClientExtension):
    """
    The Events extension of a client: ``Client(extensions=[EventsClient(...)])``.

    Parameters
    ----------
    on_event : Callable
        Told each occurrence once, with its subscription.
    on_gap : Callable, optional
        Told when the server skipped occurrences of a subscription: the
        caller reads the state again.
    on_end : Callable, optional
        Told when a subscription ended for good, with the server's error.
    cursors : MutableMapping[str, str], optional
        Where each subscription's reading stands, by `Subscription.key`;
        given by a caller that keeps it across sessions.
    heartbeat_ms : int, optional
        The heartbeat asked of the server; its own when omitted.
    sleep : Callable, optional
        What waits (a test's stand-in).
    jitter : Callable, optional
        What draws a wait between two bounds (a test's stand-in).
    clock : Callable, optional
        The client's clock, in seconds (a test's stand-in).
    """

    identifier = EVENTS_EXTENSION

    def __init__(
        self,
        *,
        on_event: OnEvent,
        on_gap: Optional[OnGap] = None,
        on_end: Optional[OnEnd] = None,
        cursors: Optional[MutableMapping[str, str]] = None,
        heartbeat_ms: Optional[int] = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[float, float], float] = random.uniform,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._on_event = on_event
        self._on_gap = on_gap
        self._on_end = on_end
        self.cursors: MutableMapping[str, str] = {} if cursors is None else cursors
        self._heartbeat_ms = heartbeat_ms
        self._sleep = sleep
        self._jitter = jitter
        self._clock = clock
        #: The subscription of each stream opened, by its request's id.
        self._streams: "OrderedDict[str, Subscription]" = OrderedDict()
        self._seen: "OrderedDict[str, None]" = OrderedDict()
        #: How many requests were made, by method.
        self.requests: Counter[str] = Counter()

    # --- what the SDK reads ------------------------------------------------------

    def notifications(self) -> Sequence[NotificationBinding[Any]]:
        """
        Say the notifications of a stream this client reads.

        Returns
        -------
        Sequence[NotificationBinding]
            The four a stream writes: confirmed, an occurrence, a
            heartbeat, ended for good.
        """
        return [
            NotificationBinding(method=ACTIVE, params_type=_Told, handler=self._active),
            NotificationBinding(method=EVENT, params_type=_Told, handler=self._event),
            NotificationBinding(
                method=HEARTBEAT, params_type=_Told, handler=self._heartbeat
            ),
            NotificationBinding(
                method=TERMINATED, params_type=_Told, handler=self._terminated
            ),
        ]

    # --- what a stream tells -----------------------------------------------------

    def _of(self, told: BaseModel) -> tuple[Optional[Subscription], dict[str, Any]]:
        """The subscription a notification is of, and what it carries."""
        wire = told.model_dump(by_alias=True)
        meta = wire.get("_meta")
        stream = meta.get(SUBSCRIPTION_META) if isinstance(meta, Mapping) else None
        return self._streams.get(str(stream)), wire

    def _heard(self, subscription: Subscription, cursor: Any) -> None:
        subscription.heard_at = self._clock()
        if isinstance(cursor, str) and cursor:
            self.cursors[subscription.key] = cursor

    async def _active(self, told: BaseModel) -> None:
        subscription, wire = self._of(told)
        if subscription is None:
            return
        subscription.confirmed = True
        subscription.delivery = PUSH
        beat = wire.get("heartbeatMs")
        if isinstance(beat, int) and beat > 0:
            subscription.heartbeat_ms = beat
        self._heard(subscription, wire.get("cursor"))
        if wire.get("truncated"):
            await self._tell(self._on_gap, subscription)

    async def _event(self, told: BaseModel) -> None:
        subscription, wire = self._of(told)
        if subscription is not None:
            await self._occurred(subscription, wire)

    async def _heartbeat(self, told: BaseModel) -> None:
        subscription, wire = self._of(told)
        if subscription is not None:
            self._heard(subscription, wire.get("cursor"))

    async def _terminated(self, told: BaseModel) -> None:
        subscription, wire = self._of(told)
        if subscription is None:
            return
        error = wire.get("error")
        subscription.ended = dict(error) if isinstance(error, Mapping) else {}

    async def _occurred(
        self, subscription: Subscription, wire: Mapping[str, Any]
    ) -> None:
        """One occurrence, from a stream or a poll: told once, its place kept."""
        self._heard(subscription, wire.get("cursor"))
        event_id = str(wire.get("eventId") or "")
        if event_id:
            if event_id in self._seen:
                return
            self._seen[event_id] = None
            while len(self._seen) > SEEN_EVENTS:
                self._seen.popitem(last=False)
        data = wire.get("data")
        cursor = wire.get("cursor")
        await self._tell(
            self._on_event,
            subscription,
            Occurrence(
                event_id=event_id,
                name=str(wire.get("name") or subscription.name),
                timestamp=str(wire.get("timestamp") or ""),
                data=dict(data) if isinstance(data, Mapping) else {},
                cursor=cursor if isinstance(cursor, str) else None,
            ),
        )

    @staticmethod
    async def _tell(callback: Optional[Callable[..., Any]], *said: Any) -> None:
        """Tell the caller, whose failure ends no reading."""
        if callback is None:
            return
        try:
            answer = callback(*said)
            if asyncio.iscoroutine(answer) or isinstance(answer, asyncio.Future):
                await answer
        except Exception:  # noqa: BLE001 - a caller's failure ends no stream
            logger.warning("An event's reader failed", exc_info=True)

    # --- what is asked -----------------------------------------------------------

    async def _ask(
        self,
        session: Any,
        method: str,
        params: Mapping[str, Any],
        request_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """One request, its result as the wire carried it."""
        data: dict[str, Any] = {"method": method, "params": dict(params)}
        opts: dict[str, Any] = {}
        if request_id is not None:
            opts["request_id"] = request_id
        session._stamp(data, opts)  # noqa: SLF001 - the revision's own stamp
        self.requests[method] += 1
        answer = await session._dispatcher.send_raw_request(  # noqa: SLF001
            method, data.get("params"), opts
        )
        return dict(answer) if isinstance(answer, Mapping) else {}

    async def delivery(self, session: Any) -> dict[str, frozenset[str]]:
        """
        Read how each event of the server is delivered (``events/list``).

        Parameters
        ----------
        session : ClientSession
            The session the events are read on.

        Returns
        -------
        dict[str, frozenset[str]]
            The ways of each event this caller may read, by its name.
        """
        listed: dict[str, frozenset[str]] = {}
        cursor: Optional[str] = None
        while True:
            page = await self._ask(
                session, LIST_METHOD, {"cursor": cursor} if cursor else {}
            )
            for event in page.get("events") or ():
                if isinstance(event, Mapping) and event.get("name"):
                    ways = event.get("delivery") or ()
                    listed[str(event["name"])] = frozenset(str(way) for way in ways)
            cursor = page.get("nextCursor")
            if not cursor:
                return listed

    async def follow(
        self,
        session: Any,
        subscriptions: Sequence[Subscription],
        *,
        delivery: Optional[Mapping[str, frozenset[str]]] = None,
    ) -> None:
        """
        Read subscriptions until each has ended for good, or this is cancelled.

        Parameters
        ----------
        session : ClientSession
            The session of a client that declares this extension.
        subscriptions : Sequence[Subscription]
            What is read: one stream each, or one poll at a time each.
        delivery : Mapping[str, frozenset[str]], optional
            How each event is delivered, when the caller read it already
            (`delivery`); asked once otherwise.

        Raises
        ------
        Exception
            What ended the session itself (a connection lost): the caller
            opens another and follows again, the cursors kept.
        """
        ways = delivery if delivery is not None else await self.delivery(session)
        if not subscriptions:
            return
        async with asyncio.TaskGroup() as group:
            for subscription in subscriptions:
                group.create_task(
                    self._read(session, subscription, ways.get(subscription.name))
                )

    async def _read(
        self, session: Any, subscription: Subscription, ways: Optional[frozenset[str]]
    ) -> None:
        """One subscription, by a stream when the server pushes it, else polled."""
        pushed = ways is not None and PUSH in ways
        ends = 0
        try:
            while subscription.ended is None:
                polled = not pushed or (
                    subscription.poll_until is not None
                    and self._clock() < subscription.poll_until
                )
                if polled:
                    subscription.delivery = "poll"
                    await self._sleep(await self._poll(session, subscription))
                    continue
                subscription.poll_until = None
                opened = self._clock()
                again = await self._stream(session, subscription)
                subscription.delivery = ""
                if not again:
                    continue
                # A terminated notification may still be on its way to its handler.
                ends = 1 if self._clock() - opened >= SETTLED_SECONDS else ends + 1
                low, high = REOPEN_SECONDS
                factor = 2 ** min(ends - 1, 6)
                await self._sleep(
                    min(MAX_REOPEN_SECONDS, self._jitter(low * factor, high * factor))
                )
        finally:
            subscription.delivery = ""
        await self._tell(self._on_end, subscription, subscription.ended or {})

    async def _poll(self, session: Any, subscription: Subscription) -> float:
        """One ``events/poll``; answers how long to wait before the next."""
        params: dict[str, Any] = {"name": subscription.name}
        if subscription.arguments:
            params["arguments"] = dict(subscription.arguments)
        cursor = self.cursors.get(subscription.key)
        if cursor:
            params["cursor"] = cursor
        try:
            page = await self._ask(session, POLL_METHOD, params)
        except MCPError as error:
            if error.code in FINAL_REFUSALS:
                subscription.ended = {"code": error.code, "message": str(error)}
                return 0.0
            logger.debug("A poll of %s failed: %s", subscription.name, error)
            return DEFAULT_POLL_SECONDS
        for occurrence in page.get("events") or ():
            if isinstance(occurrence, Mapping):
                await self._occurred(subscription, occurrence)
        after = page.get("cursor")
        if isinstance(after, str) and after:
            self.cursors[subscription.key] = after
        if page.get("truncated"):
            await self._tell(self._on_gap, subscription)
        if page.get("hasMore"):
            return 0.0
        pace = page.get("nextPollMs")
        if not isinstance(pace, (int, float)) or pace <= 0:
            return DEFAULT_POLL_SECONDS
        return max(MIN_POLL_SECONDS, pace / 1000)

    async def _stream(self, session: Any, subscription: Subscription) -> bool:
        """
        One ``events/stream``, read to its end.

        Returns
        -------
        bool
            Whether a wait comes before the next: False when the
            subscription is polled from now on, or ended for good.
        """
        request_id = f"events-stream-{next(_STREAM_IDS)}"
        params: dict[str, Any] = {"name": subscription.name}
        if subscription.arguments:
            params["arguments"] = dict(subscription.arguments)
        cursor = self.cursors.get(subscription.key)
        if cursor:
            params["cursor"] = cursor
        if self._heartbeat_ms:
            params["heartbeatMs"] = self._heartbeat_ms
            subscription.heartbeat_ms = self._heartbeat_ms
        subscription.confirmed = False
        subscription.heard_at = self._clock()
        self._streams[request_id] = subscription
        # The stream before this one may still be told its last words.
        while len(self._streams) > 64:
            self._streams.popitem(last=False)
        request = asyncio.ensure_future(
            self._ask(session, STREAM_METHOD, params, request_id)
        )
        try:
            while not request.done():
                silence = MISSED_HEARTBEATS * subscription.heartbeat_ms / 1000
                left = subscription.heard_at + silence - self._clock()
                if left <= 0:
                    logger.info(
                        "The stream of %s is silent: opened again", subscription.name
                    )
                    return True
                await asyncio.wait({request}, timeout=left)
            try:
                request.result()
            except MCPError as error:
                if error.code == TOO_MANY_STREAMS:
                    subscription.poll_until = self._clock() + PUSH_AGAIN_SECONDS
                    return False
                if error.code == JSON_ONLY:
                    subscription.poll_until = float("inf")
                    return False
                if error.code in FINAL_REFUSALS:
                    subscription.ended = {"code": error.code, "message": str(error)}
                    return False
                logger.debug("The stream of %s ended: %s", subscription.name, error)
            return True
        finally:
            if not request.done():
                request.cancel()
                await asyncio.wait({request})
            elif not request.cancelled():
                # Read, so a failure nobody waited for is not reported as lost.
                request.exception()
