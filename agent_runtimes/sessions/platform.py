# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a cloud runtime tells the platform of a session's lifecycle, through
Runtimes: the Operator's ``AgentSession`` object.

On Datalayer a session's existence and lifecycle are the Operator's: one
``AgentSession`` object per cloud session, open or paused, reached through
Runtimes' sessions API (``{DATALAYER_RUNTIMES_URL}/api/runtimes/v1/sessions``,
`SESSIONS_PATH`), which names the caller to the Operator from their bearer.
A runtime that runs on Datalayer (`runtime_locality` says ``cloud``) and knows
where Runtimes is calls it with the **person's bearer** whenever a person
opens, pauses, resumes or ends a session; a local runtime, or a runtime with
no Runtimes URL, does nothing here.

- **Opened** (`open_on_platform`): ``POST …/sessions`` with what the
  Operator's opening wants (`opening_of`): ``session_uid``, ``agent_uid``,
  ``runs {kind: agent, agentspecUid, deploymentUid, agentSpecId, harness}``,
  ``placement {engine: datalayer, runtimeUid}``, ``opened_by``, ``purpose``,
  ``title``. Awaited before the session's first run, so no event of the
  session reaches ai-agents before the Operator knows it; a refusal or a
  failure is one warning, never an error of the session.
- **Paused, resumed** (`report`): ``PATCH …/sessions/{session_uid}`` with
  ``{state: paused | open}``, fire-and-forget as the session events are.
- **Ended** (`end_on_platform`): ``PATCH …/sessions/{session_uid}
  {state: ended, why}``, awaited: the Operator exports the conversation from
  this runtime by calling its ``DELETE …/sessions/{session_uid}`` with the
  runtime's own token, keeps it as an ended conversation and deletes its
  object; the person is answered what the Operator answered. One writer of
  the ended conversation: a person's ``DELETE`` on a cloud runtime goes
  through here, the platform's deletes locally.

Who goes through here: a person or a host with a bearer (`through_runtimes`).
A visitor, an embed's visitor and a deployment's principal have no object of
the Operator's; the platform itself (the pod, the runtime's own token) is the
Operator calling back.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, Mapping, Optional, Set, Tuple

from agent_runtimes.sessions.addresses import CLOUD

logger = logging.getLogger(__name__)

#: The variable that names the platform's Runtimes service: unset, nothing is sent.
RUNTIMES_URL_VARIABLE = "DATALAYER_RUNTIMES_URL"

#: The variable that names this runtime to the platform (`placement.runtimeUid`).
RUNTIME_ID_VARIABLE = "DATALAYER_RUNTIME_ID"

#: Runtimes' sessions API, under its URL: the Operator's ``AgentSession`` objects.
SESSIONS_PATH = "/api/runtimes/v1/sessions"

#: How long an opening is waited for before the session runs anyway.
OPEN_TIMEOUT_SECONDS = 10.0

#: How long a pause's or a resume's report may take before it is let go.
REPORT_TIMEOUT_SECONDS = 5.0

#: How long an end is waited for: the Operator exports the conversation from
#: this runtime meanwhile (its own export waits up to 120 s).
END_TIMEOUT_SECONDS = 150.0

#: The callers whose sessions the Operator keeps objects of.
PERSONS = ("person", "host")

#: A transport standing in for the network (a test); ``None`` for httpx's own.
_TRANSPORT: Optional[Any] = None

#: The reports in flight, held so that none is collected before it is done.
_REPORTING: Set["asyncio.Task[Any]"] = set()


class PlatformUnreachable(RuntimeError):
    """Runtimes did not answer, said in a sentence."""


def use_platform_transport(transport: Optional[Any]) -> None:
    """What the calls go through: an ``httpx`` transport standing in for
    Runtimes in a test; ``None`` puts the network back.
    """
    global _TRANSPORT
    _TRANSPORT = transport


def runtimes_url() -> str:
    """Where the platform's Runtimes is, as configured; ``""`` when none is."""
    return (os.environ.get(RUNTIMES_URL_VARIABLE) or "").strip().rstrip("/")


def runtime_uid() -> str:
    """The uid of this runtime as the platform names it; ``""`` on a machine."""
    return (os.environ.get(RUNTIME_ID_VARIABLE) or "").strip()


def on_platform() -> bool:
    """Whether this runtime's sessions are the Operator's: a cloud runtime
    that knows where Runtimes is.
    """
    from agent_runtimes.sessions.agents import runtime_locality

    return bool(runtimes_url()) and runtime_locality() == CLOUD


def through_runtimes(caller: Any, bearer: str) -> bool:
    """Whether a caller's call on a session goes through Runtimes: on the
    platform, a person or a host with their bearer. The platform itself (the
    pod, the runtime's own token: the Operator calling back), a visitor, an
    embed's visitor and a principal act on this runtime alone.
    """
    return bool(bearer) and getattr(caller, "kind", "") in PERSONS and on_platform()


def _headers(bearer: str) -> Dict[str, str]:
    return {
        "Authorization": bearer
        if bearer.lower().startswith("bearer ")
        else f"Bearer {bearer}"
    }


def opening_of(live: Any) -> Dict[str, Any]:
    """What the Operator's opening takes (`agent_sessions.spec_of`), of a
    session this runtime holds: its uids, what it runs, where it runs, who
    opened it, its purpose and its title.
    """
    instance: Mapping[str, Any] = getattr(live, "instance", None) or {}
    runs: Dict[str, Any] = {"kind": "agent", "agentSpecId": str(live.agent_spec or "")}
    agentspec_uid = str(instance.get("agentspec_uid") or "")
    if agentspec_uid:
        runs["agentspecUid"] = agentspec_uid
    if live.deployment_uid:
        runs["deploymentUid"] = live.deployment_uid
    harness = live.harness
    if harness:
        runs["harness"] = harness
    opened_by = getattr(live.opened_by, "uid", "") or ""
    body: Dict[str, Any] = {
        "session_uid": live.uid,
        "agent_uid": live.agent_uid,
        "runs": runs,
        "placement": {"engine": "datalayer", "runtimeUid": runtime_uid()},
        "opened_by": opened_by,
        "purpose": str(instance.get("purpose") or ""),
    }
    if live.title:
        body["title"] = live.title
    return body


async def open_on_platform(live: Any, bearer: str) -> bool:
    """The Operator told of a session opened on this runtime, before its
    first run: ``POST …/sessions`` as the person. Whether it took it; a
    refusal or a failure is one warning. Nothing is sent, and ``False``
    answered, when the session is not a person's on the platform.
    """
    if not through_runtimes(live.opened_by, bearer):
        return False
    import httpx

    body = opening_of(live)
    try:
        async with httpx.AsyncClient(
            timeout=OPEN_TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            answered = await client.post(
                runtimes_url() + SESSIONS_PATH, json=body, headers=_headers(bearer)
            )
    except Exception as error:  # noqa: BLE001 - said once; the session runs anyway
        logger.warning(
            "Session %s: the platform was not told it opened: %s", live.address, error
        )
        return False
    if answered.status_code >= 300:
        logger.warning(
            "Session %s: the platform refused its opening (%s): %s",
            live.address,
            answered.status_code,
            answered.text[:200],
        )
        return False
    return True


async def send_report(session_uid: str, bearer: str, **changes: Any) -> bool:
    """Report a change of a session to the Operator, now: ``PATCH
    …/sessions/{session_uid}`` with the changes (``state``, ``why``, ``title``,
    ``active``…). Whether it was taken; a failure is one warning.
    """
    import httpx

    try:
        async with httpx.AsyncClient(
            timeout=REPORT_TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            answered = await client.patch(
                f"{runtimes_url()}{SESSIONS_PATH}/{session_uid}",
                json=dict(changes),
                headers=_headers(bearer),
            )
    except Exception as error:  # noqa: BLE001 - said once; a session never waits on a report
        logger.warning(
            "Session %s: the platform was not told %s: %s", session_uid, changes, error
        )
        return False
    if answered.status_code >= 300:
        logger.warning(
            "Session %s: the platform refused %s (%s): %s",
            session_uid,
            changes,
            answered.status_code,
            answered.text[:200],
        )
        return False
    return True


def report(live: Any, bearer: str, **changes: Any) -> None:
    """Report a change of a session a person made — paused, resumed — in a
    task of its own, fire-and-forget: the session goes on at once. Nothing
    is sent when the session is not a person's on the platform.
    """
    if not through_runtimes(live.opened_by, bearer):
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(send_report(live.uid, bearer, **changes))
    _REPORTING.add(task)
    task.add_done_callback(_REPORTING.discard)


async def end_on_platform(session_uid: str, bearer: str, why: str) -> Tuple[int, Any]:
    """A person's end of a session, through Runtimes: ``PATCH …/sessions/{session_uid}
    {state: ended, why}``, awaited. The Operator exports the conversation from
    this runtime (its ``DELETE`` with the runtime's own token) and keeps it;
    answered as the Operator answered: the status and the JSON body.

    Raises
    ------
    PlatformUnreachable
        When Runtimes did not answer.
    """
    import httpx

    try:
        async with httpx.AsyncClient(
            timeout=END_TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            answered = await client.patch(
                f"{runtimes_url()}{SESSIONS_PATH}/{session_uid}",
                json={"state": "ended", "why": why},
                headers=_headers(bearer),
            )
    except Exception as error:  # noqa: BLE001 - one sentence to the person
        raise PlatformUnreachable(
            f"The platform did not answer the end of session {session_uid}: {error}"
        ) from None
    try:
        body: Any = answered.json() if answered.content else {}
    except ValueError:
        body = {"detail": answered.text[:300]}
    return answered.status_code, body


async def settled() -> None:
    """Wait for the reports in flight on this loop (a test, a runtime stopping)."""
    loop = asyncio.get_running_loop()
    ours = [task for task in _REPORTING if task.get_loop() is loop]
    _REPORTING.difference_update(
        task for task in _REPORTING if task.get_loop() is not loop
    )
    if ours:
        await asyncio.gather(*ours, return_exceptions=True)


__all__ = [
    "END_TIMEOUT_SECONDS",
    "OPEN_TIMEOUT_SECONDS",
    "PERSONS",
    "REPORT_TIMEOUT_SECONDS",
    "RUNTIMES_URL_VARIABLE",
    "RUNTIME_ID_VARIABLE",
    "SESSIONS_PATH",
    "PlatformUnreachable",
    "end_on_platform",
    "on_platform",
    "open_on_platform",
    "opening_of",
    "report",
    "runtime_uid",
    "runtimes_url",
    "send_report",
    "settled",
    "through_runtimes",
    "use_platform_transport",
]
