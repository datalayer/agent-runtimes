# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /approvals - What waits on an approval in this conversation, and on whom."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "approvals"
ALIASES: list[str] = []
DESCRIPTION = "What waits on an approval in this conversation, and on whom"
SHORTCUT = None
GROUP = "Approvals"

LOCAL = "  On this machine an approval is asked as the run reaches it."


def OFFERED(tux: "CliTux") -> bool:
    """Listed for an agent on Datalayer: a local run asks as it reaches the call."""
    return bool(getattr(tux, "cloud_runtime", None))


async def execute(tux: "CliTux") -> Optional[str]:
    """Say each call of this conversation that waits, who settles it, and what could not be read."""
    from ..tux import APPROVAL_THIS_AGENT, STYLE_MUTED, STYLE_PRIMARY

    say = tux.status_console.print
    if not getattr(tux, "cloud_runtime", None):
        say(LOCAL, style=STYLE_MUTED)
        return None
    if not await tux.approvals_now():
        return None
    say()
    say("● Approvals", style=STYLE_PRIMARY)
    waiting = list(tux._approvals_said.values())
    if not waiting:
        say("  Nothing waits on an approval in this conversation.", style=STYLE_MUTED)
    for entry, place in waiting:
        whom = "you" if entry.settles else entry.waits_on
        where = (
            f", in another session of this agent ({entry.session})"
            if place == APPROVAL_THIS_AGENT
            else ""
        )
        say(
            f"  {entry.id}  {entry.tool or 'a call'} ({entry.kind}) waits on {whom}{where}",
            style=STYLE_MUTED,
            markup=False,
            highlight=False,
        )
    if any(entry.settles for entry, _ in waiting):
        say(
            "  Decide: /approve <id> or /reject <id> (the start of an id is enough; "
            "no id when one call waits).",
            style=STYLE_MUTED,
        )
    elsewhere = len(tux._approvals_elsewhere)
    if elsewhere:
        say(
            f"  {elsewhere} more wait{'' if elsewhere > 1 else 's'} on you elsewhere "
            "(another agent or conversation): `agent approvals ls`.",
            style=STYLE_MUTED,
            markup=False,
        )
    # What could not be read this time is said again here, asked for.
    for sentence in sorted(tux._approvals_unread):
        say(f"  {sentence}", style=STYLE_MUTED, markup=False, highlight=False)
    say()
    return None
