# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The record of an agent, written for every session.

What the runtime saw the agent do — a session starting, each tool
call, the rule that decided it, each check that did not let it pass, the
answer — is sent to ai-agents (`/api/ai-agents/v1/agents/records`), which keeps
the living instances of agents. Only what the agent's
`record.include` names is kept, for as long as its `record.keep_for` says.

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
record is sent after each run, with the token the run was made with; a
record that cannot be sent is logged, and never fails the run.

What a person says of a conversation — a thumb up or down, and a comment
— is written to the same record, as a ``feedback`` entry of that
session, by the recorder that recorded it (`recorder_of`); only when the
agent's ``record.include`` names ``feedback``. Unlike the rest, it is
sent at once and a failure to send it is said: the person is waiting for it.

What its code names a conversation — its title, tags and metadata
(``session.title``, ``session.tags``, ``session.metadata``) — is
a ``thread`` entry of that session, always kept, sent as it changes: the
person's history lists their threads under it, their own word over its.

What was said — each turn of a conversation, what the person asked and what
it answered — is kept as a ``turn`` entry, under ``conversations``, the
item of ``record.include`` that names it. Each turn says whether the
agent let its conversations be used to suggest tests when it was had
(``record.suggest_tests``): only a turn kept while it was on may
be sampled into a suggested test, and ai-agents samples no other.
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
    Awaitable,
    Callable,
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

from agent_runtimes.guardrails.credentials import redact, redacted
from agent_runtimes.agents.loading import agent_id_of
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

#: The session's own entries: its state as the record says it —
#: `session` (opened, or opened again on a resume: `open`), `paused`, `ended`
#: — and what was done to it as a session: `swapped`, `cloned`, `imported`,
#: `exported`, `titled`. Kept whatever `record.include` says: the record is
#: the session's truth, and a listing of sessions the runtime no longer holds
#: reads them.
SESSION_KINDS = (
    "paused",
    "ended",
    "swapped",
    "cloned",
    "imported",
    "exported",
    "titled",
)

#: A session's state, as the record says it: `open` (held by a
#: runtime, a turn may run), `paused` (nothing runs; held or not), `ended`.
#: `stopped` is not one: it is refused wherever a state is read or written.
SESSION_STATES = ("open", "paused", "ended")

#: What the record names as the agent of a session of a runtime agent — an
#: agent made in the runtime's process (``/api/v1/runtime-agents``) without a
#: saved agent spec — before its catalogue agentspec's id. Its sessions are
#: told from an agent's by this.
RUNTIME_AGENT_PREFIX = "agent:"

#: What a session is of: an ``agent`` (a saved agent spec, deployed or in a
#: Preview, named by its uid), or a ``runtime-agent`` (an agent made in the
#: runtime without one, run as the person with their own token, no Preview).
SESSION_KINDS_OF = ("agent", "runtime-agent")

#: How a listing's Kind column says each, short enough for a column.
SESSION_KIND_LABELS = {"agent": "agent", "runtime-agent": "runtime"}


def session_kind_label(kind: Any) -> str:
    """A session's kind as a listing's Kind column says it."""
    return SESSION_KIND_LABELS.get(str(kind or ""), str(kind or ""))


def agentspec_uid_of_runtime_agent(agent_spec: str) -> str:
    """The agent uid the sessions of a runtime agent are recorded under."""
    return f"{RUNTIME_AGENT_PREFIX}{agent_spec}"


def session_kind(agentspec_uid: Any) -> str:
    """Whether a session is an ``agent``'s or a ``runtime-agent``'s: said by
    the agent uid its record names.
    """
    return (
        "runtime-agent"
        if str(agentspec_uid or "").startswith(RUNTIME_AGENT_PREFIX)
        else "agent"
    )


#: Kept whatever `record.include` says: a session's start, a run's start
#: (what Activity reads as in progress), what its channels were
#: sent, and that it asked the person and waits (`asked`, what
#: ai-agents tells them of).
ALWAYS_KEPT = frozenset(
    {"session", "run", "notification", "thread", "asked", "rule", *SESSION_KINDS}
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

Send = Callable[[Dict[str, Any]], Awaitable[None]]

#: The recorder of each session this runtime recorded, by session.
_RECORDERS: Dict[str, "AgentRecorder"] = {}

#: The recorder of each agent's agent on this runtime, by agent id: the
#: one the session API writes a session's start to.
_AGENT_RECORDERS: Dict[str, "AgentRecorder"] = {}

#: The sends begun as a run starts, held until done: a task nothing refers to may be collected.
#: The sends in flight, by session: a stream of the session ends
#: only once they are done (`AgentRecorder.settled`), so a scheduler that stops
#: the runtime as the stream ends finds the turn on the record.
_SENDING: Dict[str, Set[Any]] = {}


def send_later(session: str, sending: Any) -> Any:
    """Send ``session``'s record in a task of its own, held until done — a
    task nothing refers to may be collected — and counted among what
    `AgentRecorder.settled` waits for.
    """
    task = asyncio.get_running_loop().create_task(sending)
    held = _SENDING.setdefault(session, set())
    held.add(task)

    def done(finished: Any) -> None:
        held.discard(finished)
        if not held and _SENDING.get(session) is held:
            _SENDING.pop(session, None)

    task.add_done_callback(done)
    return task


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
    return redact(str(value))[:limit]


class RecordNotSent(RuntimeError):
    """A record that did not reach ai-agents, and why, in a sentence."""


def token_for(deployment_uid: str) -> Tuple[Optional[str], str]:
    """The token an agent's runtime writes to ai-agents with, or why there is none.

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


def _written_at(deployment_uid: str, url: str) -> str:
    """Where a record is written: ai-agents as this runtime knows it; for a deployment
    whose principal the runtime acts as without holding its token, the address that
    token is put in for (`principal.principal_address`). A person's record, written
    with their own token, always goes to the usual address.
    """
    deployment = deployment_uid.strip()
    if not deployment:
        return url
    from agent_runtimes.agents.principal import principal_address

    return principal_address(deployment, url)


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


async def send_to_ai_agents(body: Dict[str, Any]) -> None:
    """Send a session's entries to ai-agents, with the token of the run.

    Raises
    ------
    RecordNotSent
        When there is no token or no ai-agents to send it to, or ai-agents
        refused it. A run's record is logged and let go (`AgentRecorder.flush`);
        a person's feedback is said to them.
    """
    import httpx

    token, refusal = token_for(str(body.get("deployment_uid") or ""))
    if not token:
        raise RecordNotSent(
            f"The record of {body.get('agentspec_uid')} is not sent: {refusal}"
        )
    from datalayer_core.utils.urls import DatalayerURLs

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        raise RecordNotSent(
            f"The record of {body.get('agentspec_uid')} is not sent: no ai-agents."
        )
    url = _written_at(str(body.get("deployment_uid") or ""), url)
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{url.rstrip('/')}/api/ai-agents/v1/agents/records",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
        )
    if response.status_code >= 300:
        raise RecordNotSent(
            f"The record of {body.get('agentspec_uid')} was refused "
            f"({response.status_code}): {response.text[:200]}"
        )
    logger.info(
        "The record of %s sent: %d entries, session %s.",
        body.get("agentspec_uid"),
        len(body.get("entries") or []),
        body.get("session_uid"),
    )


async def keep_sound_in_ai_agents(
    sound: bytes, *, content_type: str, params: Dict[str, Any]
) -> None:
    """Send a turn's sound to ai-agents to keep: its object store
    keeps it, the session's record points at it. With the token of the run,
    as the record is sent.

    Raises
    ------
    RecordNotSent
        When there is no token or no ai-agents, or ai-agents refused it.
    """
    import httpx

    token, refusal = token_for(str(params.get("deployment_uid") or ""))
    if not token:
        raise RecordNotSent(
            f"The sound of {params.get('agentspec_uid')} is not kept: {refusal}"
        )
    from datalayer_core.utils.urls import DatalayerURLs

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        raise RecordNotSent(
            f"The sound of {params.get('agentspec_uid')} is not kept: no ai-agents."
        )
    url = _written_at(str(params.get("deployment_uid") or ""), url)
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{url.rstrip('/')}/api/ai-agents/v1/agents/records/audio",
            params=params,
            content=sound,
            headers={"Authorization": f"Bearer {token}", "Content-Type": content_type},
        )
    if response.status_code >= 300:
        raise RecordNotSent(
            f"The sound of {params.get('agentspec_uid')} was not kept "
            f"({response.status_code}): {response.text[:200]}"
        )


async def send_to_store(body: Dict[str, Any]) -> None:
    """Send a session's entries through the active session store:
    ai-agents for the record store, a file for the file store.

    Raises
    ------
    RecordNotSent
        As :func:`send_to_ai_agents` does; a file that cannot be written too.
    """
    from agent_runtimes.agents.session_store import (
        SessionStoreRefused,
        send_through_store,
    )

    try:
        await send_through_store(body)
    except SessionStoreRefused as refused:
        raise RecordNotSent(
            f"The record of {body.get('agentspec_uid')} is not sent: {refused}"
        ) from None
    except OSError as refused:
        raise RecordNotSent(
            f"The record of {body.get('agentspec_uid')} is not kept: {refused}"
        ) from None


#: Sends a turn's sound to keep: ``(sound, content_type=, params=)``.
KeepSound = Callable[..., Awaitable[None]]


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


def local_holder() -> Optional[Dict[str, Any]]:
    """The process that holds a session of a runtime started by hand
    (`local_rule.holder`), when its sessions are kept in files on this
    machine; ``None`` when they are sent to the platform's record, which is
    told nothing of this machine.
    """
    from agent_runtimes.agents.local_rule import holder
    from agent_runtimes.agents.session_store import active_store

    if str(getattr(active_store(), "name", "")) != "file":
        return None
    return holder()


def no_lineage() -> Dict[str, Any]:
    """A session that was neither cloned nor imported: both keys said, each ``None``."""
    return {"forked_from": None, "imported_from": None}


def session_facts(facts: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The session's shape on its ``session`` entry, every key said:
    ``agent``, ``harness``, ``runs_on``, ``title``, ``archived``, ``lineage``.
    """
    given = dict(facts or {})
    return {
        "agent": str(given.get("agent") or ""),
        "harness": given.get("harness") or None,
        "runs_on": dict(given.get("runs_on") or runtime_runs_on()),
        "title": str(given.get("title") or "")[:200],
        "archived": bool(given.get("archived", False)),
        "lineage": dict(given.get("lineage") or no_lineage()),
    }


def session_from_entries(
    uid: str, entries: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """A session as the record says it (§2), from its entries in order
    — the shape ``GET /sessions`` lists and ``GET /sessions/{uid}`` answers
    for a session no runtime holds: ``None`` when the entries hold no
    ``session`` entry (a session that cannot be listed, never a default).

    Raises
    ------
    ValueError
        When an entry says a state that is none (``stopped`` included).
    """
    opened = next((e for e in entries if e.get("kind") == "session"), None)
    if opened is None:
        return None
    facts = session_facts(opened.get("payload") or {})
    payload = opened.get("payload") or {}
    described: Dict[str, Any] = {
        "uid": uid,
        "kind": session_kind(opened.get("agentspec_uid")),
        "agent": facts["agent"],
        "harness": facts["harness"],
        "agentspec": {
            "id": str(payload.get("agentspec") or ""),
            "version": int(opened.get("version") or 0),
        },
        "instance": {
            "agentspec_uid": str(opened.get("agentspec_uid") or ""),
            "deployment_uid": str(opened.get("deployment_uid") or ""),
            "version": int(opened.get("version") or 0),
        },
        "preview": not str(opened.get("deployment_uid") or ""),
        "opened_by": {
            "kind": "person" if opened.get("opened_by") else "nobody",
            "uid": str(opened.get("opened_by") or ""),
        },
        "state": "open",
        "turn": "idle",
        "held": False,
        "title": facts["title"],
        "archived": facts["archived"],
        "lineage": facts["lineage"],
        "runs_on": facts["runs_on"],
        "turns": 0,
        "started_at": str(opened.get("at") or ""),
        "resumed": False,
        "kinds": sorted({str(e.get("kind") or "") for e in entries}),
    }
    for entry in entries:
        kind, payload = entry.get("kind"), entry.get("payload") or {}
        if kind in ("session", "paused", "ended"):
            said = str(payload.get("state") or "open")
            if said not in SESSION_STATES:
                raise ValueError(
                    f"There is no session state {said!r}: one of {', '.join(SESSION_STATES)}."
                )
            described["state"] = said
            if kind == "session":
                described["runs_on"] = dict(
                    payload.get("runs_on") or described["runs_on"]
                )
                # The process that holds it, when a runtime started by hand said so.
                described["held_by"] = payload.get("held_by") or None
                described["resumed"] = bool(payload.get("resumed"))
        elif kind == "turn":
            described["turns"] += 1
        elif kind == "swapped":
            described["agent"] = str(
                payload.get("agent") or payload.get("to") or described["agent"]
            )
            described["harness"] = payload.get("harness") or payload.get("to_harness")
        elif kind == "titled":
            described["title"] = str(payload.get("title") or "")[:200]
            described["archived"] = bool(payload.get("archived", described["archived"]))
        elif kind == "cloned" and payload.get("from"):
            described["lineage"] = {
                **described["lineage"],
                "forked_from": {
                    "uid": str(payload["from"]),
                    "at_turn": int(payload.get("at_turn") or 0),
                },
            }
        elif kind == "imported":
            described["lineage"] = {
                **described["lineage"],
                "imported_from": {
                    "digest": str(payload.get("digest") or ""),
                    "exported_at": str(payload.get("exported_at") or ""),
                    # The schema's ImportedFrom; the redactions stay the
                    # `imported` entry's (an export of it imports again).
                    "exported_by": str(payload.get("exported_by") or ""),
                },
            }
    if described["state"] == "ended":
        described["runs_on"] = None
    if described["state"] != "open":
        described.pop("held_by", None)
    elif not described.get("held_by"):
        described.pop("held_by", None)
    return described


def session_state_of(entries: List[Dict[str, Any]]) -> str:
    """A session's state from its record: the last of its ``session``,
    ``paused`` and ``ended`` entries says it; ``open`` when none does.

    Raises
    ------
    ValueError
        When an entry says a state that is not one (``stopped`` included):
        the record is not read as a default.
    """
    state = "open"
    for entry in entries:
        if entry.get("kind") in ("session", "paused", "ended"):
            said = str((entry.get("payload") or {}).get("state") or "open")
            if said not in SESSION_STATES:
                raise ValueError(
                    f"There is no session state {said!r}: one of {', '.join(SESSION_STATES)}."
                )
            state = said
    return state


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
    send: Send = send_to_store
    keep_sound: KeepSound = keep_sound_in_ai_agents
    #: The bodies sent, when the record is kept in memory (`in_memory`); ``None`` otherwise.
    sent: Optional[List[Dict[str, Any]]] = None

    _pending: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict, init=False)
    _started: Set[str] = field(default_factory=set, init=False)
    _woken: Dict[str, Dict[str, Any]] = field(default_factory=dict, init=False)
    _opened: Dict[str, str] = field(default_factory=dict, init=False)
    _opener_names: Dict[str, str] = field(default_factory=dict, init=False)
    _signed: Dict[str, Dict[str, Any]] = field(default_factory=dict, init=False)
    _turns: Dict[str, int] = field(default_factory=dict, init=False)

    @classmethod
    def in_memory(cls, app: AgentSpec, **facts: Any) -> "AgentRecorder":
        """A recorder that keeps the record in this process: what an
        `AgentspecHost` records when given none — a script's, a test's. ``sent``
        holds each body as it would have been sent; `entries` reads them.

        Parameters
        ----------
        app : AgentSpec
            The agent, as its spec says it.
        **facts : Any
            The recorder's other fields (``purpose``, ``woken_by``…).

        Returns
        -------
        AgentRecorder
            The recorder, its ``send`` keeping in memory.
        """
        recorder = cls(app=app, sent=[], **facts)

        async def keep(body: Dict[str, Any]) -> None:
            assert recorder.sent is not None
            recorder.sent.append(body)

        recorder.send = keep
        return recorder

    @property
    def entries(self) -> List[Dict[str, Any]]:
        """The entries kept in memory, each with its body's facts —
        ``session_uid``, ``opened_by``, ``woken_by`` — beside its ``kind``,
        ``summary`` and ``payload``; ``[]`` for a recorder that sends.
        """
        kept: List[Dict[str, Any]] = []
        for body in self.sent or []:
            facts = {k: v for k, v in body.items() if k != "entries"}
            kept.extend({**facts, **entry} for entry in body.get("entries") or [])
        return kept

    def kept(self, kind: str) -> bool:
        # Nothing is kept of a conversation without an account.
        from agent_runtimes.agents.anonymous_shared import anonymous_shared_runtime

        if anonymous_shared_runtime() or self.visitors:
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
                "summary": redact(summary)[:2000],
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

    async def keep_said(
        self,
        session: str,
        sound: bytes,
        *,
        content_type: str,
        language: str = "",
        seconds: float = 0.0,
    ) -> str:
        """Keep what the person said in ``session`` as sound, when
        the agent's record keeps ``audio`` and a person known opened
        it: ai-agents keeps the sound, the record points at it. Why it was
        not kept, in a sentence, or ``""``.
        """
        if self.purpose == "test" or not self.kept("audio"):
            return "This agent's record does not keep what is said as sound."
        opener = self.opener(session)
        if not opener:
            return "Sound is kept only for a person who is signed in."
        params = {
            "agentspec_uid": self.agentspec_uid or self.app.id,
            "session_uid": session,
            "deployment_uid": self.deployment_uid,
            "version": self.version,
            "opened_by": opener,
            "keep_days": keep_days_of(self.app),
            "turn": self._turns.get(session, 0),
            "seconds": round(max(0.0, float(seconds or 0.0)), 2),
            "language": str(language or "")[:35],
        }
        try:
            await self.keep_sound(sound, content_type=content_type, params=params)
        except RecordNotSent as refused:
            logger.warning("%s", refused)
            return str(refused)
        return ""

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
                # the session (found on r1, 21 October 2026).
                self._started.add(session)
                _RECORDERS[session] = self
                # And who the session is: its opener, as signed, and what woke
                # it — or every entry of the new agent's turns goes to the
                # record with no opener, and the person's own read of the
                # session leaves them out (found on r1, 22 October 2026: a
                # Codex turn after a swap had its `turn` row unread).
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
                    **(written := session_facts(self._named(session, facts))),
                    # A runtime started by hand says which process holds the
                    # session, so that a listing of this machine's sessions
                    # can tell an open one from one whose process is gone
                    # (`local_rule`).
                    **(
                        {"held_by": held_by}
                        if written["runs_on"] == {"kind": "runtime", "uid": "local"}
                        and (held_by := local_holder())
                        else {}
                    ),
                },
            )

    def facts_of(self, session: str) -> Dict[str, Any]:
        """The session's shape when nothing said it: the live session's own
        when the runtime holds one; else the agent it extends, without its
        version — and the agent itself when it names no agent, as the
        record's re-index names one (``reindex_sessions``).

        A run that came before its session was opened (a hosted page's chat
        sends its first turn at once) wrote a ``session`` entry naming an
        agent of ``""`` (found on r1, 27 November 2026); so did every start
        that gave no facts — a harness's session, a schedule's tick, a
        question asked — (found on run1, 29 November 2026: a Code Explainer's
        sessions, and most of the record's, listed nowhere).
        """
        from agent_runtimes.agents.sessions import _SESSIONS

        live = _SESSIONS.get(session)
        facts = dict(live.facts()) if live is not None else {}
        if not str(facts.get("agent") or ""):
            facts["agent"] = agent_id_of(self.app) or str(self.app.id or "")
        return facts

    def _named(self, session: str, facts: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
        """``facts``, with an agent: :meth:`facts_of`'s when they name none."""
        given = dict(facts or {})
        if str(given.get("agent") or ""):
            return given
        known = self.facts_of(session)
        return {**known, **{key: value for key, value in given.items() if key != "agent" and value not in (None, "")}}

    def forget_started(self, session: str) -> None:
        """Let ``start`` say ``session`` started again: a resume on this
        runtime writes its own ``session`` entry, as a first open does.
        """
        self._started.discard(session)

    # --- the session's own entries ---------------------------------------

    def _session_entry(
        self, session: str, kind: str, summary: str, payload: Dict[str, Any]
    ) -> None:
        """One of the session's own entries, sent at once when a loop runs."""
        _SESSION.set(session)
        self.add(kind, summary, payload)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        send_later(session, self.flush(session))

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

    def cloned(
        self, session: str, *, source: str = "", target: str = "", at_turn: int
    ) -> None:
        """A clone: on the source, ``to`` the clone; on the clone,
        ``from`` the source — both at the turn it was cut at.
        """
        if bool(source) == bool(target):
            raise ValueError("A cloned entry names its source or its target, not both.")
        self._session_entry(
            session,
            "cloned",
            f"Cloned from {source} at turn {at_turn}"
            if source
            else f"Cloned to {target} at turn {at_turn}",
            {
                **({"from": source} if source else {"to": target}),
                "at_turn": at_turn,
            },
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
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        send_later(session, self.flush(session))

    def exported(
        self, session: str, *, by: str, entries: int, redactions: int, digest: str
    ) -> None:
        """The session was exported: who, how many entries, how many
        values redacted, the file's digest.
        """
        self._session_entry(
            session,
            "exported",
            f"Exported {entries} entries, {redactions} redactions",
            {"by": by, "entries": entries, "redactions": redactions, "digest": digest},
        )

    def imported(
        self,
        session: str,
        *,
        digest: str,
        exported_at: str,
        exported_by: str,
        redactions: int,
        file_version: int,
        current_version: int,
        source_uid: str,
    ) -> None:
        """The session was imported from a file: its lineage, said
        with the agent versions when they differ.
        """
        self._session_entry(
            session,
            "imported",
            f"Imported from a file exported {exported_at} ({redactions} redactions)"
            + (
                f"; the file is version {file_version} of the agent, this is {current_version}"
                if file_version != current_version
                else ""
            ),
            {
                "digest": digest,
                "exported_at": exported_at,
                "exported_by": exported_by,
                "redactions": redactions,
                "file_version": file_version,
                "current_version": current_version,
                "source_uid": source_uid,
            },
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

    def titled(self, session: str, *, title: str, archived: bool) -> None:
        """The session's title and archive flag, as they stand now."""
        self._session_entry(
            session,
            "titled",
            title or ("Archived" if archived else "Untitled"),
            {"title": title, "archived": archived},
        )

    def _body(self, session: str, entries: List[Dict[str, Any]]) -> Dict[str, Any]:
        """What is sent to ai-agents for a session's entries."""
        return {
            "agentspec_uid": self.agentspec_uid or self.app.id,
            "session_uid": session,
            "deployment_uid": self.deployment_uid,
            "version": self.version,
            "purpose": self.purpose,
            "launch_uid": self.launch_uid,
            "woken_by": self.woken(session),
            "opened_by": self.opener(session),
            "keep_days": keep_days_of(self.app),
            "entries": entries,
        }

    async def settled(self, session: str) -> None:
        """Wait until every send of ``session``'s record in flight is done,
        then send what is still pending: what a stream's end waits for,
        so nothing of the turn is lost to a runtime stopped as
        the stream ends. Never fails: a record is never worth a run.
        """
        while _SENDING.get(session):
            # Shielded: whoever waits may be cancelled — a turn whose client
            # stopped reading — and a cancelled gather cancels what it
            # gathers, which lost the entries a send had taken to send.
            await asyncio.gather(
                *(asyncio.shield(sending) for sending in list(_SENDING[session])),
                return_exceptions=True,
            )
            # Sends that are done leave the set in their callbacks, which a
            # gather of done tasks does not wait for: let them run.
            await asyncio.sleep(0)
        await self.flush(session)

    async def flush(self, session: str) -> None:
        entries = self._pending.pop(session, [])
        if not entries:
            return
        body = self._body(session, entries)
        try:
            await self.send(body)
        except Exception as error:  # noqa: BLE001 - a record is never worth a run
            logger.warning("The record of %s was not sent: %s", body["agentspec_uid"], error)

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
                "summary": redact(title)[:2000],
                "payload": redacted(
                    {"title": title, "tags": list(tags), "metadata": dict(metadata)}
                ),
            }
        )
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        send_later(session, self.flush(session))

    async def feedback(
        self,
        session: str,
        *,
        liked: bool,
        comment: str = "",
        by: str = "",
        message: str = "",
    ) -> Dict[str, Any]:
        """Write a person's word on a session to the record, and send it now.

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
        said = redact(comment.strip())[:COMMENT_LIMIT]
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
        await self.send(self._body(session, [entry]))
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
        asked = redact(asked.strip())[:TURN_LIMIT]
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
                "answered": redact(answered.strip())[:TURN_LIMIT],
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

    def answered(self, tool: str, under: str, outcome: str, note: str = "") -> None:
        """What a person answered when they were asked: an entry of its own.

        ``outcome`` is ``approved``, ``declined`` or ``unanswered``; ``under``
        the rule or Gate it was asked under, in its sentence.
        """
        said = redact(note.strip())[:COMMENT_LIMIT]
        self.add(
            "approval",
            f"{tool}: {ANSWERS.get(outcome, outcome)}" + (f": {said}" if said else ""),
            {"tool": tool, "outcome": outcome, "asked_under": under, "note": said},
        )

    def ran(self, session: str) -> None:
        """Say that a run of ``session`` began, and send it now.

        What Activity reads as *in progress*: a run that began and has not
        answered yet. Sent at once, with the session's start when it is its
        first run, in a task of its own; never fails the run.
        """
        _SESSION.set(session)
        self.add("run", f"{self.app.name} is working", {})
        send_later(session, self.flush(session))

    def asked(self, session: str, kind: str) -> None:
        """Say that the agent asked the person and waits for the answer
        (`agent.ask`), and send it now: ai-agents tells whoever opened the
        session — on their phone too. Its kind only, never the
        question's words, which the conversation keeps.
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
        send_later(session, self.flush(session))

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


@dataclass
class AgentRecordCapability(AbstractCapability[Any]):
    """Write the record of an agent's sessions.

    Sent when the run ends — and, since a client that has its answer may go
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
        asked = self._asked(ctx)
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
                "arguments": _short(args),
                "result": _short(result, 300),
            },
        )
        return result

    async def _close(
        self,
        ctx: RunContext[Any],
        status: str,
        summary: str,
        payload: Dict[str, Any],
        answered: Optional[str] = None,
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
            self.recorder.turned(self._asked(ctx), answered, spoken)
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
        # after it from the record (2026-10-10).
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
        finally:
            # First, before closing what it wraps: closing an MCP server's
            # stream from another task raises (anyio's cancel scope), and
            # nothing after a raise in a `finally` runs.
            if (cancelled or (final and not called)) and key in self._sessions:
                # The answer is given, or the client went: sent now, in a task
                # of its own, which neither a cancellation nor a client that
                # stops reading at `RUN_FINISHED` (and stops the runtime with
                # it, as the terminal does) takes away.
                answer = self._answers.get(key, "")
                task = send_later(
                    self._sessions[key],
                    self._close(
                        ctx,
                        "answered" if final else "gone",
                        _short(answer, 300),
                        {"length": len(answer)},
                        # A client gone before the answer leaves no turn.
                        answered=answer if final else None,
                    ),
                )
                # Held until done: a task nothing refers to may be collected.
                self._sending.add(task)
                task.add_done_callback(self._sending.discard)
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()

    async def after_run(self, ctx: RunContext[Any], *, result: Any) -> Any:
        output = getattr(result, "output", "")
        await self._close(
            ctx,
            "answered",
            _short(output, 300),
            {"length": len(str(output))},
            answered=str(output),
        )
        return result

    async def on_run_error(self, ctx: RunContext[Any], *, error: BaseException) -> Any:
        # A run a rule or a check stopped is recorded too: that is when it
        # matters — its turn with it, so a session whose only turn was
        # refused has a turn to list and resume from.
        await self._close(
            ctx,
            "stopped",
            f"Stopped: {_short(error, 300)}",
            {"error": type(error).__name__},
            answered=f"Stopped: {error}",
        )
        raise error


__all__ = [
    "RUNTIME_AGENT_PREFIX",
    "SESSION_KINDS_OF",
    "SESSION_KIND_LABELS",
    "session_kind_label",
    "ALWAYS_KEPT",
    "invocation_of",
    "invoked",
    "ANSWERS",
    "AgentRecordCapability",
    "AgentRecorder",
    "COMMENT_LIMIT",
    "INCLUDED_BY",
    "RUN_ENDS",
    "SESSION_KINDS",
    "SESSION_STATES",
    "no_lineage",
    "runtime_runs_on",
    "send_to_store",
    "session_facts",
    "session_from_entries",
    "session_kind",
    "session_state_of",
    "RecordNotSent",
    "TURN_LIMIT",
    "agentspec_uid_of_runtime_agent",
    "agent_recorder",
    "current_session",
    "keep_agent_recorder",
    "keep_days_of",
    "kept_of",
    "recorder_of",
    "send_to_ai_agents",
    "own_token_for",
    "persons_own_token",
    "token_for",
]
