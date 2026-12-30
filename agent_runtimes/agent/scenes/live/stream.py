# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A live stage's stream: every event numbered once, kept in a ring, sent as it comes.

- **One append per event, O(1).** The event is given its ``seq``, encoded to
  its Server-Sent Events frame once, and put in a ring of fixed size; the
  snapshot's state (episode, props, the last 200 messages, the memory
  index) is updated in place.
- **The memory starts on the scene's initial items.** Their entries
  (``initial``, ``updated_seq`` 0) are in the snapshot from the first second
  and in each ``episode`` start; their contents are read by id like any
  other, never sent in the stream.
- **A cursor per client, no replay.** A client reads the snapshot (encoded
  once per ``seq``, whoever asks) and then the events after its ``seq``,
  straight from the ring; a client behind the ring is told to read the
  snapshot again (``410``), never sent the history.
- **Watched or not, in O(1).** The open ``/live/events`` clients are counted
  as they join and leave; ``watched`` is set while there is at least one,
  so the stage plays only for an audience.
- **Read-only, nothing secret.** Events are built by the stage from what
  happened on stage — mock targets, members' words cut to 600 characters
  with the runtime's held secrets withheld, and a message's A2A payload
  (the request sent, the task it made) bounded the same way — never a
  header, a key or an internal address.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from typing import Any, AsyncIterator, Deque, Dict, List, Mapping, Optional, Sequence

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from agent_runtimes.guardrails.credentials import redact

#: The events kept for clients that reconnect: an episode's worth, many times over.
RING_SIZE = 4096

#: The messages and actions the snapshot keeps: the feed.
SNAPSHOT_MESSAGES = 200

#: The longest text a message event carries.
MESSAGE_TEXT_LIMIT = 600

#: The items a list of a message's A2A payload keeps, and how deep it is read.
A2A_ITEMS = 20
A2A_DEPTH = 8

#: How often a quiet stream says it is still there, in seconds.
HEARTBEAT_S = 15.0

#: The clients one stage streams to at once; the public proxy fans out beyond.
MAX_CLIENTS = 256

EVENT_TYPES = (
    "episode",
    "beat",
    "message",
    "action",
    "prop",
    "working",
    "memory",
    "waiting",
)


class CursorGone(LookupError):
    """A client's cursor is not in the ring any more (or never was): it reads the snapshot again."""


def cut(text: str, limit: int = MESSAGE_TEXT_LIMIT) -> str:
    """A text with held secrets withheld, cut to ``limit`` characters with ``…``."""
    text = redact(str(text or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def bounded(value: Any, depth: int = 0) -> Any:
    """A message's A2A payload, bounded as its text is: every string cut (`cut`),
    every list to its first `A2A_ITEMS`, nothing deeper than `A2A_DEPTH`.
    """
    if isinstance(value, str):
        return cut(value)
    if depth >= A2A_DEPTH:
        return "…"
    if isinstance(value, Mapping):
        return {str(key): bounded(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [bounded(item, depth + 1) for item in value[:A2A_ITEMS]]
    return value


class LiveStream:
    """The stage's events, numbered, kept in a ring, with the snapshot's state beside them."""

    def __init__(
        self,
        cast: Sequence[Mapping[str, Any]],
        props: Sequence[Mapping[str, Any]],
        *,
        positions: Optional[Mapping[str, Mapping[str, float]]] = None,
        memory: Sequence[Mapping[str, Any]] = (),
        ring_size: int = RING_SIZE,
    ) -> None:
        """``cast``: each member as the snapshot says it; ``props``: each prop's
        definition with its ``state``, kept as its ``initial`` state too;
        ``memory``: the items the memory space holds when an episode starts
        (``{id, kind, title}``), in the snapshot from the first second and in
        each episode's start."""
        self.seq = 0
        self.episode = 0
        self.title = ""
        self._positions = dict(positions) if positions else None
        self._ring: List[Optional[bytes]] = [None] * ring_size
        self._size = ring_size
        self._cast = [dict(member) for member in cast]
        self._props: Dict[str, Dict[str, Any]] = {
            str(prop["id"]): {**prop, "initial": prop["state"]} for prop in props
        }
        self._messages: Deque[Dict[str, Any]] = deque(maxlen=SNAPSHOT_MESSAGES)
        #: The memory space's initial items: older than any event, and not counted as new.
        self._initial_memory: List[Dict[str, Any]] = [
            {
                "id": str(item["id"]),
                "kind": str(item["kind"]),
                "title": str(item["title"]),
                "updated_seq": 0,
                "initial": True,
            }
            for item in memory
        ]
        self._memory: Dict[str, Dict[str, Any]] = self._memory_afresh()
        #: Why the stage does not play now (``{reason, seq}``), ``None`` while it plays.
        self._waiting: Optional[Dict[str, Any]] = None
        self._changed = asyncio.Event()
        self._snapshot: Optional[bytes] = None
        self._snapshot_seq = -1
        self.clients = 0
        #: Set while at least one client reads ``/live/events``.
        self.watched = asyncio.Event()

    # --- writing -----------------------------------------------------------------

    def append(self, event_type: str, /, **fields: Any) -> int:
        """Number an event, keep it, wake the clients; its ``seq``."""
        if event_type not in EVENT_TYPES:
            raise ValueError(f"{event_type} is not an event of the live stream.")
        if event_type == "message":
            fields["text"] = cut(fields["text"])
            if "a2a" in fields:
                # What went over A2A, bounded and with held secrets withheld as the text.
                fields["a2a"] = bounded(fields["a2a"])
        self.seq += 1
        # ``at``: when the stage made it, in epoch milliseconds, for the time beside each message.
        event = {
            "type": event_type,
            "seq": self.seq,
            "episode": self.episode,
            "at": int(time.time() * 1000),
            **fields,
        }
        self._ring[self.seq % self._size] = (
            f"id: {self.seq}\ndata: {json.dumps(event, separators=(',', ':'))}\n\n".encode()
        )
        self._keep(event)
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()
        return self.seq

    def _keep(self, event: Dict[str, Any]) -> None:
        kind = event["type"]
        # A late visitor reads why the stage waits from the snapshot: the
        # event that said it may be long gone. Anything else says it plays.
        self._waiting = (
            {"reason": event["reason"], "seq": event["seq"]}
            if kind == "waiting"
            else None
        )
        if kind in ("message", "action"):
            self._messages.append(event)
        elif kind == "prop":
            self._props[event["id"]]["state"] = event["state"]
        elif kind == "memory":
            self._memory[event["id"]] = {
                "id": event["id"],
                "kind": event["kind"],
                "title": event["title"],
                "updated_seq": event["seq"],
            }
        elif kind == "episode" and event["phase"] == "start":
            self.title = event["title"]
            self._messages.clear()
            self._memory = self._memory_afresh()
        elif kind == "episode":
            self.title = ""

    def _memory_afresh(self) -> Dict[str, Dict[str, Any]]:
        """The memory index as an episode starts: the initial items, nothing else."""
        return {item["id"]: dict(item) for item in self._initial_memory}

    def begin_episode(self, title: str, beat_count: int) -> int:
        """The next episode starts: its number, then its ``episode`` event.

        The event carries the memory's initial items, when the scene has
        some: a page then starts the episode on them, with no other request.
        """
        self.episode += 1
        initial = (
            {"memory": [dict(item) for item in self._initial_memory]}
            if self._initial_memory
            else {}
        )
        return self.append(
            "episode", phase="start", title=title, beat_count=beat_count, **initial
        )

    # --- watching ----------------------------------------------------------------

    def join(self) -> None:
        """A client starts reading the events: the stage is watched."""
        self.clients += 1
        self.watched.set()

    def leave(self) -> None:
        """A client stops reading; the last one leaving leaves the stage unwatched."""
        self.clients -= 1
        if self.clients == 0:
            self.watched.clear()

    # --- reading -----------------------------------------------------------------

    def snapshot(self) -> bytes:
        """The stage as it stands, encoded once per ``seq``."""
        if self._snapshot_seq != self.seq or self._snapshot is None:
            snapshot: Dict[str, Any] = {
                "episode": self.episode,
                "seq": self.seq,
                "title": self.title,
                "cast": self._cast,
                "props": list(self._props.values()),
                "messages": list(self._messages),
                "memory": list(self._memory.values()),
                "waiting": self._waiting,
            }
            if self._positions:
                snapshot["positions"] = self._positions
            self._snapshot = json.dumps(snapshot, separators=(",", ":")).encode()
            self._snapshot_seq = self.seq
        return self._snapshot

    def after(self, seq: int) -> List[bytes]:
        """The frames after ``seq``, from the ring; `CursorGone` when they are not all there."""
        if seq > self.seq or seq < self.seq - self._size:
            raise CursorGone(seq)
        return [self._ring[at % self._size] for at in range(seq + 1, self.seq + 1)]  # type: ignore[misc]

    async def frames(
        self, seq: int, *, heartbeat_s: float = HEARTBEAT_S
    ) -> AsyncIterator[bytes]:
        """The frames after ``seq`` as they come, forever; a comment line when quiet."""
        cursor = seq
        while True:
            changed = self._changed
            frames = self.after(cursor)
            if frames:
                cursor += len(frames)
                yield b"".join(frames)
                continue
            try:
                await asyncio.wait_for(changed.wait(), heartbeat_s)
            except asyncio.TimeoutError:
                yield b": quiet\n\n"


def live_routes(stream: LiveStream, read_memory: Any) -> List[Route]:
    """``/live/snapshot``, ``/live/events?after=<seq>`` and ``/live/memory/<id>``, read-only.

    ``read_memory(id)`` is the item's ``{id, kind, title, content}``, or None.
    A reconnecting EventSource's ``Last-Event-ID`` is its cursor.
    """

    async def snapshot(request: Request) -> Response:
        return Response(
            stream.snapshot(),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def events(request: Request) -> Response:
        said = request.headers.get("last-event-id") or request.query_params.get("after")
        if said is None:
            return JSONResponse(
                {"detail": "Say after=<seq>: the snapshot's seq."}, status_code=400
            )
        try:
            cursor = int(said)
            stream.after(cursor)
        except ValueError:
            return JSONResponse(
                {"detail": "after is a seq, a whole number."}, status_code=400
            )
        except CursorGone:
            return JSONResponse(
                {
                    "detail": "That seq is not in the stream any more: read /live/snapshot again.",
                    "seq": stream.seq,
                },
                status_code=410,
            )
        if stream.clients >= MAX_CLIENTS:
            return JSONResponse(
                {"detail": "The stage streams to as many clients as it can."},
                status_code=503,
            )

        async def body() -> AsyncIterator[bytes]:
            stream.join()
            try:
                async for frame in stream.frames(cursor):
                    yield frame
            except CursorGone:
                # Too slow for the ring: the client reconnects from the snapshot.
                return
            finally:
                stream.leave()

        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def memory(request: Request) -> Response:
        item = read_memory(request.path_params["memory_id"])
        if item is None:
            return JSONResponse(
                {"detail": "No such item in the memory space."}, status_code=404
            )
        return JSONResponse(item)

    return [
        Route("/live/snapshot", snapshot, methods=["GET"]),
        Route("/live/events", events, methods=["GET"]),
        Route("/live/memory/{memory_id}", memory, methods=["GET"]),
    ]
