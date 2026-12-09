# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent permissions``: which skills, guards and tools apply to your agents.

Your organizations, teams and your own personal policy each say which skills
an agent may load (``skills``) and which guards must run or are turned off
(``guards``), in IAM; agent-runtimes applies the strictest of them
(:mod:`agent_runtimes.guardrails.agent_permissions`). ``show`` reads them
with your credentials and says each, with the level that said it.

They also say, tool by tool, what the Datalayer MCP gateway does with a call:
``tools`` lists every tool you reach there with its server, its class and
today's decision with the level that decided (or, with ``--level``, one
level's own words); ``set`` allows, asks about or denies a tool at a level
(``inherit`` clears the level's word); ``approve`` approves a tool's changed
definition. The gateway's receipts and their verification are
``agent conformance aarm receipts|verify --cloud``. Each refusal of the
gateway is said in its own sentence.
"""

from __future__ import annotations

import json

import typer

app = typer.Typer(
    name="permissions",
    help="Show which skills, guards and gateway tools apply to your agents; set a tool's decision.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def permissions() -> None:
    """Show which skills, guards and gateway tools apply to your agents; set a tool's decision."""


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


# --- the gateway's tools -------------------------------------------------------------

#: The levels a tool's decision is read and written at.
LEVELS = ("personal", "team", "organization")
#: What a level says of a tool; ``inherit`` clears its word.
DECISIONS = ("allow", "ask", "deny", "inherit")


def _level_subject(level: str, org: str, team: str) -> str:
    """The subject a level's decisions are kept for: your uid, the team's or the organization's."""
    if level not in LEVELS:
        typer.echo(f"A level is one of {', '.join(LEVELS)}, not {level!r}.", err=True)
        raise typer.Exit(2)
    if level == "organization" and not org:
        typer.echo("Name the organization: --org <uid>.", err=True)
        raise typer.Exit(2)
    if level == "team" and not team:
        typer.echo("Name the team: --team <uid>.", err=True)
        raise typer.Exit(2)
    return {"organization": org, "team": team}.get(level, "")


@app.command("tools")
def tools(
    level: str = typer.Option(
        "",
        "--level",
        help="One level's own words (personal, team or organization), not the decision in force.",
    ),
    org: str = typer.Option("", "--org", help="With --level organization: its uid."),
    team: str = typer.Option("", "--team", help="With --level team: its uid."),
    as_json: bool = typer.Option(False, "--json", help="The tools as JSON."),
) -> None:
    """List the gateway's tools: server, class, today's decision and the level that decided."""
    from agent_runtimes.commands.aarm import gateway_call

    if level:
        subject = _level_subject(level, org, team)
        found = gateway_call(
            "GET",
            "/api/mcp/v1/tools/permissions",
            params={"level": level, "subject": subject},
            reading="read the gateway's tool permissions",
        )
        if as_json:
            typer.echo(json.dumps(found, indent=2))
            return
        said = found.get("tools") or []
        typer.echo(
            f"The {found.get('level')} level {found.get('subject')}"
            f" (version {found.get('version') if found.get('version') is not None else 'none'})"
            f"{'' if found.get('mayChange') else ', which you may not change'}:"
        )
        if not said:
            typer.echo("  no tool is decided here: each inherits")
        for row in said:
            typer.echo(f"  {row['tool']}: {row['decision']} ({row['rule']})")
        if found.get("allowlist"):
            typer.echo(f"  only these tools: {', '.join(found['allowlist'])}")
        if found.get("destructive"):
            typer.echo(f"  a destructive tool: {found['destructive']}")
        return
    found = gateway_call(
        "GET", "/api/mcp/v1/tools/inventory", reading="read the gateway's tools"
    )
    if as_json:
        typer.echo(json.dumps(found, indent=2))
        return
    items = found.get("items") or []
    if not items:
        typer.echo("You reach no tool at the gateway.")
    for item in items:
        decision = item.get("decision") or {}
        changed = (
            " — changed since it was approved: `agent permissions approve "
            f"{item['name']}`"
            if item.get("changedSinceApproved")
            else ""
        )
        typer.echo(
            f"{item['name']:<40} {item.get('server') or '-':<16} "
            f"{item.get('actionClass') or '-':<8} {decision.get('decision', '-'):<6} "
            f"by {decision.get('layer') or '-'} ({decision.get('rule') or '-'}){changed}"
        )
    if found.get("sourcesError"):
        typer.echo(f"Not listed: {found['sourcesError']}.", err=True)


def _your_uid() -> str:
    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.guardrails.managed_policies import account_of_token

    try:
        _, token = make_client()
    except NotSignedIn as error:
        typer.echo(f"{error} Sign in to change your tool permissions.", err=True)
        raise typer.Exit(2) from None
    uid = account_of_token(str(token or ""))
    if not uid:
        typer.echo("Your token names no account: sign in again.", err=True)
        raise typer.Exit(2)
    return uid


@app.command("set")
def set_tool(
    tool: str = typer.Argument(
        ..., help="The tool, as `agent permissions tools` names it."
    ),
    decision: str = typer.Argument(..., help="allow, ask, deny or inherit."),
    level: str = typer.Option(
        "personal", "--level", help="personal, team or organization."
    ),
    org: str = typer.Option("", "--org", help="With --level organization: its uid."),
    team: str = typer.Option("", "--team", help="With --level team: its uid."),
) -> None:
    """Allow, ask about or deny a gateway tool at a level; inherit clears the level's word."""
    from urllib.parse import quote

    from agent_runtimes.commands.aarm import gateway_call

    if decision not in DECISIONS:
        typer.echo(
            f"A decision is one of {', '.join(DECISIONS)}, not {decision!r}.", err=True
        )
        raise typer.Exit(2)
    subject = _level_subject(level, org, team) or _your_uid()
    found = gateway_call(
        "PUT",
        f"/api/mcp/v1/tools/permissions/{level}/{quote(subject, safe='')}/{quote(tool, safe='')}",
        body={"decision": decision},
        reading="change your tool permissions",
    )
    typer.echo(
        f"{tool}: {decision} at the {level} level {subject}"
        + (
            f" (version {found['version']})."
            if isinstance(found, dict) and found.get("version") is not None
            else "."
        )
    )


@app.command("approve")
def approve(
    tool: str = typer.Argument(
        ..., help="The tool whose current definition is approved."
    ),
) -> None:
    """Approve a gateway tool's current definition, so a changed tool stops being asked about."""
    from urllib.parse import quote

    from agent_runtimes.commands.aarm import gateway_call

    inventory = gateway_call(
        "GET", "/api/mcp/v1/tools/inventory", reading="approve a tool"
    )
    found = next(
        (item for item in inventory.get("items") or [] if item.get("name") == tool),
        None,
    )
    if found is None:
        typer.echo(
            f"You reach no tool {tool!r} at the gateway: `agent permissions tools` lists them.",
            err=True,
        )
        raise typer.Exit(1)
    approved = gateway_call(
        "POST",
        f"/api/mcp/v1/tools/{quote(tool, safe='')}/approve",
        body={"digest": found["fingerprint"]},
        reading="approve a tool",
    )
    typer.echo(
        f"{tool} of {approved.get('server')}: its definition {approved.get('fingerprint')} is approved "
        f"for {approved.get('approvalSubject')} by {approved.get('approvedBy')}."
    )


__all__ = ["app"]
