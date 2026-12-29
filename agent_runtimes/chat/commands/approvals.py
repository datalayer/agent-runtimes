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


def OFFERED(tux: "CliTux") -> bool:
    """Say whether the chat reads what waits at ai-agents: on Datalayer, or signed in on this machine."""
    # As /decisions does: a registry built with no chat offers none of them.
    reads = getattr(tux, "reads_approvals", None)
    return bool(reads is not None and reads())


async def execute(tux: "CliTux") -> Optional[str]:
    """Say each call of this conversation that waits, who settles it, and what could not be read."""
    from agent_runtimes.commands.tool_approvals import card_lines

    from ..tux import (
        APPROVAL_THIS_AGENT,
        NOT_READ_HERE,
        STYLE_MUTED,
        STYLE_PRIMARY,
        STYLE_WARNING,
    )
    from .sessions_shared import current_uid

    say = tux.status_console.print
    if not tux.reads_approvals():
        say(NOT_READ_HERE, style=STYLE_MUTED, markup=False)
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
        say(
            f"  {entry.uid}  {entry.tool or 'a call'} ({entry.kind}) waits on {whom}",
            style=STYLE_WARNING,
            markup=False,
            highlight=False,
        )
        for line in card_lines(
            entry, me=tux._approvals_me, here=current_uid(tux) or ""
        ):
            say(f"    {line}", style=STYLE_MUTED, markup=False, highlight=False)
        if place == APPROVAL_THIS_AGENT:
            say(
                "    That is another session of this agent, not this conversation.",
                style=STYLE_MUTED,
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
    feed = tux._approvals_feed
    if feed is not None and not feed.live:
        say(
            "  The live line to Datalayer's approvals is not up: this was read now.",
            style=STYLE_MUTED,
        )
    # What could not be read this time is said again here, asked for.
    for sentence in sorted(tux._approvals_unread):
        say(f"  {sentence}", style=STYLE_MUTED, markup=False, highlight=False)
    say()
    return None
