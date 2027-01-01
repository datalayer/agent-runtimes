# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What each session did so far: what the limits and the rules in time of every level read.

Kept for the life of the session, by agent: an agent made again while a
session runs, or a native agent's session opened again, goes on from it. It
is counters, the soft limits a person said yes to, the labels of its context,
and the session's events. None of it starts again from nothing:

- **the counters, the yeses and the labels** (about two kilobytes) stay until
  the session ends or is deleted (:meth:`SessionUses.forget`). They go with
  the session's details when it is paused, and are given back when it is
  resumed, here or on another runtime (:meth:`SessionUses.carried`,
  :meth:`SessionUses.restore`);
- **the events** are the `SESSIONS_HELD` latest sessions'. One session's are
  bounded by the Shield's ``EventLog``: 10,000 events, each call's arguments
  and result at most 4,096 characters, or their digest. A session whose
  events are let go, or that is resumed, is refused by the rules in time that
  read back to then, in the Shield's sentence, until their window has passed.

Finding a session's costs the same however many are kept, and asks nothing.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Mapping, Optional, Set, Tuple

from agent_shield.aarm.context import BUILT_IN_LABELS
from agent_shield.aarm.mediator import _STRICTNESS, Mediator
from agent_shield.policy.decide import LimitState
from agent_shield.policy.temporal import EventLog

__all__ = [
    "OUTSIDE_HELD",
    "SESSIONS_HELD",
    "BudgetState",
    "SessionUse",
    "SessionUses",
    "counted_by",
    "decided_on_claims",
    "session_uses",
]

#: How many sessions keep their events and their mediator: the latest used.
#: More than a runtime holds open (``routes.agentspecs.SESSIONS_HELD``).
SESSIONS_HELD = 1024
#: How many runs outside a session an agent counts: nothing says when one ends.
OUTSIDE_HELD = 4096

#: The labels the Shield itself gives for what a session did, beside
#: ``BUILT_IN_LABELS``. A host's own can open something (``confirmed:<what>``).
_DID = ("did:", "tool:")

#: The counters a session carries when it is paused; a terminal does not outlive it.
_COUNTERS = ("tool_calls", "bytes_written", "model_tokens", "spend")


@dataclass
class BudgetState:
    """What one session's model requests spent, and what the last one cost."""

    limits: LimitState = field(default_factory=LimitState)
    last_tokens: int = 0
    last_credits: int = 0
    #: USD not yet counted as a whole credit.
    usd_pending: float = 0.0
    #: The model whose price is unknown, when one was met; "" otherwise.
    unpriced: str = ""
    #: What each run of the session counted so far, by run id: reconciled
    #: against the run's own usage when it ends.
    counted_in_run: Dict[str, int] = field(default_factory=dict)


@dataclass
class SessionUse:
    """What one agent did in one session."""

    limits: LimitState = field(default_factory=LimitState)
    """The counters, and in ``soft_asked`` the limits a person said yes to
    (``levels.soft_limits_crossed`` names them)."""

    history: EventLog = field(default_factory=EventLog)
    labels: Set[str] = field(default_factory=set)
    claimed: Set[str] = field(default_factory=set)
    """The labels an imported file says it has: they make a decision stricter,
    never looser (:func:`decided_on_claims`)."""

    model: BudgetState = field(init=False)
    mediator: Optional[Tuple[Any, Any]] = None
    """The session's mediator, and who made it (``aarm.SessionMediators``)."""

    def __post_init__(self) -> None:
        """Count the model's requests in the same counters."""
        self.model = BudgetState(limits=self.limits)

    def until(self) -> Optional[datetime]:
        """The moment of its latest event, held or let go; ``None`` while it did nothing."""
        return self.history.events[-1].at if self.history.events else self.history.lost

    def let_events_go(self, until: Optional[datetime] = None) -> None:
        """Hold no event up to ``until``, its latest unsaid: rules in time that read back to it refuse."""
        lost = until or self.until()
        self.history = EventLog()
        self.history.lost = lost
        self.mediator = None

    def as_value(self) -> Dict[str, Any]:
        """Give what it carries when its session is paused; ``{}`` for nothing done."""
        until = self.until()
        found = {
            **{name: getattr(self.limits, name) for name in _COUNTERS},
            "asked": sorted(list(each) for each in self.limits.soft_asked),
            "labels": sorted(self.labels),
            "claimed": sorted(self.claimed - self.labels),
            "last_tokens": self.model.last_tokens,
            "last_credits": self.model.last_credits,
            "usd_pending": self.model.usd_pending,
            "unpriced": self.model.unpriced,
            "until": until.isoformat() if until is not None else "",
        }
        return {name: value for name, value in found.items() if value}

    def take(self, value: Mapping[str, Any]) -> None:
        """Take what a session carried: never less than what is known of it here."""
        for name in _COUNTERS:
            known = getattr(self.limits, name)
            setattr(self.limits, name, max(known, int(value.get(name) or 0)))
        self.limits.soft_asked.update(
            (str(document), str(name)) for document, name in value.get("asked") or ()
        )
        self.labels.update(str(label) for label in value.get("labels") or ())
        self.claimed.update(str(label) for label in value.get("claimed") or ())
        model = self.model
        model.last_tokens = max(model.last_tokens, int(value.get("last_tokens") or 0))
        model.last_credits = max(
            model.last_credits, int(value.get("last_credits") or 0)
        )
        model.usd_pending = max(
            model.usd_pending, float(value.get("usd_pending") or 0.0)
        )
        model.unpriced = model.unpriced or str(value.get("unpriced") or "")
        if value.get("until"):
            until, known = datetime.fromisoformat(str(value["until"])), self.until()
            if known is None or known < until:
                self.let_events_go(until)


class SessionUses:
    """What every session did, by session then by agent.

    Parameters
    ----------
    held : int, optional
        How many sessions are known at most: past it, the one used the
        longest ago is forgotten. For what nothing tells the end of, as a run
        outside a session. Without it each is known until it is forgotten by
        name.
    """

    def __init__(self, held: Optional[int] = None) -> None:
        self._held = held
        self._uses: Dict[str, Dict[str, SessionUse]] = {}
        #: Those with their events, the latest used last.
        self._whole: "OrderedDict[Tuple[str, str], SessionUse]" = OrderedDict()

    def __contains__(self, session: str) -> bool:
        """Whether anything is known of a session."""
        return session in self._uses

    def of(self, session: str, agent: str = "") -> SessionUse:
        """What an agent did in a session so far."""
        agents = self._uses.setdefault(session, {})
        if self._held is not None:
            # The latest used last.
            self._uses[session] = self._uses.pop(session)
            while len(self._uses) > self._held:
                self.forget(next(iter(self._uses)))
        use = agents.get(agent)
        if use is None:
            use = agents[agent] = SessionUse()
        self._whole[(session, agent)] = use
        self._whole.move_to_end((session, agent))
        while len(self._whole) > SESSIONS_HELD:
            self._whole.popitem(last=False)[1].let_events_go()
        return use

    def forget(self, session: str) -> None:
        """Keep nothing of a session: it ended, or was deleted."""
        for agent in self._uses.pop(session, {}):
            self._whole.pop((session, agent), None)

    def clear(self) -> None:
        """Keep nothing of any session (a test)."""
        self._uses.clear()
        self._whole.clear()

    def carried(self, session: str, agent: str) -> Dict[str, Any]:
        """Give what a session carries when it is paused, by agent; the session's own ``agent`` is ``""``."""
        found = {
            "" if name == agent else name: use.as_value()
            for name, use in self._uses.get(session, {}).items()
        }
        return {name: value for name, value in found.items() if value}

    def restore(
        self, session: str, agent: str, carried: Mapping[str, Mapping[str, Any]]
    ) -> None:
        """Give a session resumed what it carried; ``agent`` is its own agent here."""
        for name, value in carried.items():
            self.of(session, name or agent).take(value)


#: The most dollars counted toward a credit a session carries: a file that says more, or no number, says nothing.
_USD_HELD = 1_000_000


def _counted(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    found: Dict[str, Any] = {
        name: value[name]
        for name in (*_COUNTERS, "last_tokens", "last_credits")
        if type(value.get(name)) is int and value[name] > 0
    }
    pending = value.get("usd_pending")
    if (
        isinstance(pending, (int, float))
        and not isinstance(pending, bool)
        and 0 < pending < _USD_HELD
    ):
        found["usd_pending"] = pending
    did = {
        label
        for name in ("labels", "claimed")
        if isinstance(value.get(name), (list, tuple))
        for label in value[name]
        if isinstance(label, str)
        and (label in BUILT_IN_LABELS or label.startswith(_DID))
    }
    if did:
        found["claimed"] = sorted(did)
    try:
        until = datetime.fromisoformat(str(value.get("until") or ""))
    except ValueError:
        return found
    if until.tzinfo is not None:
        found["until"] = until.isoformat()
    return found


def counted_by(carried: Any) -> Dict[str, Any]:
    """What a session carried, of an export: its counts and what it did, never a yes.

    An export is a file its person can write, and the token a whole runtime's
    are imported with is one the agent's own code can read. The counters and the
    moment of the latest event are taken. The labels of what the session did
    are taken as said, not as done (``SessionUse.claimed``). A yes to a soft limit, and a label that stands for one
    (``confirmed:<what>``), are not: the person is asked again.
    """
    if not isinstance(carried, Mapping):
        return {}
    found = {str(agent): _counted(value) for agent, value in carried.items()}
    return {agent: value for agent, value in found.items() if value}


def decided_on_claims(mediator: Mediator, use: SessionUse) -> None:
    """Have a mediator decide on a session's claimed labels too, where they are stricter.

    A context rule may allow something after a label (``did:test`` before a
    deploy). What an imported file claims is no proof of it: the documents
    answer once on what the session did here, once with the claims beside it,
    and the stricter answer stands. Asked again of a mediator, it reads the
    ``use`` given last.
    """
    held = mediator.__dict__.setdefault("_claims_of", {})
    wrapped = bool(held)
    held["use"] = use
    if wrapped:
        return
    answered = mediator._answered

    def stricter(*asked: Any) -> Any:
        proven = answered(*asked)
        claimed = held["use"].claimed - held["use"].labels
        if not claimed:
            return proven
        context = mediator.context
        labels = context.labels
        context.labels = labels | claimed
        try:
            said = answered(*asked)
        finally:
            context.labels = labels
        return said if _STRICTNESS[said.answer] > _STRICTNESS[proven.answer] else proven

    mediator._answered = stricter


_USES = SessionUses()


def session_uses() -> SessionUses:
    """What the sessions of this runtime did."""
    return _USES
