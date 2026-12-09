# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent permissions``: which skills and guards apply to your agents.

Your organizations, teams and your own personal policy each say which skills
an agent may load (``skills``) and which guards must run or are turned off
(``guards``), in IAM; agent-runtimes applies the strictest of them
(:mod:`agent_runtimes.guardrails.agent_permissions`). ``show`` reads them
with your credentials and says each, with the level that said it.
"""

from __future__ import annotations

import json

import typer

app = typer.Typer(
    name="permissions",
    help="Show which skills and guards apply to your agents.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def permissions() -> None:
    """Show which skills and guards apply to your agents."""


def _levels(levels: list[str]) -> str:
    return " and ".join(levels)


@app.command("show")
def show(
    as_json: bool = typer.Option(False, "--json", help="The permissions as JSON."),
) -> None:
    """Show the skills withheld and the guards required or disabled."""
    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents.guards import EXECUTORS
    from agent_runtimes.guardrails.agent_permissions import (
        PermissionsUnavailable,
        effective_permissions,
        read_layers,
    )

    try:
        client, token = make_client()
    except NotSignedIn as error:
        typer.echo(f"{error} Sign in to read your agents' permissions.", err=True)
        raise typer.Exit(2) from None
    try:
        permissions = effective_permissions(read_layers(client.urls.iam_url, token))
    except PermissionsUnavailable as unavailable:
        typer.echo(str(unavailable), err=True)
        raise typer.Exit(1) from None
    if as_json:
        typer.echo(json.dumps(permissions.to_json(), indent=2))
        return
    if not permissions.layers:
        typer.echo("No organization, team or personal policy sets skills or guards.")
        return
    denied, allow_lists = permissions.denied, permissions.allow_lists
    typer.echo("Skills withheld:")
    if not denied and not allow_lists:
        typer.echo("  none")
    for skill, levels in sorted(denied.items()):
        typer.echo(f"  {skill}: denied by {_levels(levels)}")
    for level, allow in allow_lists:
        admitted = ", ".join(allow) or "no skill"
        typer.echo(f"  any skill but {admitted}: outside {level}'s allow list")
    typer.echo("Guards required:")
    required = permissions.required
    if not required:
        typer.echo("  none")
    for guard, levels in sorted(required.items()):
        unrun = (
            ""
            if guard in EXECUTORS
            else " (agent-runtimes cannot run it: no session starts)"
        )
        typer.echo(f"  {guard}: required by {_levels(levels)}{unrun}")
    typer.echo("Guards disabled:")
    disabled = permissions.disabled
    if not disabled:
        typer.echo("  none")
    for guard, levels in sorted(disabled.items()):
        typer.echo(f"  {guard}: disabled by {_levels(levels)}")


__all__ = ["app"]
