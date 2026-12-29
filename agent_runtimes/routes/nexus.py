# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The NEXUS routes of a session: who may be mentioned in it.

``GET {api_prefix}/agents/{agent_uid}/sessions/{session_uid}/mentionable``
answers ``{"agents": [Mentionable, …]}`` to anybody who may post in the
session: its person, the agent's owner who joined it, somebody it is shared
with to write in. Somebody it is shared with to read is told why they
mention nobody (403); anybody else is not told the session exists (404).
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request

from agent_runtimes.nexus.contract import MENTIONABLE_PATH

__all__ = ["router"]

router = APIRouter(prefix="/agents", tags=["nexus"])


@router.get(MENTIONABLE_PATH.removeprefix("/agents"))
async def session_mentionable(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """The agents the caller may mention in a session they may post in
    (`nexus.mentionable.mentionable_for`), at most `MENTIONABLE_ROWS`.
    """
    from agent_runtimes.agents.opening import NotLetIn
    from agent_runtimes.nexus.mentionable import mentionable_for
    from agent_runtimes.routes.agentspecs import _held_by

    live, _, caller = await _held_by(agent_uid, session_uid, request, shared=True)
    try:
        agents = await mentionable_for(live, caller)
    except NotLetIn as unread:
        raise HTTPException(status_code=unread.status, detail=unread.reason) from None
    return {"agents": agents}
