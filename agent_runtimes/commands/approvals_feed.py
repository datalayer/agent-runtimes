# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The live line to ai-agents' approvals: told when something changes, instead of asking again and again.

ai-agents tells every surface of a person's approvals over one websocket
(``/api/ai-agents/v1/ws``): each change is a ``tool_approval_*`` event on the
person's own channel (``user:<uid>``, subscribed by the service itself), and,
for a call an organization holds, on ``approvals:organization:<org>``, which
whoever may read that scope subscribes to. :class:`ApprovalsFeed` holds that
socket for a terminal — the chat, ``agent approvals watch`` — reconnecting
with a backoff, and says three things: it is connected (read the list again,
nothing was missed), something changed (read the list again), it is lost.

What is pushed is a signal, never the list: the reader reads the list again
with `ApprovalsClient.waiting`, which is what says who settles what. Not
everything is pushed to everybody — a member is not told of their own call an
organization holds, and an organization's channel is the service's to grant —
so :func:`follow` also reads again at a modest interval while the line is
live, and at a short one while it is lost.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Awaitable, Callable, List, Optional, Sequence, Tuple

#: What the feed says: connected (read again), something changed (read again),
#: lost (why), and a channel the service refused (its ``channel``, ``error``
#: sentence and ``status``: 403 for who may not read it, 503 when IAM did not
#: answer and it is asked again later).
CONNECTED, CHANGED, LOST, REFUSED = "connected", "changed", "lost", "refused"

WS_PATH = "/api/ai-agents/v1/ws"

#: The backoff between two tries, in seconds: doubled from the first to the last.
BACKOFF_FIRST, BACKOFF_LAST = 1.0, 30.0


ORGANIZATION_CHANNEL = "approvals:organization:"


def organization_channel(org_uid: str) -> str:
    """Name the channel ai-agents tells of an organization's held calls on."""
    return f"{ORGANIZATION_CHANNEL}{org_uid}"


def organization_of(channel: str) -> str:
    """Give the organization a channel is of, or ``""``."""
    return (
        channel[len(ORGANIZATION_CHANNEL) :]
        if channel.startswith(ORGANIZATION_CHANNEL)
        else ""
    )


def ws_url(base_url: str) -> str:
    """Build ai-agents' websocket address from its address; the token goes in a header, never here."""
    base = base_url.rstrip("/")
    for suffix in ("/api/ai-agents/v1", "/api/ai-agents"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    scheme, _, rest = base.partition("://")
    return f"{'wss' if scheme == 'https' else 'ws'}://{rest}{WS_PATH}"


def _open(url: str, token: str) -> Any:
    from websockets.asyncio.client import connect

    return connect(
        url,
        additional_headers={"Authorization": f"Bearer {token}"},
        close_timeout=5.0,
        open_timeout=10.0,
        ping_interval=20.0,
        ping_timeout=20.0,
    )


class ApprovalsFeed:
    """
    Hold one person's live line to ai-agents' approvals.

    Parameters
    ----------
    base_url : str
        The address of ai-agents.
    token : str
        The person's own sign-in: the socket is theirs, and is told what
        they are told.
    channels : Callable[[], Sequence[str]], optional
        The channels asked for beside the person's own, read at each
        connection and before each read (the organizations they own may
        change). The service grants each silently, or says it refused it
        (``subscribe_refused``), which the feed says in turn
        (:data:`REFUSED`): such a channel is asked for again when it is
        still wanted (:meth:`subscribe`).
    opener : Callable[[str, str], Any], optional
        How the socket is opened (an async context manager with ``send`` and
        ``recv``), from its address and the token; a test's.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        channels: Optional[Callable[[], Sequence[str]]] = None,
        opener: Optional[Callable[[str, str], Any]] = None,
    ) -> None:
        self._url = ws_url(base_url)
        self._token = token
        self._channels = channels or (lambda: ())
        self._opener = opener or _open
        self._events: "asyncio.Queue[Tuple[str, Any]]" = asyncio.Queue()
        self._task: Optional["asyncio.Task[None]"] = None
        #: Whether the socket is open now.
        self.live = False
        #: The channels asked for on this connection, and not refused since.
        self.asked: List[str] = []
        self._socket: Any = None

    def start(self) -> None:
        """Open the line, once, and keep it open."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def close(self) -> None:
        """Close the line."""
        task, self._task = self._task, None
        self.live = False
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def next(
        self, timeout: float, stop: Optional[asyncio.Event] = None
    ) -> Optional[Tuple[str, Any]]:
        """Give what the line says next; ``None`` when it said nothing for ``timeout`` seconds or ``stop`` was set."""
        said = asyncio.ensure_future(self._events.get())
        stopped = asyncio.ensure_future(stop.wait()) if stop is not None else None
        waited = {said} | ({stopped} if stopped is not None else set())
        try:
            done, _ = await asyncio.wait(
                waited, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            for pending in waited:
                if not pending.done():
                    pending.cancel()
        return said.result() if said in done else None

    async def subscribe(self) -> None:
        """Ask for the channels wanted now that are not asked for yet on this connection."""
        socket = self._socket
        if socket is None or not self.live:
            return
        wanted = list(await asyncio.to_thread(self._channels))
        new = [channel for channel in wanted if channel not in self.asked]
        if not new:
            return
        self.asked += new
        try:
            await socket.send(json.dumps({"subscribe": {"channels": new}}))
        except Exception:  # noqa: BLE001 - the line is going: it says so itself
            for channel in new:
                self.asked.remove(channel)

    def drain(self) -> None:
        """Forget the changes already said: one read answers them all."""
        kept: List[Tuple[str, Any]] = []
        while not self._events.empty():
            event = self._events.get_nowait()
            if event[0] != CHANGED:
                kept.append(event)
        for event in kept:
            self._events.put_nowait(event)

    async def _run(self) -> None:
        backoff = BACKOFF_FIRST
        lost_said = False
        while True:
            try:
                async with self._opener(self._url, self._token) as socket:
                    self._socket, self.asked = socket, []
                    self.live, lost_said, backoff = True, False, BACKOFF_FIRST
                    await self.subscribe()
                    self._events.put_nowait((CONNECTED, None))
                    while True:
                        raw = await socket.recv()
                        try:
                            message = json.loads(raw)
                        except (TypeError, ValueError):
                            continue
                        if not isinstance(message, dict):
                            continue
                        if message.get("type") == "subscribe_refused":
                            channel = str(message.get("channel") or "")
                            if channel in self.asked:
                                self.asked.remove(channel)
                            self._events.put_nowait((REFUSED, message))
                            continue
                        event = message.get("event")
                        if isinstance(event, str) and event.startswith(
                            "tool_approval_"
                        ):
                            self._events.put_nowait((CHANGED, message.get("data")))
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - said once, and tried again
                self.live, self._socket = False, None
                if not lost_said:
                    lost_said = True
                    self._events.put_nowait(
                        (LOST, f"{type(error).__name__}: {error}".rstrip(": "))
                    )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, BACKOFF_LAST)


async def follow(
    feed: ApprovalsFeed,
    read: Callable[[], Awaitable[None]],
    say: Callable[[str], Awaitable[None]],
    *,
    live_every: float,
    lost_every: float,
    stop: Optional[asyncio.Event] = None,
    refused: Optional[Callable[[str], None]] = None,
) -> None:
    """
    Read the list when the line says to, and say when the line is lost and back.

    A channel the service refuses for who may not read it (403: a member's
    organization, an owner no longer one) is given to ``refused`` and said
    nowhere, as the list skips it; any other refusal (503: IAM did not
    answer) is said once in the service's own sentence, and the channel is
    asked for again before the next read.

    Parameters
    ----------
    feed : ApprovalsFeed
        The person's live line, opened here.
    read : Callable[[], Awaitable[None]]
        Reads the list: called at once, at each connection (what happened
        while the line was down is caught up), at each change, and when the
        line said nothing for ``live_every`` seconds.
    say : Callable[[str], Awaitable[None]]
        Given one sentence when the line is lost and one when it is back.
    live_every : float
        The seconds between two reads while the line is live: what is not
        pushed to this person is read then.
    lost_every : float
        The seconds between two reads while the line is lost, the only way
        left then.
    stop : asyncio.Event, optional
        Ends it when set; it never ends by itself.
    refused : Callable[[str], None], optional
        Told the organization of a channel the service refused with a 403.
    """
    feed.start()
    await read()
    lost = False
    not_now: set[str] = set()
    while stop is None or not stop.is_set():
        # Until the line is up (never yet, or lost), the list is all there is.
        event = await feed.next(live_every if feed.live else lost_every, stop)
        if stop is not None and stop.is_set():
            return
        if event is not None and event[0] == LOST:
            if not lost:
                lost = True
                await say(
                    f"The live line to Datalayer's approvals is lost ({event[1]}): "
                    f"they are read every {lost_every:g} s until it is back."
                )
            continue
        if event is not None and event[0] == REFUSED:
            why = dict(event[1] or {})
            if why.get("status") == 403:
                org = organization_of(str(why.get("channel") or ""))
                if refused is not None and org:
                    refused(org)
            elif str(why.get("error") or "") not in not_now:
                not_now.add(str(why.get("error") or ""))
                await say(str(why.get("error") or "A channel was refused."))
            continue
        if event is not None and event[0] == CONNECTED and lost:
            lost = False
            await say("The live line to Datalayer's approvals is back.")
        feed.drain()
        # Before the read: a channel newly wanted, or refused for now, is asked for.
        await feed.subscribe()
        await read()
