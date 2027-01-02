# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What happens in an agent team, told to the pages of this runtime's sessions.

A member that joins, goes away or comes back, and an item of the board that
becomes ready, is finished, waits or is released, happen at the Datalayer MCP
server, often from another runtime or from a native agent. The server says
each as an event (`agent_teams.mentions.contract`: ``team.member_status``,
``board.item_ready``…). This runtime reads them as its agent, signed in with
its own key (`agent_runtimes.mcp.auth.agent_key`), and tells each one to the
page of the session it is of, so the page reads its members or its board
again at once and nothing is polled.

**The op.** One ``meta`` op ``team_event`` on the session's ui socket, its id
``team_event:<event name>``::

    {"team_event": {
        "name": "team.member_status",
        "session": "<AGENT>:<SESSION>",
        "event_id": "…",
        "changes": ["members"],
        "gap": false,
        "data": {…}
    }}

``changes`` says what the page reads again: ``members`` for a member's
status, ``board`` for an item of the board. ``gap`` is true when the server
skipped occurrences: the page reads again without knowing which. The same op
again is a later occurrence of the same event: a page that was away keeps
the last one, which is enough to read again once.

**Which sessions.** A session this runtime holds is told an event when the
event's session is its own address, or the team's session it runs a member's
turns in (``runs_on.address``). An event of a session this runtime does not
hold is dropped: nothing is kept for later.

**What it costs.** While this runtime holds at least one session: one MCP
session to the server, one ``events/list``, and one ``events/stream`` per
event followed (`FOLLOWED`, five), each resumed from its cursor when it ends.
No poll while a stream is alive (`agent_runtimes.mcp.events`). Within
`IDLE_SECONDS` of the last session ending the streams are closed and the MCP
session with them; they are opened again, from the cursors kept, when a
session is held again. A runtime that runs no agent of the platform's has no
key to sign in with and follows nothing.
"""

from __future__ import annotations

import asyncio
import logging
import random
from contextlib import AbstractAsyncContextManager
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from agent_teams.mentions.contract import (
    EVENT_ITEM_BLOCKED,
    EVENT_ITEM_FINISHED,
    EVENT_ITEM_READY,
    EVENT_ITEM_RELEASED,
    EVENT_MEMBER_STATUS,
)

from agent_runtimes.guardrails.credentials import cut
from agent_runtimes.mcp.events import EventsClient, Occurrence, Subscription

__all__ = [
    "BOARD",
    "FOLLOWED",
    "MEMBERS",
    "TEAM_EVENT_OP",
    "TeamEvents",
    "changes_of",
    "start",
    "stop",
    "tell",
]

logger = logging.getLogger(__name__)

#: The ``meta`` op of a session's ui socket that says something happened in
#: its agent team: its body's one key, and the prefix of its id.
TEAM_EVENT_OP = "team_event"

#: What a page reads again, as the page names it.
MEMBERS = "members"
BOARD = "board"

#: The events followed, with what each changes for a page.
FOLLOWED: Dict[str, Sequence[str]] = {
    EVENT_MEMBER_STATUS: (MEMBERS,),
    EVENT_ITEM_READY: (BOARD,),
    EVENT_ITEM_FINISHED: (BOARD,),
    EVENT_ITEM_BLOCKED: (BOARD,),
    EVENT_ITEM_RELEASED: (BOARD,),
}

#: How often this runtime looks whether it holds a session (in memory), and
#: so how long streams outlive the last one, in seconds.
IDLE_SECONDS = 5.0
#: The wait before the MCP session is opened again after it failed, drawn
#: between the two (seconds) and doubled at each failure in a row, up to
#: `MAX_AGAIN_SECONDS`.
AGAIN_SECONDS = (1.0, 3.0)
MAX_AGAIN_SECONDS = 60.0
#: How long nothing is asked after the server ended every subscription for
#: good (its agent is in no team, or may not read), in seconds.
ENDED_SECONDS = 300.0


def changes_of(name: str) -> List[str]:
    """
    Say what an event changes for a page.

    Parameters
    ----------
    name : str
        The event's name.

    Returns
    -------
    list[str]
        ``members``, ``board``; empty for an event a page reads nothing for.
    """
    return list(FOLLOWED.get(name, ()))


def _held_sessions() -> List[Any]:
    """The sessions this runtime holds now."""
    from agent_runtimes.agents import sessions  # noqa: PLC0415

    return list(sessions._SESSIONS.values())  # noqa: SLF001


def _is_of(live: Any, address: str) -> bool:
    """Whether a session is the team's session at ``address``, or runs in it."""
    try:
        if str(live.address).upper() == address:
            return True
    except Exception:  # noqa: BLE001 - a session with no address is not it
        pass
    runs_on = getattr(live, "runs_on", None)
    told = runs_on.get("address") if isinstance(runs_on, Mapping) else None
    return bool(told) and str(told).upper() == address


def tell(
    name: str,
    data: Mapping[str, Any],
    *,
    event_id: str = "",
    gap: bool = False,
    held: Callable[[], Sequence[Any]] = _held_sessions,
) -> int:
    """
    Tell an event of an agent team to the pages of the sessions it is of.

    Parameters
    ----------
    name : str
        The event's name.
    data : Mapping[str, Any]
        What the server says of the occurrence; its ``session`` is the
        address of the team's session. Without one (a gap), every session
        held is told.
    event_id : str
        The occurrence's id.
    gap : bool
        The server skipped occurrences: the page reads again.
    held : Callable
        The sessions this runtime holds (a test's stand-in).

    Returns
    -------
    int
        How many sessions were told.
    """
    changes = changes_of(name)
    if not changes:
        return 0
    from reactor.ui import MetaOp  # noqa: PLC0415

    address = str(data.get("session") or "").strip().upper()
    if MEMBERS in changes:
        # Who may be named there is read again by the next message or menu.
        from agent_runtimes.sessions.team_sends import forget_members  # noqa: PLC0415

        forget_members(address)
    told = 0
    for live in held():
        if address and not _is_of(live, address):
            continue
        body = {
            TEAM_EVENT_OP: {
                "name": name,
                "session": address,
                "event_id": event_id,
                "changes": changes,
                "gap": gap,
                "data": dict(data),
            }
        }
        try:
            live.show_op(
                MetaOp(scope=live.uid, id=f"{TEAM_EVENT_OP}:{name}", body=body)
            )
            told += 1
        except Exception as error:  # noqa: BLE001 - one page not told ends nothing
            logger.debug("A team's event was not told to a session: %s", error)
    return told


def _opened(events: EventsClient) -> AbstractAsyncContextManager[Any]:
    """One MCP session to the Datalayer MCP server, as this runtime's agent."""
    from mcp.client import Client  # noqa: PLC0415

    from agent_runtimes.mcp.auth.agent_key import (  # noqa: PLC0415
        AgentKeyAuth,
        sign_in_of_this_runtime,
    )
    from agent_runtimes.mcp.datalayer_gateway import gateway_url  # noqa: PLC0415
    from agent_runtimes.mcp.hosted_client import _signing  # noqa: PLC0415

    sign_in = sign_in_of_this_runtime()
    if sign_in is None:
        raise RuntimeError("This runtime runs no agent of the platform's.")
    return Client(
        gateway_url(),
        extensions=[events],
        auth=_signing(AgentKeyAuth(sign_in)),
        cache=None,
    )


class TeamEvents:
    """
    The reader of an agent team's events for this runtime's sessions.

    Parameters
    ----------
    opening : Callable
        What opens the MCP client that declares the events extension given
        (a test's stand-in); the Datalayer MCP server, signed in with this
        runtime's key, by default.
    held : Callable
        The sessions this runtime holds (a test's stand-in).
    sleep : Callable
        What waits (a test's stand-in).
    """

    def __init__(
        self,
        *,
        opening: Callable[[EventsClient], AbstractAsyncContextManager[Any]] = _opened,
        held: Callable[[], Sequence[Any]] = _held_sessions,
        sleep: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self._opening = opening
        self._held = held
        self._sleep = sleep
        #: Where each event's reading stands, kept across MCP sessions.
        self.cursors: Dict[str, str] = {}
        #: How many MCP sessions were opened.
        self.opened = 0
        #: The requests of the MCP session open now, or of the last one.
        self.requests: Mapping[str, int] = {}

    def _event(self, subscription: Subscription, occurrence: Occurrence) -> None:
        tell(
            occurrence.name,
            occurrence.data,
            event_id=occurrence.event_id,
            held=self._held,
        )

    def _gap(self, subscription: Subscription) -> None:
        tell(subscription.name, {}, gap=True, held=self._held)

    async def run(self) -> None:
        """
        Follow the events while this runtime holds a session, until cancelled.

        Nothing is asked of the server while no session is held. An MCP
        session that fails is opened again after a wait drawn at random,
        longer each time in a row.
        """
        failures = 0
        while True:
            if not self._held():
                await self._sleep(IDLE_SECONDS)
                continue
            try:
                ended = await self._followed()
                failures = 0
                if ended:
                    await self._sleep(ENDED_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - opened again, later
                failures += 1
                low, high = AGAIN_SECONDS
                factor = 2 ** min(failures - 1, 6)
                drawn = random.uniform(low * factor, high * factor)  # nosec B311 - spreads the retries
                wait = min(MAX_AGAIN_SECONDS, drawn)
                logger.info(
                    "The events of this runtime's teams are not read (%s): "
                    "again in %.0f s",
                    _why(error),
                    wait,
                )
                await self._sleep(wait)

    async def _followed(self) -> bool:
        """
        One MCP session, its streams open until no session is held.

        Returns
        -------
        bool
            Whether the server ended every subscription for good.
        """
        events = EventsClient(
            on_event=self._event, on_gap=self._gap, cursors=self.cursors
        )
        self.requests = events.requests
        self.opened += 1
        async with self._opening(events) as client:
            session = client.session
            delivery = await events.delivery(session)
            subscriptions = [
                Subscription(name) for name in FOLLOWED if name in delivery
            ]
            if not subscriptions:
                return True
            following = asyncio.ensure_future(
                events.follow(session, subscriptions, delivery=delivery)
            )
            try:
                while self._held() and not following.done():
                    await asyncio.wait({following}, timeout=IDLE_SECONDS)
                if following.done():
                    following.result()
                    return True
                return False
            finally:
                if not following.done():
                    following.cancel()
                    await asyncio.wait({following})


def _why(error: BaseException) -> str:
    """An error in a few words, through the groups it came in."""
    while getattr(error, "exceptions", None):
        error = getattr(error, "exceptions")[0]
    return cut(f"{type(error).__name__}: {error}", 200)


#: The reader of this process, and the task it runs in.
_RUNNING: Dict[str, Any] = {}


def start() -> bool:
    """
    Start reading this runtime's teams' events, once per process.

    Called as the runtime is given the proof of its launch, beside its
    agent's sign-in. Nothing is awaited and nothing is asked of the server
    until a session is held. Nothing happens on a runtime that runs no agent
    of the platform's, or outside an event loop.

    Returns
    -------
    bool
        Whether a reader runs after the call.
    """
    task = _RUNNING.get("task")
    try:
        if (
            task is not None
            and not task.done()
            and task.get_loop() is asyncio.get_running_loop()
        ):
            return True
        from agent_runtimes.mcp.auth.agent_key import (  # noqa: PLC0415
            sign_in_of_this_runtime,
        )

        if sign_in_of_this_runtime() is None:
            return False
        loop = asyncio.get_running_loop()
    except Exception as error:  # noqa: BLE001 - a runtime with no reader still serves
        logger.debug("The events of this runtime's teams are not read: %s", error)
        return False
    reader = TeamEvents()
    _RUNNING.update(reader=reader, task=loop.create_task(reader.run()))
    return True


def stop() -> None:
    """Stop the reader of this process (the runtime ends, or a test)."""
    task: Optional["asyncio.Task[None]"] = _RUNNING.pop("task", None)
    _RUNNING.pop("reader", None)
    if task is not None and not task.done():
        try:
            task.cancel()
        except RuntimeError:
            # Its loop is closed already: it runs no more.
            pass
