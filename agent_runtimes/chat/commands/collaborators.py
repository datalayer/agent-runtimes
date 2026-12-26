# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /collaborators - Who works with this agent, and who this session is shared with.

The agent's owner names its collaborators (``agent share``), each at a level;
a session is shared within them (``agent sessions share``), at ``view`` to
read it or ``execute`` to write in it too. ``/collaborators`` lists the
agent's collaborators, each with the most the agent gives them and what this
session gives them. Read at ai-agents with the person's sign-in
(``GET …/agents/sessions/{address}/sharing``): the session's person and the
agent's owner read it; anybody else is told so in ai-agents' sentence.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "collaborators"
ALIASES: list[str] = []
DESCRIPTION = (
    "The agent's collaborators with their level, and who this session is shared with"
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
    tux.console.print()
    draw_collaborators(tux.console, view)
    tux.console.print()
    return None
