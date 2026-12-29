# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /rename <title> - rename this session (`chat.session_commands`)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "rename"
ALIASES: list[str] = []
DESCRIPTION = "Rename this session (at most 200 characters; alone, takes its title back): its person's"
SHORTCUT = None
GROUP = "Sessions"
ARGS = (CommandArgSpec(name="title", description="The session's new title"),)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Rename this session."""
    from ..session_commands import rename

    await rename(tux, argv)
    return None
