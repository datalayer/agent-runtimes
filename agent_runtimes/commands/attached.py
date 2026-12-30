# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent attached``: your own agents (Claude Code, Codex, Copilot), attached to sessions by invite.

Each is an Agent of yours, one per client (*Ann's Claude Code*), made the
first time an invite of that client is redeemed and reused in every session
after (`agent sessions invite`, `agent sessions attach`):

- ``agent attached ls``: them;
- ``agent attached set <client> [--name] [--emoji]``: make one ahead, or rename it;
- ``agent attached rm <uid>``: remove one, and every invite it joined with.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import typer
from agent_teams.mentions.contract import CLIENTS
from rich.console import Console

__all__ = ["app"]

app = typer.Typer(
    name="attached",
    help="Your own agents (Claude Code, Codex, Copilot), attached to sessions by invite.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

console = Console(soft_wrap=True)
errors = Console(stderr=True, soft_wrap=True)


def _run(call: Any) -> Any:
    from agent_teams.mentions.invites import InvitesRefused

    from agent_runtimes.commands.sessions import _token

    try:
        return asyncio.run(call(_token()))
    except InvitesRefused as refused:
        errors.print(f"✗ {refused}", markup=False, highlight=False)
        raise typer.Exit(1)


@app.command(name="ls")
def ls(
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
) -> None:
    """Your attached agents: one per client (Claude Code, Codex, Copilot), reused across sessions."""
    from agent_teams.mentions import invites

    rows = _run(invites.attached_agents)
    if as_json:
        print(json.dumps(rows, indent=1))
        return
    if not rows:
        console.print(
            "No attached agent yet: `agent sessions invite <address>` invites one.",
            markup=False,
        )
    for row in rows or []:
        console.print(
            f"{row.get('emoji') or ''} {row.get('name')}  {row.get('client')}  {row.get('uid')}".strip(),
            markup=False,
            highlight=False,
        )


@app.command(name="set")
def set_(
    client: str = typer.Argument(..., help=f"The client: {', '.join(CLIENTS)}."),
    name: str = typer.Option("", "--name", help="Its name, as sessions show it."),
    emoji: str = typer.Option("", "--emoji", help="Its emoji."),
) -> None:
    """Make your attached agent of a client ahead of an invite, or rename it."""
    from agent_teams.mentions import invites

    kept = _run(
        lambda token: invites.set_attached(token, client, name=name, emoji=emoji)
    )
    console.print(
        f"{kept.get('emoji') or ''} {kept.get('name')} ({kept.get('uid')})".strip(),
        markup=False,
        highlight=False,
    )


@app.command(name="rm")
def rm(uid: str = typer.Argument(..., help="The attached agent's uid.")) -> None:
    """Remove an attached agent: every invite it joined with ends with it."""
    from agent_teams.mentions import invites

    _run(lambda token: invites.remove_attached(token, uid))
    console.print(f"Removed attached agent {uid.upper()}.", markup=False)
