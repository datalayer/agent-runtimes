# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /context - Visualize current context usage."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from rich.text import Text

from .sessions_shared import AgentWideRefused, ask_agent, session_usage_said

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "context"
ALIASES: list[str] = []
DESCRIPTION = "Visualize current context usage as a colored grid"
SHORTCUT = "escape x"


async def execute(tux: "CliTux") -> Optional[str]:
    """Display context usage visualization.

    The grid is the agent's as a whole. An agent that serves a deployment
    holds every visitor's context at once and hands it to nobody: its
    runtime's sentence is said, then what this conversation's own session
    used (`session_usage_said`).
    """
    from ..tux import STYLE_MUTED, STYLE_WARNING

    try:
        data = await ask_agent(tux, "GET", "context-table?show_context=false")
    except AgentWideRefused as refused:
        tux.console.print(f"● {refused}", style=STYLE_WARNING, markup=False)
        used = session_usage_said(tux)
        if used:
            tux.console.print(f"  {used}", style=STYLE_MUTED, markup=False)
        return None

    if data.get("error"):
        tux.console.print(f"[red]{data.get('error')}[/red]")
        return None

    table_text = data.get("table", "").rstrip()
    if table_text:
        tux.console.print(Text.from_ansi(table_text))
    else:
        tux.console.print("[red]No table content returned.[/red]")
    return None
