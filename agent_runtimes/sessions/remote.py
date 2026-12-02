# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A runtime's sessions reached over HTTP: where an agent's sessions are,
and the agent's ULID learnt from the runtime.

A client that knows an agent by the id the runtime serves it under (the
terminal, a deployment's opener, a test's player) asks the runtime for the
agent's ULID (``GET /api/v1/runtime-agents``, each agent with its
``agent_uid``) and addresses its sessions under it
(``/api/v1/agents/{agent_uid}/sessions``).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional


class AgentNotFound(RuntimeError):
    """The runtime serves no such agent, said in a sentence."""


def sessions_url(base: str, agent_uid: str) -> str:
    """Where an agent's sessions are on a runtime: ``<base>/api/v1/agents/<agent_uid>/sessions``."""
    return f"{base.rstrip('/')}/api/v1/agents/{agent_uid}/sessions"


def agent_uid_of_listing(agents: Any, agent_id: str) -> str:
    """The ULID of the agent ``agent_id`` among a runtime's listed agents, or ``""``."""
    for agent in agents or []:
        if isinstance(agent, Mapping) and str(agent.get("id") or "") == agent_id:
            return str(agent.get("agent_uid") or "")
    return ""


def agents_at(
    base: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    client: Any = None,
    get: Any = None,
    timeout: float = 30.0,
) -> List[Dict[str, Any]]:
    """The agents a runtime serves (``GET /api/v1/runtime-agents``), each as
    the runtime lists it (``id``, ``agent_uid``, ``agent_spec_id``, …): asked
    with ``client`` (an ``httpx`` client), ``get`` (a ``requests.get``-shaped
    callable), or an ``httpx`` client of this call's own.

    Raises
    ------
    AgentNotFound
        When no runtime answers there, or it refuses the listing.
    """
    url = f"{base.rstrip('/')}/api/v1/runtime-agents"
    try:
        if get is not None:
            response = get(url, headers=dict(headers or {}), timeout=timeout)
        else:
            import httpx

            http = client or httpx.Client(timeout=timeout)
            try:
                response = http.get(url, headers=dict(headers or {}))
            finally:
                if client is None:
                    http.close()
    except Exception as error:  # noqa: BLE001 - no runtime there: one sentence, never a traceback
        raise AgentNotFound(f"No runtime answers at {base}: {error}") from None
    if response.status_code >= 300:
        raise AgentNotFound(
            f"The runtime's agents could not be listed ({response.status_code}): {response.text[:200]}"
        )
    answered: Dict[str, Any] = response.json() if response.content else {}
    return [
        dict(agent)
        for agent in answered.get("agents") or []
        if isinstance(agent, Mapping)
    ]


def agent_uid_at(
    base: str,
    agent_id: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    client: Any = None,
    get: Any = None,
    timeout: float = 30.0,
) -> str:
    """The ULID of the agent a runtime serves under ``agent_id`` (`agents_at`).

    Raises
    ------
    AgentNotFound
        When the runtime lists no such agent, or one without a ULID.
    """
    agents = agents_at(base, headers=headers, client=client, get=get, timeout=timeout)
    found = agent_uid_of_listing(agents, agent_id)
    if not found:
        raise AgentNotFound(
            f"The runtime serves no agent {agent_id!r} with sessions: "
            f"{', '.join(str(a.get('id')) for a in agents) or 'none'}."
        )
    return found


__all__ = [
    "AgentNotFound",
    "agent_uid_at",
    "agent_uid_of_listing",
    "agents_at",
    "sessions_url",
]
