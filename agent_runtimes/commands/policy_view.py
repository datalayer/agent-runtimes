# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What governs an agent, read and drawn: its collaborators, its session's channels, its policy.

One reading and one drawing for the chat's ``/collaborators``, ``/channels``
and ``/policy``, for the same lines typed in ``agent sessions join``, and for
``agent permissions policy`` and ``agent permissions tools --agent``.

An agent's policy is what the Studio's Policy page shows, in the same words
and the same order (:mod:`agent_runtimes.commands.policy_model`): who it runs
as, a summary, what it does alone, asks first and never does; then its
Permissions, its Policy in force, level by level, and its Rules. ``/policy``
draws it whole at a glance; a part named, its exact detail.

It follows the one account the agent runs as (its launch billing entity: a
person, an organization or a team), then the agent's own level. Whoever asks
in a session is narrowed by their own level too, and by their teams of the
organization the agent runs as: the tools are decided with these as well. The
people, teams and organizations an agent or a session is *shared with* add no
level: they are said under collaborators, never under policy.

Read with the person's sign-in, at once rather than one after the other, and
only what the part asked for needs:

- the agent (``GET /api/runtimes/v1/agents/{uid}``) and its draft definition,
  for who it runs as, its permissions and its own rules;
- each level of its chain on IAM (``/api/iam/v1/mcp-policies/{scope}/{uid}``);
- for its tools alone, the gateway's tools on Agent Server
  (``/api/ai-agents/v1/server/tools``), each decided here with the levels
  read, by agent-shield's ``tool_verdict``, the function the gateway decides a
  call with;
- a session's sharing and channels on ai-agents
  (``…/agents/sessions/{address}/sharing|channels``).

Every refusal is a sentence (:class:`PolicyRefused`). What is changed from
here is :mod:`agent_runtimes.commands.policy_changes`'.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from agent_runtimes.agents.store import UPDATERS
from agent_runtimes.commands import policy_model as model

#: Why a level is in an agent's chain.
RUNS_AS = "runs as"
ASKS = "asks"
OWN = "agent"

#: The parts of a policy, in the order they are drawn; ``/policy <part>`` draws one.
PARTS: Tuple[str, ...] = (
    "permissions",
    "levels",
    "rules",
    "tools",
    "skills",
    "guards",
)

#: The decisions of a tool, allowed first, and what the Studio's editor calls each.
DECISIONS: Tuple[str, ...] = ("allow", "ask", "deny")
DECISION_WORDS: Dict[str, str] = {
    "allow": "Allow",
    "ask": "Ask first",
    "deny": "Not offered",
}

#: How each decision, and each behaviour, is coloured in a terminal.
DECISION_STYLES: Dict[str, str] = {"allow": "green", "ask": "yellow", "deny": "red"}
GROUP_STYLES: Dict[str, str] = {"alone": "green", "asks": "yellow", "never": "red"}

#: The rule a tool whose definition changed since it was approved is asked about under.
RULE_DEFINITION_CHANGED = "definitionChanged"

#: Said under the tools: where each decision shown was made.
DECIDED_HERE = "Decided here from the levels; the gateway decides at call time."

#: What is typed in a chat to read a policy; on the command line, the command with the agent's uid.
IN_A_CHAT = "/policy"

#: How many actions a behaviour, and how many lines each thing it reaches, show at a glance.
SHOWN_ACTIONS, SHOWN_REACH = 6, 3

NOT_A_SESSION = (
    "This conversation is not a session yet: it is one from its first message."
)


class PolicyRefused(RuntimeError):
    """What governs an agent could not be read or changed: said in a sentence."""


@dataclass(frozen=True)
class Readers:
    """What reads an agent's policy: Datalayer with the person's sign-in, or a test's stubs."""

    #: The agent as the Operator keeps it, by its uid.
    agent: Callable[[str], Mapping[str, Any]]
    #: The agent's draft definition, by its uid: its ``spec``, and the Studio's ``state`` beside it.
    definition: Callable[[str], Mapping[str, Any]]
    #: The person and what they are a member of (`agents.hosted.People`).
    people: Callable[[], Any]
    #: One level by scope and subject: its rules (``None`` when the person may not read it), its version, IAM's sentence.
    layer: Callable[[str, str], Tuple[Optional[Mapping[str, Any]], int, str]]
    #: The gateway's tools the person reaches (Agent Server's ``/server/tools``).
    inventory: Callable[[], Mapping[str, Any]]
    #: The name of each Space the person reaches, by its uid.
    spaces: Callable[[], Mapping[str, str]]
    #: What the person approved in advance for the agent.
    approvals: Callable[[str], Sequence[Mapping[str, Any]]]
    #: What waits for the person's yes now, whichever agent asked it.
    waiting: Callable[[], Sequence[Mapping[str, Any]]]


def readers() -> Readers:
    """Build the readers of Datalayer, signed as the person.

    Returns
    -------
    Readers
        What an agent's policy is read from, each read when asked.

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
            f"The policy levels cannot be reached: {refused}."
        ) from None
    signed = {"Authorization": f"Bearer {token}"}

    def agent(uid: str) -> Mapping[str, Any]:
        try:
            return dict(client.get_agent(uid))
        except AgentRefusedError as refused:
            raise PolicyRefused(refused.reason) from None

    def definition(uid: str) -> Mapping[str, Any]:
        try:
            return dict(client.get_agent_definition(uid))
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

    def spaces() -> Mapping[str, str]:
        try:
            return {str(space.uid): str(space.name) for space in client.list_spaces()}
        except (AgentRefusedError, RuntimeError, httpx.HTTPError) as refused:
            raise PolicyRefused(f"Spaces refused: {refused}") from None

    def approvals(uid: str) -> Sequence[Mapping[str, Any]]:
        from agent_runtimes.commands.policy_grants import Approvals, GrantsRefused

        try:
            with httpx.Client(timeout=20.0, headers=signed) as http:
                return Approvals(http, iam_url).of(uid)
        except GrantsRefused as refused:
            raise PolicyRefused(str(refused)) from None

    def waiting() -> Sequence[Mapping[str, Any]]:
        from agent_runtimes.commands.tool_approvals import (
            ApprovalsClient,
            ApprovalsError,
        )

        base = str(DatalayerURLs.from_environment().ai_agents_url).rstrip("/")
        try:
            return ApprovalsClient(base, str(token), iam_url=iam_url).list(limit=200)
        except ApprovalsError as refused:
            raise PolicyRefused(str(refused).strip()) from None

    return Readers(
        agent=agent,
        definition=definition,
        people=people,
        layer=layer,
        inventory=inventory,
        spaces=spaces,
        approvals=approvals,
        waiting=waiting,
    )


# --- the levels of an agent ----------------------------------------------------------


def chain_of(agent: Mapping[str, Any], me: Any = None) -> List[Dict[str, Any]]:
    """List the levels an agent's policy comes from, outermost first.

    Those of the one account the agent runs as, then the agent's own, the
    innermost: what the Studio shows. With ``me``, those a call is decided
    with when ``me`` asks: between the two, their teams of the organization it
    runs as and their own level. Never a principal the agent is shared with.

    Parameters
    ----------
    agent : Mapping
        The agent as the Operator keeps it (``uid``, ``name``, ``access``,
        ``launch.billing_entity``).
    me : People or None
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
        return {"scope": scope, "subject": subject, "name": name or subject, "why": why}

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
        for team in me.of_kind("team") if me is not None else ():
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
        # Somebody it is shared with does not run it as themselves: the person is its owner.
        chain.append(
            one(
                "personal",
                whose,
                "You" if agent.get("access") == "owner" else "Its owner",
                RUNS_AS,
            )
        )
    else:
        raise PolicyRefused(
            f"The agent {uid} names nobody it runs as: its policy cannot be read."
        )
    if (
        me is not None
        and me.uid
        and not any(
            (layer["scope"], layer["subject"]) == ("personal", me.uid)
            for layer in chain
        )
    ):
        chain.append(one("personal", str(me.uid), "You", ASKS))
    chain.append(one("agent", uid, str(agent.get("name") or ""), OWN))
    return chain


def decider_words(level: Mapping[str, Any]) -> str:
    """Name the level that decided a tool: ``acme (organization)``, ``You``, ``its own policy``."""
    return (
        model.OWN_POLICY if level.get("scope") == "agent" else model.level_words(level)
    )


def tool_rows(
    items: Sequence[Mapping[str, Any]], layers: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    """Decide each tool with the levels read, as the gateway decides a call.

    Parameters
    ----------
    items : sequence of Mapping
        The gateway's tools, as Agent Server lists them.
    layers : sequence of Mapping
        The agent's chain, each with its ``rules`` (``None`` where none is written or readable).

    Returns
    -------
    list of dict
        Each ``{server, tool, class, decision, level, rule, subject, changed}``,
        by server, the allowed first, then by name.

    Raises
    ------
    PolicyRefused
        A level's approval policy says a word nobody wrote.
    """
    from agent_shield.policy.tools import tool_verdict

    read = [
        (str(layer["scope"]), str(layer["subject"]), layer["rules"])
        for layer in layers
        if layer.get("rules") is not None
    ]
    words = {
        (str(layer["scope"]), str(layer["subject"])): decider_words(layer)
        for layer in layers
    }
    rows: List[Dict[str, Any]] = []
    for item in items:
        name = str(item.get("name") or "")
        try:
            said = tool_verdict(name, read, destructive=destroys(item))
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


def destroys(item: Mapping[str, Any]) -> bool:
    """Whether a tool of the gateway says it destroys."""
    return bool((item.get("annotations") or {}).get("destructiveHint"))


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


# --- the reading ----------------------------------------------------------------------

#: What each part is read from, beside the agent itself; ``""`` is the glance, ``all`` every part.
_NEEDS: Dict[str, Tuple[str, ...]] = {
    "": ("definition", "levels"),
    "permissions": ("definition",),
    "levels": ("levels",),
    "rules": ("definition", "approvals", "waiting"),
    "tools": ("levels", "people", "inventory"),
    "skills": ("levels",),
    "guards": ("levels",),
    "all": ("definition", "levels", "approvals", "waiting", "people", "inventory"),
}


#: The parts decided from the levels: unread when a level is.
_OF_LEVELS: Tuple[str, ...] = ("tools", "skills", "guards")

#: Why no tool is decided when what the person is a member of was not read.
NO_MEMBERSHIPS = "Your teams could not be read, and their levels narrow the tools too."

#: Reads one level by scope and subject: its rules, its version, IAM's sentence.
ReadsLevel = Callable[[str, str], Tuple[Optional[Mapping[str, Any]], int, str]]


def read_level(read: ReadsLevel, level: Mapping[str, Any]) -> Dict[str, Any]:
    """Read one level: its rules (``None`` when none is written or it is hidden), its version.

    Parameters
    ----------
    read : callable
        What reads it, by scope and subject (`Readers.layer`).
    level : Mapping
        One level of :func:`chain_of`.

    Returns
    -------
    dict
        The level with ``rules``, ``version``, ``hidden`` and why it is.
    """
    rules, version, refusal = read(level["scope"], level["subject"])
    return {
        **level,
        "rules": dict(rules) if rules is not None and version else None,
        "version": version or None,
        "hidden": rules is None,
        "refusal": refusal,
    }


def policy_of(
    agent_uid: str,
    *,
    session: str = "",
    part: str = "",
    read: Optional[Readers] = None,
) -> Dict[str, Any]:
    """Read the policy in force for an agent, for the person who asks.

    What the part needs is read at once: the agent, its definition and its own
    level together, then the levels of the account it runs as.

    Parameters
    ----------
    agent_uid : str
        The agent's uid.
    session : str
        The session's address it is read in, when it is one.
    part : str
        One of :data:`PARTS`, ``all`` for every part, nothing for the glance.
    read : Readers or None
        What reads it; Datalayer with the person's sign-in when unsaid.

    Returns
    -------
    dict
        ``agent``, ``runsAs``, ``session`` and ``unread`` (why a part was not
        read, by its name; ``memberships`` and ``spaces`` beside them), then what the part was read for: ``summary``,
        ``behaviours``, ``reach``, ``permissions``, ``rules``, ``approvals``,
        ``levels``, ``skills``, ``guards``, ``tools``, ``counts``, ``decided``
        and ``notes``.

    Raises
    ------
    PolicyRefused
        The agent could not be read, or the one source of the part asked.
    """
    read = read or readers()
    needs = _NEEDS[part]
    reads = set(PARTS) if part == "all" else {part}
    unread: Dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        asked: Dict[str, "Future[Any]"] = {"agent": pool.submit(read.agent, agent_uid)}
        if "definition" in needs:
            asked["definition"] = pool.submit(read.definition, agent_uid)
        if "levels" in needs:
            asked["own"] = pool.submit(read.layer, "agent", agent_uid)
        if "people" in needs:
            asked["people"] = pool.submit(read.people)
        if "inventory" in needs:
            asked["inventory"] = pool.submit(read.inventory)
        if "approvals" in needs:
            asked["approvals"] = pool.submit(read.approvals, agent_uid)
        if "waiting" in needs:
            asked["waiting"] = pool.submit(read.waiting)
        agent = {**asked["agent"].result()}
        agent["uid"] = str(agent.get("uid") or agent_uid)
        chain = chain_of(agent)
        above = (
            [pool.submit(read_level, read.layer, level) for level in chain[:-1]]
            if "levels" in needs
            else []
        )
        definition: Optional[Mapping[str, Any]] = None
        spaces: Mapping[str, str] = {}
        if "definition" in asked:
            try:
                definition = asked["definition"].result()
            except PolicyRefused as refused:
                unread["permissions"] = unread["rules"] = str(refused)
        spec = (definition or {}).get("spec") or {}
        if part != "rules" and (spec.get("permissions") or {}).get("spaces"):
            try:
                spaces = read.spaces()
            except PolicyRefused as refused:
                unread["spaces"] = str(refused)
        levels: Optional[List[Dict[str, Any]]] = None
        if "levels" in needs:
            try:
                levels = [
                    *(level.result() for level in above),
                    read_level(lambda scope, uid: asked["own"].result(), chain[-1]),
                ]
            except PolicyRefused as refused:
                unread["levels"] = str(refused)
                # Each is decided from the levels.
                unread.update(
                    {name: str(refused) for name in _OF_LEVELS if name in reads}
                )
        people = None
        if "people" in asked:
            try:
                people = asked["people"].result()
            except PolicyRefused as refused:
                unread["memberships"] = str(refused)
        tools: Dict[str, Any] = {}
        if "tools" in reads and "tools" not in unread:
            try:
                if people is None:
                    # Decided without them, a tool would be shown looser than it is.
                    raise PolicyRefused(f"{NO_MEMBERSHIPS} {unread['memberships']}")
                tools = _tools_read(read, pool, asked, chain_of(agent, people), levels)
            except PolicyRefused as refused:
                unread["tools"] = str(refused)
        under_rules: Dict[str, List[Mapping[str, Any]]] = {}
        for name in ("approvals", "waiting"):
            if name in asked:
                try:
                    under_rules[name] = [dict(one) for one in asked[name].result()]
                except PolicyRefused as refused:
                    unread[name] = str(refused)
    narrowing: Dict[str, Any] = {}
    if levels is not None and reads & {"skills", "guards"}:
        try:
            narrowing = _permissions_of(levels)
        except PolicyRefused as refused:
            unread.update({name: str(refused) for name in ("skills", "guards")})
    if part in unread:
        raise PolicyRefused(unread[part])
    outer = chain[-2]
    view: Dict[str, Any] = {
        "agent": {
            "uid": agent["uid"],
            "name": str(agent.get("name") or agent["uid"]),
            "access": str(agent.get("access") or ""),
        },
        "runsAs": {
            **dict((agent.get("launch") or {}).get("billing_entity") or {}),
            "says": model.level_words(outer),
        },
        "session": session.upper() or None,
        "unread": unread,
    }
    view.update(
        _model_of(
            view["agent"]["name"], definition, spaces, levels, part in ("", "all")
        )
    )
    if "approvals" in under_rules:
        view["approvals"] = under_rules["approvals"]
    if "waiting" in under_rules:
        view["waiting"] = len(
            model.waiting_of(
                under_rules["waiting"], str(spec.get("id") or ""), agent["uid"]
            )
        )
    view.update(narrowing)
    view.update(tools)
    return view


def _model_of(
    name: str,
    definition: Optional[Mapping[str, Any]],
    spaces: Mapping[str, str],
    levels: Optional[List[Dict[str, Any]]],
    glance: bool,
) -> Dict[str, Any]:
    """What the Policy page says, from what was read of it; its glance when all of it was."""
    found: Dict[str, Any] = {}
    lines: List[model.Line] = []
    rows: List[Dict[str, Any]] = []
    known = levels or []
    reach = None
    if definition is not None:
        spec = definition.get("spec") or {}
        lines = model.permission_lines(spec, definition.get("state"), spaces)
        rows = model.rule_rows(spec)
        reach = model.reach_of(lines, known)
        said = model.said_by_rules(lines, rows)
        found["permissions"] = [
            {**model.as_json(line), "number": at, "inRules": line.key in said}
            for at, line in enumerate(lines, 1)
        ]
        found["rules"], found["reach"] = rows, reach
        changes = (definition.get("state") or {}).get("permissionChanges") or []
        found["changes"] = [
            {**change, "says": model.change_words(change)}
            for change in reversed(changes[-model.CHANGES_SHOWN :])
        ]
    if glance:
        behaviours = model.behaviours_of(lines, rows, known, definition is not None)
        found["behaviours"] = behaviours
        found["summary"] = model.summary_of(
            name, behaviours, reach, levels, rows if definition is not None else None
        )
    if levels is not None:
        found["levels"] = [
            {
                **model.level_row(level),
                "detail": model.level_detail(level["rules"])
                if level["rules"] is not None
                else None,
            }
            for level in levels
        ]
    return found


def _permissions_of(levels: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The skills withheld and the guards required or disabled by the levels read."""
    from agent_runtimes.guardrails.agent_permissions import (
        PermissionsUnavailable,
        effective_permissions,
    )

    try:
        permissions = effective_permissions(
            [
                {
                    "scope": level["scope"],
                    "subject": level["subject"],
                    **{
                        rule: level["rules"][rule]
                        for rule in ("skills", "guards")
                        if isinstance(level["rules"].get(rule), Mapping)
                    },
                }
                for level in levels
                if level["rules"] is not None
            ]
        ).to_json()
    except PermissionsUnavailable as unavailable:
        raise PolicyRefused(str(unavailable)) from None
    return {"skills": permissions["skills"], "guards": permissions["guards"]}


def _tools_read(
    read: Readers,
    pool: ThreadPoolExecutor,
    asked: Mapping[str, "Future[Any]"],
    full: Sequence[Mapping[str, Any]],
    levels: Optional[Sequence[Mapping[str, Any]]],
) -> Dict[str, Any]:
    """The gateway's tools decided with the agent's levels and those of whoever asks."""
    known = {(level["scope"], level["subject"]): level for level in levels or ()}
    asking = {
        (level["scope"], level["subject"]): pool.submit(read_level, read.layer, level)
        for level in full
        if (level["scope"], level["subject"]) not in known
    }
    decided = [
        known.get(key) or asking[key].result()
        for key in ((level["scope"], level["subject"]) for level in full)
    ]
    inventory = asked["inventory"].result()
    rows = tool_rows(
        [item for item in inventory.get("items") or [] if isinstance(item, Mapping)],
        decided,
    )
    notes = [
        f"{decider_words(level)}: {model.HIDDEN_SAYS} What it narrows is not counted here."
        for level in decided
        if level["hidden"]
    ]
    if inventory.get("sourcesError"):
        notes.append(f"Not listed: {inventory['sourcesError']}.")
    return {
        "tools": rows,
        "counts": counts_of(rows),
        "decided": DECIDED_HERE,
        "notes": notes,
    }


def without_rules(view: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a policy as its JSON says it: each level by what it says, not its whole document.

    Parameters
    ----------
    view : Mapping
        What :func:`policy_of` read.

    Returns
    -------
    dict
        The same, each level without its ``rules``.
    """
    if "levels" not in view:
        return dict(view)
    return {
        **view,
        "levels": [
            {key: value for key, value in level.items() if key != "rules"}
            for level in view["levels"]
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


def _text(
    out: Any,
    pieces: Sequence[Tuple[str, str]],
    indent: int = 0,
    hang: Optional[int] = None,
) -> None:
    """Draw a line of styled pieces, wrapped under itself in a terminal, whole when piped."""
    from rich.padding import Padding
    from rich.text import Text

    line = Text()
    for words, style in pieces:
        line.append(words, style=style or None)
    if not out.is_terminal:
        out.print(Text(" " * indent) + line, highlight=False, soft_wrap=True)
        return
    under = indent if hang is None else hang
    width = max(20, out.width - under)
    first, rest = (
        line.divide([max(0, under - indent)]) if under > indent else (None, line)
    )
    wrapped = rest.wrap(out, width)
    for at, one in enumerate(wrapped):
        one.rstrip()
        if at == 0 and first is not None:
            out.print(Padding(first + one, (0, 0, 0, indent)), highlight=False)
        else:
            out.print(Padding(one, (0, 0, 0, under)), highlight=False)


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


def studio_policy_url(agent_uid: str) -> str:
    """Where the Studio shows and changes an agent's policy."""
    from agent_runtimes.agent.paused import SITE

    return f"{SITE}/studio/agents/{agent_uid}?tab=govern&part=policy"


def read_only_says(name: str) -> str:
    """What somebody who does not own an agent is told of its policy."""
    return f"Only the owner of {name} changes its policy. You see what applies."


def updater_says(name: str) -> str:
    """What somebody its sharing lets update an agent is told of its policy."""
    return (
        f"You may update {name}: its rules and its permissions are yours to change too. "
        "Its own policy, and what its owner lends it, are its owner's."
    )


def _link(out: Any, url: str) -> None:
    """Draw a link on a line of its own, never cut: a terminal opens it whole."""
    out.print(url, style="dim", markup=False, highlight=False, soft_wrap=True)


def _heading(out: Any, title: str, asks: str) -> None:
    _say(out)
    _text(out, [(title, "bold"), (f"  {asks}", "dim")])


def _not_read(out: Any, title: str, why: str) -> None:
    _text(out, [(f"{title} could not be read. {why}", "red")], 2)


def _draw_head(out: Any, view: Mapping[str, Any]) -> None:
    agent = view["agent"]
    _text(out, [(f"Policy of {agent['name']}", "bold"), (f"  {agent['uid']}", "dim")])
    _say(out, f"Runs as {view['runsAs']['says']}")
    if view["session"]:
        _say(out, f"Session {view['session']}", "dim")


def _draw_behaviours(out: Any, view: Mapping[str, Any], shown: int, ask: str) -> None:
    _say(out)
    _say(out, model.DOES_TITLE, "bold")
    for group in model.GROUPS:
        word, stem, none = model.GROUP_WORDS[group]
        items = view["behaviours"][group]
        style = f"bold {GROUP_STYLES[group]}"
        _text(out, [(word, style), (f"  {stem if items else none}", "dim")], 2)
        kept = items[:shown] if shown else items
        for item in kept:
            notes = [
                part
                for part in (
                    item["note"],
                    f"set by {item['from']}" if item["from"] else "",
                )
                if part
            ]
            _text(
                out,
                [
                    ("· ", "dim"),
                    (item["says"], ""),
                    (f" ({', '.join(notes)})" if notes else "", "dim"),
                ],
                4,
                6,
            )
        if len(items) > len(kept):
            _say(out, f"    and {len(items) - len(kept)} more: {ask} all", "dim")
    for sentence in _partial(view):
        _text(out, [(sentence, "dim")], 2)


def _partial(view: Mapping[str, Any]) -> List[str]:
    """What the behaviours lack: a source not read, a level this person may not read."""
    names = {
        "permissions": "Its permissions",
        "levels": "Its policies",
        "rules": "Its rules",
    }
    said = [
        f"{names[part]} could not be read, so this is not the whole picture."
        for part in names
        if part in view["unread"]
    ]
    if any(level["hidden"] for level in view.get("levels") or []):
        said.append(model.HIDDEN_TOO)
    return said


def _draw_reach(out: Any, view: Mapping[str, Any], shown: int, ask: str) -> None:
    for key, label in (
        ("connections", "Connections"),
        ("spaces", "Spaces"),
        ("computer", "Computer"),
    ):
        group = view["reach"][key]
        lines = group["lines"] or [group["none"]]
        kept = lines[:shown] if shown else lines
        for at, says in enumerate(kept):
            _text(out, [(f"{label if at == 0 else '':<13}", "dim"), (says, "")], 2, 15)
        if len(lines) > len(kept):
            _say(
                out,
                f"{'':15}and {len(lines) - len(kept)} more: {ask} permissions",
                "dim",
            )
    if view["reach"]["company"]:
        _text(out, [(view["reach"]["company"], "")], 2)


def draw_glance(out: Any, view: Mapping[str, Any], ask: str = IN_A_CHAT) -> None:
    """Draw a policy whole, at a glance: what the Studio's Policy page shows before a part is opened.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    view : Mapping
        What :func:`policy_of` read.
    ask : str
        What is typed to read a part.
    """
    unread = view["unread"]
    _say(out)
    for at, sentence in enumerate(view["summary"]):
        _text(out, [(sentence, "" if at == 0 else "dim")])
    _draw_behaviours(out, view, SHOWN_ACTIONS, ask)

    _heading(out, model.PERMISSIONS_TITLE, model.PERMISSIONS_ASKS)
    if "permissions" in unread:
        _not_read(out, model.PERMISSIONS_TITLE, unread["permissions"])
    else:
        _draw_reach(out, view, SHOWN_REACH, ask)
        lines = sum(1 for line in view["permissions"] if not line["inRules"])
        _say(
            out, f"  Every permission, line by line ({lines}): {ask} permissions", "dim"
        )

    _heading(out, model.LEVELS_TITLE, model.LEVELS_ASKS)
    if "levels" in unread:
        _not_read(out, model.LEVELS_TITLE, unread["levels"])
    else:
        _draw_levels_glance(out, view["levels"], ask)

    _heading(out, model.RULES_TITLE, model.RULES_ASKS)
    if "rules" in unread:
        _not_read(out, model.RULES_TITLE, unread["rules"])
    else:
        count = len(view["rules"])
        _text(
            out,
            [(f"{'' if count else model.NO_RULE + ' '}{model.BY_DEFAULT}", "")],
            2,
        )
        _say(
            out,
            f"  Every rule, as it is written ({count}): {ask} rules"
            if count
            else f"  What always stays with you: {ask} rules",
            "dim",
        )
    if view["session"]:
        _say(out, f"  The rules of this session too: {ask} rules", "dim")


def _draw_levels_glance(
    out: Any, levels: Sequence[Mapping[str, Any]], ask: str
) -> None:
    if not any(level["hidden"] or level["rules"] is not None for level in levels):
        _text(out, [(model.NO_POLICY, "")], 2)
    else:
        _say(out, f"  {model.TIGHTENS}", "dim")
    width = max(len(str(level["name"])) for level in levels)
    styles = {"policy": "bold", "none": "dim", "hidden": "yellow"}
    for level in levels:
        name = str(level["name"]) if level["label"] != level["name"] else ""
        _text(
            out,
            [
                (f"{level['label']:<13}", "dim"),
                (f"{name:<{width}}  ", ""),
                (f"{level['stateWord']:<10}", styles[level["state"]]),
                (level["says"], "" if level["state"] == "policy" else "dim"),
            ],
            2,
            15,
        )
    written = sum(1 for level in levels if level["rules"] is not None)
    if written:
        _say(out, f"  What each level says, exactly ({written}): {ask} levels", "dim")


def _draw_permissions(out: Any, view: Mapping[str, Any], ask: str, whole: bool) -> None:
    lines = [line for line in view["permissions"] if not line["inRules"]]
    _heading(
        out, model.PERMISSIONS_TITLE, f"Every permission, line by line ({len(lines)})"
    )
    for line in lines:
        number = f"{line['number']:>3}" if may_remove(view, line) else "  ·"
        _text(out, [(f"{number}  ", "dim"), (line["says"], "bold")], 0, 5)
        detail = str(line["detail"])
        tools = list(line["through"])
        if len(tools) > 3 and not whole:
            detail = detail.replace(
                ", ".join(tools), f"{', '.join(tools[:3])} and {len(tools) - 3} more"
            )
        if detail:
            _text(out, [(detail, "dim")], 5)
    said = sum(1 for line in view["permissions"] if line["inRules"])
    if said:
        _text(
            out,
            [
                (
                    f"{model.counted(said, 'line', 'lines')} about what it does alone or "
                    f"asks first {'is' if said == 1 else 'are'} said once, in Rules "
                    f"({ask} rules).",
                    "dim",
                )
            ],
            2,
        )
    if "spaces" in view["unread"]:
        _not_read(out, "The names of its Spaces", view["unread"]["spaces"])
    if _updates(view):
        _say(out, f"  Take one away: {ask} remove <number>", "dim")
    _text(
        out,
        [
            (
                model.PREVIEW_SPACES
                if view["reach"]["spaces"]["lines"]
                else model.PREVIEW_NO_SPACE,
                "dim",
            )
        ],
        2,
    )
    _say(out)
    _say(out, f"  {model.CHANGES_TITLE}", "bold")
    if not view["changes"]:
        _text(out, [(model.NO_CHANGES, "dim")], 2)
    for change in view["changes"]:
        _text(out, [("· ", "dim"), (change["says"], "")], 2, 4)


def _draw_levels(out: Any, view: Mapping[str, Any], ask: str, whole: bool) -> None:
    levels = view["levels"]
    written = [level for level in levels if level["detail"] is not None]
    _heading(out, model.LEVELS_TITLE, f"What each level says, exactly ({len(written)})")
    if not written:
        _draw_levels_glance(out, levels, ask)
    for level in levels:
        name = str(level["name"])
        label = "" if level["label"] == name else f"  {level['label']}"
        if level["detail"] is None:
            if written:
                _text(
                    out,
                    [(name, "bold"), (f"{label}  {level['says']}", "dim")],
                    2,
                )
            continue
        _text(out, [(name, "bold"), (label, "dim")], 2)
        _draw_level_detail(out, level["detail"])


def _draw_level_detail(out: Any, detail: Mapping[str, Any]) -> None:
    """Say exactly what one level's policy holds."""
    drawn = False
    for rule in detail["rules"]:
        group = model.GROUP_OF_DECISION[rule["decision"]]
        _text(
            out,
            [
                ("· ", "dim"),
                (f"{rule['name']}  ", ""),
                (rule["decides"], GROUP_STYLES[group]),
            ],
            4,
            6,
        )
        more = ". ".join(
            part
            for part in (
                f"Covers: {rule['covers']}" if rule["covers"] else "",
                rule["reason"],
            )
            if part
        )
        if more:
            _text(out, [(more, "dim")], 6)
        drawn = True
    for sentence in detail["says"]:
        _text(out, [(sentence, "")], 4)
        drawn = True
    for title, names in (
        ("Tools switched off", detail["denied"]),
        ("Tools asked first", detail["asked"]),
        ("Only these tools", detail["only"]),
        ("Fetches only from", detail["fetch"]),
        ("Only these MCP servers", detail["servers"]),
    ):
        if names:
            _text(out, [(f"{title}: ", "dim"), (", ".join(names), "")], 4)
            drawn = True
    if detail["limits"]:
        _say(out, "    Limits in a session", "dim")
        for limit in detail["limits"]:
            _text(out, [("· ", "dim"), (limit, "")], 4, 6)
        drawn = True
    if not drawn:
        _say(out, f"    {model.NOTHING_YET}", "dim")


def draw_rules(out: Any, rows: Sequence[Mapping[str, Any]]) -> None:
    """Draw an agent's own rules, what decides with none, and what always stays with a person.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    rows : sequence of Mapping
        The rules (:func:`agent_runtimes.commands.policy_model.rule_rows`).
    """
    _heading(
        out,
        model.RULES_TITLE,
        f"Every rule, as it is written ({len(rows)})" if rows else model.NO_RULE,
    )
    for at, row in enumerate(rows, 1):
        group = model.GROUP_OF_BEHAVIOUR.get(row["behaviour"], "asks")
        _text(
            out,
            [
                (f"{at:>3}  ", "dim"),
                (f"{row['action']}  ", "bold"),
                (row["says"], GROUP_STYLES[group]),
            ],
            0,
            5,
        )
        _text(out, [(f"Covers: {', '.join(row['covers'])}. {row['means']}", "dim")], 5)
    _text(out, [(model.BY_DEFAULT, "dim")], 2)
    _text(out, [(model.ALWAYS_TITLE, "bold"), (f"  {model.ALWAYS_INTRO}", "dim")], 2)
    for says, why, _ in model.ALWAYS_WITH_YOU:
        _text(out, [("· ", "dim"), (f"{says}. ", ""), (why, "dim")], 2, 4)


def _draw_rules(out: Any, view: Mapping[str, Any], ask: str, whole: bool) -> None:
    from agent_runtimes.agent.paused import SITE
    from agent_runtimes.commands.policy_grants import actions_to_approve, draw_approvals

    draw_rules(out, view["rules"])
    if _updates(view):
        _say(out, f"  Change one: {ask} rule <number or action> <what it does>", "dim")
    _text(out, [(model.STRICTEST, "dim")], 2)
    _say(out)
    spec = {
        "rules": [
            {"behaviour": row["behaviour"], "applies_to": row["appliesTo"]}
            for row in view["rules"]
        ]
    }
    if "approvals" in view["unread"]:
        _not_read(out, "What is approved in advance", view["unread"]["approvals"])
    elif view["approvals"] or actions_to_approve(spec):
        draw_approvals(out, view["agent"]["name"], view["approvals"])
    else:
        _say(out, "Approved in advance", "bold")
        _text(
            out,
            [
                (
                    "None of its rules says Do it if I asked, so nothing it does waits "
                    "on an approval in advance.",
                    "dim",
                )
            ],
            2,
        )
    _say(out)
    _say(out, model.WAITING_TITLE, "bold")
    if "waiting" in view["unread"]:
        _not_read(out, model.WAITING_TITLE, view["unread"]["waiting"])
    else:
        _text(out, [(model.waiting_words(view["waiting"]), "")], 2)
    _text(out, [(f"{model.WAITING_WHERE} /approvals, or", "dim")], 2)
    _link(out, f"{SITE}/agents/approvals")


def _draw_skills(out: Any, view: Mapping[str, Any], ask: str, whole: bool) -> None:
    skills = view["skills"]
    _say(out)
    _say(out, "Skills withheld", "bold")
    if not skills["denied"] and not skills["allowLists"]:
        _say(out, "  none")
    for skill, levels in sorted(skills["denied"].items()):
        _say(out, f"  {skill}: denied by {_levels(levels)}")
    for said in skills["allowLists"]:
        admitted = ", ".join(said["allow"]) or "no skill"
        _say(out, f"  any skill but {admitted}: outside {said['level']}'s allow list")


def _draw_guards(out: Any, view: Mapping[str, Any], ask: str, whole: bool) -> None:
    from agent_runtimes.agents.guards import EXECUTORS

    guards = view["guards"]
    _say(out)
    _say(out, "Guards required", "bold")
    if not guards["required"]:
        _say(out, "  none")
    for guard, levels in sorted(guards["required"].items()):
        unrun = (
            ""
            if guard in EXECUTORS
            else " (agent-runtimes cannot run it: no session starts)"
        )
        _say(out, f"  {guard}: required by {_levels(levels)}{unrun}")
    _say(out, "Guards disabled", "bold")
    if not guards["disabled"]:
        _say(out, "  none")
    for guard, levels in sorted(guards["disabled"].items()):
        _say(out, f"  {guard}: disabled by {_levels(levels)}")


def _counted(rows: Sequence[Mapping[str, Any]]) -> str:
    counts = counts_of(rows)
    return (
        f"{counts['allow']} allowed, {counts['ask']} asked first, "
        f"{counts['deny']} not offered"
    )


def draw_tools(
    out: Any,
    rows: Sequence[Mapping[str, Any]],
    only: str = "",
    *,
    denied: bool = False,
    more: str = f"{IN_A_CHAT} all tools",
) -> None:
    """Draw the gateway's tools, a table a server, the allowed first, counted in each heading.

    The tools not offered are counted in every heading and listed only when
    asked for: under a list of the only tools offered they are hundreds of rows
    around the few that matter. A server with no tool offered keeps its
    heading, with no table; one line under the tables says how many are not
    shown, and what lists them.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    rows : sequence of Mapping
        The rows of :func:`tool_rows`.
    only : str
        A server, or a part of a name, to narrow to.
    denied : bool
        Whether the tools not offered are listed too.
    more : str
        What lists them, where this is drawn (``/policy all tools`` in a
        chat, ``--all`` on the command line).
    """
    kept = narrowed(rows, only)
    of = f" matching “{only.strip()}”" if only.strip() else ""
    _say(
        out,
        f"Tools{of}: {len(kept)} ({_counted(kept)})" if kept else f"Tools{of}: none",
        "bold",
    )
    servers: Dict[str, List[Mapping[str, Any]]] = {}
    for row in kept:
        servers.setdefault(row["server"], []).append(row)
    for server, every in servers.items():
        heading = f"{server}: {model.counted(len(every), 'tool', 'tools')} ({_counted(every)})"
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
                    DECISION_WORDS[tool["decision"]],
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
            f"  {model.counted(hidden, 'tool', 'tools')} not offered: "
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


_DRAWN: Dict[str, Callable[[Any, Mapping[str, Any], str, bool], None]] = {
    "permissions": _draw_permissions,
    "levels": _draw_levels,
    "rules": _draw_rules,
    "skills": _draw_skills,
    "guards": _draw_guards,
}
_TITLES: Dict[str, str] = {
    "permissions": model.PERMISSIONS_TITLE,
    "levels": model.LEVELS_TITLE,
    "rules": model.RULES_TITLE,
    "tools": "Tools",
    "skills": "Skills",
    "guards": "Guards",
}


def _owns(view: Mapping[str, Any]) -> bool:
    return bool(view["agent"]["access"] == "owner")


def _updates(view: Mapping[str, Any]) -> bool:
    """Whether the person changes its rules and its permissions: its owner, or an updater."""
    return view["agent"]["access"] in UPDATERS


def may_remove(view: Mapping[str, Any], line: Mapping[str, Any]) -> bool:
    """Whether the person may take a permission away: an updater, but for what its owner lends.

    Parameters
    ----------
    view : Mapping
        What :func:`policy_of` read.
    line : Mapping
        One of its ``permissions``.

    Returns
    -------
    bool
        As the Operator answers the save.
    """
    return bool(
        line["removes"] and _updates(view) and (_owns(view) or not line["lent"])
    )


def draw_policy(
    out: Any,
    view: Mapping[str, Any],
    *,
    part: str = "",
    only: str = "",
    whole: bool = False,
    ask: str = IN_A_CHAT,
) -> None:
    """Draw a policy: at a glance, one part exactly, or everything.

    Parameters
    ----------
    out : Console
        Where it is drawn: coloured in a terminal, nothing cut when piped.
    view : Mapping
        What :func:`policy_of` read, for the same part.
    part : str
        One of :data:`PARTS` alone; the glance when unsaid.
    only : str
        With the tools: a server, or a part of a name, to narrow to.
    whole : bool
        Whether nothing is left out: with no part, every part; with the tools,
        those not offered too.
    ask : str
        What is typed to read it: ``/policy``, or the command with the agent's uid.
    """
    _draw_head(out, view)
    if whole and not part:
        _say(out)
        for at, sentence in enumerate(view["summary"]):
            _text(out, [(sentence, "" if at == 0 else "dim")])
        _draw_behaviours(out, view, 0, ask)
    if not part and not whole:
        draw_glance(out, view, ask)
    else:
        for name in PARTS if not part else (part,):
            why = view["unread"].get(name)
            if why:
                _say(out)
                _not_read(out, _TITLES[name], why)
            elif name == "tools":
                _say(out)
                draw_tools(
                    out, view["tools"], only, denied=whole, more=f"{ask} all tools"
                )
                for note in view["notes"]:
                    _say(out, f"  {note}", "dim")
            else:
                _DRAWN[name](out, view, ask, whole)
    _draw_foot(out, view, ask, glance=not part and not whole)


def _draw_foot(out: Any, view: Mapping[str, Any], ask: str, glance: bool) -> None:
    """Who changes it and how, where the Studio shows it, and how the rest is asked for."""
    from agent_runtimes.agent.paused import SITE

    _say(out)
    if not _updates(view):
        _text(out, [(read_only_says(view["agent"]["name"]), "")])
    else:
        if not _owns(view):
            _text(out, [(updater_says(view["agent"]["name"]), "")])
        _say(out, f"Change it: {ask} help, or in the Studio:")
        _link(out, studio_policy_url(view["agent"]["uid"]))
        if glance:
            _text(
                out,
                [
                    (
                        "What was decided while it ran, allowed, held or refused, is on "
                        "its Shield:",
                        "dim",
                    )
                ],
            )
            _link(out, f"{SITE}/agents/shields")
    if glance:
        _say(out, f"{ask} all to show more details", "dim")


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
        "the policy in force: what the agent does alone, asks first and never does, what "
        "it reaches, who decided (`/policy <part>` and `/policy all` say more; "
        "`/policy help` says how it is changed)"
    ),
}


def _session_policy(out: Any, argv: str, address: str, token: str) -> None:
    """Answer ``/policy`` typed in a joined session: read it, or change it once ``--yes`` says so."""
    from agent_runtimes.commands.policy_changes import asked_of, draw_help, planned

    asked = asked_of(argv)
    uid = address.partition(":")[0].upper()
    if asked.help:
        draw_help(out, agent_uid=uid)
        return
    if asked.change:
        change = planned(uid, asked.change)
        _say(out, change.says)
        _say(out, change.kept, "dim")
        # The lines of a session are its conversation's: nothing else is asked there.
        _say(
            out,
            change.save()
            if asked.yes
            else f"Nothing is changed yet: `{IN_A_CHAT} {argv.strip()} --yes` changes it.",
        )
        return
    reading = asked.part or ("all" if asked.whole else "")
    draw_policy(
        out,
        policy_of(uid, session=address, part=reading),
        part=asked.part,
        only=asked.only,
        whole=asked.whole,
    )
    if reading in ("rules", "all"):
        draw_rules_of_session(out, lambda: _session_rules(token, address))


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
            _session_policy(out, argv, address, token)
        else:
            _say(out, f"Unknown command: {name}. A session answers:")
            for known, shows in SESSION_LINES.items():
                _say(out, f"  {known}: {shows}")
    except PolicyRefused as refused:
        _say(out, str(refused))
    return True


__all__ = [
    "IN_A_CHAT",
    "PARTS",
    "PolicyRefused",
    "Readers",
    "SESSION_LINES",
    "chain_of",
    "collaborators_of",
    "counts_of",
    "draw_channels",
    "draw_collaborators",
    "draw_glance",
    "draw_policy",
    "draw_present",
    "draw_rules",
    "draw_rules_of_session",
    "draw_tools",
    "narrowed",
    "policy_of",
    "read_channels",
    "read_collaborators",
    "read_level",
    "read_only_says",
    "updater_says",
    "may_remove",
    "readers",
    "session_command",
    "studio_policy_url",
    "tool_rows",
    "without_rules",
]
