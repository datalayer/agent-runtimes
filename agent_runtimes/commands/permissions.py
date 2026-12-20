# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent permissions``: which skills, guards and tools apply to your agents.

Your organizations, teams and your own personal policy each say which skills
an agent may load (``skills``) and which guards must run or are turned off
(``guards``), in IAM; agent-runtimes applies the strictest of them
(:mod:`agent_runtimes.guardrails.agent_permissions`). ``show`` reads them
with your credentials and says each, with the level that said it; with
``--harness``, what applies to an agent on a coding-agent harness through
the Shield's proxy, and what of that harness's steps the Shield does not see;
with ``--agent``, what applies to one agent: the layers of the one entity it
runs for, then its own, and the Shield's documents in force for it.

They also say, tool by tool, what the Datalayer MCP gateway does with a call:
``tools`` lists every tool you reach there with its server, its class and
today's decision with the level that decided (or, with ``--level``, one
level's own words); ``set`` allows, asks about or denies a tool at a level
(``inherit`` clears the level's word); ``approve`` approves a tool's changed
definition. These are read and changed on Agent Server (ai-agents,
``/api/ai-agents/v1/server/tools`` and ``/server/permissions``), which says
when every gateway decides with a change. An agent's own layer
(``--level agent --agent <uid>``), which its owner writes and which only
narrows what its entity says, is read and written on IAM's layer route
(``/api/iam/v1/mcp-policies/agent/{uid}``). The gateway's receipts and their
verification are ``agent conformance aarm receipts|verify --cloud``. Each
refusal is said in its own sentence.
"""

from __future__ import annotations

import json
from typing import Any

import typer

app = typer.Typer(
    name="permissions",
    help="Show and set which skills, guards and gateway tools apply to your agents.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def permissions() -> None:
    """Show and set which skills, guards and gateway tools apply to your agents."""


def _levels(levels: list[str]) -> str:
    return " and ".join(levels)


def harness_said(harness_id: str, permissions: Any) -> dict[str, Any]:
    """What applies to an agent on a coding-agent harness, through the Shield's proxy.

    Its skills and guards rules become documents of the policy the proxy
    enforces (:mod:`agent_runtimes.guardrails.harness_permissions`); what
    the harness runs without asking is said, read from its spec.
    """
    from agent_shield.aarm.receipts import shield_home
    from agentspecs.harnesses import get_harness

    from agent_runtimes.guardrails.harness_permissions import (
        GUARD_DOCUMENTS,
        GUARD_FORMS,
        GUARD_RULES,
        HOME_SKILL_DIRS,
        SET_ASIDE_DIR,
        SKILL_DIRS,
        enforced_before,
        not_enforced,
        set_aside_kept,
    )

    harness = get_harness(harness_id)
    if harness is None:
        raise KeyError(harness_id)
    guards: list[dict[str, Any]] = []
    for guard, levels in sorted(permissions.required.items()):
        held = guard in GUARD_RULES or guard in GUARD_DOCUMENTS
        holds, unseen = GUARD_FORMS.get(guard, ("", ""))
        guards.append(
            {
                "guard": guard,
                "requiredBy": levels,
                "enforced": held,
                "holds": holds,
                "notSeen": unseen,
            }
        )
    dirs = list(
        dict.fromkeys(
            [*SKILL_DIRS, *([harness.skills.dir] if harness.skills.dir else [])]
        )
    )
    return {
        "id": harness.id,
        "name": harness.name,
        "skillsDir": harness.skills.dir,
        "guards": guards,
        # Where a Datalayer runtime sets a withheld skill's folder aside, and
        # what this machine holds set aside (a runtime's own, read there).
        "setAsideFrom": dirs,
        "setAsideFromHome": list(HOME_SKILL_DIRS),
        "setAsideIn": str(shield_home() / SET_ASIDE_DIR),
        "setAside": [
            {"workspace": workspace, **item.to_json()}
            for workspace, item in set_aside_kept()
        ],
        "askedBefore": enforced_before(harness),
        "notEnforced": not_enforced(harness),
    }


@app.command("show")
def show(
    as_json: bool = typer.Option(False, "--json", help="The permissions as JSON."),
    harness: str = typer.Option(
        "",
        "--harness",
        help="What applies to an agent on this harness (claude-code, codex, opencode).",
    ),
    agent: str = typer.Option(
        "",
        "--agent",
        help="What applies to this agent (its uid): its entity's layers, then its own.",
    ),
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
        permissions = effective_permissions(
            read_layers(client.urls.iam_url, token, agent=agent)
        )
    except PermissionsUnavailable as unavailable:
        typer.echo(str(unavailable), err=True)
        raise typer.Exit(1) from None
    shield: list[dict[str, Any]] | None = None
    if agent:
        shield = _agent_shield_documents(client.urls.iam_url, str(token), agent)
    on_harness: dict[str, Any] | None = None
    if harness:
        try:
            on_harness = harness_said(harness, permissions)
        except KeyError:
            typer.echo(
                f"There is no harness named {harness!r} in the catalogue.", err=True
            )
            raise typer.Exit(2) from None
    if as_json:
        found = permissions.to_json()
        if shield is not None:
            found["agent"] = agent
            found["shield"] = shield
        if on_harness is not None:
            found["harness"] = on_harness
        typer.echo(json.dumps(found, indent=2))
        return
    if shield is not None:
        typer.echo(f"The Shield's documents in force for the agent {agent}:")
        if not shield:
            typer.echo("  none")
        for row in shield:
            typer.echo(f"  {row['document']} (version {row['version']})")
    if not permissions.layers:
        typer.echo(
            "No organization, team, personal or agent policy sets skills or guards."
            if agent
            else "No organization, team or personal policy sets skills or guards."
        )
        if on_harness is not None:
            _harness_lines(on_harness)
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
    if on_harness is not None:
        _harness_lines(on_harness)


def _agent_shield_documents(
    iam_url: str, token: str, agent: str
) -> list[dict[str, Any]]:
    """The Shield's documents in force for one agent, strictest first, its own last."""
    from agent_shield.saas import PolicyUnavailable

    from agent_runtimes.guardrails.managed_policies import IamAgentPolicySource

    try:
        served = IamAgentPolicySource(iam_url, token, agent).fetch()
    except (PolicyUnavailable, ValueError) as unavailable:
        typer.echo(f"The Shield's documents cannot be read: {unavailable}.", err=True)
        raise typer.Exit(1) from None
    return [
        {"document": document, "version": version}
        for document, version in served.versions.items()
    ]


def _harness_lines(said: dict[str, Any]) -> None:
    """What applies on a harness, in sentences: through the Shield, and what it does not see."""
    name = said["name"]
    typer.echo(f"On {name}, through the Shield's proxy:")
    where = f"in {said['skillsDir']}" if said["skillsDir"] else "for it"
    typer.echo(
        f"  A withheld skill is not written {where}; reading it, running from it or "
        "calling it by name is refused, with a receipt."
    )
    for row in said["guards"]:
        levels = _levels(row["requiredBy"])
        if row["enforced"]:
            unseen = f"; not seen: {row['notSeen']}" if row["notSeen"] else ""
            typer.echo(
                f"  {row['guard']} (required by {levels}): {row['holds']}{unseen}."
            )
        else:
            typer.echo(
                f"  {row['guard']} (required by {levels}): the Shield cannot hold a "
                f"harness to it, so {name} is not run."
            )
    typer.echo(
        f"  On a Datalayer runtime, a withheld skill's folder already in the workspace "
        f"({', '.join(said['setAsideFrom'])}) or in {name}'s home "
        f"({', '.join(said['setAsideFromHome'])}) is set aside before {name} starts "
        f"and at each session's start: moved, never deleted, to {said['setAsideIn']}, "
        "and put back when the skill is allowed again."
    )
    for line in said["askedBefore"]:
        typer.echo(f"  {line}")
    typer.echo(
        "  A required guard runs whatever the agent's spec says; a disabled one does not."
    )
    typer.echo("Set aside on this machine:")
    if not said["setAside"]:
        typer.echo("  none")
    for row in said["setAside"]:
        where = (
            row["source"]
            if row["source"].startswith("~/")
            else f"{row['workspace']}/{row['source']}"
        )
        typer.echo(f"  {row['skill']}: {where} -> {row['kept']} (since {row['at']})")
    typer.echo("Not enforced:")
    for line in said["notEnforced"]:
        typer.echo(f"  {line}")


# --- the gateway's tools -------------------------------------------------------------

#: The levels a tool's decision is read and written at.
LEVELS = ("personal", "team", "organization", "agent")
#: What a level says of a tool; ``inherit`` clears its word.
DECISIONS = ("allow", "ask", "deny", "inherit")


def _level_subject(level: str, org: str, team: str, agent: str = "") -> str:
    """The subject a level's decisions are kept for: your uid, the team's, the organization's or the agent's."""
    if level not in LEVELS:
        typer.echo(f"A level is one of {', '.join(LEVELS)}, not {level!r}.", err=True)
        raise typer.Exit(2)
    if level == "organization" and not org:
        typer.echo("Name the organization: --org <uid>.", err=True)
        raise typer.Exit(2)
    if level == "team" and not team:
        typer.echo("Name the team: --team <uid>.", err=True)
        raise typer.Exit(2)
    if level == "agent" and not agent:
        typer.echo("Name the agent: --agent <uid>.", err=True)
        raise typer.Exit(2)
    return {"organization": org, "team": team, "agent": agent}.get(level, "")


def _agent_layers() -> Any:
    """Return IAM's policy layers, with your credentials: where an agent's own layer is kept."""
    from agent_shield.saas.layers import LayerRefused, Layers

    from agent_runtimes.agent.launch import NotSignedIn, make_client

    try:
        client, token = make_client()
    except NotSignedIn as error:
        typer.echo(f"{error} Sign in to read your agents' tool permissions.", err=True)
        raise typer.Exit(2) from None
    try:
        return Layers(str(client.urls.iam_url), str(token or ""))
    except LayerRefused as refused:
        typer.echo(f"The agent's layer cannot be reached: {refused}.", err=True)
        raise typer.Exit(2) from None


def _agent_layer(layers: Any, agent: str) -> Any:
    """The agent's own layer as IAM keeps it (version 0 when nobody wrote one)."""
    from agent_shield.saas.layers import AGENT, LayersUnavailable, Subject

    try:
        return layers.read(Subject(AGENT, agent))
    except LayersUnavailable as refused:
        typer.echo(f"IAM refused: {refused}.", err=True)
        raise typer.Exit(1) from None


@app.command("tools")
def tools(
    level: str = typer.Option(
        "",
        "--level",
        help="One level's own words (personal, team, organization or agent), not the decision in force.",
    ),
    org: str = typer.Option("", "--org", help="With --level organization: its uid."),
    team: str = typer.Option("", "--team", help="With --level team: its uid."),
    agent: str = typer.Option("", "--agent", help="With --level agent: its uid."),
    as_json: bool = typer.Option(False, "--json", help="The tools as JSON."),
) -> None:
    """List the gateway's tools: server, class, today's decision and the level that decided."""
    from agent_runtimes.commands.aarm import server_call

    if level == "agent":
        _agent_level_tools(_level_subject(level, org, team, agent), as_json)
        return
    if level:
        subject = _level_subject(level, org, team)
        found = server_call(
            "GET",
            "/permissions",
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
    found = server_call("GET", "/tools", reading="read the gateway's tools")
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


def _agent_level_tools(agent: str, as_json: bool) -> None:
    """The agent's own words of each tool, read on IAM's layer route."""
    from agent_shield.policy.tools import DESTRUCTIVE_SENTINEL, layer_tools

    layer = _agent_layer(_agent_layers(), agent)
    rules = layer.rules
    found = {
        "level": "agent",
        "subject": agent,
        "version": layer.version or None,
        "tools": layer_tools(rules),
        "allowlist": sorted(str(entry) for entry in rules.get("toolAllowlist") or [])
        or None,
        "destructive": (rules.get("approvalPolicy") or {}).get(DESTRUCTIVE_SENTINEL),
    }
    if as_json:
        typer.echo(json.dumps(found, indent=2))
        return
    typer.echo(
        f"The agent level {agent} (version {layer.version if layer.written else 'none'}):"
    )
    if not found["tools"]:
        typer.echo("  no tool is decided here: each inherits")
    for row in found["tools"]:
        typer.echo(f"  {row['tool']}: {row['decision']} ({row['rule']})")
    if found["allowlist"]:
        typer.echo(f"  only these tools: {', '.join(found['allowlist'])}")
    if found["destructive"]:
        typer.echo(f"  a destructive tool: {found['destructive']}")


def _set_agent_level(agent: str, tool: str, decision: str) -> None:
    """Change one tool's word on the agent's own layer, on IAM's layer route, replacing the version read."""
    from agent_shield.policy.tools import edited_rules
    from agent_shield.saas.layers import AGENT, LayerRefused, LayersUnavailable, Subject

    layers = _agent_layers()
    layer = _agent_layer(layers, agent)
    try:
        version = layers.write(
            Subject(AGENT, agent),
            edited_rules(layer.rules, tool, decision),
            replaces=layer.version,
        )
    except LayerRefused as refused:
        typer.echo(f"The agent's layer is not sent: {refused}.", err=True)
        raise typer.Exit(2) from None
    except LayersUnavailable as refused:
        typer.echo(f"IAM refused: {refused}.", err=True)
        raise typer.Exit(1) from None
    typer.echo(
        f"{tool}: {decision} at the agent level {agent}"
        + (f" (version {version})" if version else "")
        + "; it narrows what the agent's organization, team or person says, never widens it."
    )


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
        "personal", "--level", help="personal, team, organization or agent."
    ),
    org: str = typer.Option("", "--org", help="With --level organization: its uid."),
    team: str = typer.Option("", "--team", help="With --level team: its uid."),
    agent: str = typer.Option(
        "", "--agent", help="With --level agent: its uid (you own it)."
    ),
) -> None:
    """Allow, ask about, deny or inherit a gateway tool at a level."""
    from urllib.parse import quote

    from agent_runtimes.commands.aarm import server_call

    if decision not in DECISIONS:
        typer.echo(
            f"A decision is one of {', '.join(DECISIONS)}, not {decision!r}.", err=True
        )
        raise typer.Exit(2)
    if level == "agent":
        _set_agent_level(_level_subject(level, org, team, agent), tool, decision)
        return
    subject = _level_subject(level, org, team) or _your_uid()
    found = server_call(
        "PUT",
        f"/permissions/{level}/{quote(subject, safe='')}/{quote(tool, safe='')}",
        body={"decision": decision},
        reading="change your tool permissions",
    )
    found = found if isinstance(found, dict) else {}
    typer.echo(
        f"{tool}: {decision} at the {level} level {subject}"
        + (f" (version {found['version']})" if found.get("version") is not None else "")
        # What Agent Server says is true: stored now, and decided with by every
        # gateway within the time a gateway keeps a policy it read.
        + (f"; {found['effective']}." if found.get("effective") else ".")
    )


@app.command("approve")
def approve(
    tool: str = typer.Argument(
        ..., help="The tool whose current definition is approved."
    ),
) -> None:
    """Approve a gateway tool's current definition, so a changed tool stops being asked about."""
    from urllib.parse import quote

    from agent_runtimes.commands.aarm import server_call

    inventory = server_call("GET", "/tools", reading="approve a tool")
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
    approved = server_call(
        "POST",
        f"/tools/{quote(tool, safe='')}/approve",
        body={"digest": found["fingerprint"]},
        reading="approve a tool",
    )
    typer.echo(
        f"{tool} of {approved.get('server')}: its definition {approved.get('fingerprint')} is approved "
        f"for {approved.get('approvalSubject')} by {approved.get('approvedBy')}."
    )


__all__ = ["app"]
