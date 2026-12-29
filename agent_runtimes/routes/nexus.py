# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The NEXUS routes of a session: who may be mentioned in it, and an
agent's A2A route a mention is sent to (`nexus.a2a`).

``GET {api_prefix}/agents/{agent_uid}/sessions/{session_uid}/mentionable``
answers ``{"agents": [Mentionable, …]}`` to anybody who may post in the
session: its person, the agent's owner who joined it, somebody it is shared
with to write in. Somebody it is shared with to read is told why they
mention nobody (403); anybody else is not told the session exists (404).

``GET {api_prefix}/agents/{agent_uid}/a2a/.well-known/agent-card.json`` and
``POST {api_prefix}/agents/{agent_uid}/a2a/``: the agent's A2A card, and a
mention ai-agents sends it as its poster, with the NEXUS extension.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request

from agent_runtimes.nexus.contract import A2A_PATH, CARD_PATH, MENTIONABLE_PATH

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


@router.get(CARD_PATH.removeprefix("/agents"))
async def agent_card(agent_uid: str, request: Request) -> Dict[str, Any]:
    """The agent's A2A card, declaring the NEXUS extension (`nexus.a2a.card`)."""
    from agent_runtimes.nexus.a2a import card

    return await card(agent_uid, request)


@router.post(A2A_PATH.removeprefix("/agents"))
@router.post(A2A_PATH.removeprefix("/agents").rstrip("/"), include_in_schema=False)
async def agent_mentioned(agent_uid: str, request: Request) -> Any:
    """A mention of the agent, sent over A2A as its poster (`nexus.a2a.answer`)."""
    from agent_runtimes.nexus.a2a import answer

    return await answer(agent_uid, request)
