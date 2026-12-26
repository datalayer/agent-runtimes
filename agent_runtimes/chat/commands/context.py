# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /context - Visualize current context usage."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional

from reactor.slash import CommandArgSpec
from rich.text import Text

from .sessions_shared import (
    AgentWideRefused,
    ask,
    ask_agent,
    current_uid,
    session_usage_said,
)

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "context"
ALIASES: list[str] = []
DESCRIPTION = "Visualize this session's context usage as a colored grid (`agent`: the agent's as a whole)"
SHORTCUT = "escape x"
#: What a runtime answers for a path it does not serve (FastAPI's ``detail``).
NO_SUCH_ROUTE = "Not Found"

#: The agent-runtimes release whose runtime serves a session's context.
SESSION_CONTEXT_SINCE = "1.14.8"

#: Said when the session's runtime is older than that release.
OLDER_RUNTIME = (
    "This runtime does not serve a session's context yet: it comes with "
    f"agent-runtimes {SESSION_CONTEXT_SINCE}; until then, here is the session's usage:"
)

ARGS = (
    CommandArgSpec(
        name="whose",
        description="`agent` for the agent's context as a whole; nothing for this session's",
    ),
)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Display context usage visualization.

    In a session, the grid is that session's own
    (``GET …/sessions/<uid>/context-table``): its agent's instructions, tool
    definitions and context window, and this conversation and its usage
    alone — on an agent that serves a deployment too. Before the first
    message, or with ``/context agent``, it is the agent's as a whole, which
    an agent that serves a deployment refuses (every visitor's context at
    once): its runtime's sentence is said, then what this conversation's own
    session used (`session_usage_said`).
    """
    from ..tux import STYLE_MUTED, STYLE_WARNING

    whose = argv.strip().lower()
    if whose not in ("", "agent"):
        tux.console.print(
            "● `/context` shows this session's context; `/context agent` the agent's as a whole.",
            style=STYLE_WARNING,
            markup=False,
        )
        return None
    uid = current_uid(tux)
    if uid and not whose:
        try:
            said: Dict[str, Any] = ask(
                tux, "GET", f"/{uid}/context-table?show_context=true"
            ).json()
        except (RuntimeError, OSError, ValueError) as refused:
            if str(refused) == NO_SUCH_ROUTE:
                # A runtime older than the route: FastAPI's own sentence for
                # a path it does not serve, never a session's refusal (each
                # says which session, in a sentence of its own).
                tux.console.print(
                    f"● {OLDER_RUNTIME}", style=STYLE_WARNING, markup=False
                )
                used = session_usage_said(tux)
                if used:
                    tux.console.print(f"  {used}", style=STYLE_MUTED, markup=False)
                return None
            tux.console.print(
                f"● This session's context could not be read: {refused}",
                style=STYLE_WARNING,
                markup=False,
            )
            return None
        model = f", {said['model']}" if said.get("model") else ""
        tux.console.print(
            f"● This session's context ({said.get('address') or uid}{model}): "
            "the agent's instructions and tools, and this conversation alone.",
            style=STYLE_MUTED,
            markup=False,
        )
        _print_table(tux, said)
        return None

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
    _print_table(tux, data)
    return None


def _print_table(tux: "CliTux", data: Dict[str, Any]) -> None:
    """The grid a context-table route answered, with its colours."""
    table_text = str(data.get("table") or "").rstrip()
    if table_text:
        tux.console.print(Text.from_ansi(table_text))
    else:
        tux.console.print("[red]No table content returned.[/red]")
