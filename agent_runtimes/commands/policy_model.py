# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the policy of an agent says, worked out from what was read.

The Studio's Policy page and ``/policy`` say the same things in the same
words: this module is the page's model (``components/policy`` in the Studio:
``policyWords``, ``policyViewModel``; ``appPermissions``, ``policyLevels``)
for a terminal. From three readings (the agent's definition, the levels its
policy comes from, and who it runs as) it works out:

- the three behaviours: what it does alone, asks first and never does;
- what it reaches: connections, Spaces, its computer, a company;
- its permissions, a sentence a line, and the edit that takes one away;
- each level: whether it has a policy, its facts, and its exact words;
- the summary, in two or three sentences.

Nothing here is read or written, and nothing decides: the runtime's own rules
(:mod:`agent_runtimes.agents.rules`) say what the agent does about an action.
"""

from __future__ import annotations

import copy
import re
from dataclasses import asdict, dataclass
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from agent_shield.rules import (
    ASK_FIRST,
    BEHAVIOURS,
    DEFAULT_BEHAVIOURS,
    DO_IT,
    IF_ASKED,
    LEAVE_TO_ME,
    classes_of,
    gives,
    is_read_only,
    matches,
    split_ref,
    tool_behaviours,
    tool_escalations,
)

from agent_runtimes.agents.rules import MARKED as MARKED_BY_THE_CATALOGUE
from agent_runtimes.agents.rules import TABLES, as_read, behaviour_for, decision_for

#: The three behaviours, in the order a person asks about them.
GROUPS: Tuple[str, ...] = ("alone", "asks", "never")

#: Each behaviour: its word, the start of the sentence its actions finish, and what is said of none.
GROUP_WORDS: Dict[str, Tuple[str, str, str]] = {
    "alone": (
        "Does it alone",
        "Without asking, it may:",
        "Nothing is written that it does alone.",
    ),
    "asks": (
        "Asks you first",
        "It waits for your yes to:",
        "Nothing is written that it asks first.",
    ),
    "never": (
        "Never does it",
        "It leaves these to you, and will never:",
        "Nothing is written that it never does.",
    ),
}

GROUP_OF_BEHAVIOUR: Dict[str, str] = {
    DO_IT: "alone",
    IF_ASKED: "alone",
    ASK_FIRST: "asks",
    LEAVE_TO_ME: "never",
}
GROUP_OF_DECISION: Dict[str, str] = {"allow": "alone", "ask": "asks", "deny": "never"}

#: What each behaviour of a rule is called, and what it means.
BEHAVIOUR_SAYS: Dict[str, str] = {
    DO_IT: "Do it",
    IF_ASKED: "Do it if I asked",
    ASK_FIRST: "Ask me first",
    LEAVE_TO_ME: "Leave it to me",
}
BEHAVIOUR_MEANS: Dict[str, str] = {
    DO_IT: "It does it without asking.",
    IF_ASKED: "Only what you approved in advance.",
    ASK_FIRST: "It waits for your yes.",
    LEAVE_TO_ME: "It never does it, and hands it to you.",
}

#: Each class of action, as a rule's *Covers* names it.
ACTION_WORDS: Dict[str, str] = {
    "read": "Read",
    "write": "Create or change",
    "send": "Send",
    "buy": "Buy",
    "delete": "Delete",
    "publish": "Share or publish",
}

IN_ADVANCE = "only what you approved in advance"
ALWAYS = "whatever its rules say"
MARKED = "marked to ask first, and no rule names it"
OWN_POLICY = "its own policy"
HIDDEN_TOO = "A level you cannot read applies too: it may only tighten this."
DOES_TITLE = "What it does"

PERMISSIONS_TITLE, PERMISSIONS_ASKS = "Permissions", "What it reaches"
LEVELS_TITLE, LEVELS_ASKS = "Policy in force", "Who decided"
RULES_TITLE, RULES_ASKS = "Rules", "Action by action"

TIGHTENS = "Each level only tightens the one before."
NO_POLICY = (
    "No policy is defined: nothing is narrowed at any level. "
    "Its permissions and its rules still decide what it does."
)
NO_RULE = "No rule of its own."
BY_DEFAULT = "With no rule on an action: reading is done, anything else waits for you."
ALWAYS_TITLE = "Always with you"
ALWAYS_INTRO = "Some actions it never takes alone, whatever its rules say."

#: The actions that always stay with a person: what, why, and the behaviour they are shown under.
ALWAYS_WITH_YOU: Tuple[Tuple[str, str, str], ...] = (
    (
        "Change a password, a key or a sign-in",
        "Who can get into an account is always yours to change. It never does it, "
        "and hands it to you.",
        "never",
    ),
    (
        "Pay more than its limit",
        "A payment over its limit always waits for your yes. A limit cannot be set "
        "yet, so every payment asks you first, or is left to you.",
        "asks",
    ),
)

STRICTEST = (
    "The strictest word wins: a rule that says do it never lifts what a policy in force "
    "asks or refuses."
)
WAITING_TITLE = "What waits now"
WAITING_WHERE = "Answered on the Agent Server, while it runs:"
CHANGES_TITLE = "Changes"
NO_CHANGES = (
    "Nobody has changed what it may reach yet: each change is listed here, with who made "
    "it and when."
)
#: How many recorded changes are shown, the newest first.
CHANGES_SHOWN = 5
PREVIEW_SPACES = (
    "In its Preview too it reaches these Spaces and no other, though it runs as you: what "
    "you try is what you deploy."
)
PREVIEW_NO_SPACE = (
    "In its Preview too it reaches no Space, though it runs as you: what you try is what "
    "you deploy."
)

#: When a change of its own policy is in force, and when one of its permissions or rules is.
KEPT_OWN = "The policy of {name} alone, saved on its own: in force on its next request."
KEPT_DRAFT = "Part of its definition: saved as a new version, in force once that one is deployed."
KEPT_IN_ADVANCE = "Yours alone, and in force at once: {name} is not deployed again."

#: A level's state, in a word.
STATE_WORDS: Dict[str, str] = {
    "policy": "Policy",
    "none": "No policy",
    "hidden": "Not shown",
}
HIDDEN_SAYS = "It applies too, and only its owner reads it."
NOTHING_YET = "Nothing narrowed yet."
NOTHING_HERE = "Nothing narrowed at this level."
LEVEL_LABELS: Dict[str, str] = {
    "organization": "Organization",
    "team": "Team",
    "personal": "You",
    "agent": "Agent",
}

#: The limits of a session, by the name the Shield's document holds them under.
LIMIT_WORDS: Dict[str, Tuple[str, str]] = {
    "tool_calls": ("Calls in a session", "calls"),
    "terminals_open": ("Terminals open at once", "terminals"),
    "bytes_written": ("Bytes written in a session", "bytes"),
    "model_tokens": ("Model tokens in a session", "tokens"),
    "spend": ("Credits spent in a session", "credits (100 a USD)"),
}
WHERE_WORDS: Dict[str, str] = {
    "inside": "inside the workspace",
    "outside": "outside the workspace",
}

_CLASS_VERBS: Dict[str, str] = {
    "read": "read",
    "write": "create or change",
    "send": "send",
    "buy": "buy",
    "delete": "delete",
    "publish": "share or publish",
}


def counted(n: int, one: str, many: str) -> str:
    """Count in words: ``1 tool``, ``3 tools``."""
    return f"{n} {one if n == 1 else many}"


def listed(names: Sequence[str], last: str = "and") -> str:
    """Say names in a sentence, the last after *and* (or *or*)."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} {last} {names[-1]}"


def _tidy(words: str) -> str:
    return re.sub(r"\.+$", "", words.strip())


def _strings(value: Any) -> List[str]:
    return (
        [item for item in value if isinstance(item, str) and item.strip()]
        if isinstance(value, list)
        else []
    )


# --- an agent's spec ------------------------------------------------------------------


def spec_of(document: Optional[Mapping[str, Any]]) -> Any:
    """Read what the rules of an agent are decided from, out of its spec as it is kept.

    Parameters
    ----------
    document : Mapping or None
        The agent's spec, as its definition holds it.

    Returns
    -------
    AgentSpec
        Its connections, abilities, rules, Spaces and computer alone.
    """
    from agent_runtimes.types import AgentSpec

    held = document or {}
    permissions = held.get("permissions") or {}
    return AgentSpec.model_validate(
        {
            "id": str(held.get("id") or "agent"),
            "name": str(held.get("name") or "agent"),
            # A server reached at its defaults is written as its ref.
            "mcp_servers": [
                {"server": entry} if isinstance(entry, str) else entry
                for entry in held.get("mcp_servers") or []
            ],
            "backend_tools": list(held.get("backend_tools") or []),
            "rules": [
                {
                    "action": str(rule.get("action") or ""),
                    "applies_to": targets_of(rule),
                    "behaviour": str(rule.get("behaviour") or ""),
                }
                for rule in held.get("rules") or []
            ],
            "permissions": {
                "spaces": list(permissions.get("spaces") or []),
                "computer": dict(permissions.get("computer") or {}),
            },
        }
    )


def targets_of(rule: Mapping[str, Any]) -> List[str]:
    """What a rule of a spec covers: its file writes one class alone, or a list."""
    said = rule.get("applies_to")
    return [said] if isinstance(said, str) else [str(entry) for entry in said or []]


def _id_of(ref: str) -> str:
    base, _, version = str(ref).rpartition(":")
    return base if base and "." in version else str(ref)


@dataclass(frozen=True)
class ToolDecision:
    """What its rules decide of one tool it reaches, in one use of it."""

    tool: str
    classes: Tuple[str, ...]
    behaviour: str
    #: Whether an argument makes the tool do more than its plain use.
    besides: bool = False


def tool_decisions(spec: Any) -> List[ToolDecision]:
    """Decide each classed tool an agent reaches, in its plain use and where an argument changes it.

    Parameters
    ----------
    spec : AgentSpec
        What :func:`spec_of` read.

    Returns
    -------
    list of ToolDecision
        One a tool, one more for each argument that makes it do more.
    """
    from agent_runtimes.specs.actions import SERVER_ACTIONS

    found: List[ToolDecision] = []
    behaviours = tool_behaviours(as_read(spec), tables=TABLES)
    for connection in spec.mcp_servers:
        server = _id_of(connection.server)
        actions = SERVER_ACTIONS.get(server)
        for name, classes in (actions.tools if actions else {}).items():
            tool = f"{server}.{name}"
            left_out = connection.only and not any(
                matches(name, pattern) for pattern in connection.only
            )
            if not left_out and classes and tool in behaviours:
                found.append(ToolDecision(tool, tuple(classes), behaviours[tool]))
    for tool, escalations in tool_escalations(as_read(spec), tables=TABLES).items():
        for escalation in escalations:
            found.append(
                ToolDecision(
                    tool,
                    tuple(escalation["classes"]),
                    escalation["behaviour"],
                    besides=True,
                )
            )
    for ref in spec.backend_tools:
        tool = split_ref(ref)[1]
        own = classes_of(tool, tables=TABLES)
        if own:
            found.append(ToolDecision(tool, tuple(own), behaviour_for(spec, tool)))
    return found


def _normal(target: str) -> str:
    if target in DEFAULT_BEHAVIOURS:
        return target
    server, name = split_ref(target)
    return f"{server}.{name}" if server is not None else name


def _because(spec: Any, decision: ToolDecision, action: str) -> str:
    """The words of the rule that decided, or nothing when none did."""
    if not decision.besides:
        for rule in spec.rules:
            if any(
                target not in DEFAULT_BEHAVIOURS and _normal(target) == decision.tool
                for target in rule.applies_to
            ):
                return str(rule.action)
    # The last rule on a class is the one the runtime reads.
    for rule in reversed(spec.rules):
        if action in rule.applies_to:
            return str(rule.action) if rule.behaviour == decision.behaviour else ""
    return ""


def _freest(
    decisions: Iterable[ToolDecision], action: str
) -> Tuple[str, List[ToolDecision]]:
    """What it does about an action, from the freest of what does it; ``""`` when nothing does."""
    doing = [one for one in decisions if action in one.classes]
    if not doing:
        return "", []
    behaviour = min((one.behaviour for one in doing), key=BEHAVIOURS.index)
    return behaviour, [one for one in doing if one.behaviour == behaviour]


# --- its permissions ------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    """One permission: a sentence, what is behind it, and what taking it away does."""

    key: str
    says: str
    detail: str = ""
    #: What removing it does; empty when it cannot be removed.
    removes: str = ""
    #: The tools an action goes through, when it is about one.
    through: Tuple[str, ...] = ()
    #: How it is said of one tool the catalogue marks to ask first, when the mark decides.
    marked: str = ""
    #: Whether removing it takes back a connection its owner lends: its owner's alone.
    lent: bool = False


#: The actions it may take beside reading, in the order a person asks about them.
ACTIONS: Tuple[str, ...] = ("write", "send", "buy", "delete", "publish")
#: An action as the start of a line, as *never* says it, and as a verb.
_ACTION_SAYS: Dict[str, Tuple[str, str, str]] = {
    "send": ("Sends", "Never sends", "send"),
    "buy": ("Buys", "Never buys", "buy"),
    "delete": ("Deletes", "Never deletes", "delete"),
    "publish": ("Shares", "Never shares", "share"),
    "write": (
        "Creates and changes things",
        "Never creates or changes anything",
        "create or change anything",
    ),
}
_COMPUTER: Tuple[Tuple[str, str, str], ...] = (
    ("browse", "Browses the web", "It stops browsing the web."),
    (
        "files",
        "Reads and writes files on its computer",
        "It stops reaching files on its computer.",
    ),
    (
        "shell",
        "Runs commands on its computer",
        "It stops running commands on its computer.",
    ),
)
_REACH_VERBS: Dict[str, str] = {
    "read": "read",
    "write": "create or change things",
    "send": "send",
    "delete": "delete",
    "publish": "share",
    "buy": "buy",
}
_SIGN_IN: Dict[str, str] = {
    "direct": "in a window",
    "device": "with a code",
    "mediated": "in a protected form",
}
NO_CONNECTION = "Reaches nothing: no connection"
NO_SPACE = "Reaches no Space"
NO_COMPUTER = "No computer"
SPACE_SHARED = (
    "Shared with the agent itself while it is deployed, and with nobody else: in it, "
    "it acts as itself, not as you."
)


def _reaches(name: str, given: List[str], held: int, known: bool, level: str) -> str:
    """What a connection gives at its level, in a sentence or two."""
    if not known:
        return (
            f"Nobody has said yet what {name} does: whatever it would do is left to you."
            if level == "write"
            else f"Nobody has said yet what {name} does, so it is taken to change "
            "things: at this level it gives nothing."
        )
    classes = {
        item
        for tool in given
        for item in (classes_of(tool, tables=TABLES) or ["write"])
    }
    verbs = [verb for item, verb in _REACH_VERBS.items() if item in classes]
    can = f"Can {listed(verbs)}." if verbs else "Gives nothing at this level."
    if not held:
        return can
    things = "one thing" if held == 1 else f"{held} things"
    return f"{can} {things} that change things {'is' if held == 1 else 'are'} held back at this level."


def server_name(server: str) -> str:
    """A server's name as a person reads it: *Google Workspace*, its id when the catalogue has none."""
    from agent_runtimes.mcp.catalog_mcp_servers import MCP_SERVER_CATALOG

    known = MCP_SERVER_CATALOG.get(server)
    return re.sub(r"\s+MCP$", "", known.name if known else server)


def _server_line(connection: Any, spec: Any, lent: bool) -> Line:
    from agent_runtimes.specs.actions import SERVER_ACTIONS

    server = _id_of(connection.server)
    name = server_name(server)
    actions = SERVER_ACTIONS.get(server)
    offered = [
        f"{server}.{tool}"
        for tool in (actions.tools if actions else {})
        if not connection.only
        or any(matches(tool, pattern) for pattern in connection.only)
    ]
    alone = spec.model_copy(update={"mcp_servers": [connection]})
    given = [tool for tool in offered if gives(alone, tool, tables=TABLES)]
    writes = connection.access == "write"
    detail = _reaches(
        name,
        given,
        len(offered) - len(given),
        bool(actions and actions.tools),
        connection.access,
    )
    whose = "each person’s own" if connection.acts_as == "user" else "your"
    return Line(
        f"connection:server:{server}",
        f"Reads and writes in {whose} {name}" if writes else f"Reads {whose} {name}",
        detail,
        f"It will only read {name}." if writes else f"It stops reaching {name}.",
        lent=lent and not writes,
    )


def _lent(document: Mapping[str, Any]) -> Set[str]:
    """The servers whose connection its owner lends, read as the Operator reads them."""
    return {
        _id_of(str(entry.get("server") or ""))
        for entry in document.get("mcp_servers") or []
        if isinstance(entry, Mapping) and entry.get("lent") not in (None, False)
    }


def _ability_line(ref: str, spec: Any) -> Line:
    from agent_runtimes.specs.backend_tools import BACKEND_TOOL_CATALOG

    tool = _id_of(ref)
    known = BACKEND_TOOL_CATALOG.get(tool)
    name = re.sub(r"^Runtime\s+", "", known.name if known else tool)
    classes = classes_of(tool, tables=TABLES)
    level = "read" if is_read_only(classes) else "write"
    return Line(
        f"connection:ability:{tool}",
        f"Uses {name}",
        _reaches(name, [tool], 0, bool(classes), level),
        f"It stops using {name}.",
        marked=f"Use {name}"
        if decision_for(spec, tool).because == MARKED_BY_THE_CATALOGUE
        else "",
    )


def _block(spec: Mapping[str, Any], block: str, entries: str) -> List[Dict[str, Any]]:
    held = spec.get(block)
    found = held.get(entries) if isinstance(held, Mapping) else None
    return [dict(one) for one in found or [] if isinstance(one, Mapping)]


def _writes(entry: Mapping[str, Any]) -> bool:
    return str(entry.get("access") or "read") == "write"


def _pap_line(entry: Mapping[str, Any], named: Callable[[str], str]) -> Line:
    company = str(entry.get("company") or "")
    name = named(company)
    at = f"{name} ({company})" if name != company else company
    # A connection to a company is each person's own unless it says otherwise.
    whom = (
        "in your account" if entry.get("as") == "owner" else "for each signed-in person"
    )
    scopes = [str(one) for one in entry.get("scopes") or []]
    sign_in = [
        _SIGN_IN.get(str(one), str(one))
        for one in entry.get("sign_in") or ["direct", "device"]
    ]
    asking = (
        f"Asking for {', '.join(scopes)}"
        if scopes
        else "Asking for nothing beyond what anybody may ask"
    )
    writes = _writes(entry)
    return Line(
        f"pap:{entry.get('id')}",
        f"{'Reads and changes things' if writes else 'Reads'} at {at} {whom}",
        f"{asking}; signing in {', then '.join(sign_in)}",
        f"It will only read at {at}." if writes else f"It stops working with {at}.",
    )


def _pact_line(entry: Mapping[str, Any], named: Callable[[str], str]) -> Line:
    brand = str(entry.get("brand") or "")
    name = named(brand)
    at = f"{name} ({brand})" if name != brand else brand
    scopes = [str(one) for one in entry.get("scopes") or []]
    return Line(
        f"pact:{entry.get('id')}",
        f"{'Reads and changes things' if _writes(entry) else 'Reads'} at {at} "
        "for each signed-in person",
        f"Asking each person for {', '.join(scopes)}; they sign in at {brand}"
        if scopes
        else "Asking nobody to sign in: as itself only",
        f"It stops working with {at}.",
    )


def _merchant_line(entry: Mapping[str, Any]) -> Line:
    shop, limit = str(entry.get("merchant") or ""), entry.get("limit")
    over = str(entry.get("protocol") or "ucp").upper()
    buys = _writes(entry) and isinstance(limit, Mapping)
    return Line(
        f"commerce:{entry.get('id')}",
        f"Buys at {shop} over {over}, up to {limit['currency']} {limit['amount']} a "
        "purchase, asking each person first"
        if buys and isinstance(limit, Mapping)
        else f"Searches and reads its checkouts at {shop} over {over}; buys nothing",
        "A test merchant: nothing real is bought; each purchase is asked of the "
        "person, exactly, then made once"
        if buys
        else "A test merchant",
        f"It will only search and read at {shop}."
        if buys
        else f"It stops shopping at {shop}.",
    )


def _site_line(entry: Mapping[str, Any]) -> Line:
    site = str(entry.get("site") or "")
    return Line(
        f"signed-fetch:{entry.get('id')}",
        f"Reads pages at {site} with GET only, every request signed with this "
        "agent’s key; sends nothing else there",
        "Each request signed is recorded: the site, the key and what it answered",
        f"It stops reading pages at {site}.",
    )


def _action_line(
    spec: Any, decisions: Sequence[ToolDecision], action: str
) -> Optional[Line]:
    behaviour, doing = _freest(decisions, action)
    if not behaviour:
        return None
    does, never, verb = _ACTION_SAYS[action]
    says = {
        DO_IT: f"{does} without asking",
        IF_ASKED: f"{does} {IN_ADVANCE}",
        ASK_FIRST: f"{does} only when you approve",
        LEAVE_TO_ME: f"{never}: leaves it to you",
    }[behaviour]
    tools = list(dict.fromkeys(one.tool for one in doing))
    rules = list(
        dict.fromkeys(said for one in doing if (said := _because(spec, one, action)))
    )
    detail = [f"Through {', '.join(tools)}"]
    if rules:
        detail.append(f"by the rule “{'”, “'.join(rules)}”")
    removes = {
        ASK_FIRST: "It will ask you first.",
        LEAVE_TO_ME: f"It will never {verb}: it leaves it to you.",
        "": "",
    }[_stricter(behaviour)]
    return Line(f"action:{action}", says, ", ".join(detail), removes, tuple(tools))


def _stricter(behaviour: str) -> str:
    """The behaviour one step stricter: what removing a line about an action leaves."""
    return {DO_IT: ASK_FIRST, IF_ASKED: ASK_FIRST, ASK_FIRST: LEAVE_TO_ME}.get(
        behaviour, ""
    )


def permission_lines(
    document: Mapping[str, Any],
    state: Optional[Mapping[str, Any]] = None,
    spaces: Optional[Mapping[str, str]] = None,
) -> List[Line]:
    """Say everything an agent may reach and do, a sentence a line.

    Parameters
    ----------
    document : Mapping
        The agent's spec, as its definition holds it.
    state : Mapping or None
        What the Studio keeps beside it: the verified names of the companies
        and businesses it works with.
    spaces : Mapping or None
        The name of each Space by its uid; a Space it does not name is said by its uid.

    Returns
    -------
    list of Line
        What it reaches, what it does, its Spaces, its computer, in this order.
    """
    spec = spec_of(document)
    names = {
        **{
            str(domain): str(said.get("business") or domain)
            for domain, said in ((state or {}).get("pactVerified") or {}).items()
        },
        **{
            str(domain): str(said.get("company") or domain)
            for domain, said in ((state or {}).get("papVerified") or {}).items()
        },
    }

    def named(domain: str) -> str:
        return names.get(domain, domain)

    lent = _lent(document)

    lines = [
        *(
            _server_line(connection, spec, _id_of(connection.server) in lent)
            for connection in spec.mcp_servers
        ),
        *(_ability_line(ref, spec) for ref in spec.backend_tools),
        *(_pap_line(one, named) for one in _block(document, "pap", "connections")),
        *(_pact_line(one, named) for one in _block(document, "pact", "connections")),
        *(_merchant_line(one) for one in _block(document, "commerce", "merchants")),
        *(_site_line(one) for one in _block(document, "signed_fetch", "sites")),
    ] or [Line("none:connection", NO_CONNECTION)]
    decisions = tool_decisions(spec)
    lines += [
        line for action in ACTIONS if (line := _action_line(spec, decisions, action))
    ]
    for grant in spec.permissions.spaces:
        name, writes = (
            (spaces or {}).get(grant.space, grant.space),
            (grant.access == "write"),
        )
        lines.append(
            Line(
                f"space:{grant.space}",
                f"Reads and writes in the Space {name}"
                if writes
                else f"Reads the Space {name}",
                SPACE_SHARED,
                f"It will only read {name}."
                if writes
                else f"It stops reaching {name}.",
            )
        )
    if not spec.permissions.spaces:
        lines.append(Line("none:space", NO_SPACE))
    computer = [
        Line(f"computer:{part}", says, "", stops)
        for part, says, stops in _COMPUTER
        if getattr(spec.permissions.computer, part)
    ]
    return [*lines, *(computer or [Line("none:computer", NO_COMPUTER)])]


class NothingToRemove(ValueError):
    """Why a permission cannot be taken away, in a sentence."""


def _without_entry(
    after: Dict[str, Any], block: str, entries: str, entry_id: str, protocol: str
) -> None:
    """Take one entry out of a block; the last one takes the block, and what it speaks, with it."""
    held = _block(after, block, entries)
    kept = [one for one in held if str(one.get("id")) != entry_id]
    gone = {str(one.get("protocol") or protocol) for one in held if one not in kept}
    still = {str(one.get("protocol") or protocol) for one in kept}
    stays = bool(kept)
    if block == "pact" and ((after[block].get("business") or {}).get("enabled")):
        # A business it answers as keeps the block, and what it speaks.
        stays, still = True, {*still, protocol}
    if stays:
        after[block] = {**after[block], entries: kept}
    else:
        after.pop(block)
    if after.get("protocols"):
        after["protocols"] = [
            one for one in after["protocols"] if one not in gone - still
        ]


def without_line(
    document: Mapping[str, Any],
    line: Line,
    tighten: Callable[[List[Dict[str, Any]], int, str], List[Dict[str, Any]]],
    new_rule: Callable[[List[Dict[str, Any]], str], List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Take one permission away: a connection one level lower, an action one step
    stricter, a Space one level lower, a part of its computer off.

    Parameters
    ----------
    document : Mapping
        The agent's spec, as its file writes it.
    line : Line
        The permission, as :func:`permission_lines` says it.
    tighten : callable
        Gives the rules with one, by its place, at a behaviour; it refuses what
        always stays with a person.
    new_rule : callable
        Gives the rules with one more, on an action, in its default words.

    Returns
    -------
    dict
        The spec to save.

    Raises
    ------
    NothingToRemove
        The line says what it does not do, or its rules cannot be made stricter.
    """
    if not line.removes:
        raise NothingToRemove(
            f"“{line.says}” is not something it may do: there is nothing to remove."
        )
    after = copy.deepcopy(dict(document))
    kind, _, what = line.key.partition(":")
    if kind == "connection":
        which, _, name = what.partition(":")
        if which == "ability":
            after["backend_tools"] = [
                ref for ref in after["backend_tools"] if _id_of(ref) != name
            ]
        else:
            servers = []
            for entry in after["mcp_servers"]:
                said = {"server": entry} if isinstance(entry, str) else entry
                if _id_of(said["server"]) != name:
                    servers.append(entry)
                elif _writes(said):
                    servers.append({**said, "access": "read"})
            after["mcp_servers"] = servers
    elif kind in ("pap", "commerce"):
        entries = "connections" if kind == "pap" else "merchants"
        held = _block(after, kind, entries)
        if any(str(one.get("id")) == what and _writes(one) for one in held):
            after[kind] = {
                **after[kind],
                entries: [
                    one
                    if str(one.get("id")) != what
                    else {
                        **{key: said for key, said in one.items() if key != "limit"},
                        "access": "read",
                    }
                    for one in held
                ],
            }
        elif kind == "pap":
            after[kind] = {
                **after[kind],
                entries: [one for one in held if str(one.get("id")) != what],
            }
        else:
            _without_entry(after, kind, entries, what, "")
    elif kind == "pact":
        _without_entry(after, "pact", "connections", what, "pact")
    elif kind == "signed-fetch":
        _without_entry(after, "signed_fetch", "sites", what, "signed-fetch")
    elif kind == "action":
        after["rules"] = _stricter_on(document, what, tighten, new_rule)
    elif kind == "space":
        permissions = after["permissions"]
        permissions["spaces"] = [
            entry if entry["space"] != what else {**entry, "access": "read"}
            for entry in permissions["spaces"]
            if entry["space"] != what or _writes(entry)
        ]
    elif kind == "computer":
        after["permissions"]["computer"] = {
            **after["permissions"]["computer"],
            what: False,
        }
    return after


def _stricter_on(
    document: Mapping[str, Any],
    action: str,
    tighten: Callable[[List[Dict[str, Any]], int, str], List[Dict[str, Any]]],
    new_rule: Callable[[List[Dict[str, Any]], str], List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Make one action a step stricter in its rules: those on its class, then those naming its tools."""
    rules = [dict(rule) for rule in document.get("rules") or []]
    now, _ = _freest(tool_decisions(spec_of(document)), action)
    to = _stricter(now)

    def freer(behaviour: str) -> bool:
        return BEHAVIOURS.index(behaviour) < BEHAVIOURS.index(to)

    if not any(action in targets_of(rule) for rule in rules):
        rules = new_rule(rules, action)
    tools = {
        one.tool
        for one in tool_decisions(spec_of({**document, "rules": rules}))
        if action in one.classes and freer(one.behaviour)
    }
    for at, rule in enumerate(list(rules)):
        targets = targets_of(rule)
        on = action in targets or any(_normal(one) in tools for one in targets)
        if on and freer(str(rule.get("behaviour"))):
            rules = tighten(rules, at, to)
    left, _ = _freest(tool_decisions(spec_of({**document, "rules": rules})), action)
    if left and freer(left):
        raise NothingToRemove(
            f"Its rules could not be made stricter on “{_ACTION_SAYS[action][0].lower()}”: "
            "change them with `/policy rule`."
        )
    return rules


# --- its rules ------------------------------------------------------------------------


def cover_of(target: str) -> str:
    """What a rule covers, in words: a class of action, or a tool with its server."""
    if target in ACTION_WORDS:
        return ACTION_WORDS[target]
    server, name = split_ref(target)
    return f"{name} ({server})" if server else name


def rule_rows(document: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """An agent's own rules, each in words.

    Parameters
    ----------
    document : Mapping
        The agent's spec, as its definition holds it.

    Returns
    -------
    list of dict
        Each ``{action, appliesTo, behaviour, covers, says, means}``.
    """
    rows = []
    for rule in document.get("rules") or []:
        if not isinstance(rule, Mapping):
            continue
        targets, behaviour = targets_of(rule), str(rule.get("behaviour") or "")
        rows.append(
            {
                "action": str(rule.get("action") or ""),
                "appliesTo": targets,
                "behaviour": behaviour,
                "covers": [cover_of(target) for target in targets],
                "says": BEHAVIOUR_SAYS.get(behaviour, behaviour),
                "means": BEHAVIOUR_MEANS.get(behaviour, ""),
            }
        )
    return rows


# --- its levels -----------------------------------------------------------------------


def waiting_words(count: int) -> str:
    """How many of its actions wait for a yes now, in a sentence."""
    if not count:
        return "Nothing waits for a yes now."
    return f"{counted(count, 'action waits', 'actions wait')} for a yes now."


def waiting_of(
    approvals: Sequence[Mapping[str, Any]], spec_id: str, agent_uid: str
) -> List[Mapping[str, Any]]:
    """Keep the approvals of one agent: asked by it, or marked as its own.

    Parameters
    ----------
    approvals : sequence of Mapping
        What waits on the person, as ai-agents lists it.
    spec_id : str
        The id its spec gives it: what its agent is created under.
    agent_uid : str
        Its uid.

    Returns
    -------
    list of Mapping
        Those pending, of this agent.
    """

    def of_agent(one: Mapping[str, Any]) -> bool:
        args = one.get("tool_args")
        args = args if isinstance(args, Mapping) else {}
        return bool(
            (spec_id and spec_id in (one.get("agent_id"), args.get("_app")))
            or args.get("_agentspec_uid") == agent_uid
            # A company's operation to confirm is asked under the agent's uid.
            or (
                one.get("tool_name") == "pap_confirm"
                and one.get("agent_id") == agent_uid
            )
        )

    return [
        one for one in approvals if one.get("status") == "pending" and of_agent(one)
    ]


def change_words(change: Mapping[str, Any]) -> str:
    """A recorded change of its permissions in a line: when, who, what was removed and added."""
    when = str(change.get("at") or "").replace("T", " ")[:16]
    parts = [
        f"{word} {', '.join(f'“{says}”' for says in _strings(change.get(word)))}"
        for word in ("removed", "added")
        if _strings(change.get(word))
    ]
    return f"{when}, {change.get('by') or 'somebody'}: {'; '.join(parts)}."


def level_words(level: Mapping[str, Any]) -> str:
    """A level as a sentence names it: ``acme (organization)``, ``You``."""
    name = str(level.get("name") or level.get("subject") or "")
    if level["scope"] == "personal":
        return name
    return f"{name} ({LEVEL_LABELS[level['scope']].lower()})"


def company_of(rules: Optional[Mapping[str, Any]]) -> Any:
    """The Odoo company a level sets, its name or its id; ``None`` when it sets none."""
    settings = (rules or {}).get("connectionSettings")
    odoo = settings.get("odoo") if isinstance(settings, Mapping) else None
    company = odoo.get("company") if isinstance(odoo, Mapping) else None
    if isinstance(company, str):
        return company.strip() or None
    return company


def company_words(company: Any) -> str:
    """A company as a person reads it: its name, or ``id 3``."""
    said = str(company)
    return f"id {said}" if said.isascii() and said.isdigit() else said


def inherited_company(levels: Sequence[Mapping[str, Any]]) -> Tuple[Any, str]:
    """The company the outermost level that sets one sets, and that level; ``(None, "")`` for none."""
    for level in levels:
        company = company_of(level.get("rules"))
        if company is not None:
            return company, level_words(level)
    return None, ""


def _shield(rules: Mapping[str, Any]) -> Mapping[str, Any]:
    shield = rules.get("shield")
    return shield if isinstance(shield, Mapping) else {}


def _shield_rules(rules: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    found = _shield(rules).get("rules")
    return [rule for rule in found or [] if isinstance(rule, Mapping)]


#: The name ``approvalPolicy`` keeps for every tool that destroys.
DESTROYING = "destructiveHint"
#: The caps beside the credits a day, in the order they are said.
CAP_WORDS: Dict[str, str] = {
    "maxCallsPerMinute": "tool calls a minute",
    "maxConcurrentSandboxes": "sandboxes at once",
    "storageBytes": "bytes of storage",
    "gpuHoursPerMonth": "GPU hours a month",
    "sessionMaxHours": "hours a sign-in lasts",
}
#: What else a level may hold, edited elsewhere: named, so that it is never read as empty.
ALSO_IN_RULES: Dict[str, str] = {
    "allowedClients": "MCP clients",
    "allowedProviders": "model providers",
    "allowedEnvironments": "environments",
    "environments": "custom environments",
    "agentProtocols": "agent protocols",
    "purchasing": "purchasing",
    "skills": "skills",
    "guards": "guards",
}
ALSO_IN_SHIELD: Dict[str, str] = {
    "firewall": "a firewall",
    "rate_limits": "rate limits",
    "aarm": "AARM approvals",
}


def _part(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def asked_tools(rules: Mapping[str, Any]) -> Tuple[List[str], bool]:
    """The tools a level asks about first, and whether it asks before every tool that destroys."""
    approvals = _part(rules.get("approvalPolicy"))
    tools = [
        str(tool)
        for tool, mode in approvals.items()
        if mode == "ask" and tool != DESTROYING
    ]
    return sorted(tools), approvals.get(DESTROYING) == "ask"


def waiting_tools(rules: Mapping[str, Any]) -> List[str]:
    """Those of them it does not switch off as well: a tool that is off is never asked about."""
    denied = set(_strings(rules.get("toolDenylist")))
    return [tool for tool in asked_tools(rules)[0] if tool not in denied]


def caps_of(rules: Mapping[str, Any]) -> List[str]:
    """The caps a level sets beside its credits a day, each in words."""
    return [
        f"{_number(rules[cap])} {words}"
        for cap, words in CAP_WORDS.items()
        if isinstance(rules.get(cap), (int, float))
    ]


def _holds(value: Any) -> bool:
    """Whether a part of a level says anything: not only empty lists; an empty ``allow`` lets nothing through."""
    if value is None or value == "":
        return False
    if isinstance(value, Mapping):
        return isinstance(value.get("allow"), list) or any(
            _holds(one) for one in value.values()
        )
    if isinstance(value, (list, tuple)):
        return any(_holds(one) for one in value)
    return True


def also_set(rules: Mapping[str, Any]) -> List[str]:
    """The other parts a level sets, by name."""
    shield = _shield(rules)
    return [
        *(words for key, words in ALSO_IN_RULES.items() if _holds(rules.get(key))),
        *(words for key, words in ALSO_IN_SHIELD.items() if _holds(shield.get(key))),
    ]


def _limits(rules: Mapping[str, Any]) -> List[Tuple[str, Any, Any]]:
    """The limits in a session a level sets, each with both its thresholds."""
    return [
        (str(name), limit["soft"], limit["hard"])
        for name, limit in _part(_shield(rules).get("limits")).items()
        if isinstance(limit, Mapping)
        and isinstance(limit.get("soft"), (int, float))
        and isinstance(limit.get("hard"), (int, float))
    ]


def _shield_lists(rules: Mapping[str, Any]) -> Dict[str, Any]:
    """What a level's Shield document reaches and admits, and whose credentials run a native agent."""
    shield = _shield(rules)
    harnesses = _part(shield.get("harnesses"))
    return {
        "fetch": _strings(_part(shield.get("network")).get("fetch")),
        "servers": _strings(_part(shield.get("mcp")).get("allow")),
        "admit": _strings(harnesses.get("admit")),
        "credentials": str(harnesses.get("credentials") or ""),
        "inTime": _holds(shield.get("dogwood")),
    }


def only_these(rules: Optional[Mapping[str, Any]]) -> Optional[List[str]]:
    """Return the only tools a level offers, or ``None`` when it offers every tool.

    An empty list restricts nothing at the gateway: it is no restriction.

    Parameters
    ----------
    rules : Mapping or None
        The level's rules, as IAM keeps them.

    Returns
    -------
    list of str or None
        The tools its ``toolAllowlist`` names; ``None`` when it names none.
    """
    listed = (rules or {}).get("toolAllowlist")
    return (
        [str(name) for name in listed] if isinstance(listed, list) and listed else None
    )


def level_facts(rules: Mapping[str, Any]) -> List[str]:
    """The facts of a level, in short phrases: everything it narrows, counted."""
    facts = []
    denied = len(_strings(rules.get("toolDenylist")))
    allowed = len(only_these(rules) or ())
    waiting = len(waiting_tools(rules))
    decided = [rule.get("decision") for rule in _shield_rules(rules)]
    asks, refuses = decided.count("ask"), decided.count("deny")
    if denied:
        facts.append(f"{counted(denied, 'tool', 'tools')} denied")
    if allowed:
        facts.append(f"only {counted(allowed, 'tool', 'tools')} allowed")
    if waiting:
        facts.append(f"{counted(waiting, 'tool', 'tools')} asked first")
    if asked_tools(rules)[1]:
        facts.append("tools that destroy asked first")
    if asks:
        facts.append(f"{counted(asks, 'rule asks', 'rules ask')} first")
    if refuses:
        facts.append(counted(refuses, "rule refuses", "rules refuse"))
    if isinstance(rules.get("maxCreditsPerDay"), (int, float)):
        facts.append(f"{_number(rules['maxCreditsPerDay'])} credits a day")
    facts.extend(caps_of(rules))
    company = company_of(rules)
    if company is not None:
        facts.append(f"Odoo company: {company_words(company)}")
    lists = _shield_lists(rules)
    limits = len(_limits(rules))
    if lists["fetch"]:
        facts.append(
            f"fetches only from {counted(len(lists['fetch']), 'place', 'places')}"
        )
    if lists["servers"]:
        facts.append(
            f"only {counted(len(lists['servers']), 'MCP server', 'MCP servers')}"
        )
    if limits:
        facts.append(f"{counted(limits, 'limit', 'limits')} in a session")
    if lists["admit"]:
        facts.append(
            f"{counted(len(lists['admit']), 'native agent', 'native agents')} admitted"
        )
    if lists["credentials"]:
        facts.append("credentials of native agents")
    if lists["inTime"]:
        facts.append("rules in time")
    also = also_set(rules)
    if also:
        facts.append(f"also sets {', '.join(also)}")
    return facts


def _number(value: Any) -> str:
    """A number as it was written: ``100``, ``2.5``."""
    return str(int(value)) if float(value).is_integer() else str(value)


def limit_words(name: str, soft: Any, hard: Any) -> str:
    """A limit in words: *Calls in a session: warns at 50, stops at 100 calls*."""
    says, unit = LIMIT_WORDS.get(name, (name, ""))
    return f"{says}: warns at {soft}, stops at {hard} {unit}".strip()


def level_detail(rules: Mapping[str, Any]) -> Dict[str, Any]:
    """Say exactly what a level's policy holds.

    Parameters
    ----------
    rules : Mapping
        The level's rules, as IAM keeps them.

    Returns
    -------
    dict
        ``rules`` (each ``name``, ``decides``, ``covers``, ``reason``),
        ``says`` (sentences: its caps, its company, its native agents, and
        what else it sets), ``denied``, ``asked``, ``only`` (``None`` when it
        lists none), ``fetch``, ``servers`` and ``limits``.
    """
    says: List[str] = []
    if isinstance(rules.get("maxCreditsPerDay"), (int, float)):
        says.append(f"At most {_number(rules['maxCreditsPerDay'])} credits a day.")
    says.extend(f"At most {cap}." for cap in caps_of(rules))
    company = company_of(rules)
    if company is not None:
        says.append(f"Works in the Odoo company {company_words(company)}.")
    asked, destroying = asked_tools(rules)
    if destroying:
        says.append(ASKS_DESTROYING)
    lists = _shield_lists(rules)
    if lists["admit"]:
        says.append(f"Native agents admitted: {', '.join(lists['admit'])}.")
    if lists["credentials"]:
        says.append(
            f"Their credentials: {CREDENTIALS_WORDS.get(lists['credentials'], lists['credentials'])}."
        )
    if lists["inTime"]:
        says.append(IN_TIME)
    also = also_set(rules)
    if also:
        says.append(f"It also sets {', '.join(also)}.")
    return {
        "rules": [
            {
                "name": _tidy(str(rule.get("name") or "")),
                "decides": GROUP_WORDS[GROUP_OF_DECISION[str(rule.get("decision"))]][0],
                "decision": str(rule.get("decision")),
                "covers": " · ".join(
                    part
                    for part in (
                        ", ".join(
                            ACTION_WORDS.get(name, name)
                            for name in _strings(rule.get("classes"))
                        ),
                        WHERE_WORDS.get(str(rule.get("where")), ""),
                        ", ".join(_strings(rule.get("paths"))),
                        ", ".join(f"“{one}”" for one in _strings(rule.get("commands"))),
                    )
                    if part
                ),
                "reason": str(rule.get("reason") or "").strip(),
            }
            for rule in _shield_rules(rules)
            if str(rule.get("decision")) in GROUP_OF_DECISION
        ],
        "says": says,
        "denied": _strings(rules.get("toolDenylist")),
        "asked": asked,
        "only": only_these(rules),
        "fetch": lists["fetch"],
        "servers": lists["servers"],
        "limits": [limit_words(*limit) for limit in _limits(rules)],
    }


#: The tools that destroy, as an action it asks first.
USES_DESTROYING = "Use any tool that destroys"
#: Said of a level that asks before every tool that destroys.
ASKS_DESTROYING = "Asks first before every tool that destroys."
#: Said of a level with rules in time, which need the Studio's form.
IN_TIME = "It has rules in time: read them in the Studio."
#: Whose credentials run a native agent a level admits.
CREDENTIALS_WORDS: Dict[str, str] = {
    "account": "The account’s own declared secret",
    "platform": "Datalayer’s key",
    "either": "Either",
}


def level_row(level: Mapping[str, Any]) -> Dict[str, Any]:
    """One level in a line: what it is called, whether it has a policy, and its facts.

    Parameters
    ----------
    level : Mapping
        ``scope``, ``name``, ``rules`` (``None`` for none written), ``hidden``.

    Returns
    -------
    dict
        The same, with ``label``, ``state``, ``stateWord`` and ``says``.
    """
    rules = level.get("rules")
    state = "hidden" if level.get("hidden") else "none" if rules is None else "policy"
    return {
        **level,
        # A person's own level is *You* to them, and a person's to anybody else.
        "label": "Person"
        if level["scope"] == "personal" and level["name"] != "You"
        else LEVEL_LABELS[level["scope"]],
        "state": state,
        "stateWord": STATE_WORDS[state],
        "says": HIDDEN_SAYS
        if state == "hidden"
        else NOTHING_HERE
        if rules is None
        else " · ".join(level_facts(rules)) or NOTHING_YET,
    }


# --- what it does, what it reaches, who decided ----------------------------------------

_LINE_GROUPS: Tuple[Tuple[str, str, str], ...] = (
    (" only when you approve", "asks", ""),
    (" without asking", "alone", ""),
    (f" {IN_ADVANCE}", "alone", IN_ADVANCE),
)


def _group_of_line(line: Line) -> Tuple[str, str]:
    """The behaviour a permission about an action says, and what narrows it."""
    if not line.key.startswith("action:"):
        return "", ""
    for ending, group, note in _LINE_GROUPS:
        if line.says.endswith(ending):
            return group, note
    return "never", ""


def said_by_rules(lines: Sequence[Line], rows: Sequence[Mapping[str, Any]]) -> Set[str]:
    """The permissions about an action that a rule of the same behaviour says already, by key."""
    covered = {
        (GROUP_OF_BEHAVIOUR.get(row["behaviour"], ""), target)
        for row in rows
        for target in row["appliesTo"]
    }
    return {
        line.key
        for line in lines
        if line.key.startswith("action:")
        and (_group_of_line(line)[0], line.key.partition(":")[2]) in covered
    }


def behaviours_of(
    lines: Sequence[Line],
    rows: Sequence[Mapping[str, Any]],
    levels: Sequence[Mapping[str, Any]],
    with_rules: bool = True,
) -> Dict[str, List[Dict[str, str]]]:
    """Gather the actions under each behaviour, each said once.

    Its own rules first, then its permissions, its policies, and what always
    stays with a person.

    Parameters
    ----------
    lines : sequence of Line
        Its permissions.
    rows : sequence of Mapping
        Its own rules (:func:`rule_rows`).
    levels : sequence of Mapping
        Its levels, the outermost first.
    with_rules : bool
        Whether its definition was read: what always stays with a person is said with its rules.

    Returns
    -------
    dict
        By group, each ``{says, phrase, note, from}``.
    """
    groups: Dict[str, List[Dict[str, str]]] = {group: [] for group in GROUPS}
    seen: Set[Tuple[str, str]] = set()

    def add(
        group: str,
        says: str,
        note: str = "",
        by: str = "",
        phrase: str = "",
        counts: bool = False,
    ) -> None:
        words = _tidy(says)
        # A count of tools is a level's own: two may count as many different tools.
        once = f"{words} {by}".lower() if counts else words.lower()
        if words and (group, once) not in seen:
            seen.add((group, once))
            groups[group].append(
                {
                    "says": words,
                    "phrase": phrase or _in_sentence(words),
                    "note": note,
                    "from": by,
                }
            )

    for row in rows:
        group = GROUP_OF_BEHAVIOUR.get(row["behaviour"])
        if group:
            add(
                group,
                row["action"],
                IN_ADVANCE if row["behaviour"] == IF_ASKED else "",
            )
    # What its permissions say of whole kinds of action, beyond its rules: one line a behaviour.
    said = said_by_rules(lines, rows)
    kinds: Dict[Tuple[str, str], List[str]] = {}
    for line in lines:
        group, note = _group_of_line(line)
        if group and line.key not in said:
            kinds.setdefault((group, note), []).append(
                _CLASS_VERBS[line.key.partition(":")[2]]
            )
    for (group, note), verbs in kinds.items():
        phrase = f"{listed(verbs, 'or')} anything{' else' if groups[group] else ''}"
        add(group, phrase[0].upper() + phrase[1:], note, phrase=phrase)
    for line in lines:
        if line.marked:
            add("asks", line.marked, MARKED)
    for level in levels:
        rules = level.get("rules")
        if rules is None:
            continue
        by = OWN_POLICY if level["scope"] == "agent" else level_words(level)
        for rule in _shield_rules(rules):
            group = {"ask": "asks", "deny": "never"}.get(str(rule.get("decision")), "")
            if group and isinstance(rule.get("name"), str):
                add(group, str(rule["name"]), by=by)
        waiting = len(waiting_tools(rules))
        if waiting:
            add("asks", f"Use {waiting} of its tools", by=by, counts=True)
        if asked_tools(rules)[1]:
            add("asks", USES_DESTROYING, by=by)
        denied = len(_strings(rules.get("toolDenylist")))
        if denied:
            off = counted(denied, "tool that is", "tools that are")
            add("never", f"Use {off} switched off", by=by, counts=True)
    if with_rules:
        for says, _, group in ALWAYS_WITH_YOU:
            add(group, says, ALWAYS)
    return groups


def _in_sentence(words: str) -> str:
    """An action inside a sentence: its first letter lowered, unless its first word is a name or an acronym."""
    first = words.split(None, 1)[0]
    return (
        words[0].lower() + words[1:] if re.fullmatch(r"[A-Z][a-z']*", first) else words
    )


_REACH: Dict[str, str] = {
    "connection": "connections",
    "pap": "connections",
    "pact": "connections",
    "commerce": "connections",
    "signed-fetch": "connections",
    "space": "spaces",
    "computer": "computer",
}


def reach_of(
    lines: Sequence[Line], levels: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    """Group what it reaches: connections, Spaces, its computer, and the company it works in.

    Parameters
    ----------
    lines : sequence of Line
        Its permissions.
    levels : sequence of Mapping
        Its levels: the outermost that sets a company decides it.

    Returns
    -------
    dict
        ``connections``, ``spaces`` and ``computer``, each ``{lines, none}``, and ``company``.
    """
    reach: Dict[str, Any] = {
        kind: {"lines": [], "none": ""}
        for kind in ("connections", "spaces", "computer")
    }
    for line in lines:
        kind, _, what = line.key.partition(":")
        if kind == "none":
            reach[_REACH[what]]["none"] = line.says
        elif kind in _REACH:
            reach[_REACH[kind]]["lines"].append(line.says)
    company, by = inherited_company(levels)
    reach["company"] = (
        f"Works in the Odoo company {company_words(company)}, set by {by}" if by else ""
    )
    return reach


def summary_of(
    name: str,
    behaviours: Mapping[str, Sequence[Mapping[str, str]]],
    reach: Optional[Mapping[str, Any]],
    levels: Optional[Sequence[Mapping[str, Any]]],
    rows: Optional[Sequence[Mapping[str, Any]]],
) -> List[str]:
    """Sum an agent's policy up: what it does, what it reaches, who decided; a sentence each.

    Parameters
    ----------
    name : str
        The agent's name.
    behaviours : Mapping
        What :func:`behaviours_of` gathered.
    reach : Mapping or None
        What :func:`reach_of` grouped; ``None`` when its definition was not read.
    levels : sequence of Mapping or None
        Its levels; ``None`` when they were not read.
    rows : sequence of Mapping or None
        Its own rules; ``None`` when its definition was not read.

    Returns
    -------
    list of str
        The sentences, each left out when its source was not read.
    """
    found: List[str] = []
    clauses = [
        f"{before} {behaviours[group][0]['phrase']}{after}"
        for group, before, after in (
            ("alone", "may", " alone"),
            ("asks", "asks you first to", ""),
            ("never", "will never", ""),
        )
        if behaviours[group]
    ]
    if clauses:
        joined = (
            f"{', '.join(clauses[:-1])}, and {clauses[-1]}"
            if len(clauses) > 2
            else " and ".join(clauses)
        )
        found.append(f"{name} {joined}.")
    elif rows is not None:
        found.append(
            f"Nothing is written yet about what {name} does alone. By default it reads, "
            "and anything else waits for you."
        )
    if reach is not None:
        connections = len(reach["connections"]["lines"])
        spaces = len(reach["spaces"]["lines"])
        found.append(
            "It reaches "
            + (
                counted(connections, "connection", "connections")
                if connections
                else "no connection"
            )
            + " and "
            + (counted(spaces, "Space", "Spaces") if spaces else "no Space")
            + ", and "
            + (
                "has a computer of its own."
                if reach["computer"]["lines"]
                else "has no computer."
            )
        )
    if levels is not None:
        who = [
            "a level you cannot read"
            if level.get("hidden")
            else OWN_POLICY
            if level["scope"] == "agent"
            else level_words(level)
            for level in levels
            if level.get("hidden") or level.get("rules") is not None
        ]
        if rows:
            who.append("its own rules")
        found.append(
            f"Decided by {listed(list(dict.fromkeys(who)))}."
            if who
            else "No policy narrows it at any level."
        )
    return found


def as_json(line: Line) -> Dict[str, str]:
    """A permission as the policy's JSON says it."""
    return asdict(line)


__all__ = [
    "Line",
    "NothingToRemove",
    "behaviours_of",
    "company_of",
    "company_words",
    "inherited_company",
    "level_detail",
    "level_facts",
    "level_row",
    "level_words",
    "limit_words",
    "permission_lines",
    "reach_of",
    "rule_rows",
    "said_by_rules",
    "spec_of",
    "summary_of",
    "tool_decisions",
    "without_line",
]
