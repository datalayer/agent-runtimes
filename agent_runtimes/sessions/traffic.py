# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What reached a deployment's agent that no session event can say, counted
a minute at a time.

A session event (`sessions.events`) is taken by ai-agents only for a session
the Operator holds. Three things reach an agent without one:

- **a visitor's turn**: a session nobody's account holds — a signed-out
  visitor's at the agent's address, a messaging app's visitor who never
  linked, an embed's visitor — has no object of the Operator's;
- **a turn with no session at all**: a call of its MCP server, its REST API,
  its web page or an operation a person approved (`addresses.addressed`), an
  A2A task (`transports.a2a`), an ACP prompt (`routes.acp`);
- **how a caller said its task went** (``feedback.reported``): one of
  `events.FEEDBACK`, reported by a caller who said who they are, at most once
  for each call it was answered (`CREDITS` held at most), never by an
  anonymous caller (:class:`FeedbackRefused`) — nobody can paint an agent as
  failing.

Each is counted in this process, by the minute it happened, which way it came
(`events.VIAS`) and whose it was (`events.AUDIENCES`): ``visitor`` — nobody
whose identity this runtime verified — or ``signed_in``. Nothing else is kept
— no words, no caller, no address.

**What the caller came for** is counted where it is known with no classifier:
a call of the agent's MCP server, API or web page, or an operation a person
approved (`events.OPERATION_VIAS`), is the call of one operation of the
agent's own spec, and its row says which (``operation``, the ``operationId``).
Only a name of the spec is counted, at most `events.OPERATIONS_A_MINUTE` names
a minute; the turns of any further one, and of a name not written as
`events.OPERATION_PATTERN`, are counted under `events.OTHER_OPERATION`. A
turn of any other way is words: it carries no operation.

Once a minute, a few seconds into it (a delay of this runtime's own, up to
`FLUSH_JITTER_SECONDS`, so that the runtimes do not all send at once), the
minutes that are over are sent to ai-agents with the proof that this runtime
was launched for its deployment
(``POST {ai-agents}/api/ai-agents/v1/agents/internal/traffic/deployments/{uid}``,
`PATH`), as ``{minutes: [{minute, via, audience, operation?, turns, failed,
conversations, feedback: {worked, partly, failed}}]}``, at most
`events.MINUTE_ROWS_A_SEND` rows at once, the oldest first. A minute ai-agents
did not take is sent again with the next (at most `KEEP_MINUTES` are held);
one it refused (422) is dropped with a warning. However many visitors come, a
runtime sends one request a minute.

A report is counted on the way of the call it is about: the newest call this
runtime answered the caller that they have not reported on yet.

Counting never fails what it counts: `count_turn` logs and returns.

**Across replicas**: the counts, and the answers a caller may still report
on, are this process's alone. Two runtimes of one deployment each send their
own minutes, which ai-agents sums; but a caller's report reaching another
replica than the one that answered them is refused there (429), and a caller
answered by several replicas may report once for each answer on the replica
that gave it. Nothing is shared between replicas.

Nothing is counted on a runtime launched for no deployment (a machine's).
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from agent_runtimes.sessions.events import (
    AUDIENCES,
    FEEDBACK,
    MINUTE_ROWS_A_SEND,
    OPERATION_VIAS,
    OPERATIONS_A_MINUTE,
    OTHER_OPERATION,
    VIAS,
    operation_named,
)

logger = logging.getLogger(__name__)

#: Where ai-agents takes a deployment's minutes, under its URL.
PATH = "/api/ai-agents/v1/agents/internal/traffic/deployments/{deployment_uid}"

#: How often the minutes that are over are sent.
FLUSH_SECONDS = 60.0

#: How long after the minute a runtime sends at most: each runtime its own
#: delay, drawn once, so that ai-agents and Solr are not written by all at once.
FLUSH_JITTER_SECONDS = 20.0

#: How many minutes not yet taken are held at most: older ones are dropped.
KEEP_MINUTES = 60

#: How long a send may take.
TIMEOUT_SECONDS = 10.0

#: How many reports a caller may hold, one for each call answered them.
CREDITS = 5

#: How many callers' reports are held at most: the oldest forgotten first.
CALLERS = 10_000

VISITOR, SIGNED_IN = AUDIENCES

#: Who a session nobody's account holds was opened by: no object of the Operator's.
NOBODYS = ("visitor", "embed")

#: A transport standing in for the network (a test); ``None`` for httpx's own.
_TRANSPORT: Optional[Any] = None

#: Sends a deployment's minutes: ai-agents' status.
Sender = Callable[[str, List[Dict[str, Any]]], Awaitable[int]]

#: A row's key: its minute, its way, its audience and its operation (``""`` for none).
Key = Tuple[str, str, str, str]


class FeedbackRefused(Exception):
    """A report that is not taken: its status and why, in a sentence."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def use_traffic_transport(transport: Optional[Any]) -> None:
    """What the minutes are sent through: an ``httpx`` transport standing in
    for ai-agents in a test; ``None`` puts the network back.
    """
    global _TRANSPORT
    _TRANSPORT = transport


def _launched_for() -> str:
    from agent_runtimes.agents.principal import launched_for

    return launched_for()


def _minute(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")


def _empty() -> Dict[str, Any]:
    return {
        "turns": 0,
        "failed": 0,
        "conversations": 0,
        "feedback": {said: 0 for said in FEEDBACK},
    }


def nobodys(caller: Any) -> bool:
    """Whether a session opened by ``caller`` is nobody's account's: a
    visitor's or an embed's visitor's, which the Operator holds no object of.
    """
    return getattr(caller, "kind", "") in NOBODYS


def via_of_caller(caller: Any) -> str:
    """Which way the turns of a session opened by ``caller`` come: an embed's
    visitor by the embed, a messaging app's person or visitor by the host,
    the deployment's principal by a trigger, anybody else by the chat.
    """
    from agent_runtimes.agents.callers import is_host_visitor

    kind = getattr(caller, "kind", "")
    if kind == "embed":
        return "embed"
    if kind == "host" or is_host_visitor(caller):
        return "host"
    if kind == "principal":
        return "trigger"
    return "chat"


class TrafficCounter:
    """The minutes of one runtime, sent once a minute (`flush`)."""

    def __init__(
        self,
        send: Optional[Sender] = None,
        *,
        clock: Callable[[], float] = time.time,
        deployment: Optional[Callable[[], str]] = None,
        sends_itself: bool = True,
        jitter: Optional[float] = None,
    ) -> None:
        """``sends_itself``: whether a send is scheduled each minute something
        is counted; a test that sends by hand (`flush`) says no. ``jitter``:
        how long after the minute it sends, drawn once when not given.
        """
        self.send = send or ai_agents_sender
        self.sends_itself = sends_itself
        self.clock = clock
        self.deployment = deployment or _launched_for
        self.jitter = (
            random.uniform(0.0, FLUSH_JITTER_SECONDS)  # nosec B311 - spreads the sends
            if jitter is None
            else jitter
        )
        self.minutes: Dict[Key, Dict[str, Any]] = {}
        #: The operations each minute not yet over names (`OPERATIONS_A_MINUTE` at most).
        self.operations: Dict[str, set[str]] = {}
        #: For each caller, the ways of the calls answered them that they
        #: have not reported on yet, oldest first (`CREDITS` at most).
        self.credits: "OrderedDict[str, List[str]]" = OrderedDict()
        self._task: Optional["asyncio.Task[Any]"] = None

    # --- counting ----------------------------------------------------------------

    def _operation(self, minute: str, operation: str) -> str:
        """What ``operation`` is counted under this minute: itself, or
        `OTHER_OPERATION` for a name not written as one, or past the
        minute's `OPERATIONS_A_MINUTE`.
        """
        if not operation:
            return ""
        if operation == OTHER_OPERATION or not operation_named(operation):
            return OTHER_OPERATION
        named = self.operations.setdefault(minute, set())
        if operation in named:
            return operation
        if len(named) >= OPERATIONS_A_MINUTE:
            return OTHER_OPERATION
        named.add(operation)
        return operation

    def _bucket(
        self, via: str, audience: str, operation: str = ""
    ) -> Optional[Dict[str, Any]]:
        if via not in VIAS:
            raise ValueError(
                f"There is no way {via!r} a turn comes: one of {', '.join(VIAS)}."
            )
        if audience not in AUDIENCES:
            raise ValueError(
                f"A turn is of one of {', '.join(AUDIENCES)}; not {audience!r}."
            )
        if operation and via not in OPERATION_VIAS:
            raise ValueError(
                f"Only a turn that came by {', '.join(OPERATION_VIAS)} is an operation's; not one by {via}."
            )
        if not self.deployment():
            return None
        minute = _minute(self.clock())
        key = (minute, via, audience, self._operation(minute, operation))
        bucket = self.minutes.get(key)
        if bucket is None:
            bucket = self.minutes[key] = _empty()
        self._schedule()
        return bucket

    def turn(
        self,
        via: str,
        audience: str,
        *,
        failed: bool = False,
        opened: bool = False,
        operation: str = "",
    ) -> None:
        """One turn that came ``via``, of ``audience``: answered, or ``failed``;
        ``opened`` when it is the first of a visitor's conversation;
        ``operation`` the operation of the agent's spec it called, for a way
        of `OPERATION_VIAS` — the caller of this method gives a name of the
        spec only, never one a caller of the agent wrote.
        """
        bucket = self._bucket(via, audience, operation)
        if bucket is None:
            return
        bucket["failed" if failed else "turns"] += 1
        if opened:
            bucket["conversations"] += 1

    def answered(self, caller: str, via: str) -> None:
        """A call that came ``via`` answered ``caller`` (who said who they
        are): one report more they may make, on that way, `CREDITS` at most.
        """
        if not caller:
            return
        if via not in VIAS:
            raise ValueError(
                f"There is no way {via!r} a turn comes: one of {', '.join(VIAS)}."
            )
        held = self.credits.setdefault(caller, [])
        held.append(via)
        del held[:-CREDITS]
        self.credits.move_to_end(caller)
        while len(self.credits) > CALLERS:
            self.credits.popitem(last=False)

    def report(self, caller: str, said: str) -> None:
        """``caller`` says how its task went (``feedback.reported``): counted
        on the way of the newest call answered them not yet reported on.

        Raises
        ------
        FeedbackRefused
            422 for a word that is none of `FEEDBACK`; 403 for an anonymous
            caller; 429 for a caller with no call answered left to report on.
        """
        if said not in FEEDBACK:
            raise FeedbackRefused(
                422, f"How it went is one of {', '.join(FEEDBACK)}; not {said!r}."
            )
        if not caller:
            raise FeedbackRefused(
                403,
                "Only a caller who said who they are may report how it went: an anonymous report is not taken.",
            )
        held = self.credits.get(caller)
        if not held:
            raise FeedbackRefused(
                429,
                "There is no answer of this agent to you left to report on: report once for each call it answered.",
            )
        via = held.pop()
        bucket = self._bucket(via, SIGNED_IN)
        if bucket is not None:
            bucket["feedback"][said] += 1

    # --- sending -----------------------------------------------------------------

    def due(self) -> List[Dict[str, Any]]:
        """The minutes that are over, taken out to be sent, oldest first, at
        most `MINUTE_ROWS_A_SEND` rows (the rest wait for the next send);
        those older than `KEEP_MINUTES` dropped.
        """
        now = self.clock()
        current = _minute(now)
        oldest = _minute(now - KEEP_MINUTES * 60)
        for minute in [minute for minute in self.operations if minute < current]:
            del self.operations[minute]
        rows: List[Dict[str, Any]] = []
        for key in sorted(self.minutes):
            minute, via, audience, operation = key
            if minute >= current:
                continue
            if minute < oldest:
                del self.minutes[key]
                continue
            if len(rows) >= MINUTE_ROWS_A_SEND:
                break
            counts = self.minutes.pop(key)
            row: Dict[str, Any] = {"minute": minute, "via": via, "audience": audience}
            if operation:
                row["operation"] = operation
            rows.append({**row, **counts})
        return rows

    def _held_again(self, rows: List[Dict[str, Any]]) -> None:
        """Hold the minutes not taken, to be sent with the next."""
        for row in rows:
            key = (
                row["minute"],
                row["via"],
                row["audience"],
                str(row.get("operation") or ""),
            )
            bucket = self.minutes.setdefault(key, _empty())
            for name in ("turns", "failed", "conversations"):
                bucket[name] += int(row.get(name) or 0)
            for said in FEEDBACK:
                bucket["feedback"][said] += int(
                    (row.get("feedback") or {}).get(said) or 0
                )

    async def flush(self) -> int:
        """Send the minutes that are over: how many rows ai-agents took."""
        rows = self.due()
        deployment = self.deployment()
        if not rows or not deployment:
            return 0
        try:
            status = await self.send(deployment, rows)
        except Exception as error:  # noqa: BLE001 - said, held for the next minute
            logger.warning(
                "The traffic of %d minutes was not sent: %s", len(rows), error
            )
            self._held_again(rows)
            return 0
        if 200 <= status < 300:
            return len(rows)
        if status == 422:
            logger.warning(
                "ai-agents refused the traffic of %d minutes (422): dropped.", len(rows)
            )
            return 0
        logger.warning(
            "ai-agents did not take the traffic of %d minutes (%s).", len(rows), status
        )
        self._held_again(rows)
        return 0

    def _schedule(self) -> None:
        """A send at the next minute, when none is on its way."""
        if not self.sends_itself:
            return
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = loop.create_task(self._every_minute())

    def until_next_send(self) -> float:
        """How long until this runtime's next send: the next minute, a
        second, and its own delay (`jitter`).
        """
        return FLUSH_SECONDS - (self.clock() % 60.0) + 1.0 + self.jitter

    async def _every_minute(self) -> None:
        while self.minutes:
            await asyncio.sleep(self.until_next_send())
            await self.flush()


async def ai_agents_sender(deployment: str, minutes: List[Dict[str, Any]]) -> int:
    """Send a deployment's minutes to the ai-agents this runtime's proof was
    given by, with the proof: ai-agents' status.
    """
    import httpx

    from agent_runtimes.agents.principal import (
        _asked_with_proof,
        launched_ai_agents_url,
    )

    url = launched_ai_agents_url().rstrip("/")
    if not url:
        raise RuntimeError("this runtime knows no ai-agents to send them to")
    async with httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, transport=_TRANSPORT
    ) as client:
        answer = await _asked_with_proof(
            deployment,
            url,
            lambda proved: client.post(
                url + PATH.format(deployment_uid=deployment),
                json={"minutes": minutes},
                headers=proved,
            ),
        )
    return int(answer.status_code)


_COUNTER = TrafficCounter()


def traffic() -> TrafficCounter:
    """Return this runtime's counter."""
    return _COUNTER


def use_counter(counter: TrafficCounter) -> TrafficCounter:
    """Count with ``counter`` from now (a test): the one it replaces."""
    global _COUNTER
    before, _COUNTER = _COUNTER, counter
    return before


def count_turn(
    via: str,
    audience: str,
    *,
    failed: bool = False,
    opened: bool = False,
    operation: str = "",
) -> None:
    """One turn, counted on this runtime's counter (`TrafficCounter.turn`).

    Never raises: what is counted — a turn, a call, a task — goes on whatever
    becomes of its count, which is said in the log and left.
    """
    try:
        _COUNTER.turn(via, audience, failed=failed, opened=opened, operation=operation)
    except Exception as error:  # noqa: BLE001 - counting never fails a request
        logger.warning("A turn by %r was not counted: %s", via, error)


__all__ = [
    "CALLERS",
    "CREDITS",
    "FLUSH_JITTER_SECONDS",
    "FLUSH_SECONDS",
    "FeedbackRefused",
    "KEEP_MINUTES",
    "NOBODYS",
    "PATH",
    "SIGNED_IN",
    "TrafficCounter",
    "VISITOR",
    "ai_agents_sender",
    "count_turn",
    "nobodys",
    "traffic",
    "use_counter",
    "use_traffic_transport",
    "via_of_caller",
]
