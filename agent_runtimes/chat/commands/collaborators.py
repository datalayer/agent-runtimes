# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /collaborators - Who works with this agent, who this session is shared with, and who is connected now.

The agent's owner names its collaborators (``agent share``), each at a level;
a session is shared within them (``agent sessions share``), at ``view`` to
read it or ``execute`` to write in it too. ``/collaborators`` lists the
agent's members, its owner first (role *Owner*), then its collaborators
(role *Collaborator*), each with the most the agent gives them and what this
session gives them. Read at ai-agents with the person's sign-in
(``GET …/agents/sessions/{address}/sharing``): the session's person and the
agent's owner read it; anybody else is told so in ai-agents' sentence.

Under them, *Connected now*: who is in the session at this moment and from
where (web, cli, slack…), as its runtime says it
(``GET …/sessions/{uid}/presence``, `sessions.presence`), else as the
session's live socket last told it. `/who` shows that part alone.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "collaborators"
ALIASES: list[str] = []
DESCRIPTION = (
    "The agent's owner and collaborators, who this session is shared with, "
    "and who is connected now"
)
SHORTCUT = None
GROUP = "Sessions"


async def execute(tux: "CliTux") -> Optional[str]:
    """Draw the agent's collaborators and this session's sharing."""
    from agent_runtimes.commands.policy_view import (
        NOT_A_SESSION,
        PolicyRefused,
        draw_collaborators,
        read_collaborators,
    )

    from .policy import token_of, where

    try:
        _, address = where(tux)
        if not address:
            raise PolicyRefused(
                f"{NOT_A_SESSION} Its agent's collaborators: `agent get <agent>`."
            )
        view = await asyncio.to_thread(read_collaborators, token_of(), address)
    except PolicyRefused as refused:
        tux._failed(str(refused))
        return None
    present, why = await present_now(tux)
    tux.console.print()
    draw_collaborators(tux.console, view, present, why)
    tux.console.print()
    return None


async def roster_now(
    tux: "CliTux",
) -> Tuple[Optional[List[Dict[str, Any]]], List[Dict[str, Any]], str]:
    """Who is in this conversation's session now, and which of its attached
    agents are away (`sessions.presence`), in one read: as its runtime says
    it, else who its live socket last told (nobody known away); ``None`` and
    why when neither says.
    """
    from .sessions_shared import ask, current_uid

    uid = current_uid(tux)
    if not uid:
        return None, [], "no session yet"
    try:
        said = (await asyncio.to_thread(ask, tux, "GET", f"/{uid}/presence")).json()
        return list(said.get("people") or []), list(said.get("away") or []), ""
    except (RuntimeError, OSError, ValueError) as refused:
        if tux.session_presence:
            return list(tux.session_presence), [], ""
        return None, [], str(refused)


async def present_now(tux: "CliTux") -> Tuple[Optional[List[Dict[str, Any]]], str]:
    """Who is in this conversation's session now (`roster_now`); ``None``
    and why when nothing says.
    """
    present, _, why = await roster_now(tux)
    return present, why
