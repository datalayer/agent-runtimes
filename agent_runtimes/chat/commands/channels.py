# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /channels - The channels this session is part of.

A session declares a place of another service (a Slack or a Discord channel) with
``agent sessions channels add``: what is asked of the agent there is a turn
of the session, known as "<name> in Slack channel #<channel>". ``/channels``
lists them, with who declared each. Read at ai-agents with the person's
sign-in (``GET …/agents/sessions/{address}/channels``): whoever reads the
session reads its channels.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "channels"
ALIASES: list[str] = []
DESCRIPTION = "The channels this session is part of (a Slack or a Discord channel), and who declared each"
SHORTCUT = None
GROUP = "Sessions"


async def execute(tux: "CliTux") -> Optional[str]:
    """Draw the channels of this conversation's session."""
    from agent_runtimes.commands.policy_view import (
        NOT_A_SESSION,
        PolicyRefused,
        draw_channels,
        read_channels,
    )

    from .policy import token_of, where

    try:
        _, address = where(tux)
        if not address:
            raise PolicyRefused(
                f"{NOT_A_SESSION} A session's channels: `agent sessions channels <address>`."
            )
        kept = await asyncio.to_thread(read_channels, token_of(), address)
    except PolicyRefused as refused:
        tux._failed(str(refused))
        return None
    tux.console.print()
    draw_channels(tux.console, kept, address)
    tux.console.print()
    return None
