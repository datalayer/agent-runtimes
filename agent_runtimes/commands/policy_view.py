# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What governs an agent, read and drawn: its collaborators, its session's channels, its policy.

One reading and one drawing for the chat's ``/collaborators``, ``/channels``
and ``/policy``, for the same lines typed in ``agent sessions join``, and for
``agent permissions policy`` and ``agent permissions tools --agent``.

An agent's policy follows the one account it runs as (its launch billing
entity: a person, an organization or a team), then the agent's own layer;
whoever asks in a session is narrowed by their own layer too, and by their
teams of the organization the agent runs as. The people, teams and
organizations an agent or a session is *shared with* add no layer: they are
said under collaborators, never under policy.

Read with the person's sign-in:

- the agent (``GET /api/runtimes/v1/agents/{uid}``) and its draft spec, for
  who it runs as and its own rules;
- each layer of its chain on IAM (``/api/iam/v1/mcp-policies/{scope}/{uid}``);
- the gateway's tools on Agent Server (``/api/ai-agents/v1/server/tools``),
  each decided here with the layers read, by agent-shield's ``tool_verdict``,
  the function the gateway decides a call with;
- a session's sharing and channels on ai-agents
  (``…/agents/sessions/{address}/sharing|channels``).

In a terminal the tables are drawn; piped, they are markdown tables with
nothing cut. Every refusal is a sentence (:class:`PolicyRefused`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

#: Why a layer is in an agent's chain.
RUNS_AS = "runs as"
ASKS = "asks"
OWN = "agent"

#: What each reason reads as, beside a layer.
WHY_WORDS: Dict[str, str] = {
    RUNS_AS: "the account it runs as",
    ASKS: "you, asking it",
    OWN: "the agent's own",
}

#: The parts of a policy, in the order they are drawn; ``/policy <part>`` draws one.
SECTIONS: Tuple[str, ...] = ("layers", "skills", "guards", "rules", "limits", "tools")

#: The decisions of a tool, allowed first.
DECISIONS: Tuple[str, ...] = ("allow", "ask", "deny")

#: How each decision is coloured in a terminal.
DECISION_STYLES: Dict[str, str] = {"allow": "green", "ask": "yellow", "deny": "red"}

#: The rule a tool whose definition changed since it was approved is asked about under.
RULE_DEFINITION_CHANGED = "definitionChanged"

#: What the behaviours of an agent's own rules read as.
BEHAVIOUR_WORDS: Dict[str, str] = {
    "do_it": "does it alone",
    "if_asked": "only what was approved in advance",
    "ask_first": "asks first",
    "leave_to_me": "never: left to a person",
}

FOLLOWS = (
    "Policy follows the account an agent runs as, then the agent's own layer; "
    "whoever it is shared with adds no layer."
)

#: Said under the tools: where each decision shown was made.
DECIDED_HERE = "Decided here from the layers; the gateway decides at call time."

#: What lists the denied tools too: in a chat and in a session, on the command line.
MORE_IN_A_CHAT = "/policy all"

#: Said in grey under `/policy`: how the whole of it is asked for.
MORE_DETAILS = "/policy all to show more details"
MORE_ON_THE_COMMAND_LINE = "--all"

NOT_A_SESSION = (
    "This conversation is not a session yet: it is one from its first message."
)


class PolicyRefused(RuntimeError):
    """What governs an agent could not be read: said in a sentence."""


@dataclass(frozen=True)
class Readers:
    """What reads an agent's policy: Datalayer with the person's sign-in, or a test's stubs."""

    #: The agent as the Operator keeps it, by its uid.
    agent: Callable[[str], Mapping[str, Any]]
    #: The agent's draft spec, by its uid.
    spec: Callable[[str], Mapping[str, Any]]
    #: The person and what they are a member of (`agents.hosted.People`).
    people: Callable[[], Any]
    #: One layer by scope and subject: its rules (``None`` when the person may not read it), its version, IAM's sentence.
    layer: Callable[[str, str], Tuple[Optional[Mapping[str, Any]], int, str]]
    #: The gateway's tools the person reaches (Agent Server's ``/server/tools``).
    inventory: Callable[[], Mapping[str, Any]]


def readers() -> Readers:
    """Build the readers of Datalayer, signed as the person.

    Returns
    -------
    Readers
        The agent, its spec, the person, a layer and the gateway's tools, each read when asked.

    Raises
    ------
    PolicyRefused
        Signed out, or IAM's address is none.
    """
    import httpx
    from agent_shield.saas.layers import (
        LayerRefused,
        Layers,
        LayersUnavailable,
        Subject,
    )
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents.hosted import HostedRefused, read_people
    from agent_runtimes.client.agent_client import AgentRefusedError
    from agent_runtimes.commands.aarm import SERVER_PATH

    try:
        client, token = make_client()
    except NotSignedIn as error:
        raise PolicyRefused(
            f"{error} Sign in to read an agent's policy: `datalayer sign in`."
        ) from None
    iam_url = str(client.urls.iam_url)
    try:
        layers = Layers(iam_url, str(token))
    except LayerRefused as refused:
        raise PolicyRefused(
            f"The policy layers cannot be reached: {refused}."
        ) from None
    signed = {"Authorization": f"Bearer {token}"}

    def agent(uid: str) -> Mapping[str, Any]:
        try:
            return dict(client.get_agent(uid))
        except AgentRefusedError as refused:
            raise PolicyRefused(refused.reason) from None

    def spec(uid: str) -> Mapping[str, Any]:
        try:
            return dict(client.get_agent_definition(uid).get("spec") or {})
        except AgentRefusedError as refused:
            raise PolicyRefused(refused.reason) from None

    def people() -> Any:
        try:
            with httpx.Client(timeout=20.0, headers=signed) as http:
                return read_people(http, iam_url)
        except (HostedRefused, httpx.HTTPError) as refused:
            raise PolicyRefused(str(refused)) from None

    def layer(scope: str, uid: str) -> Tuple[Optional[Mapping[str, Any]], int, str]:
        try:
            read = layers.read(Subject(scope, uid))
        except LayersUnavailable as refused:
            if refused.status == 403:
                return None, 0, str(refused)
            raise PolicyRefused(f"IAM refused: {refused}.") from None
        return read.rules, read.version, ""

    def inventory() -> Mapping[str, Any]:
        base = str(DatalayerURLs.from_environment().ai_agents_url).rstrip("/")
        try:
            answer = httpx.get(f"{base}{SERVER_PATH}/tools", headers=signed, timeout=60)
        except httpx.HTTPError as error:
            raise PolicyRefused(
                f"Agent Server at {base} could not be reached: {error}"
            ) from None
        if answer.status_code != 200:
            detail = (
                answer.json().get("detail")
                if "json" in answer.headers.get("content-type", "")
                else answer.text
            )
            raise PolicyRefused(
                f"Agent Server refused ({answer.status_code}): {detail}"
            )
        return dict(answer.json() or {})

    return Readers(
        agent=agent, spec=spec, people=people, layer=layer, inventory=inventory
    )


# --- the layers of an agent ----------------------------------------------------------


def chain_of(agent: Mapping[str, Any], me: Any) -> List[Dict[str, Any]]:
    """List the layers a call of an agent is decided with when ``me`` asks it, outermost first.

    Those of the one account the agent runs as; then, of whoever asks, their
    teams of the organization it runs as and their own layer; then the
    agent's own, the innermost. Never a principal the agent is shared with.

    Parameters
    ----------
    agent : Mapping
        The agent as the Operator keeps it (``uid``, ``name``, ``launch.billing_entity``).
    me : People
        The person who asks, and what they are a member of.

    Returns
    -------
    list of dict
        Each ``{scope, subject, name, why}``.

    Raises
    ------
    PolicyRefused
        The agent names nobody it runs as, or a team without its organization.
    """
    uid = str(agent.get("uid") or "")
    entity = (agent.get("launch") or {}).get("billing_entity") or {}
    kind, whose = str(entity.get("type") or ""), str(entity.get("uid") or "")
    handle = str(entity.get("handle") or "")

    def one(scope: str, subject: str, name: str, why: str) -> Dict[str, Any]:
        return {"scope": scope, "subject": subject, "name": name, "why": why}

    chain: List[Dict[str, Any]] = []
    if kind == "team":
        organization = str(entity.get("source_organization_uid") or "")
        if not organization:
            raise PolicyRefused(
                f"The agent {uid} runs as the team {handle or whose}, said without its "
                "organization: its policy cannot be read."
            )
        chain.append(
            one(
                "organization",
                organization,
                str(entity.get("source_organization_handle") or ""),
                RUNS_AS,
            )
        )
        chain.append(one("team", whose, handle, RUNS_AS))
    elif kind == "organization" and whose:
        chain.append(one("organization", whose, handle, RUNS_AS))
        for team in me.of_kind("team"):
            if str(team.get("organization_uid") or "") == whose:
                chain.append(
                    one(
                        "team",
                        str(team.get("uid") or ""),
                        str(team.get("handle") or ""),
                        ASKS,
                    )
                )
    elif kind == "user" and whose:
        chain.append(one("personal", whose, handle, RUNS_AS))
    else:
        raise PolicyRefused(
            f"The agent {uid} names nobody it runs as: its policy cannot be read."
        )
    if me.uid and not any(
        (layer["scope"], layer["subject"]) == ("personal", me.uid) for layer in chain
    ):
        chain.append(one("personal", str(me.uid), str(me.handle or ""), ASKS))
    chain.append(one("agent", uid, str(agent.get("name") or ""), OWN))
    return chain


def layer_words(layer: Mapping[str, Any]) -> str:
    """Name a layer as a line does: ``organization @acme``, ``you``, ``the agent``.

    Parameters
    ----------
    layer : Mapping
        One layer of :func:`chain_of`.

    Returns
    -------
    str
        Its scope and whose it is, by handle when it is known.
    """
    scope = str(layer.get("scope") or "")
    name = str(layer.get("name") or "")
    who = f"@{name}" if name else str(layer.get("subject") or "")
    if scope == "agent":
        return "the agent"
    if scope == "personal":
        return "you" if layer.get("why") == ASKS else f"{who} (personal)"
    return f"{scope} {who}"


def _targets(rule: Mapping[str, Any]) -> List[str]:
    """What a rule of a spec covers: its file writes one class alone, or a list."""
    said = rule.get("applies_to") or rule.get("appliesTo") or []
    return [said] if isinstance(said, str) else [str(entry) for entry in said]


def _layer_says(rules: Mapping[str, Any]) -> str:
    """What a layer's document holds, counted on one line."""
    from agent_shield.policy.tools import layer_tools
    from agent_shield.saas.layers import NUMBER_CAPS, WHOLE_CAPS

    skills = rules.get("skills") or {}
    guards = rules.get("guards") or {}
    counted = (
        (len(layer_tools(rules)), "tool"),
        (len(rules.get("toolAllowlist") or []), "tool allowed only"),
        (len(skills.get("deny") or []) + len(skills.get("allow") or []), "skill"),
        (
            len(guards.get("required") or []) + len(guards.get("disabled") or []),
            "guard",
        ),
        (sum(1 for cap in (*WHOLE_CAPS, *NUMBER_CAPS) if cap in rules), "limit"),
    )
    said = [
        f"{count} {word}{'s' if count > 1 else ''}" for count, word in counted if count
    ]
    if rules.get("shield"):
        said.append("a Shield document")
    return ", ".join(said) or "nothing of tools, skills, guards or limits"


def _limits(layers: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The caps in force: for each, the lowest a layer says, and the layer that says it."""
    from agent_shield.saas.layers import NUMBER_CAPS, RULE_SAYS, WHOLE_CAPS

    found: List[Dict[str, Any]] = []
    for cap in (*WHOLE_CAPS, *NUMBER_CAPS):
        said = [
            (layer["rules"][cap], layer)
            for layer in layers
            if isinstance((layer.get("rules") or {}).get(cap), (int, float))
        ]
        if said:
            value, layer = min(said, key=lambda pair: pair[0])
            found.append(
                {
                    "rule": cap,
                    "says": RULE_SAYS.get(cap, cap),
                    "value": value,
                    "level": layer_words(layer),
                }
            )
    return found


def tool_rows(
    items: Sequence[Mapping[str, Any]], layers: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    """Decide each tool with the layers read, as the gateway decides a call.

    Parameters
    ----------
    items : sequence of Mapping
        The gateway's tools, as Agent Server lists them.
    layers : sequence of Mapping
        The agent's chain, each with its ``rules`` (``None`` where not readable).

    Returns
    -------
    list of dict
        Each ``{server, tool, class, decision, level, rule, subject, changed}``,
        by server, the allowed first, then by name.

    Raises
    ------
    PolicyRefused
        A layer's approval policy says a word nobody wrote.
    """
    from agent_shield.policy.tools import tool_verdict

    read = [
        (str(layer["scope"]), str(layer["subject"]), layer["rules"])
        for layer in layers
        if layer.get("rules") is not None
    ]
    words = {
        (str(layer["scope"]), str(layer["subject"])): layer_words(layer)
        for layer in layers
    }
    rows: List[Dict[str, Any]] = []
    for item in items:
        name = str(item.get("name") or "")
        try:
            said = tool_verdict(
                name,
                read,
                destructive=bool(
                    (item.get("annotations") or {}).get("destructiveHint")
                ),
            )
        except ValueError as refused:
            raise PolicyRefused(f"The policy cannot be read: {refused}.") from None
        decision, level, rule = said.decision, said.layer, said.rule
        subject = said.subject
        changed = bool(item.get("changedSinceApproved"))
        if changed and decision == "allow":
            decision, level, rule, subject = (
                "ask",
                "platform",
                RULE_DEFINITION_CHANGED,
                "",
            )
        rows.append(
            {
                "server": str(item.get("server") or "-"),
                "tool": name,
                "class": str(item.get("actionClass") or "-"),
                "decision": decision,
                "level": words.get((level, subject), level),
                "rule": rule,
                "subject": subject or None,
                "changed": changed,
            }
        )
    rows.sort(
        key=lambda row: (row["server"], DECISIONS.index(row["decision"]), row["tool"])
    )
    return rows


def counts_of(rows: Sequence[Mapping[str, Any]]) -> Dict[str, int]:
    """Count tools by decision.

    Parameters
    ----------
    rows : sequence of Mapping
        The rows of :func:`tool_rows`.

    Returns
    -------
    dict
        ``allow``, ``ask`` and ``deny``, each a count.
    """
    return {
        decision: sum(1 for row in rows if row["decision"] == decision)
        for decision in DECISIONS
    }


def policy_of(
    agent_uid: str, *, session: str = "", read: Optional[Readers] = None
) -> Dict[str, Any]:
    """Read the policy in force for an agent, for the person who asks.

    Parameters
    ----------
    agent_uid : str
        The agent's uid.
    session : str
        The session's address it is read in, when it is one.
    read : Readers or None
        What reads it; Datalayer with the person's sign-in when unsaid.

    Returns
    -------
    dict
        ``agent``, ``runsAs``, ``session``, ``layers``, ``skills``, ``guards``,
        ``rules``, ``limits``, ``tools``, ``counts``, ``decided`` (where the
        tools' decisions were made) and ``notes``.

    Raises
    ------
    PolicyRefused
        What could not be read, in the sentence of whoever refused.
    """
    from agent_runtimes.agents.hosted import entity_says
    from agent_runtimes.agents.rules import DEFAULT_BEHAVIOURS
    from agent_runtimes.guardrails.agent_permissions import (
        PermissionsUnavailable,
        effective_permissions,
    )

    read = read or readers()
    agent = read.agent(agent_uid)
    me = read.people()
    notes: List[str] = [FOLLOWS]
    layers: List[Dict[str, Any]] = []
    for layer in chain_of({**agent, "uid": agent.get("uid") or agent_uid}, me):
        rules, version, refusal = read.layer(layer["scope"], layer["subject"])
        layers.append(
            {
                **layer,
                "rules": None if rules is None else dict(rules),
                "version": version or None,
                "readable": rules is not None,
            }
        )
        if rules is None:
            notes.append(
                f"The layer of {layer_words(layer)} is not yours to read ({refusal}): "
                "what it narrows is not counted here."
            )
    # Skills and guards follow the account the agent runs as and the agent's
    # own layer: whoever asks narrows the tools of their calls, nothing else.
    enforced = [
        {
            "scope": layer["scope"],
            "subject": layer["subject"],
            **{
                rule: layer["rules"][rule]
                for rule in ("skills", "guards")
                if isinstance(layer["rules"].get(rule), Mapping)
            },
        }
        for layer in layers
        if layer["readable"] and layer["why"] != ASKS
    ]
    try:
        permissions = effective_permissions(enforced).to_json()
    except PermissionsUnavailable as unavailable:
        raise PolicyRefused(str(unavailable)) from None
    rules_said: Optional[List[Dict[str, Any]]] = None
    try:
        spec = read.spec(agent_uid)
    except PolicyRefused as refused:
        notes.append(f"Its own rules are not yours to read ({refused}).")
    else:
        rules_said = [
            {
                "action": str(rule.get("action") or ""),
                "appliesTo": _targets(rule),
                "behaviour": str(rule.get("behaviour") or ""),
            }
            for rule in spec.get("rules") or []
            if isinstance(rule, Mapping)
        ]
    inventory = read.inventory()
    tools = tool_rows(
        [item for item in inventory.get("items") or [] if isinstance(item, Mapping)],
        layers,
    )
    if inventory.get("sourcesError"):
        notes.append(f"Not listed: {inventory['sourcesError']}.")
    entity = dict((agent.get("launch") or {}).get("billing_entity") or {})
    return {
        "agent": {
            "uid": str(agent.get("uid") or agent_uid),
            "name": str(agent.get("name") or ""),
            "access": str(agent.get("access") or ""),
        },
        "runsAs": {**entity, "says": entity_says(entity)},
        "session": session.upper() or None,
        "layers": [
            {
                **layer,
                "says": _layer_says(layer["rules"]) if layer["readable"] else None,
            }
            for layer in layers
        ],
        "skills": permissions["skills"],
        "guards": permissions["guards"],
        "rules": rules_said,
        "defaults": dict(DEFAULT_BEHAVIOURS),
        "limits": _limits([layer for layer in layers if layer["readable"]]),
        "tools": tools,
        "counts": counts_of(tools),
        "decided": DECIDED_HERE,
        "notes": notes,
    }


def without_rules(view: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a policy as its JSON says it: each layer by what it holds, not its whole document.

    Parameters
    ----------
    view : Mapping
        What :func:`policy_of` read.

    Returns
    -------
    dict
        The same, each layer without its ``rules``.
    """
    return {
        **view,
        "layers": [
            {key: value for key, value in layer.items() if key != "rules"}
            for layer in view["layers"]
        ],
    }


def narrowed(rows: Sequence[Mapping[str, Any]], only: str) -> List[Mapping[str, Any]]:
    """Keep the tools of one server, else those whose server or name holds the word.

    Parameters
    ----------
    rows : sequence of Mapping
        The rows of :func:`tool_rows`.
    only : str
        A server's name, or a part of a server's or a tool's name; nothing keeps all.

    Returns
    -------
    list of Mapping
        The rows kept.
    """
    word = only.strip().lower()
    if not word:
        return list(rows)
    of_server = [row for row in rows if row["server"].lower() == word]
    return of_server or [
        row
        for row in rows
        if word in row["server"].lower() or word in row["tool"].lower()
    ]


# --- drawing -------------------------------------------------------------------------


def _say(out: Any, text: str = "", style: Optional[str] = None) -> None:
    out.print(text, style=style, markup=False, highlight=False)


def _table(
    out: Any,
    title: str,
    names: Sequence[str],
    rows: Sequence[Sequence[str]],
    styles: Optional[Sequence[Optional[str]]] = None,
) -> None:
    """Draw a table under its title: drawn in a terminal, a markdown table piped.

    ``styles`` colours one cell a row (the second column's) in a terminal.
    """
    if not out.is_terminal:
        from agent_runtimes.commands.runtimes import _markdown_table

        _say(out, title)
        for line in _markdown_table(names, rows):
            out.print(line, markup=False, highlight=False, soft_wrap=True)
        return
    from rich import box
    from rich.table import Table
    from rich.text import Text

    table = Table(
        title=Text(title, style="bold"),
        title_justify="left",
        box=box.SIMPLE_HEAD,
        header_style="bold",
        pad_edge=False,
    )
    for name in names:
        table.add_column(name, overflow="fold")
    for index, row in enumerate(rows):
        style = styles[index] if styles else None
        table.add_row(
            *(
                Text(str(cell), style=style or "") if column == 1 else Text(str(cell))
                for column, cell in enumerate(row)
            )
        )
    out.print(table)


def _levels(levels: Sequence[str]) -> str:
    return " and ".join(levels)


def _draw_head(out: Any, view: Mapping[str, Any]) -> None:
    agent = view["agent"]
    named = f"{agent['name']} ({agent['uid']})" if agent["name"] else agent["uid"]
    lines = [
        f"Policy of {named}",
        f"Run as: {view['runsAs']['says'] or 'nobody said'}",
    ]
    if agent["access"]:
        lines.append(
            "You: its owner"
            if agent["access"] == "owner"
            else f"You: it is shared with you ({agent['access']})"
        )
    if view["session"]:
        lines.append(f"Session: {view['session']}")
    if out.is_terminal:
        from rich.panel import Panel
        from rich.text import Text

        out.print(Panel(Text("\n".join(lines)), expand=False, border_style="cyan"))
    else:
        for line in lines:
            _say(out, line)


def _draw_layers(out: Any, view: Mapping[str, Any]) -> None:
    _table(
        out,
        f"Layers ({len(view['layers'])}), outermost first; each only narrows",
        ("Level", "Whose", "Why", "Version", "Says"),
        [
            (
                layer["scope"],
                layer_words(layer),
                WHY_WORDS[layer["why"]],
                str(layer["version"] or "none written"),
                layer["says"] if layer["readable"] else "not yours to read",
            )
            for layer in view["layers"]
        ],
    )


def _draw_skills(out: Any, view: Mapping[str, Any]) -> None:
    skills = view["skills"]
    _say(out, "Skills withheld:", "bold")
    if not skills["denied"] and not skills["allowLists"]:
        _say(out, "  none")
    for skill, levels in sorted(skills["denied"].items()):
        _say(out, f"  {skill}: denied by {_levels(levels)}")
    for said in skills["allowLists"]:
        admitted = ", ".join(said["allow"]) or "no skill"
        _say(out, f"  any skill but {admitted}: outside {said['level']}'s allow list")


def _draw_guards(out: Any, view: Mapping[str, Any]) -> None:
    from agent_runtimes.agents.guards import EXECUTORS

    guards = view["guards"]
    _say(out, "Guards required:", "bold")
    if not guards["required"]:
        _say(out, "  none")
    for guard, levels in sorted(guards["required"].items()):
        unrun = (
            ""
            if guard in EXECUTORS
            else " (agent-runtimes cannot run it: no session starts)"
        )
        _say(out, f"  {guard}: required by {_levels(levels)}{unrun}")
    _say(out, "Guards disabled:", "bold")
    if not guards["disabled"]:
        _say(out, "  none")
    for guard, levels in sorted(guards["disabled"].items()):
        _say(out, f"  {guard}: disabled by {_levels(levels)}")


def _draw_rules(out: Any, view: Mapping[str, Any]) -> None:
    rules = view["rules"]
    defaults = ", ".join(
        f"{action} {BEHAVIOUR_WORDS.get(behaviour, behaviour)}"
        for action, behaviour in view["defaults"].items()
    )
    if rules is None:
        _say(out, "Its own rules: not yours to read", "bold")
        return
    if not rules:
        _say(out, "Its own rules: none", "bold")
    else:
        _table(
            out,
            f"Its own rules ({len(rules)})",
            ("Action", "Behaviour", "Covers"),
            [
                (
                    rule["action"],
                    BEHAVIOUR_WORDS.get(rule["behaviour"], rule["behaviour"]),
                    ", ".join(rule["appliesTo"]) or "-",
                )
                for rule in rules
            ],
        )
    _say(out, f"  With no rule of its own: {defaults}.")


def _draw_limits(out: Any, view: Mapping[str, Any]) -> None:
    _say(out, "Limits:", "bold")
    if not view["limits"]:
        _say(out, "  none said by a layer")
    for limit in view["limits"]:
        _say(
            out,
            f"  {limit['rule']}: {limit['value']} ({limit['says']}), said by {limit['level']}",
        )


def _counted(rows: Sequence[Mapping[str, Any]]) -> str:
    counts = counts_of(rows)
    return ", ".join(f"{counts[decision]} {decision}" for decision in DECISIONS)


def draw_tools(
    out: Any,
    rows: Sequence[Mapping[str, Any]],
    only: str = "",
    *,
    denied: bool = False,
    more: str = MORE_IN_A_CHAT,
) -> None:
    """Draw the gateway's tools, a table a server, the allowed first, counted in each heading.

    The denied tools are counted in every heading and listed only when asked
    for: under an allowlist they are hundreds of rows around the few that
    matter. A server whose tools are all denied keeps its heading, with no
    table; one line under the tables says how many are not shown, and what
    lists them.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    rows : sequence of Mapping
        The rows of :func:`tool_rows`.
    only : str
        A server, or a part of a name, to narrow to.
    denied : bool
        Whether the denied tools are listed too.
    more : str
        What lists the denied tools, where this is drawn (``/policy all`` in a
        chat, ``--all`` on the command line).
    """
    kept = narrowed(rows, only)
    of = f" matching “{only.strip()}”" if only.strip() else ""
    _say(
        out,
        f"Gateway tools{of}: {len(kept)} ({_counted(kept)})"
        if kept
        else f"Gateway tools{of}: none",
        "bold",
    )
    servers: Dict[str, List[Mapping[str, Any]]] = {}
    for row in kept:
        servers.setdefault(row["server"], []).append(row)
    for server, every in servers.items():
        heading = f"{server}: {len(every)} tool{'s' if len(every) > 1 else ''} ({_counted(every)})"
        tools = [tool for tool in every if denied or tool["decision"] != "deny"]
        if not tools:
            _say(out, heading, "bold")
            continue
        _table(
            out,
            heading,
            ("Tool", "Decision", "Class", "Decided by", "Changed"),
            [
                (
                    tool["tool"],
                    tool["decision"],
                    tool["class"],
                    f"{tool['level']} ({tool['rule']})",
                    "changed since approved" if tool["changed"] else "-",
                )
                for tool in tools
            ],
            [DECISION_STYLES[tool["decision"]] for tool in tools],
        )
    hidden = 0 if denied else counts_of(kept)["deny"]
    if hidden:
        _say(
            out,
            f"  {hidden} denied tool{'s' if hidden > 1 else ''} not shown: "
            f"{more} lists {'them' if hidden > 1 else 'it'}.",
        )
    if any(row["changed"] for row in kept):
        _say(
            out,
            "  A changed tool is asked about until its owner approves it: "
            "`agent permissions approve <tool>`.",
        )
    if kept:
        _say(out, f"  {DECIDED_HERE}", "dim")


_DRAWN: Dict[str, Callable[[Any, Mapping[str, Any]], None]] = {
    "layers": _draw_layers,
    "skills": _draw_skills,
    "guards": _draw_guards,
    "rules": _draw_rules,
    "limits": _draw_limits,
}


def draw_policy(
    out: Any,
    view: Mapping[str, Any],
    *,
    section: str = "",
    only: str = "",
    denied: bool = False,
    more: str = MORE_IN_A_CHAT,
) -> None:
    """Draw a policy: who the agent runs as, its layers, skills, guards, rules, limits and tools.

    Parameters
    ----------
    out : Console
        Where it is drawn: tables in a terminal, markdown tables piped.
    view : Mapping
        What :func:`policy_of` read.
    section : str
        One part alone (one of :data:`SECTIONS`); every part when unsaid.
    only : str
        With the tools: a server, or a part of a name, to narrow to.
    denied : bool
        Whether the denied tools are listed too (:func:`draw_tools`).
    more : str
        What lists the denied tools, where this is drawn.

    Raises
    ------
    PolicyRefused
        ``section`` names no part.
    """
    if section and section not in SECTIONS:
        raise PolicyRefused(
            f"A policy's parts are {', '.join(SECTIONS)}, not {section!r}."
        )
    _draw_head(out, view)
    for name in SECTIONS:
        if section and name != section:
            continue
        if name == "tools":
            draw_tools(out, view["tools"], only, denied=denied, more=more)
        else:
            _DRAWN[name](out, view)
    for note in view["notes"]:
        _say(out, note, "dim")


# --- collaborators and channels --------------------------------------------------------


def _session_levels(sharing: Mapping[str, Any]) -> Dict[Tuple[str, str], str]:
    """Who a session is shared with, each ``(kind, uid)`` with its level."""
    from agent_runtimes.agents.hosted import principals_of

    return {(kind, uid): level for level, kind, uid in principals_of(sharing)}


def collaborators_of(
    kept: Mapping[str, Any], people: Any = None, address: str = ""
) -> Dict[str, Any]:
    """Say who works with an agent and who a session of it is shared with.

    Parameters
    ----------
    kept : Mapping
        What ai-agents answers of a session's sharing: ``sharing``,
        ``owners``, ``collaborators``, ``everyone``, ``audience`` and
        ``shared_by_uid``.
    people : People or None
        Who the person knows by handle; uids are said otherwise.
    address : str
        The session's address.

    Returns
    -------
    dict
        ``address``, ``everyone``, ``audience``, ``shared_by_uid``,
        ``owners`` (each ``{kind, uid, name, emoji, role}``, the agent's
        owner) and ``collaborators``, each ``{kind, uid, name, emoji, role,
        level, session}`` (``emoji`` their profile's where it is known here,
        else ``""``):
        ``level`` the most the agent gives them, ``session`` what this session
        gives them (``None`` when it is not shared with them).
    """
    shared = _session_levels(kept.get("sharing") or {})

    def named(kind: str, uid: str) -> str:
        return people.name_of(kind, uid) if people is not None else uid

    def chosen(kind: str, uid: str) -> str:
        # The profile's emoji where it is known here; the kind's own is said at drawing.
        return people.emoji_of(kind, uid) if people is not None else ""

    owners = []
    for one in kept.get("owners") or []:
        uid = str(one.get("uid") or "") if isinstance(one, Mapping) else ""
        if uid:
            kind = str(one.get("type") or "user")
            owners.append(
                {
                    "kind": kind,
                    "uid": uid,
                    "name": named(kind, uid),
                    "emoji": chosen(kind, uid),
                    "role": "owner",
                }
            )
    rows = []
    seen = {(one["kind"], one["uid"]) for one in owners}
    for one in kept.get("collaborators") or []:
        kind, uid = str(one.get("kind") or ""), str(one.get("uid") or "")
        if (kind, uid) in seen:
            continue
        seen.add((kind, uid))
        rows.append(
            {
                "kind": kind,
                "uid": uid,
                "name": named(kind, uid),
                "emoji": chosen(kind, uid),
                "role": "collaborator",
                "level": str(one.get("level") or ""),
                "session": shared.get((kind, uid)),
            }
        )
    for (kind, uid), level in shared.items():
        if (kind, uid) not in seen:
            rows.append(
                {
                    "kind": kind,
                    "uid": uid,
                    "name": named(kind, uid),
                    "emoji": chosen(kind, uid),
                    "role": "collaborator",
                    "level": "",
                    "session": level,
                }
            )
    return {
        "address": address.upper() or None,
        "everyone": bool(kept.get("everyone")),
        "audience": kept.get("audience"),
        "shared_by_uid": kept.get("shared_by_uid"),
        "owners": owners,
        "collaborators": rows,
    }


def draw_collaborators(
    out: Any,
    view: Mapping[str, Any],
    present: Optional[Sequence[Mapping[str, Any]]] = None,
    present_why: str = "",
) -> None:
    """Draw an agent's owner and collaborators, each with their role, their
    level and what this session gives them; then who is connected to the
    session now, and from where (`sessions.presence`).

    Parameters
    ----------
    out : Console
        Where it is drawn.
    view : Mapping
        What :func:`collaborators_of` says.
    present : list of Mapping, optional
        Who is in the session now (`SessionPresence.people`); ``None`` when
        it was not read (``present_why`` says why).
    present_why : str
        Why who is connected was not read.
    """
    from agent_runtimes.sessions.presence import emoji_of

    owners = list(view.get("owners") or [])
    rows = view["collaborators"]
    # A person's profile emoji, as their sign-in says it when they are connected.
    connected = {
        str(person.get("uid") or ""): str(person.get("emoji") or "")
        for person in present or []
    }

    def who(row: Mapping[str, Any]) -> str:
        chosen = row.get("emoji") or (
            connected.get(row["uid"], "") if row["kind"] == "user" else ""
        )
        return f"{emoji_of(row['kind'], chosen)} {row['name']}"

    if view["everyone"]:
        _say(out, "The agent is open to everyone on Datalayer.")
    members = [
        (
            who(row),
            "Owner",
            "owns it",
            row["kind"],
            "everything",
        )
        for row in owners
    ] + [
        (
            who(row),
            "Collaborator",
            row["session"] or "not shared",
            row["kind"],
            row["level"] or "no longer a collaborator",
        )
        for row in rows
    ]
    if members:
        _table(
            out,
            f"Members of the agent ({len(members)})",
            ("Who", "Role", "This session", "Kind", "On the agent, up to"),
            members,
            [DECISION_STYLES["allow"] for _ in owners]
            + [DECISION_STYLES["allow"] if row["session"] else "dim" for row in rows],
        )
    if not rows:
        _say(
            out,
            "The agent has no collaborator: its owner names them with "
            "`agent share <agent> --user <who>`.",
            "dim",
        )
    shared = [row for row in rows if row["session"]]
    where = f"Session {view['address']}" if view["address"] else "This session"
    _say(
        out,
        f"{where} is shared with "
        + (
            ", ".join(
                f"{row['kind']} {row['name']} ({row['session']})" for row in shared
            )
            if shared
            else "nobody"
        )
        + ": view reads it, execute also writes in it "
        "(`agent sessions share <address> --user <who> --level view|execute`).",
    )
    draw_present(out, present, present_why)
    _say(
        out,
        "A collaborator works inside the agent's policy and adds no layer to it: /policy.",
        "dim",
    )


def draw_present(
    out: Any, present: Optional[Sequence[Mapping[str, Any]]], why: str = ""
) -> None:
    """Draw who is connected to a session now, and from where: one line
    each, ``@eric · Owner · cli, web · 12m`` (`sessions.presence`).

    Parameters
    ----------
    out : Console
        Where it is drawn.
    present : list of Mapping or None
        Who is in the session now; ``None`` when it was not read.
    why : str
        Why it was not read.
    """
    from agent_runtimes.sessions.presence import connected_line

    if present is None:
        _say(out, f"Connected now: not read ({why or 'no session'}).", "dim")
        return
    if not present:
        _say(out, "Connected now: nobody.", "dim")
        return
    _say(out, f"Connected now ({len(present)})")
    for person in present:
        _say(out, f"  {connected_line(person)}", DECISION_STYLES["allow"])


def draw_channels(out: Any, kept: Mapping[str, Any], address: str = "") -> None:
    """Draw the channels a session is part of.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    kept : Mapping
        What ai-agents answers of a session's channels: ``channels`` and ``may_change``.
    address : str
        The session's address.
    """
    from agent_runtimes.commands.session_channels import channel_said

    channels = [one for one in kept.get("channels") or [] if isinstance(one, Mapping)]
    where = f"Session {address.upper()}" if address else "This session"
    if not channels:
        _say(out, f"{where} is part of no channel.")
    else:
        _table(
            out,
            f"Channels of {where[0].lower()}{where[1:]} ({len(channels)})",
            ("Channel", "Kind", "Declared by", "Messages are known as"),
            [
                (
                    channel_said(one),
                    str(one.get("kind") or ""),
                    str(one.get("declared_by_uid") or "-"),
                    f"<name> in {one.get('label') or one.get('kind')} "
                    f"{one.get('place') or 'channel'} "
                    f"{one.get('sigil') or ''}{one.get('place_name') or one.get('place_id')}",
                )
                for one in channels
            ],
        )
    _say(
        out,
        "You may declare and remove its channels: `agent sessions channels add|rm "
        f"{address.upper() or '<address>'}`."
        if kept.get("may_change")
        else "Its channels are declared by the agent's owner and whoever writes in it.",
        "dim",
    )


def read_collaborators(token: str, address: str) -> Dict[str, Any]:
    """Read who a session and its agent are shared with, at ai-agents.

    Parameters
    ----------
    token : str
        The person's token.
    address : str
        The session's address.

    Returns
    -------
    dict
        What :func:`collaborators_of` says of it.

    Raises
    ------
    PolicyRefused
        The sentence of ai-agents when it refuses.
    """
    import asyncio

    from agent_runtimes.agent.cloud_sessions import (
        CloudSessionsRefused,
        session_sharing,
    )

    try:
        kept = asyncio.run(session_sharing(token, address))
    except CloudSessionsRefused as refused:
        raise PolicyRefused(str(refused)) from None
    return collaborators_of(kept, _people(token), address)


def read_channels(token: str, address: str) -> Dict[str, Any]:
    """Read the channels a session is part of, at ai-agents.

    Parameters
    ----------
    token : str
        The person's token.
    address : str
        The session's address.

    Returns
    -------
    dict
        What ai-agents answers: ``channels``, ``may_change``, ``kinds`` and ``installations``.

    Raises
    ------
    PolicyRefused
        The sentence of ai-agents when it refuses.
    """
    import asyncio

    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused
    from agent_runtimes.commands.session_channels import session_channels

    try:
        return asyncio.run(session_channels(token, address))
    except CloudSessionsRefused as refused:
        raise PolicyRefused(str(refused)) from None


def _people(token: str) -> Any:
    """Who the person knows by handle, or ``None`` when IAM does not say: uids are said then."""
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents.hosted import HostedRefused, read_people

    try:
        with httpx.Client(
            timeout=20.0, headers={"Authorization": f"Bearer {token}"}
        ) as http:
            return read_people(
                http, str(DatalayerURLs.from_environment().iam_url or "")
            )
    except (HostedRefused, httpx.HTTPError):
        return None


# --- a line typed in a session ---------------------------------------------------------

#: The lines a session answers itself, with what each shows.
SESSION_LINES: Dict[str, str] = {
    "/collaborators": (
        "the agent's owner and collaborators, who this session is shared with, "
        "and who is connected to it now"
    ),
    "/who": "who is connected to this session now, and from where",
    "/channels": "the channels this session is part of",
    "/policy": (
        "the policy in force: who the agent runs as, its layers, skills, guards, "
        "rules and the tools allowed or asked about (`/policy tools <server>` narrows; "
        "`/policy all` lists the denied tools too)"
    ),
}


def policy_asked(argv: str) -> Tuple[bool, str, str]:
    """Read what follows ``/policy``: ``all`` first for the denied tools too,
    then one part, and what narrows its tools.

    Parameters
    ----------
    argv : str
        What was typed after the command's name.

    Returns
    -------
    tuple
        Whether the denied tools are listed too, the part (``""`` for all of
        them) and the word that narrows the tools.

    Raises
    ------
    PolicyRefused
        The first word after ``all``, or the first, names no part.
    """
    words = argv.split()
    denied = bool(words) and words[0] == "all"
    section, only = policy_words(
        " ".join(words[1:] if denied else words), "/policy all" if denied else "/policy"
    )
    return denied, section, only


def policy_words(argv: str, name: str = "/policy") -> Tuple[str, str]:
    """Read what follows ``/policy`` or ``/policy all``: one part, and what narrows its tools.

    Parameters
    ----------
    argv : str
        What was typed after the command's name.
    name : str
        The command typed, said in a refusal.

    Returns
    -------
    tuple of str
        The part (``""`` for all of them) and the word that narrows the tools.

    Raises
    ------
    PolicyRefused
        The first word names no part.
    """
    words = argv.split()
    if not words:
        return "", ""
    if words[0] not in SECTIONS:
        raise PolicyRefused(
            f"`{name}` alone shows it whole; one part is one of {', '.join(SECTIONS)} "
            f"(`{name} tools <server>` narrows the tools), not {words[0]!r}."
        )
    if words[0] != "tools" and len(words) > 1:
        raise PolicyRefused(f"`{name} {words[0]}` takes nothing else.")
    return words[0], " ".join(words[1:])


def _session_rules(token: str, address: str) -> Mapping[str, Any]:
    from agent_runtimes.commands.policy_rules import session_rules_at

    return session_rules_at(address, token)


def draw_rules_of_session(out: Any, read: Callable[[], Mapping[str, Any]]) -> None:
    """Draw the rules of one running session under an agent's own, or why they are not read.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    read : callable
        What decides the session now, as its runtime answers it.
    """
    from agent_runtimes.commands.policy_rules import RulesRefused, draw_session_rules

    try:
        said = read()
    except RulesRefused as refused:
        _say(out, f"This session's rules: not read ({refused})", "dim")
        return
    draw_session_rules(out, said)


def session_command(
    out: Any,
    line: str,
    address: str,
    token: str,
    present: Optional[Callable[[], Optional[Sequence[Mapping[str, Any]]]]] = None,
) -> bool:
    """Answer a line of a session that is one of its own commands.

    Parameters
    ----------
    out : Console
        Where the answer is drawn.
    line : str
        What was typed.
    address : str
        The session's address (``<agent>:<session>``).
    token : str
        The person's token.
    present : callable, optional
        Who is in the session now, as its ui socket last told it
        (`sessions.presence`); ``None`` before it told anything.

    Returns
    -------
    bool
        Whether the line was a command of the session: answered here, or
        refused in a sentence, and never posted.
    """
    typed = line.strip()
    if not typed.startswith("/"):
        return False
    name, _, argv = typed.partition(" ")
    try:
        people = present() if present is not None else None
        not_read = "its live messages are not followed here"
        if name == "/collaborators":
            draw_collaborators(
                out, read_collaborators(token, address), people, not_read
            )
        elif name == "/who":
            draw_present(out, people, not_read)
        elif name == "/channels":
            draw_channels(out, read_channels(token, address), address)
        elif name == "/policy":
            denied, section, only = policy_asked(argv)
            draw_policy(
                out,
                policy_of(address.partition(":")[0].upper(), session=address),
                section=section,
                only=only,
                denied=denied,
            )
            if section in ("", "rules"):
                draw_rules_of_session(out, lambda: _session_rules(token, address))
            if not denied:
                _say(out, MORE_DETAILS)
        else:
            _say(out, f"Unknown command: {name}. A session answers:")
            for known, shows in SESSION_LINES.items():
                _say(out, f"  {known}: {shows}")
    except PolicyRefused as refused:
        _say(out, str(refused))
    return True


__all__ = [
    "MORE_DETAILS",
    "MORE_IN_A_CHAT",
    "MORE_ON_THE_COMMAND_LINE",
    "PolicyRefused",
    "Readers",
    "SECTIONS",
    "SESSION_LINES",
    "chain_of",
    "collaborators_of",
    "counts_of",
    "draw_channels",
    "draw_collaborators",
    "draw_policy",
    "draw_present",
    "draw_rules_of_session",
    "draw_tools",
    "layer_words",
    "narrowed",
    "policy_of",
    "policy_words",
    "read_channels",
    "read_collaborators",
    "readers",
    "session_command",
    "tool_rows",
    "without_rules",
]
