# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /who - Who is connected to this session now, and from where.

Each person once, the owner first: their role (*Owner* or *Collaborator*),
the channels they are connected from (``web``, ``cli``, ``slack``…) and
since when — ``@eric · Owner · cli, web · 12m``. Read on the session's
runtime (``GET …/sessions/{uid}/presence``, `sessions.presence`), else as
the session's live socket last told it. Who comes and leaves is said in a
quiet line as it happens; `/collaborators` says who *may* be there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "who"
ALIASES: list[str] = []
DESCRIPTION = "Who is connected to this session now, and from where"
SHORTCUT = None
GROUP = "Sessions"


async def execute(tux: "CliTux") -> Optional[str]:
    """Draw who is in this conversation's session now."""
    from agent_runtimes.commands.policy_view import draw_present

    from .collaborators import present_now

    present, why = await present_now(tux)
    tux.console.print()
    draw_present(tux.console, present, why)
    tux.console.print()
    return None
