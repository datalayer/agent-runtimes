# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /share - whom this session is shared with; add or remove one of the agent's
collaborators (`chat.session_commands`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "share"
ALIASES: list[str] = []
DESCRIPTION = (
    "Whom this session is shared with, their role and permission; `add <handle|uid> [read|write]`, "
    "`remove <handle|uid>`: its person and the agent's owner, within the agent's collaborators"
)
SHORTCUT = None
GROUP = "Sessions"
ARGS = (
    CommandArgSpec(
        name="what",
        description="add <handle|uid> [read|write], or remove <handle|uid>; nothing lists",
    ),
)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """List or change whom this session is shared with."""
    from ..session_commands import share

    await share(tux, argv)
    return None
