# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent permissions``: which skills, guards and tools apply to your agents.

Your organizations, teams and your own personal policy each say which skills
an agent may load (``skills``) and which guards must run or are turned off
(``guards``), in IAM; agent-runtimes applies the strictest of them
(:mod:`agent_runtimes.guardrails.agent_permissions`). ``show`` reads them
with your credentials and says each, with the level that said it; with
``--harness``, what applies to an agent on a native agent harness through
the Shield's proxy, and what of that harness's steps the Shield does not see;
with ``--agent``, what applies to one agent: the layers of the one entity it
runs as, then its own, and the Shield's documents in force for it.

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

``policy <agent>`` says what governs one agent, as the Studio's Policy page
and ``/policy`` in a chat do (:mod:`agent_runtimes.commands.policy_view`),
and changes what its owner may change of it
(:mod:`agent_runtimes.commands.policy_changes`); ``tools --agent <uid>`` is
its tools alone. ``skill`` withholds or allows a skill at a level and
``guard`` requires, disables or leaves a guard, each written on IAM's layer
route by whoever may change that level: the agent's owner for
``--level agent``. The other rules of a layer (the only tools offered, the
caps, the Odoo company) are ``agent shield policies set|unset|company``.

``rules`` lists, sets and unsets an agent's own rules (its spec's, saved as
its draft the way the Studio saves them) or, with ``--session``, the rules of
one running session (:mod:`agent_runtimes.commands.policy_rules`); ``grants``
lists, adds and withdraws what you approved in advance for an agent
(:mod:`agent_runtimes.commands.policy_grants`).
"""

from __future__ import annotations

import json
from typing import Any, List, Optional, Sequence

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
    """What applies to an agent on a native agent harness, through the Shield's proxy.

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
    agent: str = typer.Option(
        "",
        "--agent",
        help="An agent's uid: alone, the tools as decided for it; with --level agent, its own words.",
    ),
    server: str = typer.Option(
        "",
        "--server",
        help="With --agent alone: only this server's tools, or those whose name holds the word.",
    ),
    everything: bool = typer.Option(
        False,
        "--all",
        help="With --agent alone: list the denied tools too; without it they are counted, not listed.",
    ),
    as_json: bool = typer.Option(False, "--json", help="The tools as JSON."),
) -> None:
    """List the gateway's tools: server, class, today's decision and the level that decided."""
    from agent_runtimes.commands.aarm import server_call

    if server and (level or not agent):
        typer.echo(
            "--server narrows the tools decided for an agent: say it with --agent <uid>, without --level.",
            err=True,
        )
        raise typer.Exit(2)
    if everything and (level or not agent):
        typer.echo(
            "--all lists the denied tools of those decided for an agent: say it with --agent <uid>, without --level.",
            err=True,
        )
        raise typer.Exit(2)
    if agent and not level:
        _agent_tools(agent, server, as_json, denied=everything)
        return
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
    """Change one tool's word on the agent's own level, as ``/policy tool`` does."""
    from agent_runtimes.commands.policy_changes import planned
    from agent_runtimes.commands.policy_view import PolicyRefused

    try:
        change = planned(agent, ("tool", tool, decision))
        typer.echo(change.says)
        typer.echo(change.save())
    except PolicyRefused as refused:
        typer.echo(str(refused), err=True)
        raise typer.Exit(1) from None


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


# --- everything that governs one agent ------------------------------------------------


def _policy_view(agent: str, session: str = "", part: str = "") -> dict[str, Any]:
    """The policy in force for an agent, or its refusal said and the command ended."""
    from agent_runtimes.commands.policy_view import PolicyRefused, policy_of

    try:
        return policy_of(agent.strip().upper(), session=session, part=part)
    except PolicyRefused as refused:
        typer.echo(str(refused), err=True)
        raise typer.Exit(1) from None


def _out() -> Any:
    """Where a policy is drawn: tables in a terminal, markdown tables piped, nothing cut."""
    import sys

    from rich.console import Console

    return Console(soft_wrap=not sys.stdout.isatty())


def _agent_tools(agent: str, server: str, as_json: bool, denied: bool = False) -> None:
    """The gateway's tools as decided for one agent, a table a server, the allowed first.

    Those not offered are counted, and listed with ``denied`` (``--all``); as
    JSON every tool is said.
    """
    from agent_runtimes.commands.policy_view import counts_of, draw_tools, narrowed

    view = _policy_view(agent, part="tools")
    if as_json:
        kept = narrowed(view["tools"], server)
        typer.echo(
            json.dumps(
                {
                    "agent": view["agent"],
                    "runsAs": view["runsAs"],
                    "tools": kept,
                    "counts": counts_of(kept),
                    "decided": view["decided"],
                    "notes": view["notes"],
                },
                indent=2,
            )
        )
        return
    out = _out()
    out.print(
        f"The agent {view['agent']['name']} runs as {view['runsAs']['says']}.",
        markup=False,
        highlight=False,
    )
    draw_tools(out, view["tools"], server, denied=denied, more="--all")
    for note in view["notes"]:
        out.print(f"  {note}", markup=False, highlight=False)


@app.command(
    "policy",
    # The options of a change (`--name`, `--until`) are read with its words.
    context_settings={"ignore_unknown_options": True},
)
def policy(
    agent: str = typer.Argument(..., help="The agent's uid."),
    words: Optional[List[str]] = typer.Argument(
        None,
        help="Nothing for the whole at a glance; permissions, levels, rules, tools "
        "[server], skills, guards or all; or a change, as `help` lists them.",
    ),
    session: str = typer.Option(
        "", "--session", help="The session's address it is read in, said with it."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Make the change without being asked."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="What was read as JSON, every tool in it."
    ),
) -> None:
    """Show what governs an agent, as the Studio's Policy page does, or change it as its owner."""
    from agent_runtimes.commands.policy_changes import asked_words, draw_help
    from agent_runtimes.commands.policy_view import (
        PolicyRefused,
        counts_of,
        draw_policy,
        narrowed,
        without_rules,
    )

    uid = agent.strip().upper()
    ask = f"agent permissions policy {uid}"
    try:
        asked = asked_words(words or [])
    except PolicyRefused as refused:
        typer.echo(str(refused), err=True)
        raise typer.Exit(2) from None
    if asked.help:
        draw_help(_out(), ask, uid)
        return
    if asked.change:
        _change_policy(uid, asked.change, yes)
        return
    view = _policy_view(uid, session, asked.part or ("all" if asked.whole else ""))
    if as_json:
        found = without_rules(view)
        if "tools" in view:
            found["tools"] = narrowed(view["tools"], asked.only)
            found["counts"] = counts_of(found["tools"])
        typer.echo(json.dumps(found, indent=2))
        return
    draw_policy(
        _out(), view, part=asked.part, only=asked.only, whole=asked.whole, ask=ask
    )


def _change_policy(agent: str, words: Sequence[str], yes: bool) -> None:
    """Say what a change does, ask unless it is answered already, and save it."""
    from agent_runtimes.agent.launch import interactive
    from agent_runtimes.commands.policy_changes import NOTHING_CHANGED, planned
    from agent_runtimes.commands.policy_view import PolicyRefused

    try:
        change = planned(agent, words)
        typer.echo(change.says)
        typer.echo(change.kept)
        if not yes:
            if not interactive():
                typer.echo(
                    "It asks first, and nobody is there to answer: --yes says it.",
                    err=True,
                )
                raise typer.Exit(1)
            if not typer.confirm(
                f"Change the policy of {change.agent}?", default=False
            ):
                typer.echo(NOTHING_CHANGED)
                return
        typer.echo(change.save())
    except PolicyRefused as refused:
        typer.echo(str(refused), err=True)
        raise typer.Exit(1) from None


# --- skills and guards, at a level ---------------------------------------------------

#: What a level says of a skill.
SKILL_WORDS = ("withhold", "allow")
#: What a level says of a guard; ``inherit`` leaves it to the agent's choice.
GUARD_WORDS = ("require", "disable", "inherit")


def skills_with(rule: Any, skill: str, word: str) -> dict[str, Any]:
    """
    Change one skill's word in a level's ``skills`` rule.

    Withheld, it is on the level's deny list and off its allow list; allowed,
    off the deny list and, when the level has an allow list, on it.

    Parameters
    ----------
    rule : Mapping or None
        The level's ``skills`` rule (``deny`` and, when it has one, ``allow``).
    skill : str
        The skill's id.
    word : str
        ``withhold`` or ``allow``.

    Returns
    -------
    dict
        The rule after the change; empty when it says nothing any more.
    """
    rule = rule if isinstance(rule, dict) else {}
    deny = {str(entry) for entry in rule.get("deny") or []} - {skill}
    allow = rule.get("allow")
    if word == "withhold":
        deny.add(skill)
    said: dict[str, Any] = {"deny": sorted(deny)} if deny else {}
    if allow is not None:
        kept = {str(entry) for entry in allow} - {skill}
        said["allow"] = sorted(kept | {skill} if word == "allow" else kept)
    return said


def guards_with(rule: Any, guard: str, word: str) -> dict[str, Any]:
    """
    Change one guard's word in a level's ``guards`` rule.

    Parameters
    ----------
    rule : Mapping or None
        The level's ``guards`` rule (``required`` and ``disabled``).
    guard : str
        The guard's id.
    word : str
        ``require``, ``disable`` or ``inherit``.

    Returns
    -------
    dict
        The rule after the change; empty when it says nothing any more.
    """
    rule = rule if isinstance(rule, dict) else {}
    lists = {
        name: {str(entry) for entry in rule.get(name) or []} - {guard}
        for name in ("required", "disabled")
    }
    if word == "require":
        lists["required"].add(guard)
    elif word == "disable":
        lists["disabled"].add(guard)
    return {name: sorted(ids) for name, ids in lists.items() if ids}


def _write_rule(
    level: str, org: str, team: str, agent: str, rule: str, edit: Any
) -> tuple[str, int]:
    """Change one rule of a level's layer on IAM's layer route, replacing the version read.

    Returns the level's subject and the new version. IAM decides who may
    change a level (a person their own, an organization's or a team's owners
    theirs, the agent's owner the agent's): its refusal is said as it says it.
    """
    from agent_shield.saas.layers import (
        LayerRefused,
        LayersUnavailable,
        Subject,
    )

    subject = _level_subject(level, org, team, agent) or _your_uid()
    layers = _agent_layers()
    whose = Subject(level, subject)
    try:
        layer = layers.read(whose)
        rules = dict(layer.rules)
        said = edit(rules.get(rule))
        if said:
            rules[rule] = said
        else:
            rules.pop(rule, None)
        # A first version is held to there being none: no version is -1.
        version = layers.write(whose, rules, replaces=layer.version or -1)
    except LayerRefused as refused:
        typer.echo(f"The {level} layer is not sent: {refused}.", err=True)
        raise typer.Exit(2) from None
    except LayersUnavailable as refused:
        typer.echo(f"IAM refused: {refused}.", err=True)
        raise typer.Exit(1) from None
    return subject, int(version)


_NARROWS = "a level only narrows what the levels above it say, never widens it."


@app.command("skill")
def skill(
    skill: str = typer.Argument(..., help="The skill's id, as the catalogue names it."),
    word: str = typer.Argument(..., help="withhold or allow."),
    level: str = typer.Option(
        "personal", "--level", help="personal, team, organization or agent."
    ),
    org: str = typer.Option("", "--org", help="With --level organization: its uid."),
    team: str = typer.Option("", "--team", help="With --level team: its uid."),
    agent: str = typer.Option(
        "", "--agent", help="With --level agent: its uid (you own it)."
    ),
) -> None:
    """Withhold a skill from a level's agents, or allow it again."""
    if word not in SKILL_WORDS:
        typer.echo(
            f"A skill is said {' or '.join(SKILL_WORDS)}, not {word!r}.", err=True
        )
        raise typer.Exit(2)
    subject, version = _write_rule(
        level, org, team, agent, "skills", lambda rule: skills_with(rule, skill, word)
    )
    typer.echo(
        f"{skill}: {'withheld' if word == 'withhold' else 'allowed'} at the {level} level {subject}"
        + (f" (version {version})" if version else "")
        + f"; {_NARROWS}"
    )


@app.command("guard")
def guard(
    guard: str = typer.Argument(..., help="The guard's id, as the catalogue names it."),
    word: str = typer.Argument(..., help="require, disable or inherit."),
    level: str = typer.Option(
        "personal", "--level", help="personal, team, organization or agent."
    ),
    org: str = typer.Option("", "--org", help="With --level organization: its uid."),
    team: str = typer.Option("", "--team", help="With --level team: its uid."),
    agent: str = typer.Option(
        "", "--agent", help="With --level agent: its uid (you own it)."
    ),
) -> None:
    """Require a guard at a level, disable it, or leave it to each agent's choice."""
    from agent_runtimes.agents.guards import EXECUTORS
    from agent_runtimes.specs.guards import get_guard

    if word not in GUARD_WORDS:
        typer.echo(f"A guard is said {', '.join(GUARD_WORDS)}, not {word!r}.", err=True)
        raise typer.Exit(2)
    if get_guard(guard) is None:
        typer.echo(f"There is no guard named {guard!r} in the catalogue.", err=True)
        raise typer.Exit(2)
    if word == "require" and guard not in EXECUTORS:
        typer.echo(
            f"agent-runtimes does not run the guard {guard} yet: required, no session "
            f"would start. The guards it runs: {', '.join(sorted(EXECUTORS))}.",
            err=True,
        )
        raise typer.Exit(2)
    subject, version = _write_rule(
        level, org, team, agent, "guards", lambda rule: guards_with(rule, guard, word)
    )
    said = {
        "require": "required",
        "disable": "disabled",
        "inherit": "left to each agent's choice",
    }[word]
    typer.echo(
        f"{guard}: {said} at the {level} level {subject}"
        + (f" (version {version})" if version else "")
        + f"; {_NARROWS}"
    )


from agent_runtimes.commands.policy_grants import app as _grants_app  # noqa: E402
from agent_runtimes.commands.policy_grants import (  # noqa: E402
    in_my_name_app as _in_my_name_app,
)
from agent_runtimes.commands.policy_rules import app as _rules_app  # noqa: E402

app.add_typer(_rules_app)
app.add_typer(_grants_app)
app.add_typer(_in_my_name_app)

__all__ = ["app"]
