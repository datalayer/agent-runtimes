# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The team routes of a session: who may be mentioned in it, and where the
platform tells an agent one turn of an agent team.

``GET {api_prefix}/agents/{agent_uid}/sessions/{session_uid}/mentionable``
answers ``{"agents": [Mentionable, …]}`` to anybody who may post in the
session: its person, the agent's owner who joined it, somebody it is shared
with to write in. Somebody it is shared with to read is told why they
mention nobody (403); anybody else is not told the session exists (404).

``POST {api_prefix}/agents/{agent_uid}/team/turns``: one turn of an agent
team, told by ai-agents with a mention token (202). The runtime runs it and
answers at the Datalayer MCP server with the team tools, signed in with its
own key (`agent_runtimes.sessions.team_turns`): the answer is never read in
this route's response.

The mention token is that route's one credential. Nothing in front of it
authorizes its caller (`agents.own_routes`: an agent route verifies its
caller itself): the token is verified with ai-agents' published keys, and a
person's sign-in, the runtime's own token and the pod's secret are refused
there as any other text that is no mention token (401).
"""

from __future__ import annotations

from typing import Any, Dict

from agent_teams.mentions.contract import MENTIONABLE_PATH
from fastapi import APIRouter, HTTPException, Request

from agent_runtimes.sessions.team_turns import TURNS_PATH, TeamTurn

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


@router.post(TURNS_PATH.removeprefix("/agents"), status_code=202)
async def team_turn(agent_uid: str, body: TeamTurn, request: Request) -> Dict[str, Any]:
    """One turn of an agent team, told by the platform with a mention token
    and no other credential, and answered through the team tools
    (`agent_runtimes.sessions.team_turns.take`).
    """
    from agent_runtimes.sessions.team_turns import take

    return await take(agent_uid, request, body)
