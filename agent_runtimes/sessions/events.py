# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Session events: what a runtime tells the platform of a session as it happens.

A runtime writes no session record. What those writes used to drive — the
inbox's notices, the hosts' fan-out of a finished turn, the agent's incidents,
the conformance evidence, the Operator's session objects staying current — is
driven by events the runtime emits to ai-agents after each turn:

``POST {DATALAYER_AI_AGENTS_URL}/api/ai-agents/v1/sessions/{address}/events``
with ``{kind, at, turn?, usage?, title?, question?, error?, run?, tool?}`` and
the kinds `KINDS`: ``turn.completed`` (the turn's number, the usage so far,
the title once set), ``question.asked`` (the agent waits for the person: the
question's words and type), ``question.answered``, ``run.failed`` (a
sentence), ``run.finished``, ``tool.called`` (name, outcome).

Sent with the caller's bearer when the turn has one, else with the token
the runtime acts on the platform with (`record.token_for`), else the
runtime's own; fire-and-forget, a short timeout, one warning log on a
failure — a session never waits on an event — and nothing at all on a
runtime with no platform URL configured (a machine's local runtime).
"""

from __future__ import annotations

import asyncio
import logging
import os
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


def _token(bearer: str) -> str:
    """What an event is signed with: the caller's bearer, else what the
    runtime acts on the platform with, else the runtime's own token.
    """
    if bearer:
        return bearer
    from agent_runtimes.agents.record import token_for

    token, _ = token_for("")
    if token:
        return token
    from agent_runtimes.agents.callers import runtime_token

    return runtime_token()


async def send_event(
    address: str, kind: str, *, bearer: str = "", **fields: Any
) -> bool:
    """Send one event, now: whether ai-agents took it. A failure is one
    warning, never an exception. Nothing is sent, and ``False`` answered,
    on a runtime with no platform URL.

    Raises
    ------
    ValueError
        For a kind that is none of `KINDS`.
    """
    if kind not in KINDS:
        raise ValueError(f"There is no session event {kind!r}: one of {', '.join(KINDS)}.")
    url = ai_agents_url()
    if not url:
        return False
    import httpx

    body: Dict[str, Any] = {"kind": kind, "at": _now(), **fields}
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            response = await client.post(
                f"{url}/api/ai-agents/v1/sessions/{address}/events",
                json=body,
                headers={"Authorization": f"Bearer {_token(bearer)}"},
            )
    except Exception as error:  # noqa: BLE001 - said once; a session never waits on an event
        logger.warning("Session %s: the event %s was not sent: %s", address, kind, error)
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


def emit(address: str, kind: str, *, bearer: str = "", **fields: Any) -> None:
    """Send one event in a task of its own, fire-and-forget: the session goes
    on at once. Outside a running loop, or with no platform URL, nothing is sent.
    """
    if not ai_agents_url():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(send_event(address, kind, bearer=bearer, **fields))
    _SENDING.add(task)
    task.add_done_callback(_SENDING.discard)


async def settled() -> None:
    """Wait for the events in flight (a test, a runtime stopping)."""
    if _SENDING:
        await asyncio.gather(*list(_SENDING), return_exceptions=True)


__all__ = [
    "AI_AGENTS_URL_VARIABLE",
    "KINDS",
    "TIMEOUT_SECONDS",
    "ai_agents_url",
    "emit",
    "send_event",
    "settled",
    "use_events_transport",
]
