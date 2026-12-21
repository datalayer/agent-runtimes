# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your sessions on Datalayer, as the Operator says them.

A cloud session is an ``AgentSession`` object the Operator alone writes, read
by its owner through Runtimes (``GET /api/runtimes/v1/sessions[?state=open|paused]``,
``GET /api/runtimes/v1/sessions/{uid}``) with their Datalayer token: which
sessions exist, each with its agent's ULID (its address), its state, its
title and turns as its runtime reported them, where it runs (``placement``,
``runtime_uid``) and its last activity. A session's conversation is its
runtime's while it runs, and the platform's while it is paused.

An Operator that does not answer is a refusal, in one sentence
(`CloudSessionsRefused`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from agent_runtimes.agents.record import agentspec_uid_of_runtime_agent, session_kind

#: Where Runtimes serves the Operator's sessions API.
SESSIONS_PATH = "/api/runtimes/v1/sessions"

#: The states the Operator holds; an ended session is nobody's.
LIVE_STATES = ("open", "paused")

#: A transport standing in for Runtimes in a test; ``None`` for the network.
_TRANSPORT: Optional[Any] = None


class CloudSessionsRefused(Exception):
    """Your sessions on Datalayer could not be read: said in one sentence."""


def use_operator_transport(transport: Optional[Any]) -> None:
    """What the reads of the Operator's sessions go through: an ``httpx``
    transport standing in for Runtimes in a test; ``None`` puts the network back.
    """
    global _TRANSPORT
    _TRANSPORT = transport


def _runtimes_url() -> str:
    from datalayer_core.utils.urls import DatalayerURLs

    url = str(getattr(DatalayerURLs.from_environment(), "runtimes_url", "") or "")
    if not url:
        raise CloudSessionsRefused(
            "Your sessions on Datalayer cannot be read: no runtimes service is configured (DATALAYER_RUNTIMES_URL)."
        )
    return url.rstrip("/")


async def _ask(token: str, path: str, params: Optional[Dict[str, str]] = None) -> Any:
    import httpx

    if not token:
        raise CloudSessionsRefused(
            "Your sessions on Datalayer are read with your token: sign in with `datalayer sign in`."
        )
    url = f"{_runtimes_url()}{SESSIONS_PATH}{path}"
    try:
        async with httpx.AsyncClient(timeout=10.0, transport=_TRANSPORT) as client:
            return await client.get(
                url, params=params or None, headers={"Authorization": f"Bearer {token}"}
            )
    except httpx.HTTPError as error:
        raise CloudSessionsRefused(
            f"Your sessions on Datalayer could not be read from {url}: {error}"
        ) from None


def _refused(response: Any) -> CloudSessionsRefused:
    try:
        detail = (response.json() or {}).get("detail")
    except ValueError:
        detail = None
    return CloudSessionsRefused(
        f"Datalayer refused to list your sessions ({response.status_code}): "
        f"{str(detail or response.text)[:200]}"
    )


async def operator_sessions(token: str, state: str = "") -> List[Dict[str, Any]]:
    """The person's open and paused sessions as the Operator answers them,
    only the ``state`` named when one is (``open`` or ``paused``).
    """
    response = await _ask(token, "", {"state": state} if state else None)
    if response.status_code >= 300:
        raise _refused(response)
    return [dict(one) for one in (response.json() or {}).get("sessions") or []]


async def operator_session(token: str, uid: str) -> Optional[Dict[str, Any]]:
    """One session as the Operator answers it, or ``None`` when it holds none
    of the caller's by that uid (not theirs, or ended: the record's then).
    """
    response = await _ask(token, f"/{uid}")
    if response.status_code == 404:
        return None
    if response.status_code >= 300:
        raise _refused(response)
    return dict((response.json() or {}).get("session") or {})


def runs_on_of(answer: Mapping[str, Any]) -> Dict[str, Any]:
    """Where a session runs, in the record's words (``runs_on``), from the
    Operator's placement: AgentCore's ARN, a team run's execution, or a runtime.
    """
    placement = answer.get("placement") or {}
    if placement.get("engine") == "agentcore":
        return {
            "kind": "agentcore",
            "arn": (placement.get("agentcore") or {}).get("arn"),
        }
    if placement.get("engine") == "team_run":
        run = placement.get("teamRun") or {}
        return {"kind": "team_run", "execution_id": run.get("executionId")}
    runtime = answer.get("runtime_uid") or placement.get("runtimeUid")
    if runtime:
        return {"kind": "runtime", "uid": runtime}
    return {}


def _moment(epoch: Any) -> str:
    """An epoch in seconds as the record says a moment (ISO 8601, UTC), or ``""``."""
    if epoch in (None, ""):
        return ""
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()


def as_listed(answer: Mapping[str, Any]) -> Dict[str, Any]:
    """An Operator's session in the shape the listings read (`describe`'s):
    its existence, address, state, place, title, turns and last activity,
    all the Operator's.
    """
    runs = answer.get("runs") or {}
    # Every session runs an agent (`runs.kind` agent): one naming its saved
    # agent spec (`agentspecUid`) is that spec's, the others the agent's own.
    spec = str(runs.get("agentSpecId") or "")
    agentspec_uid = str(
        runs.get("agentspecUid") or ""
    ) or agentspec_uid_of_runtime_agent(spec)
    kind = session_kind(agentspec_uid)
    last_activity = _moment(answer.get("last_activity_at"))
    agent_uid = str(answer.get("agent_uid") or answer.get("agentUid") or "")
    return {
        "uid": str(answer.get("session_uid") or ""),
        "agent_uid": agent_uid,
        "address": str(answer.get("address") or "")
        or (f"{agent_uid}:{answer.get('session_uid')}" if agent_uid else ""),
        "state": str(answer.get("state") or ""),
        "kind": kind,
        "agentspec_uid": agentspec_uid,
        "deployment_uid": str(runs.get("deploymentUid") or ""),
        "agent": spec,
        "harness": str(runs.get("harness") or ""),
        "runs_on": runs_on_of(answer),
        "last_activity_at": last_activity,
        "paused_at": _moment(answer.get("paused_at")),
        "title": str(answer.get("title") or ""),
        "turns": int(answer.get("turns") or 0),
        "started_at": str(answer.get("opened_at") or answer.get("started_at") or "")
        or last_activity,
        "locality": "cloud",
        # Whose it is: the account it is held under, and the person who
        # opened it (a visitor on one of your agents is not you).
        "owner_uid": str((answer.get("owner") or {}).get("userUid") or ""),
        "opened_by": str(answer.get("opened_by") or ""),
        # ``test`` for a session a test opened: the web lists real use only.
        "purpose": str(answer.get("purpose") or ""),
    }


async def live_sessions(token: str, state: str = "") -> List[Dict[str, Any]]:
    """The person's open and paused sessions on Datalayer (or those of one
    ``state``), newest activity first.
    """
    answers = await operator_sessions(token, state)
    listed = [as_listed(answer) for answer in answers]
    return sorted(listed, key=lambda one: one["last_activity_at"], reverse=True)


async def live_session(token: str, uid: str) -> Optional[Dict[str, Any]]:
    """One open or paused session on Datalayer, or ``None`` when the
    Operator holds none of the person's by that uid.
    """
    answer = await operator_session(token, uid)
    if answer is None:
        return None
    return as_listed(answer)


__all__ = [
    "CloudSessionsRefused",
    "LIVE_STATES",
    "SESSIONS_PATH",
    "as_listed",
    "live_session",
    "live_sessions",
    "operator_session",
    "operator_sessions",
    "runs_on_of",
    "use_operator_transport",
]
