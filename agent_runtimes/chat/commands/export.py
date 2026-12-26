# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /export - Export current context to CSV."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from .sessions_shared import AgentWideRefused, ask_agent, current_uid

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "export"
# `/export` is the session's file; the context goes out as `/context-export`.
ALIASES: list[str] = []
DESCRIPTION = "Export the current context to a CSV file"
SHORTCUT = "escape e"


async def execute(tux: "CliTux") -> Optional[str]:
    """Export the current context to a CSV file."""
    from ..tux import STYLE_ACCENT, STYLE_MUTED, STYLE_WARNING

    try:
        data = await ask_agent(tux, "GET", "context-export")
    except AgentWideRefused as refused:
        # An agent that serves a deployment hands its context to nobody.
        tux.console.print(f"● {refused}", style=STYLE_WARNING, markup=False)
        if current_uid(tux):
            tux.console.print(
                "  `/sessions export [file]` writes this session's own conversation.",
                style=STYLE_MUTED,
                markup=False,
            )
        return None

    if data.get("error"):
        tux.console.print(f"[red]{data.get('error')}[/red]")
        return None

    filename = data.get("filename", "agent_runtimes_cli_context.csv")
    csv_content = data.get("csv", "")

    if not csv_content:
        tux.console.print("[red]No CSV content returned.[/red]")
        return None

    try:
        with open(filename, "w", newline="") as csvfile:
            csvfile.write(csv_content)

        tools_count = data.get("toolsCount", 0)
        messages_count = data.get("messagesCount", 0)

        tux.console.print()
        tux.console.print(f"● Context exported to {filename}", style=STYLE_ACCENT)
        if tools_count or messages_count:
            tux.console.print(
                f"  Contains {tools_count} tools and {messages_count} messages",
                style=STYLE_MUTED,
            )
        tux.console.print()
    except IOError as e:
        tux.console.print(f"[red]Error writing file: {e}[/red]")
    return None
