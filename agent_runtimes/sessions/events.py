# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Session events: what a runtime tells the platform of a session as it happens.

A runtime writes no session record. What those writes used to drive — the
inbox's notices, the hosts' fan-out of a finished turn, the agent's incidents,
the conformance evidence, the Operator's session objects staying current — is
driven by events the runtime emits to ai-agents after each turn:

``POST {DATALAYER_AI_AGENTS_URL}/api/ai-agents/v1/agents/sessions/{address}/events``
(`EVENTS_PATH`) with ``{kind, at, turn?, usage?, name?, question?, error?,
run?, tool?, outcome?, decision?, because?, command?, via?}`` and the kinds
`KINDS`: ``turn.completed`` (the turn's number, the usage so far, the name
once set, and ``via``, which way the turn came — one of `VIAS`),
``question.asked`` (the agent waits for the person: the question's words
and type), ``question.answered``, ``run.failed`` (a sentence, and ``via``),
``run.finished``, ``tool.called`` (the tool's name, its ``outcome`` — one
of `OUTCOMES`: ``ran``, ``refused`` by the person asked, ``failed``,
``against_rules`` when a rule stopped it with nobody asked — and, when the
agent's rules decided the call, the ``decision`` the rules took, ``do_it``,
``ask_first``, ``if_asked`` or ``leave_to_me``, why in ``because``, and the
``command`` a code tool was to run).

Sent with the caller's bearer when the turn has one, but for the ask token of a
question through a client (`sessions.asked`), which is no sign-in; else with the token
the runtime acts on the platform with (`record.token_for`), else the
runtime's own; always beside the proof that this runtime was launched for
its deployment (`principal.runtime_proof_header`, the
``X-Datalayer-Runtime-Proof`` header) when it holds one, so that ai-agents
knows the event is the agent's side's and not a person's own post.
Fire-and-forget, a short timeout, one warning log on a failure — a session
never waits on an event — and nothing at all on a runtime with no platform
URL configured (a machine's local runtime).

A session nobody's account holds (a visitor's, an embed's visitor's) has no
object of the Operator's, so ai-agents takes none of its events: its turns
are counted a minute at a time instead (`sessions.traffic`), as are the
turns that come with no session at all (MCP, A2A, the API, the web page,
ACP) and the feedback a caller reports; a call of one of the agent's own
operations (`OPERATION_VIAS`) is counted under the operation's name.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

logger = logging.getLogger(__name__)

#: The kinds of event a session emits.
KINDS = (
    "turn.completed",
    "question.asked",
    "question.answered",
    "run.failed",
    "run.finished",
    "tool.called",
)

#: What came of a tool call (``tool.called``): it ran, the person asked refused
#: it, it failed, or a rule stopped it with nobody asked.
OUTCOMES = ("ran", "refused", "failed", "against_rules")

#: Which way a turn came to the agent: the one vocabulary of the platform,
#: which ai-agents validates against and Agent Server's Traffic counts by.
#: ``chat`` — its chat (Datalayer's page, Studio, the chat at its agent host,
#: a Vercel AI chat); ``embed`` — its chat on another website; ``host`` — a
#: messaging app (Slack, Discord, WhatsApp…); ``voice`` — spoken in its chat;
#: ``trigger`` — a run the platform started for it (a schedule, an event,
#: another agent, as its principal); ``mcp``, ``a2a``, ``api``, ``web`` — its
#: MCP server, A2A, its REST API, its web page; ``pap`` — an operation a
#: person approved through their personal agent; ``acp`` — an editor, over
#: ACP; ``unknown`` — what cannot be told (an event of a runtime that did
#: not say it is read so).
VIAS = (
    "chat",
    "embed",
    "host",
    "voice",
    "trigger",
    "mcp",
    "a2a",
    "api",
    "web",
    "pap",
    "acp",
    "unknown",
)

#: How a caller says its task went (``feedback.reported``), and nothing else:
#: no words of theirs are kept.
FEEDBACK = ("worked", "partly", "failed")

#: Who a turn counted without a session is of (`sessions.traffic`): a
#: visitor nobody knows, or a caller who said who they are.
AUDIENCES = ("visitor", "signed_in")

#: The ways whose turn is the call of one operation of the agent's own spec
#: (its ``openapi``'s ``operationId``, a closed set): what the caller came
#: for is known there with no classifier, and counted (`sessions.traffic`).
#: A turn of any other way — a chat, A2A, ACP — is words, and is not classed.
OPERATION_VIAS = ("mcp", "api", "web", "pap")

#: What an operation's name is counted as: letters, digits, ``_``, ``.``
#: and ``-``, a letter or a digit first, 64 characters at most. A name of
#: the spec written otherwise is counted with `OTHER_OPERATION`.
OPERATION_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"

#: Where the operations past `OPERATIONS_A_MINUTE`, and those whose name is
#: not of `OPERATION_PATTERN`, are counted together.
OTHER_OPERATION = "(other)"

#: How many operations one minute names at most on a runtime, by name: the
#: turns of any further one are counted with `OTHER_OPERATION`.
OPERATIONS_A_MINUTE = 20

#: How many rows of minutes one send carries at most: the rest goes with
#: the next (`sessions.traffic`).
MINUTE_ROWS_A_SEND = 2000

#: The tool every agent's MCP server offers beside its operations
#: (`addresses.mcp`): no operation of a spec takes its name
#: (`agents.loading.load_agent` refuses it).
REPORT_OUTCOME = "report_outcome"

_OPERATION = re.compile(OPERATION_PATTERN)


def operation_named(name: Any) -> bool:
    """Whether ``name`` is one an operation is counted under: of
    `OPERATION_PATTERN`, or `OTHER_OPERATION`.
    """
    return isinstance(name, str) and (
        name == OTHER_OPERATION or _OPERATION.fullmatch(name) is not None
    )


#: Where ai-agents takes a session's events, under its URL.
EVENTS_PATH = "/api/ai-agents/v1/agents/sessions/{address}/events"

#: How long a send may take before it is let go.
TIMEOUT_SECONDS = 5.0

#: The variable that names the platform's ai-agents: unset, nothing is emitted.
AI_AGENTS_URL_VARIABLE = "DATALAYER_AI_AGENTS_URL"

#: A transport standing in for the network (a test); ``None`` for httpx's own.
_TRANSPORT: Optional[Any] = None

#: The sends in flight, held so that none is collected before it is done.
_SENDING: Set["asyncio.Task[Any]"] = set()


def use_events_transport(transport: Optional[Any]) -> None:
    """What the events are sent through: an ``httpx`` transport standing in
    for ai-agents in a test; ``None`` puts the network back.
    """
    global _TRANSPORT
    _TRANSPORT = transport


def ai_agents_url() -> str:
    """Where the platform's ai-agents is, as configured; ``""`` on a runtime
    that is configured none (a local runtime emits nothing).
    """
    return (os.environ.get(AI_AGENTS_URL_VARIABLE) or "").strip().rstrip("/")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _token(bearer: str, deployment_uid: str) -> str:
    """What an event is signed with: the caller's bearer, else what the
    runtime acts on the platform with for that deployment (its principal's
    token; the person's or the runtime's for a session of no deployment),
    else the runtime's own token.
    """
    if bearer:
        return bearer
    from agent_runtimes.agents.record import token_for

    token, _ = token_for(deployment_uid)
    if token:
        return token
    from agent_runtimes.agents.callers import runtime_token

    return runtime_token()


def _destination(
    address: str, bearer: str, deployment_uid: str
) -> tuple[str, Dict[str, str]]:
    """Where an event goes and what it is sent with. With the caller's bearer,
    ai-agents' usual address. Without one, the call is made as the
    deployment's principal: to the address its token is put in for
    (`principal.principal_address`). Either way with the proof this runtime
    was launched for its deployment, when it holds one.
    """
    from agent_runtimes.agents.principal import (
        principal_address,
        runtime_proof_header,
    )
    from agent_runtimes.sessions.asked import is_ask_token

    if is_ask_token(bearer):
        # No sign-in, and the turn may outlive it: the event is the agent's side's.
        bearer = ""
    url = ai_agents_url()
    headers = {"Authorization": f"Bearer {_token(bearer, deployment_uid)}"}
    # The proof beside any bearer: the event is the agent's side's, which
    # Agent Server's Traffic counts, never a person's own post.
    headers.update(runtime_proof_header(url))
    if not bearer:
        if deployment_uid:
            url = principal_address(deployment_uid, url).rstrip("/")
    return url + EVENTS_PATH.format(address=address), headers


async def send_event(
    address: str,
    kind: str,
    *,
    bearer: str = "",
    deployment_uid: str = "",
    **fields: Any,
) -> bool:
    """Send one event, now: whether ai-agents took it. A failure is one
    warning, never an exception. Nothing is sent, and ``False`` answered,
    on a runtime with no platform URL. ``deployment_uid`` names the
    deployment the session is of, when it is of one: without a
    bearer, the event is sent as its principal (`_destination`).

    Raises
    ------
    ValueError
        For a kind that is none of `KINDS`.
    """
    if kind not in KINDS:
        raise ValueError(
            f"There is no session event {kind!r}: one of {', '.join(KINDS)}."
        )
    via = fields.get("via")
    if via is not None and via not in VIAS:
        raise ValueError(
            f"There is no way {via!r} a turn comes: one of {', '.join(VIAS)}."
        )
    outcome = fields.get("outcome")
    if outcome is not None and outcome not in OUTCOMES:
        raise ValueError(
            f"There is no outcome {outcome!r} of a tool call: one of {', '.join(OUTCOMES)}."
        )
    if not ai_agents_url():
        return False
    import httpx

    body: Dict[str, Any] = {"kind": kind, "at": _now(), **fields}
    try:
        url, headers = _destination(address, bearer, deployment_uid)
        async with httpx.AsyncClient(
            timeout=TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            response = await client.post(url, json=body, headers=headers)
    except Exception as error:  # noqa: BLE001 - said once; a session never waits on an event
        logger.warning(
            "Session %s: the event %s was not sent: %s", address, kind, error
        )
        return False
    if response.status_code >= 300:
        logger.warning(
            "Session %s: the event %s was refused (%s): %s",
            address,
            kind,
            response.status_code,
            response.text[:200],
        )
        return False
    return True


def emit(
    address: str,
    kind: str,
    *,
    bearer: str = "",
    deployment_uid: str = "",
    **fields: Any,
) -> None:
    """Send one event in a task of its own, fire-and-forget: the session goes
    on at once. Outside a running loop, or with no platform URL, nothing is sent.
    """
    if not ai_agents_url():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(
        send_event(
            address, kind, bearer=bearer, deployment_uid=deployment_uid, **fields
        )
    )
    _SENDING.add(task)
    task.add_done_callback(_SENDING.discard)


async def settled() -> None:
    """Wait for the events in flight on this loop (a test, a runtime
    stopping). A send left on a loop that is gone is forgotten.
    """
    loop = asyncio.get_running_loop()
    ours = [task for task in _SENDING if task.get_loop() is loop]
    # A list, not a generator: the set is not changed while it is iterated.
    _SENDING.difference_update(
        [task for task in _SENDING if task.get_loop() is not loop]
    )
    if ours:
        await asyncio.gather(*ours, return_exceptions=True)


__all__ = [
    "AI_AGENTS_URL_VARIABLE",
    "AUDIENCES",
    "EVENTS_PATH",
    "FEEDBACK",
    "KINDS",
    "MINUTE_ROWS_A_SEND",
    "OPERATIONS_A_MINUTE",
    "OPERATION_PATTERN",
    "OPERATION_VIAS",
    "OTHER_OPERATION",
    "OUTCOMES",
    "REPORT_OUTCOME",
    "VIAS",
    "TIMEOUT_SECONDS",
    "ai_agents_url",
    "emit",
    "operation_named",
    "send_event",
    "settled",
    "use_events_transport",
]
