# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /clear - Clear conversation history."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from rich.markup import escape

from .sessions_shared import AgentWideRefused, ask_agent

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "clear"
ALIASES = ["reset", "new"]
DESCRIPTION = "Clear conversation history and free up context"
SHORTCUT = "escape c"


async def execute(tux: "CliTux") -> Optional[str]:
    """Clear conversation history."""
    from ..tux import STYLE_PRIMARY, SessionStats

    try:
        await ask_agent(tux, "POST", "context-details/reset")
    except AgentWideRefused as refused:
        # An agent that serves a deployment counts every visitor's usage at
        # once and resets it for nobody (404): this conversation still
        # starts afresh, in a new session. Anything else is said, and the
        # conversation is left as it is.
        if refused.status != 404:
            tux.console.print(f"[red]{escape(str(refused))}[/red]")
            return None

    # Reset local AG-UI client to clear conversation history
    if tux._agui_client is not None:
        await tux._agui_client.disconnect()
        tux._agui_client = None

    # The next message opens a new session; the one cleared stays in the
    # record, where `/sessions` lists it.
    tux.session.session_uid = None
    tux.session.conversation_id = None
    tux.stats = SessionStats()
    tux.console.print("● Conversation cleared. Starting fresh.", style=STYLE_PRIMARY)
    return None
