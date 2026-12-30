# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The mention routes of a session: who may be mentioned in it, and an
agent's A2A route a mention is sent to (`agent_teams.mentions.a2a`).

``GET {api_prefix}/agents/{agent_uid}/sessions/{session_uid}/mentionable``
answers ``{"agents": [Mentionable, …]}`` to anybody who may post in the
session: its person, the agent's owner who joined it, somebody it is shared
with to write in. Somebody it is shared with to read is told why they
mention nobody (403); anybody else is not told the session exists (404).

``GET {api_prefix}/agents/{agent_uid}/a2a/.well-known/agent-card.json`` and
``POST {api_prefix}/agents/{agent_uid}/a2a/``: the agent's A2A card, and a
mention ai-agents sends it with the mentions extension and a mention token.

The mention token is that route's one credential. Nothing in front of it
authorizes its caller (`agents.own_routes`: an agent route verifies its
caller itself), and the route asks who nobody is: agent-teams verifies the
token with ai-agents' published keys (`agent_teams.mentions.a2a.answer`),
then asks this runtime to run the turn for the poster the token names
(`sessions.team_host.RuntimeHost.mention_turn`). A person's sign-in, the
runtime's own token and the pod's secret are refused there as any other
text that is no mention token (401).
"""

from __future__ import annotations

from typing import Any, Dict

from agent_teams.mentions.contract import A2A_PATH, CARD_PATH, MENTIONABLE_PATH
from fastapi import APIRouter, HTTPException, Request

__all__ = ["router"]

router = APIRouter(prefix="/agents", tags=["mentions"])


@router.get(MENTIONABLE_PATH.removeprefix("/agents"))
async def session_mentionable(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """The agents the caller may mention in a session they may post in
    (`agent_teams.mentions.mentionable.mentionable_for`), at most `MENTIONABLE_ROWS`.
    """
    from agent_teams.mentions.mentionable import NotListed, mentionable_for

    from agent_runtimes.routes.agentspecs import _held_by

    live, _, caller = await _held_by(agent_uid, session_uid, request, shared=True)
    try:
        agents = await mentionable_for(live, caller)
    except NotListed as unread:
        raise HTTPException(status_code=unread.status, detail=unread.reason) from None
    return {"agents": agents}


@router.get(CARD_PATH.removeprefix("/agents"))
async def agent_card(agent_uid: str, request: Request) -> Dict[str, Any]:
    """The agent's A2A card, declaring the mentions extension (`agent_teams.mentions.a2a.card`)."""
    from agent_teams.mentions.a2a import card

    return await card(agent_uid, request)


@router.post(A2A_PATH.removeprefix("/agents"))
@router.post(A2A_PATH.removeprefix("/agents").rstrip("/"), include_in_schema=False)
async def agent_mentioned(agent_uid: str, request: Request) -> Any:
    """A mention of the agent, sent over A2A with a mention token and no
    other credential (`agent_teams.mentions.a2a.answer`).
    """
    from agent_teams.mentions.a2a import answer

    return await answer(agent_uid, request)
