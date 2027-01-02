# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The record of an agent: what the runtime saw it do in each session.

A session starting, each tool call, the rule that decided it, each check
that did not let it pass, the answer: each is an entry of the session's
record, kept in this process for the session's life — what an agent's code
reads back (``host.recorder.entries``), what a test grades, what the
terminal shows — and written nowhere else. A session's conversation is not
the record's: it is the session's `Conversation`, kept by the agent's
sessions capability (:mod:`agent_runtimes.sessions`). Only what the agent's
`record.include` names is kept.

A session run to test the agent (the Evals engine's runs) says so:
the instance names its `purpose`, `test`, and the launch that ran it, and
both are sent with its entries, so that ai-agents reads tests apart from
real use. A session that names no purpose is real use. A test's session
keeps every entry, whatever `record.include` says: the engine grades the
test on it.

A session nobody opened says what woke it: the instance, or the
host that ran it, names `woken_by` — ``{"kind": "schedule", ...}`` with the
schedule's details — and it is sent with the entries and written on the
session's first one. A session a person opened names nothing.

Who opened a session is sent with its entries (``opened_by``):
the uid of the person the runtime verified, its owner or anybody it is shown
to — what they export and delete their own conversations by. A session
nobody opened, or opened by somebody nobody knows (an embed's visitor, a
visitor not signed in), names nobody.

A session is a conversation when the run names one, a run otherwise. The
record is kept as each run ends; keeping it never fails the run.

What a person says of a conversation — a thumb up or down, and a comment
— is a ``feedback`` entry of that session, written by the recorder that
recorded it (`recorder_of`); only when the agent's ``record.include`` names
``feedback``.

What its code names a conversation — its title, tags and metadata
(``session.title``, ``session.tags``, ``session.metadata``) — is
a ``thread`` entry of that session, always kept.

What was said — each turn of a conversation, what the person asked and what
it answered — is kept as a ``turn`` entry, under ``conversations``, the
item of ``record.include`` that names it.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    AsyncIterable,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Set,
    Tuple,
)

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ToolRetryError
from pydantic_ai.messages import (
    AgentStreamEvent,
    FinalResultEvent,
    ModelRequest,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.agents.loading import agent_id_of

# Said from a module that imports nothing, for the CLI's session commands.
from agent_runtimes.agents.session_kinds import (
    RUNTIME_AGENT_PREFIX,
    agentspec_uid_of_runtime_agent,
    session_kind,
)
from agent_runtimes.guardrails.credentials import cut, redacted
from agent_runtimes.guardrails.new_input import as_given, input_checks_in, new_text
from agent_runtimes.mcp.displays import mcp_server_of
from agent_runtimes.sessions.stopped import Stopped, stopped_of, what_is_kept
from agent_runtimes.types import AgentSpec

logger = logging.getLogger(__name__)

#: What each kind of entry is kept under, in `record.include`.
INCLUDED_BY = {
    "tool_call": "actions",
    "decision": "decisions",
    "check": "checks",
    "approval": "approvals",
    "output": "outputs",
    "feedback": "feedback",
    "turn": "conversations",
    # What the agent did, step by step: with its actions.
    "step": "actions",
    # A harness's edits whole, and its terminals' output:
    # each is a hash and a size, or a command and an exit, unless named.
    "diff": "diffs",
    "terminal": "terminals",
    # What the person said, as sound, with their consent: kept by
    # ai-agents in its object store, the record pointing at it.
    "audio": "audio",
    # A file given to the conversation or produced by it: its name,
    # size, digest and place in the sandbox — never its bytes.
    "file": "conversations",
}

#: The session's own entries: its state — `session` (opened, or opened again
#: on a resume: `open`), `paused`, `ended` — and what was done to it as a
#: session: `swapped`, `forked`, `imported`, `exported`, `titled`. Kept
#: whatever `record.include` says.
SESSION_KINDS = (
    "paused",
    "ended",
    "swapped",
    "forked",
    "imported",
    "exported",
    "titled",
)

#: A session's state: `open` (a turn may run) or `paused` (nothing runs
#: until it is resumed). An ended session is deleted, and has none.
SESSION_STATES = ("open", "paused")

#: What a session is of: an ``agent`` (an agent spec saved in the space, deployed or in a
#: Preview, named by its uid), or a ``runtime-agent`` (an agent made in the
#: runtime without one, run as the person with their own token, no Preview).
SESSION_KINDS_OF = ("agent", "runtime-agent")


#: Kept whatever `record.include` says: a session's start, a run's start
#: (what Activity reads as in progress), what its channels were
#: sent, and that it asked the person and waits (`asked`, what
#: ai-agents tells them of).
ALWAYS_KEPT = frozenset(
    {
        "session",
        "run",
        "notification",
        "thread",
        "asked",
        "rule",
        # The mediator's signed receipt of each decision (AARM): the evidence
        # of what was decided, kept whatever the record includes.
        "receipt",
        *SESSION_KINDS,
    }
)

#: How a run ended, in the `output` entry that ends it (`AgentRecorder.ended`):
#: it answered, it stopped (a rule, a check, an error), or its client went
#: before the answer.
RUN_ENDS = ("answered", "stopped", "gone")

#: What a person's answer is said as, in an approval entry.
ANSWERS = {
    "approved": "approved",
    "declined": "declined",
    "unanswered": "not answered in time",
}

#: What a decision is said as when its call is refused with nobody asked.
REFUSED = "refused"

#: Why such a call was refused, in the entry's summary.
REFUSALS = {"space_not_granted": "not granted to write that Space"}

#: The session the current run belongs to.
_SESSION: contextvars.ContextVar[str] = contextvars.ContextVar(
    "agent_app_session", default=""
)

#: The recorder of each session this runtime recorded, by session.
_RECORDERS: Dict[str, "AgentRecorder"] = {}

#: The recorder of each agent's agent on this runtime, by agent id: the
#: one the session API writes a session's start to.
_AGENT_RECORDERS: Dict[str, "AgentRecorder"] = {}

#: The most entries a session's record keeps in the process: the oldest go
#: first past it.
KEPT_LIMIT = 5000


#: The longest comment kept with a thumb.
COMMENT_LIMIT = 2000

#: The longest question, and the longest answer, a turn keeps.
TURN_LIMIT = 4000


#: The platform invocation the current run answers, when a platform calls the
#: runtime once per turn (AgentCore's ``POST /invocations``): ``{target,
#: started_at, started, microvm_started_at}``, set by the target for the time
#: of the call (`invoked`). ``None`` on every other runtime.
_INVOCATION: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "agent_app_invocation", default=None
)


def _iso(moment: float) -> str:
    """A UTC instant as the record writes one (``…Z``)."""
    return (
        datetime.fromtimestamp(moment, timezone.utc).isoformat().replace("+00:00", "Z")
    )


@contextmanager
def invoked(
    target: str, started: float, microvm_started: Optional[float] = None
) -> Iterator[None]:
    """Hold, for the time of a platform's invocation, when it arrived.

    The run's ``output`` entry then carries an ``invocation`` payload
    (`invocation_of`): what the platform's invocation of the turn lasted,
    measured, never estimated.

    Parameters
    ----------
    target : str
        The platform that invoked the runtime (``agentcore``).
    started : float
        When the invocation arrived, a ``time.time()``.
    microvm_started : float, optional
        When the process that answers it started, a ``time.time()``.
    """
    held = _INVOCATION.set(
        {
            "target": target,
            "started": float(started),
            "started_at": _iso(started),
            **(
                {"microvm_started_at": _iso(microvm_started)}
                if microvm_started is not None
                else {}
            ),
        }
    )
    try:
        yield
    finally:
        _INVOCATION.reset(held)


def invocation_of(ended: float) -> Optional[Dict[str, Any]]:
    """The invocation the current run answers, as its ``output`` entry carries it.

    ``{target, started_at, ended_at, seconds, microvm_started_at?}``: the
    invocation's wall time, from its arrival to the run's end (``seconds``),
    and when the process answering it started. ``None`` outside an invocation.
    """
    held = _INVOCATION.get()
    if held is None:
        return None
    said = {k: v for k, v in held.items() if k != "started"}
    said["ended_at"] = _iso(ended)
    said["seconds"] = round(max(0.0, ended - held["started"]), 3)
    return said


def current_session() -> str:
    """The session the current run belongs to, or ``""``."""
    return _SESSION.get()


def recorder_of(session: str) -> Optional["AgentRecorder"]:
    """The recorder that recorded a session on this runtime, or None."""
    return _RECORDERS.get(session)


def keep_agent_recorder(agent_id: str, recorder: Optional["AgentRecorder"]) -> None:
    """Keep the recorder the agent an agent extends was made with; ``None`` forgets it."""
    if recorder is None:
        _AGENT_RECORDERS.pop(agent_id, None)
    else:
        _AGENT_RECORDERS[agent_id] = recorder


def agent_recorder(agent_id: str) -> Optional["AgentRecorder"]:
    """The recorder of the agent an agent extends on this runtime, or None."""
    return _AGENT_RECORDERS.get(agent_id)


def kept_of(app: AgentSpec) -> Any:
    """What the record keeps and for how long: as `record` says, or as the
    Track the agent names under `checks` says.

    Read from agentspecs (`kept_record`), not from the generated
    `retention_days`, which is a plain field there and says a year whatever
    `keep_for` says.
    """
    from agentspecs.agents import kept_record

    return kept_record(
        app.record.keep_for,
        list(app.record.include),
        app.checks.track,
    )


def keep_days_of(app: AgentSpec) -> int:
    """How many days the record is kept: `record.keep_for`, or its Track's retention."""
    return int(kept_of(app).days)


def _trace_id() -> str:
    """The current run's trace ID, the correlation ID its calls carry to the
    gateway; ``""`` without a trace, never one made up.
    """
    from agent_runtimes.mcp.tracing import trace_headers
    from agent_runtimes.orchestration.adapter import trace_id_of

    trace_id = trace_id_of(trace_headers().get("traceparent"))
    return trace_id if trace_id and trace_id.strip("0") else ""


def _short(value: Any, limit: int = 500) -> str:
    return cut(str(value), limit)


def token_for(deployment_uid: str) -> Tuple[Optional[str], str]:
    """The token an agent's runtime acts on the platform with, or why there is none.

    A deployment's is its agent's principal's, and nobody
    else's; anything else — a Preview, a test — writes as the person whose
    request it is, else as the runtime's own token.
    """
    deployment = deployment_uid.strip()
    if deployment:
        from agent_runtimes.agents.principal import (
            principal_token,
            principal_token_refusal,
        )

        token = principal_token(deployment)
        if not token:
            return None, str(principal_token_refusal(deployment))
        return token, ""
    try:
        from agent_runtimes.context.identities import get_request_user_jwt

        token = get_request_user_jwt()
    except Exception:  # noqa: BLE001 - no request context: the runtime's token
        token = None
    token = token or os.environ.get("DATALAYER_USER_TOKEN")
    return (token, "") if token else (None, "no token.")


#: The user's own token during a Preview's run, whose request token is
#: theirs narrowed to the Spaces its agent is granted.
_PERSONS_OWN: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "agent_preview_persons_own_token", default=None
)


@contextmanager
def persons_own_token(token: Optional[str]) -> Iterator[None]:
    """Keep the person's own token beside a Preview's narrowed one, for one run."""
    held = _PERSONS_OWN.set(token or None)
    try:
        yield
    finally:
        _PERSONS_OWN.reset(held)


def own_token_for(deployment_uid: str) -> Tuple[Optional[str], str]:
    """The token for what the runtime does for a person that reaches no Space
    — an agent's documents: `token_for`, but in a Preview's run the
    person's own, not the one narrowed to its Space grants.
    """
    own = _PERSONS_OWN.get()
    if own and not deployment_uid.strip():
        return own, ""
    return token_for(deployment_uid)


def runtime_runs_on() -> Dict[str, Any]:
    """Where a session of this runtime runs: ``{kind: runtime, uid}``,
    the runtime's uid as the platform names it (``DATALAYER_RUNTIME_ID``),
    ``local`` for a runtime started by hand; on Amazon Bedrock AgentCore,
    ``{kind: agentcore, arn}``, the agent runtime it was told it is
    (``AGENTCORE_RUNTIME_ARN``).
    """
    from agent_runtimes.agentcore.settings import is_agentcore_target

    arn = (os.environ.get("AGENTCORE_RUNTIME_ARN") or "").strip()
    if arn and is_agentcore_target():
        return {"kind": "agentcore", "arn": arn}
    return {
        "kind": "runtime",
        "uid": (os.environ.get("DATALAYER_RUNTIME_ID") or "").strip() or "local",
    }


def session_facts(facts: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The session's shape on its ``session`` entry, every key said:
    ``agent``, ``harness``, ``runs_on``, ``title``.
    """
    given = dict(facts or {})
    return {
        "agent": str(given.get("agent") or ""),
        "harness": given.get("harness") or None,
        "runs_on": dict(given.get("runs_on") or runtime_runs_on()),
        "title": str(given.get("title") or "")[:200],
    }


@dataclass
class AgentRecorder:
    """The entries of an agent's sessions, kept until they are sent."""

    app: AgentSpec
    #: The agent as the platform knows it (its `app` item); its id otherwise.
    agentspec_uid: str = ""
    deployment_uid: str = ""
    version: int = 0
    #: `test` when the session is run to test the agent; real use otherwise.
    purpose: str = ""
    #: The launch that ran it, for a test.
    launch_uid: str = ""
    #: What woke its sessions, when nobody opened them: ``{"kind": "schedule", ...}``.
    woken_by: Dict[str, Any] = field(default_factory=dict)
    #: The agent only visitors without an account talk to, on the runtime its
    #: deployment is kept on: nothing of it is kept, as on theirs.
    visitors: bool = False
    #: The entries kept, by session, each with its body's facts — ``session_uid``,
    #: ``opened_by``, ``woken_by`` — beside its ``kind``, ``summary`` and ``payload``.
    kept_entries: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)

    _pending: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict, init=False)
    _started: Set[str] = field(default_factory=set, init=False)
    _woken: Dict[str, Dict[str, Any]] = field(default_factory=dict, init=False)
    _opened: Dict[str, str] = field(default_factory=dict, init=False)
    _opener_names: Dict[str, str] = field(default_factory=dict, init=False)
    _signed: Dict[str, Dict[str, Any]] = field(default_factory=dict, init=False)
    _turns: Dict[str, int] = field(default_factory=dict, init=False)
    #: What the rules last decided of each tool, by the name it was called by:
    #: ``{decision, because, refused}``, read once by the call's event (`tool_called`).
    _decided: Dict[str, Dict[str, str]] = field(default_factory=dict, init=False)

    @property
    def entries(self) -> List[Dict[str, Any]]:
        """Every entry kept, in order, each with its body's facts —
        ``session_uid``, ``opened_by``, ``woken_by`` — beside its ``kind``,
        ``summary`` and ``payload``.
        """
        return [entry for kept in self.kept_entries.values() for entry in kept]

    def entries_of(self, session: str) -> List[Dict[str, Any]]:
        """The entries kept of one session, in order."""
        return list(self.kept_entries.get(session) or [])

    def kept(self, kind: str) -> bool:
        # Nothing is kept of a conversation without an account.
        if self.visitors:
            return False
        # What a channel was sent, or why it was not, is always kept: a
        # notification that reached nobody is never silent.
        if kind in ALWAYS_KEPT:
            return True
        # A test's session keeps everything: its record is what the test is
        # graded on — the tools it called, its rules' decisions, its checks
        # — and it is nobody's conversation, read apart.
        if self.purpose == "test":
            return True
        return INCLUDED_BY.get(kind) in kept_of(self.app).include

    def add(
        self, kind: str, summary: str, payload: Optional[Dict[str, Any]] = None
    ) -> None:
        if not self.kept(kind):
            return
        self._append(kind, summary, payload)

    def calling(self, call_id: str, tool: str, server: str) -> None:
        """A call about to run: its id, its tool and the MCP server it goes
        to (``""`` for the agent's own tool). The record keeps the call when
        it has ended, ran or failed (a ``tool_call`` entry); a stage's
        recorder opens it here, so a call that never ends is still seen.
        """

    def _append(
        self, kind: str, summary: str, payload: Optional[Dict[str, Any]] = None
    ) -> None:
        session = _SESSION.get()
        if not session:
            return
        # Nothing kept holds a credential, whoever wrote the entry.
        self._pending.setdefault(session, []).append(
            {
                "kind": kind,
                "summary": cut(summary, 2000),
                "payload": redacted(payload or {}),
            }
        )

    def opened(self, session: str, person_uid: str, name: str = "") -> None:
        """Say which person opened ``session``, and their name when
        it is known; ``""`` for nobody known.
        """
        if person_uid:
            self._opened[session] = person_uid
        else:
            self._opened.pop(session, None)
        if person_uid and name:
            self._opener_names[session] = name
        else:
            self._opener_names.pop(session, None)

    def opener(self, session: str) -> str:
        """The person who opened ``session``, or ``""``."""
        return self._opened.get(session, "")

    def signed(self, session: str, user: Optional[Dict[str, Any]]) -> None:
        """Say which user the host's server signed for ``session``; ``None`` for none."""
        if user:
            self._signed[session] = dict(user)
        else:
            self._signed.pop(session, None)

    def signed_user(self, session: str) -> Dict[str, Any]:
        """The user the host's server signed for ``session`` — ``{sub, name}`` — or ``{}``."""
        return dict(self._signed.get(session) or {})

    def acts_for(self, session: str) -> str:
        """The name of the person it acts for in ``session``: the
        user the host's server signed, else who opened it; ``""`` when no name
        is known — never a uid.
        """
        signed = str((self._signed.get(session) or {}).get("name") or "").strip()
        return signed or self._opener_names.get(session, "")

    def woken(self, session: str) -> Dict[str, Any]:
        """What woke a session: its own, or every session's; empty when a person opened it."""
        return self._woken.get(session) or self.woken_by

    def start(
        self,
        session: str,
        *,
        woken_by: Optional[Dict[str, Any]] = None,
        resumed: bool = False,
        facts: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """Make ``session`` the one entries are added to, and say it started.

        A session resumed from its record says it resumed, in an
        entry of the same session: its record goes on where it stopped.

        ``facts`` is the session's shape (§2 of the session model):
        ``agent``, ``harness``, ``runs_on``, ``title``, ``archived`` and
        ``lineage`` — written on the ``session`` entry with ``state: open``,
        so the record says what the session is without the runtime. Facts
        that name no agent, or none given, take it from :meth:`facts_of`:
        an opening that names no agent is listed nowhere by the record.
        """
        _SESSION.set(session)
        if session not in self._started:
            earlier = _RECORDERS.get(session)
            if (
                earlier is not None
                and earlier is not self
                and not resumed
                and session in earlier._started
            ):
                # Started on this runtime by another recorder — the session's
                # agent was swapped and the new agent's recorder goes
                # on with the same session: no second opening, which said an
                # agent of "" and had the record refuse every later entry of
                # the session.
                self._started.add(session)
                _RECORDERS[session] = self
                # And who the session is: its opener, as signed, and what woke
                # it — or every entry of the new agent's turns goes to the
                # record with no opener, and the person's own read of the
                # session leaves them out.
                carried: List[Tuple[Dict[str, Any], Dict[str, Any]]] = [
                    (self._opened, earlier._opened),
                    (self._opener_names, earlier._opener_names),
                    (self._signed, earlier._signed),
                    (self._woken, earlier._woken),
                    (self._turns, earlier._turns),
                ]
                for kept, given in carried:
                    if session in given:
                        kept[session] = given[session]
                return
            self._started.add(session)
            _RECORDERS[session] = self
            if woken_by:
                self._woken[session] = dict(woken_by)
            woken = self.woken(session)
            self.add(
                "session",
                f"A session of {self.app.name} "
                + ("resumed" if resumed else "started")
                + (f", woken by its {woken.get('kind')}" if woken else ""),
                {
                    "agentspec": self.app.id,
                    "state": "open",
                    **({"woken_by": woken} if woken else {}),
                    **({"resumed": True} if resumed else {}),
                    **session_facts(self._named(session, facts)),
                },
            )

    def facts_of(self, session: str) -> Dict[str, Any]:
        """The session's shape when nothing said it: the live session's own
        when the runtime holds one; else the agent it extends, without its
        version — and the agent itself when it names no agent, as the
        record's re-index names one (``reindex_sessions``).

        A run that came before its session was opened (a hosted page's chat
        sends its first turn at once) writes a ``session`` entry naming an
        agent of ``""``; so does every start
        that gives no facts — a harness's session, a schedule's tick, a
        question asked.
        """
        from agent_runtimes.agents.sessions import _SESSIONS

        live = _SESSIONS.get(session)
        facts = dict(live.facts()) if live is not None else {}
        if not str(facts.get("agent") or ""):
            facts["agent"] = agent_id_of(self.app) or str(self.app.id or "")
        return facts

    def _named(
        self, session: str, facts: Optional[Mapping[str, Any]]
    ) -> Mapping[str, Any]:
        """``facts``, with an agent: :meth:`facts_of`'s when they name none."""
        given = dict(facts or {})
        if str(given.get("agent") or ""):
            return given
        known = self.facts_of(session)
        return {
            **known,
            **{
                key: value
                for key, value in given.items()
                if key != "agent" and value not in (None, "")
            },
        }

    def forget_started(self, session: str) -> None:
        """Let ``start`` say ``session`` started again: a resume on this
        runtime writes its own ``session`` entry, as a first open does.
        """
        self._started.discard(session)

    # --- the session's own entries ---------------------------------------

    def _session_entry(
        self, session: str, kind: str, summary: str, payload: Dict[str, Any]
    ) -> None:
        """One of the session's own entries, kept at once."""
        _SESSION.set(session)
        self.add(kind, summary, payload)
        self.keep(session)

    def paused(
        self,
        session: str,
        *,
        cancelled: Optional[Dict[str, bool]] = None,
        remembered: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """The session is paused: nothing runs, held or not. ``cancelled``
        says what the pause cut short — a running turn, a question asked;
        ``remembered`` what its agent's memory was given first, when it has
        one (``{saved, turns}``, with ``refused`` when it took nothing).
        """
        cut = {k: bool(v) for k, v in (cancelled or {}).items() if v}
        self._session_entry(
            session,
            "paused",
            f"A session of {self.app.name} paused"
            + (
                " (" + " and ".join(f"the {what} cancelled" for what in cut) + ")"
                if cut
                else ""
            ),
            {
                "state": "paused",
                "cancelled": cut,
                **({"remembered": dict(remembered)} if remembered else {}),
            },
        )

    def session_ended(self, session: str, *, by: str) -> None:
        """The session ended: its code's ``end`` ran, or the person signed out
        (``by``: ``end``, ``logout``, ``app``, ``run``); the record stays.
        """
        self._session_entry(
            session,
            "ended",
            f"A session of {self.app.name} ended",
            {"state": "ended", "by": by},
        )

    def swapped(
        self,
        session: str,
        *,
        from_agent: str,
        to_agent: str,
        from_harness: Optional[str],
        to_harness: Optional[str],
        at_turn: int,
        said: str,
        carried: Dict[str, Any],
        dropped: Dict[str, Any],
    ) -> None:
        """The session's agent was swapped in place: the new agent on
        the entry, as the ``session`` entry names the first.
        """
        self._session_entry(
            session,
            "swapped",
            f"Swapped from {from_agent} to {to_agent} at turn {at_turn}",
            {
                "from": from_agent,
                "to": to_agent,
                "from_harness": from_harness,
                "to_harness": to_harness,
                "agent": to_agent,
                "harness": to_harness,
                "at_turn": at_turn,
                "said": said,
                "carried": dict(carried),
                "dropped": dict(dropped),
            },
        )

    def forked(
        self, session: str, *, source: str = "", target: str = "", at: Optional[int]
    ) -> None:
        """A fork: on the source, ``to`` the fork; on the fork, ``from`` the
        source — both at the message it was cut at (``None`` for the whole).
        """
        if bool(source) == bool(target):
            raise ValueError("A forked entry names its source or its target, not both.")
        self._session_entry(
            session,
            "forked",
            f"Forked from {source}" if source else f"Forked to {target}",
            {**({"from": source} if source else {"to": target}), "at": at},
        )

    def refused(self, session: str, *, operation: str, by: str, sentence: str) -> None:
        """An operation of the session API the budget refused:
        a ``decision`` entry said refused, whatever ``record.include``
        keeps — a refusal is never silent, as a notification that reached
        nobody is not.
        """
        _SESSION.set(session)
        self._append(
            "decision",
            f"{operation.capitalize()} refused: {sentence}",
            {
                "tool": f"session.{operation}",
                "behaviour": REFUSED,
                "because": "budget",
                "classes": [],
                "refused": sentence,
                "by": by,
            },
        )
        self.keep(session)

    def exported(self, session: str, *, by: str, messages: int) -> None:
        """The session's conversation was exported: who, how many messages."""
        self._session_entry(
            session,
            "exported",
            f"Exported {messages} messages",
            {"by": by, "messages": messages},
        )

    def imported(self, session: str, *, by: str, source: str, messages: int) -> None:
        """The session's conversation was imported: who, from which address, how many messages."""
        self._session_entry(
            session,
            "imported",
            f"Imported {messages} messages from {source}",
            {"by": by, "source": source, "messages": messages},
        )

    def ruled(
        self, session: str, *, rule: Optional[Dict[str, Any]] = None, removed: str = ""
    ) -> None:
        """A rule the person added to the session, or took back: kept
        always, so a session resumed from its record has its Rules again.
        """
        self._session_entry(
            session,
            "rule",
            f"Rule {removed!r} taken back"
            if removed
            else f"Rule {str((rule or {}).get('name') or '')!r} added",
            {"removed": removed} if removed else {"rule": dict(rule or {})},
        )

    def filed(
        self,
        session: str,
        *,
        name: str,
        media_type: str,
        size: int,
        digest: str,
        path: str,
    ) -> None:
        """A file given to the conversation: its name, type, size,
        digest and place in the sandbox — never its bytes.
        """
        _SESSION.set(session)
        self.add(
            "file",
            f"File {name} ({size} bytes)" + (f" at {path}" if path else ""),
            {
                "name": name,
                "type": media_type,
                "size": size,
                "digest": digest,
                "path": path,
            },
        )

    def titled(self, session: str, *, title: str) -> None:
        """The session's title, as it stands now."""
        self._session_entry(session, "titled", title or "Untitled", {"title": title})

    def facts_for(self, session: str) -> Dict[str, Any]:
        """What every entry of ``session`` is kept with."""
        return {
            "agentspec_uid": self.agentspec_uid or self.app.id,
            "session_uid": session,
            "deployment_uid": self.deployment_uid,
            "version": self.version,
            "purpose": self.purpose,
            "launch_uid": self.launch_uid,
            "woken_by": self.woken(session),
            "opened_by": self.opener(session),
        }

    def keep(self, session: str) -> None:
        """Keep what is pending of ``session``, each entry with the session's
        facts and when it was kept; the oldest go past `KEPT_LIMIT`.
        """
        entries = self._pending.pop(session, [])
        if not entries:
            return
        facts = self.facts_for(session)
        at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        kept = self.kept_entries.setdefault(session, [])
        kept.extend({**facts, **entry, "at": at} for entry in entries)
        del kept[:-KEPT_LIMIT]

    def forget(self, session: str) -> None:
        """The session is gone: so is its record."""
        self.kept_entries.pop(session, None)
        self._pending.pop(session, None)

    async def settled(self, session: str) -> None:
        """What is pending of ``session``, kept: what a stream's end waits for."""
        self.keep(session)

    async def flush(self, session: str) -> None:
        """What is pending of ``session``, kept."""
        self.keep(session)

    def named(
        self,
        session: str,
        *,
        title: str,
        tags: List[str],
        metadata: Dict[str, Any],
    ) -> None:
        """What its code names a conversation now — its title, tags and
        metadata — as a ``thread`` entry of ``session``, sent in
        a task of its own when a loop runs, else with the session's next
        send. The latest one stands.
        """
        if not self.kept("thread"):
            return
        self._pending.setdefault(session, []).append(
            {
                "kind": "thread",
                "summary": cut(title, 2000),
                "payload": redacted(
                    {"title": title, "tags": list(tags), "metadata": dict(metadata)}
                ),
            }
        )
        self.keep(session)

    async def feedback(
        self,
        session: str,
        *,
        liked: bool,
        comment: str = "",
        by: str = "",
        message: str = "",
    ) -> Dict[str, Any]:
        """Keep a person's word on a session in its record.

        Parameters
        ----------
        session : str
            The session, as this recorder recorded it.
        liked : bool
            The thumb: up or down.
        comment : str
            What they said besides, if anything.
        by : str
            Who said it, as the runtime knows the caller.
        message : str
            The answer it is about, as the chat names it; ``""`` for the
            conversation as a whole.

        Returns
        -------
        dict
            The entry sent.

        Raises
        ------
        ValueError
            When this recorder did not record the session, or the
            agent keeps no feedback.
        """
        if session not in self._started:
            raise ValueError(
                f"No session {session!r} of {self.app.name} was recorded here."
            )
        if not self.kept("feedback"):
            raise ValueError(
                f"{self.app.name} keeps no feedback: its record does not name it."
            )
        said = cut(comment.strip(), COMMENT_LIMIT)
        entry = {
            "kind": "feedback",
            "summary": (
                ("Liked it" if liked else "Did not like it")
                + (f": {said}" if said else "")
            )[:COMMENT_LIMIT],
            "payload": {
                "liked": liked,
                "comment": said,
                "by": by,
                **({"message": message[:200]} if message else {}),
            },
        }
        self._pending.setdefault(session, []).append(entry)
        self.keep(session)
        return entry

    def turned(
        self, asked: str, answered: str, spoken: Optional[Dict[str, str]] = None
    ) -> None:
        """Keep a turn of the conversation: what was asked, what it answered.

        Kept under ``conversations``; it says whether the agent let its
        conversations suggest tests then (``record.suggest_tests``). A turn
        the person said aloud is kept as its transcript, marked ``spoken``
        with how it was heard — never the sound.
        """
        asked = cut(asked.strip(), TURN_LIMIT)
        if not asked:
            return
        session = _SESSION.get()
        if session:
            self._turns[session] = self._turns.get(session, 0) + 1
        self.add(
            "turn",
            asked,
            {
                "asked": asked,
                "answered": cut(answered.strip(), TURN_LIMIT),
                "suggest_tests": bool(self.app.record.suggest_tests),
                **({"spoken": spoken} if spoken else {}),
            },
        )

    def turns_of(self, session: str) -> int:
        """How many turns of ``session`` this recorder kept.

        What a Python agent's code turn reads to tell whether the
        agent its code ran kept the turn already.

        Parameters
        ----------
        session : str
            The session's id.

        Returns
        -------
        int
            The turns kept.
        """
        return self._turns.get(session, 0)

    def stepped(self, step: Any) -> None:
        """Keep a step that ended, as the chain of thought shows it.

        Kept under ``actions``: its name and kind, the step it is nested in,
        what it started from and what it gave, or why it failed, each cut
        and redacted as a tool call's are, and when it started and ended.
        """
        started, ended = step.started_at, step.ended_at
        self.add(
            "step",
            f"{step.name}: {step.error}" if step.error else step.name,
            {
                "id": step.id,
                "name": step.name,
                "kind": step.kind,
                "parent_id": step.parent_id or "",
                "input": "" if step.input is None else _short(step.input),
                "output": "" if step.output is None else _short(step.output, 300),
                "error": _short(step.error, 300) if step.error else "",
                "started_at": started.isoformat(),
                "ended_at": ended.isoformat() if ended else "",
            },
        )

    def shown(
        self,
        message_id: str,
        author: str,
        nodes: Any,
        data: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """Keep what an answer showed under its message.

        Kept under ``outputs``, as the answer is: the message it came with,
        who said it, each component of the catalog by its kind and id and
        the words it shows (a title, a label, a file's name), and the names
        of what its data held — never the data itself, which the page drew
        and the conversation keeps.
        """
        shown: List[Dict[str, str]] = []
        for node in nodes:
            if node.get("component") in ("Row", "Column", "Card", "List", "Tabs"):
                continue
            said = next(
                (
                    node[key]
                    for key in ("title", "text", "label", "name")
                    if isinstance(node.get(key), str) and node[key]
                ),
                "",
            )
            shown.append(
                {
                    "id": str(node.get("id", "")),
                    "component": str(node.get("component", "")),
                    "said": _short(said, 200) if said else "",
                }
            )
        if not shown:
            return
        self.add(
            "output",
            f"{author} showed "
            + ", ".join(
                f"{one['component']} {one['said'] or one['id']}" for one in shown
            ),
            {
                "message": message_id,
                "author": author,
                "shows": shown,
                "data": sorted(str(key) for key in (data or {})),
            },
        )

    # --- what the other capabilities tell it ---------------------------------------

    def decided(self, enforced: Any) -> None:
        decision = getattr(enforced, "decision", enforced)
        # A call refused with nobody asked — a Space it is not granted — is said refused: the behaviour that lets its tool run only
        # to refuse it is not what was decided.
        refused = str(getattr(enforced, "refused", "") or "")
        behaviour = REFUSED if refused else getattr(decision, "behaviour", "")
        # Kept for the call's event, whether or not the record keeps decisions.
        from agent_shield.rules import BEHAVIOURS

        self._decided[
            str(getattr(enforced, "tool_name", "") or getattr(decision, "tool", ""))
        ] = {
            "decision": behaviour if behaviour in BEHAVIOURS else "",
            "because": str(getattr(decision, "because", "") or ""),
            "refused": refused,
        }
        detail = {
            "tool": getattr(decision, "tool", ""),
            "behaviour": behaviour,
            "because": getattr(decision, "because", ""),
            # What the call does: a send is counted against its approval.
            "classes": list(getattr(decision, "classes", ()) or ()),
        }
        if refused:
            detail["refused"] = refused
        # What a company's tool was decided on.
        inputs = getattr(enforced, "inputs", None)
        if inputs:
            detail["inputs"] = dict(inputs)
            detail["rule"] = getattr(decision, "rule", "")
            # The correlation ID its call carries to the gateway, so the Activity shows the
            # gateway's rows of it beside this decision; none without a trace, never one made up.
            trace_id = _trace_id()
            if trace_id:
                detail["trace_id"] = trace_id
        # Done without asking because the person approved it in advance.
        approved = getattr(enforced, "approved", None)
        if approved is not None:
            detail["approved_in_advance"] = approved.uid
            detail["approved_words"] = approved.words
        self.add(
            "decision",
            f"{getattr(decision, 'tool', '?')}: {behaviour or '?'}"
            + (f" ({REFUSALS.get(refused, refused)})" if refused else "")
            + (f" (approved in advance: {approved.words})" if approved else ""),
            detail,
        )

    def decision_of(self, tool: str) -> Dict[str, str]:
        """What the rules decided of the call of that tool about to be told of,
        ``{decision, because, refused}``, taken: empty when none was decided
        (a tool of no rules).
        """
        return self._decided.pop(tool, {})

    def answered(self, tool: str, under: str, outcome: str, note: str = "") -> None:
        """What a person answered when they were asked: an entry of its own.

        ``outcome`` is ``approved``, ``declined`` or ``unanswered``; ``under``
        the rule or Gate it was asked under, in its sentence.
        """
        said = cut(note.strip(), COMMENT_LIMIT)
        self.add(
            "approval",
            f"{tool}: {ANSWERS.get(outcome, outcome)}" + (f": {said}" if said else ""),
            {"tool": tool, "outcome": outcome, "asked_under": under, "note": said},
        )

    def ran(self, session: str) -> None:
        """Say that a run of ``session`` began: what reads as *in progress*,
        a run that began and has not answered yet.
        """
        _SESSION.set(session)
        self.add("run", f"{self.app.name} is working", {})
        self.keep(session)

    def asked(self, session: str, kind: str) -> None:
        """Say that the agent asked the person and waits for the answer
        (`agent.ask`). Its kind only, never the question's words, which the
        conversation keeps.
        """
        _SESSION.set(session)
        self.add(
            "asked",
            "It asked and waits for the answer",
            {
                "kind": kind,
                "asked_at": datetime.now(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            },
        )
        self.keep(session)

    def ended(
        self, status: str, summary: str, payload: Optional[Dict[str, Any]] = None
    ) -> None:
        """Say that the current run ended.

        An ``output`` entry, kept whatever ``record.include`` says: a session
        whose latest run has no end reads *in progress* in Activity, and never
        *Completed*. Its ``status`` (one of `RUN_ENDS`), when it ended and the
        run's trace ID are always kept; what it answered — ``summary`` and
        ``payload`` — only under ``outputs``, which stay opt-in.
        """
        if status not in RUN_ENDS:
            raise ValueError(f"A run ends {', '.join(RUN_ENDS)}; not {status!r}.")
        now = time.time()
        end: Dict[str, Any] = {"status": status, "ended_at": _iso(now)}
        trace_id = _trace_id()
        if trace_id:
            end["trace_id"] = trace_id
        # The platform's invocation of the run, when one called it (`invoked`):
        # always kept with the end, as the end is.
        invocation = invocation_of(now)
        if invocation is not None:
            end["invocation"] = invocation
        if self.kept("output"):
            self._append("output", summary, {**(payload or {}), **end})
        elif self.kept("run"):
            # As a run's start is kept: never of a visitor's conversation.
            self._append("output", "", end)

    def approvals_unread(self, why: str) -> None:
        """What the person approved in advance could not be read: they are asked."""
        self.add("decision", why, {"approvals_unread": why})

    def receipted(self, receipt: Mapping[str, Any]) -> None:
        """A receipt of the mediator (AARM): the decision, signed and chained,
        whole — its hash and signature verify from the agent's public key
        alone (``agent conformance aarm verify``). It names the action by its digest and
        never carries its arguments.
        """
        action = receipt.get("action") or {}
        self.add(
            "receipt",
            f"{action.get('tool', '?')}: {receipt.get('decision', '?')}",
            dict(receipt),
        )

    def checked(self, stage: str, verdict: Any) -> None:
        """A check's verdict: the stage, what it did, the Gate that decided
        and the Guard that checked (``built-in`` for the built-in check),
        and whether it passed — at a session's start every Guard's verdict is
        kept, passed or failed; later, those that stop a step.
        """
        guard = getattr(verdict, "guard", "")
        passed = getattr(verdict, "passed", None)
        self.add(
            "check",
            getattr(verdict, "sentence", "") or getattr(verdict, "action", ""),
            {
                "stage": stage,
                "action": getattr(verdict, "action", ""),
                "gate": getattr(verdict, "gate", ""),
                **({"guard": guard} if guard else {}),
                **({"passed": passed} if passed is not None else {}),
            },
        )


#: How much of a command the platform is told.
COMMAND_LIMIT = 500


def command_of(tool: str, args: Any) -> str:
    """The command a call was to run, for the platform (`tool_called`): a
    ``command`` argument, or the code of a code tool; empty for any other call.
    """
    from agent_runtimes.agents.computer import SHELL_TOOLS

    if not isinstance(args, dict):
        return ""
    command = args.get("command")
    if not isinstance(command, str) and tool in SHELL_TOOLS:
        command = args.get("code")
    return cut(command, COMMAND_LIMIT) if isinstance(command, str) else ""


def tool_called(
    ctx: Optional[RunContext[Any]],
    tool: str,
    outcome: str,
    *,
    decision: str = "",
    because: str = "",
    command: str = "",
) -> None:
    """The platform told of a tool call of a session's turn (`sessions.events`,
    ``tool.called``): the tool, its ``outcome`` (`events.OUTCOMES`) and, when
    the rules decided it, their ``decision``, why (``because``) and the
    ``command`` a code tool was to run. Nothing for a run of no session this
    runtime holds.
    """
    from agent_runtimes.agents.sessions import session_of
    from agent_runtimes.context.identities import get_request_user_jwt
    from agent_runtimes.sessions import events

    if ctx is None:
        return
    live = session_of(str(ctx.conversation_id or ""))
    if live is None:
        return
    told: Dict[str, Any] = {"tool": tool, "outcome": outcome}
    if decision:
        told["decision"] = decision
    if because:
        told["because"] = because
    if command:
        told["command"] = command
    events.emit(
        live.address,
        "tool.called",
        bearer=get_request_user_jwt() or "",
        deployment_uid=live.deployment_uid,
        run=str(ctx.run_id or ""),
        **told,
    )


@dataclass
class AgentRecordCapability(AbstractCapability[Any]):
    """Write the record of an agent's sessions.

    Kept when the run ends — and, since a client that has its answer may go
    before the run has ended (the terminal stops its runtime at once, a
    browser closes its tab), as soon as the stream that carried the final
    answer ends, or is cancelled, in a task of its own. Once per run.
    """

    recorder: AgentRecorder

    _sessions: Dict[str, str] = field(default_factory=dict, init=False, repr=False)
    _answers: Dict[str, str] = field(default_factory=dict, init=False, repr=False)
    _spoken: Dict[str, Dict[str, str]] = field(
        default_factory=dict, init=False, repr=False
    )
    _sending: Set[Any] = field(default_factory=set, init=False, repr=False)
    #: The runs whose answer was streamed to its end, not ended themselves yet.
    _given: Set[str] = field(default_factory=set, init=False, repr=False)
    _started: Set[str] = field(default_factory=set, init=False, repr=False)

    def _key(self, ctx: RunContext[Any]) -> str:
        return str(ctx.run_id or ctx.conversation_id or "run")

    @staticmethod
    def _asked(ctx: RunContext[Any]) -> str:
        """What the person asked in this run: its prompt, else the last one in its messages."""
        prompt = ctx.prompt
        if prompt is None:
            for message in reversed(ctx.messages or []):
                if not isinstance(message, ModelRequest):
                    continue
                parts = [p for p in message.parts if isinstance(p, UserPromptPart)]
                if parts:
                    prompt = parts[-1].content
                    break
        if isinstance(prompt, str):
            return prompt
        return " ".join(item for item in prompt or [] if isinstance(item, str))

    async def before_run(self, ctx: RunContext[Any]) -> None:
        session = str(ctx.conversation_id or ctx.run_id or "run")
        logger.info("Recording %s, session %s.", self.recorder.app.id, session)
        self._sessions[self._key(ctx)] = session
        # Said rather than typed: how its words were heard.
        from agent_runtimes.voice import heard

        spoken = heard()
        if spoken is not None:
            self._spoken[self._key(ctx)] = spoken.as_payload()
        self.recorder.start(session, facts=self.recorder.facts_of(session))
        self.recorder.ran(session)
        # A person's Approve or Dismiss on a recommendation's card arrives as
        # their turn: kept in the record before the agent reads it.
        asked = new_text(ctx)
        if "a2ui-submission" in asked:
            from agent_runtimes.tools.recommendations import decided_in

            await decided_in(asked, session)

    async def after_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        result: Any,
    ) -> Any:
        self.recorder.add(
            "tool_call",
            f"{call.tool_name} called",
            {
                "tool": call.tool_name,
                "id": call.tool_call_id,
                "server": mcp_server_of(ctx, call.tool_name),
                "arguments": _short(args),
                "result": _short(result, 300),
            },
        )
        self._told(ctx, call, args, "ran")
        return result

    async def before_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        """The call as it starts, the rules, checks and budget before it
        having let it: what it does may have happened even if it then fails,
        and a call they refused is never recorded (it did nothing).
        """
        self._started.add(call.tool_call_id)
        self.recorder.calling(
            call.tool_call_id, call.tool_name, mcp_server_of(ctx, call.tool_name)
        )
        return args

    async def wrap_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: Any,
    ) -> Any:
        """A call that failed and is given back to the model to retry
        (``ToolRetryError``: an MCP tool's error, a ``ModelRetry``) reaches
        no other hook: it is kept failed here.

        pydantic-ai runs every ``before_tool_execute`` inside this handler,
        so a call is only kept failed when it was started.
        """
        try:
            return await handler(args)
        except ToolRetryError as error:
            if call.tool_call_id in self._started:
                self._failed(ctx, call, args, error)
            raise
        finally:
            self._started.discard(call.tool_call_id)

    async def on_tool_execute_error(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: Any,
        error: Exception,
    ) -> Any:
        self._failed(ctx, call, args, error)
        raise error

    def _failed(
        self, ctx: RunContext[Any], call: ToolCallPart, args: Any, error: BaseException
    ) -> None:
        """A call that failed, kept and told: it may have done what it does before failing."""
        self.recorder.add(
            "tool_call",
            f"{call.tool_name} failed",
            {
                "tool": call.tool_name,
                "id": call.tool_call_id,
                "server": mcp_server_of(ctx, call.tool_name),
                "arguments": _short(args),
                "error": _short(str(error) or type(error).__name__, 300),
            },
        )
        self._told(ctx, call, args, "failed")

    def _told(
        self, ctx: RunContext[Any], call: ToolCallPart, args: Any, outcome: str
    ) -> None:
        """The platform told of the call, with what the rules decided of it. A
        call refused with nobody asked (a Space not granted) ran only to say
        so: it went against the rules.
        """
        decided = self.recorder.decision_of(call.tool_name)
        refused = decided.get("refused", "")
        tool_called(
            ctx,
            call.tool_name,
            "against_rules" if refused else outcome,
            decision=decided.get("decision", ""),
            because=refused or decided.get("because", ""),
            command=command_of(call.tool_name, args),
        )

    async def _close(
        self,
        ctx: RunContext[Any],
        status: str,
        summary: str,
        payload: Dict[str, Any],
        answered: Optional[str] = None,
        stopped: Optional[Stopped] = None,
    ) -> None:
        """Add the run's last entries and send its session, once.

        A run that answered keeps its turn, what was asked and what it
        answered; one that stopped keeps how it stopped; every run keeps its
        end (`AgentRecorder.ended`).
        """
        session = self._sessions.pop(self._key(ctx), None)
        self._answers.pop(self._key(ctx), None)
        spoken = self._spoken.pop(self._key(ctx), None)
        if session is None:
            return
        _SESSION.set(session)
        if answered is not None and self.recorder.kept("turn"):
            # As the model was given it.
            asked = as_given(input_checks_in(ctx), self._asked(ctx))
            if stopped is not None:
                question = ModelRequest(parts=[UserPromptPart(asked)])
                asked = what_is_kept(stopped, [question]).asked
                spoken = None if stopped.withheld else spoken
            self.recorder.turned(asked, answered, spoken)
        self.recorder.ended(status, summary, payload)
        await self.recorder.flush(session)

    async def wrap_run_event_stream(
        self, ctx: RunContext[Any], *, stream: AsyncIterable[AgentStreamEvent]
    ) -> AsyncIterable[AgentStreamEvent]:
        key = self._key(ctx)
        cancelled = False
        final = False
        # A response that also calls a tool is not the last: words and a call
        # in one response ("let me check…", then the search) carry the run on,
        # and closing the turn at its words lost the call and every answer
        # after it from the record.
        called = False
        try:
            async for event in stream:
                if isinstance(event, FinalResultEvent):
                    final = True
                if isinstance(event, PartStartEvent) and isinstance(
                    event.part, ToolCallPart
                ):
                    called = True
                if isinstance(event, PartStartEvent) and isinstance(
                    event.part, TextPart
                ):
                    self._answers[key] = event.part.content
                elif isinstance(event, PartDeltaEvent) and isinstance(
                    event.delta, TextPartDelta
                ):
                    self._answers[key] = (
                        self._answers.get(key, "") + event.delta.content_delta
                    )
                yield event
        except (asyncio.CancelledError, GeneratorExit):
            # The client went. A node's stream ending, or failing, is not
            # this: the run goes on, or says how it stopped (`on_run_error`).
            cancelled = True
            raise
        except Exception:
            # It failed before its answer was whole.
            final = False
            raise
        finally:
            # First, before closing what it wraps: closing an MCP server's
            # stream from another task raises (anyio's cancel scope), and
            # nothing after a raise in a `finally` runs.
            if final and (cancelled or not called):
                # Given, and not checked yet: closed as the run ends.
                self._given.add(key)
            elif cancelled:
                self._send(ctx, "gone")
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()

    def _send(self, ctx: RunContext[Any], status: str) -> None:
        """Close a run whose answer was streamed, or whose client went: in a
        task of its own, which neither a cancellation nor a client that stops
        reading at `RUN_FINISHED` (and stops the runtime with it, as the
        terminal does) takes away.
        """
        if self._key(ctx) not in self._sessions:
            return
        answer = self._answers.get(self._key(ctx), "")
        task = asyncio.get_running_loop().create_task(
            self._close(
                ctx,
                status,
                _short(answer, 300),
                {"length": len(answer)},
                # A client gone before the answer leaves no turn.
                answered=answer if status == "answered" else None,
            )
        )
        # Held until done: a task nothing refers to may be collected.
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)

    async def after_run(self, ctx: RunContext[Any], *, result: Any) -> Any:
        if self._key(ctx) in self._given:
            self._send(ctx, "answered")
            return result
        output = getattr(result, "output", "")
        await self._close(
            ctx,
            "answered",
            _short(output, 300),
            {"length": len(str(output))},
            answered=str(output),
        )
        return result

    async def wrap_run(self, ctx: RunContext[Any], *, handler: Any) -> Any:
        try:
            return await handler()
        except Exception as error:
            # A check that stops a run before it starts reaches no
            # `on_run_error`: its session would read *In progress* for ever.
            # A run already closed is not closed twice.
            await self._stopped(ctx, error)
            raise
        except BaseException:
            # The client went once it had the answer.
            if self._key(ctx) in self._given:
                self._send(ctx, "answered")
            raise
        finally:
            self._given.discard(self._key(ctx))

    async def on_run_error(self, ctx: RunContext[Any], *, error: BaseException) -> Any:
        await self._stopped(ctx, error)
        raise error

    async def _stopped(self, ctx: RunContext[Any], error: BaseException) -> None:
        """Keep how a run stopped: one whose answer was given, and that no
        check stopped, answered.
        """
        stopped = stopped_of(error)
        checked = stopped.unsaid or stopped.withheld or stopped.texts
        if self._key(ctx) in self._given and not checked:
            self._send(ctx, "answered")
            return
        # A run a rule or a check stopped is recorded too: that is when it
        # matters — its turn with it, so a session whose only turn was
        # refused has a turn to list and resume from.
        await self._close(
            ctx,
            "stopped",
            f"Stopped: {_short(error, 300)}",
            {"error": type(error).__name__},
            answered=f"Stopped: {error}",
            stopped=stopped,
        )


__all__ = [
    "RUNTIME_AGENT_PREFIX",
    "SESSION_KINDS_OF",
    "ALWAYS_KEPT",
    "invocation_of",
    "invoked",
    "ANSWERS",
    "AgentRecordCapability",
    "COMMAND_LIMIT",
    "command_of",
    "tool_called",
    "AgentRecorder",
    "COMMENT_LIMIT",
    "INCLUDED_BY",
    "RUN_ENDS",
    "SESSION_KINDS",
    "SESSION_STATES",
    "KEPT_LIMIT",
    "runtime_runs_on",
    "session_facts",
    "session_kind",
    "TURN_LIMIT",
    "agentspec_uid_of_runtime_agent",
    "agent_recorder",
    "current_session",
    "keep_agent_recorder",
    "keep_days_of",
    "kept_of",
    "recorder_of",
    "own_token_for",
    "persons_own_token",
    "token_for",
]
