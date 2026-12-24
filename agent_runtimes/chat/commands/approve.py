# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /approve [id] [note] - Approve a call of this conversation that waits on you."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "approve"
ALIASES: list[str] = []
DESCRIPTION = "Approve a call of this conversation that waits on you"
SHORTCUT = None
GROUP = "Approvals"
ARGS = (
    CommandArgSpec(
        name="id",
        description="The call's id or its start (as /approvals lists it); none when one call waits",
    ),
    CommandArgSpec(
        name="note",
        description="A note kept with the decision, after the id",
    ),
)


def OFFERED(tux: "CliTux") -> bool:
    """Say whether the chat reads what waits at ai-agents: on Datalayer, or signed in on this machine."""
    # As /decisions does: a registry built with no chat offers none of them.
    reads = getattr(tux, "reads_approvals", None)
    return bool(reads is not None and reads())


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Approve the call ``argv`` names (its id, then a note if any): its run goes on, or it runs at the asker's next turn."""
    ref, _, note = (argv or "").strip().partition(" ")
    await tux.settle_waiting(ref, approve=True, note=note.strip() or None)
    return None
