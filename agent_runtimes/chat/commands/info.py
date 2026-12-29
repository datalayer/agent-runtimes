# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /info - this session's information in one panel (`chat.session_commands`)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "info"
ALIASES: list[str] = []
DESCRIPTION = (
    "This session: address, title, agent and who it runs as, state, times, turns, tokens, "
    "credits, runtime and image, and its people (connected ones lit)"
)
SHORTCUT = None
GROUP = "Sessions"


async def execute(tux: "CliTux") -> Optional[str]:
    """Draw this session's information."""
    from ..session_commands import info

    await info(tux)
    return None
