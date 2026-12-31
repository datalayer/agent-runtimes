# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /approvals - What waits on an answer or an approval in this conversation, and on whom.

Two lists, one command. The messages sent to agents of the session's agent
team that wait for somebody: what the *Message* page of the team tools says
of one (`team_request_status`: its task is ``input_required``, and who it
``waits_for``), here for every one of the session at once, from what the
session's socket already told this chat (`SessionRoster.waiting`). Then the
calls of this conversation that wait on an approval, read at ai-agents
(`CliTux.approvals_now`), decided with ``/approve`` and ``/reject``.

``/approvals web`` opens the page of Datalayer where approvals are decided
(`commands.agent_list.approvals_page`) in the person's browser, kept to the
session this chat is connected to (else to its agent), and prints its
address; it reads nothing.

**What it costs.** Nothing for the messages: the chat follows its session's
socket anyway, which tells each message's task as it changes and replays
the last word of each to a chat that comes later; no team tool is called
and nothing is asked per message. One read at ai-agents for the calls, as
before.
"""

from __future__ import annotations

import webbrowser
from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "approvals"
ALIASES: list[str] = []
DESCRIPTION = "What waits on an answer or an approval in this conversation, and on whom"
SHORTCUT = None
GROUP = "Approvals"

#: What `/approvals` takes after its name: nothing, or where to open them.
PLACES = ("web",)

ARGS = (
    CommandArgSpec(
        name="where",
        description="web: open the page of Datalayer where approvals are decided",
        choices=PLACES,
    ),
)


def OFFERED(tux: "CliTux") -> bool:
    """Say whether the chat reads what waits at ai-agents: on Datalayer, or signed in on this machine."""
    # As /decisions does: a registry built with no chat offers none of them.
    reads = getattr(tux, "reads_approvals", None)
    return bool(reads is not None and reads())


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Say each message to an agent and each call of this conversation that waits, on whom, and what could not be read.

    With ``web``, open the page of Datalayer where approvals are decided, and print its address.
    """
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
    where = (argv or "").strip().lower()
    if where and where not in PLACES:
        say(
            f"  Unknown argument {where!r}: /approvals lists what waits, "
            "/approvals web opens the page where approvals are decided.",
            style=STYLE_MUTED,
            markup=False,
        )
        return None
    if where:
        from agent_runtimes.commands.agent_list import approvals_page

        # The session this chat is connected to; before its first message, its agent.
        session = str(getattr(tux.session, "address", "") or "")
        agent = "" if session else str(getattr(tux.session, "agent_uid", "") or "")
        url = approvals_page(session=session, agent=agent)
        of = " of this session" if session else " of this agent" if agent else ""
        say()
        say(f"  Approvals{of} in Datalayer: {url}", markup=False, highlight=False)
        say()
        webbrowser.open(url)
        return None
    if not tux.reads_approvals():
        say(NOT_READ_HERE, style=STYLE_MUTED, markup=False)
        return None
    # Why the calls could not be read is said by the read itself.
    read = await tux.approvals_now()
    roster = tux.roster
    messages = roster.waiting_lines()
    if not read and not messages:
        return None
    say()
    say("● Approvals", style=STYLE_PRIMARY)
    for line in messages:
        say(f"  {line}", style=STYLE_WARNING, markup=False, highlight=False)
    waiting = list(tux._approvals_said.values()) if read else []
    if not waiting and not messages:
        say("  Nothing waits for an answer or an approval.", style=STYLE_MUTED)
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
    if messages:
        say(
            "  A message's approval is decided in Datalayer, by the person its "
            "agent is run as: /approvals web opens the page, `agent approvals ls` lists yours.",
            style=STYLE_MUTED,
            markup=False,
        )
    elif not roster.mentionable:
        say(
            "  This conversation has no agent team: no message to an agent waits here.",
            style=STYLE_MUTED,
        )
    elsewhere = len(tux._approvals_elsewhere) if read else 0
    if elsewhere:
        say(
            f"  {elsewhere} more wait{'' if elsewhere > 1 else 's'} on you elsewhere "
            "(another agent or conversation): `agent approvals ls`.",
            style=STYLE_MUTED,
            markup=False,
        )
    feed = tux._approvals_feed if read else None
    if feed is not None and not feed.live:
        say(
            "  The live line to Datalayer's approvals is not up: this was read now.",
            style=STYLE_MUTED,
        )
    # What could not be read this time is said again here, asked for.
    for sentence in sorted(tux._approvals_unread if read else ()):
        say(f"  {sentence}", style=STYLE_MUTED, markup=False, highlight=False)
    say()
    return None
