# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What ``/policy`` changes, as the Studio's Policy page does.

One grammar and one function a change, for ``/policy <change>`` in a chat, the
same line typed in ``agent sessions join``, ``agent permissions policy <agent>
<change>`` and ``agent permissions set --level agent``:

Who changes what is what the servers accept: the draft (permissions and rules)
from the agent's owner and whoever its sharing lets update it, but a connection
its owner lends, taken back by them alone; the agent's own policy from its
owner; an approval in advance from whoever it is asked of.

- **Permissions**: take a line away, one level at a time;
- **its own policy**, the agent's level, which only tightens those above it:
  a tool, only these tools, the Odoo company, the Shield's rules, limits,
  hosts, servers and native agents;
- **Rules**: what it does about an action, and what you approve in advance.

Each is worked out first (:func:`planned`): what is typed is checked before
anything is read, what it needs is read at once, and the change is said on one
line, before and after. It is written only when it is saved
(:attr:`Change.save`), with the version it was read at: one saved meanwhile is
said and never written over.

They are the person's own, at the keyboard: nothing here is a tool an agent is
given. What is not changed here is listed in :data:`IN_THE_STUDIO`.
"""

from __future__ import annotations

import shlex
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from agent_runtimes.agents.store import UPDATERS
from agent_runtimes.commands import policy_model as model
from agent_runtimes.commands.policy_view import (
    DECISION_WORDS,
    IN_A_CHAT,
    PARTS,
    PolicyRefused,
    Readers,
    _link,
    _say,
    _text,
    chain_of,
    destroys,
    read_level,
    read_only_says,
    readers,
    studio_policy_url,
    updater_says,
)

#: Each change, under the section of the page it is on: what is typed, and what it does.
CHANGES: Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...] = (
    (
        model.PERMISSIONS_TITLE,
        (
            (
                "remove <number>",
                "take a permission away, by its number in `permissions`: a connection "
                "or a Space reads only, then goes; an action asks first, then is left to you",
            ),
        ),
    ),
    (
        f"{model.LEVELS_TITLE}, {model.OWN_POLICY}",
        (
            (
                "tool <tool> allow|ask|deny",
                "allow a tool, ask first, or do not offer it",
            ),
            (
                "only on|off",
                "only these tools: on, a tool added later is not offered until you allow it",
            ),
            (
                "company <name or id>|none",
                "the one Odoo company its sessions see and act on",
            ),
            (
                "shield allow|ask|deny <actions> --name <name>",
                "a Shield rule on read, write, send, buy, delete, execute or any; "
                "--where inside|outside, --path, --command, --reason",
            ),
            ("shield remove <name>", "take a Shield rule away"),
            (
                "limit <name> <soft> <hard>|none",
                "past the soft one the next action asks you, past the hard one it is refused: "
                + ", ".join(model.LIMIT_WORDS),
            ),
            ("host add|remove <host>", "the only hosts it fetches from"),
            ("server add|remove <server>", "the only MCP servers it is lent"),
            ("admit add|remove <agent>", "the native agents it admits"),
            (
                "credentials account|platform|either|none",
                "whose credentials run an admitted native agent",
            ),
        ),
    ),
    (
        model.RULES_TITLE,
        (
            (
                "rule <number or action> allow|if-asked|ask|deny",
                "what it does about one of its rules, by its number in `rules`, or about "
                "send, buy, delete, publish, write or read; --words names the rule",
            ),
            (
                "rule <number or action> unset",
                "take the rule away: its default decides again",
            ),
            (
                "approve <action> --until <day> --words <words>",
                "approve in advance what a rule that says Do it if I asked does; --to whom",
            ),
            ("withdraw <uid>", "withdraw what you approved in advance: it asks again"),
        ),
    ),
)

#: The first word of each change.
VERBS: Tuple[str, ...] = tuple(
    dict.fromkeys(usage.split()[0] for _, changes in CHANGES for usage, _ in changes)
)

#: What is left to the Studio: it needs a form.
IN_THE_STUDIO = (
    "Rules in time (Dogwood) are written in the Studio: a rule decided over what the "
    "session already did needs its form."
)

SAVED = (
    "Saved: the new version is in force on the next model request of every running "
    "agent, within seconds."
)
CONFLICT = "Somebody saved another version while you edited. Read it again and reapply your change."
NEVER_LOOSENED = "A level above can be tightened here, never loosened."
TOOLS_EMPTY = (
    "Only these tools is on and no tool is offered: allow one, or turn it off."
)
NOTHING_CHANGED = "Nothing was changed."

#: The classes of action a Shield rule names.
SHIELD_CLASSES: Tuple[str, ...] = ("read", "write", "send", "buy", "delete", "execute")
_STRICTNESS: Dict[str, int] = {"allow": 0, "ask": 1, "deny": 2}


@dataclass(frozen=True)
class Change:
    """A change worked out and not written: what it changes on one line, and what writes it."""

    #: The agent's name.
    agent: str
    #: Before → after, one line.
    says: str
    #: When it is in force: at once, or once the version it saves is deployed.
    kept: str
    #: Writes it, and answers what is said then; `PolicyRefused` when it is not.
    save: Callable[[], str]


@dataclass(frozen=True)
class Asked:
    """What follows ``/policy``: a part to read, a change to make, or the help."""

    part: str = ""
    only: str = ""
    whole: bool = False
    #: The words of a change; empty for a reading.
    change: Tuple[str, ...] = ()
    yes: bool = False
    help: bool = False


def asked_of(argv: str) -> Asked:
    """Read what follows ``/policy``.

    Parameters
    ----------
    argv : str
        What was typed after the command's name, its quotes as a shell reads them.

    Returns
    -------
    Asked
        The part read, or the change.

    Raises
    ------
    PolicyRefused
        It is neither, or a quote is not closed.
    """
    try:
        words = shlex.split(argv)
    except ValueError:
        # An apostrophe in plain words is not a quote: `/policy rule send ask --words don't`.
        raise PolicyRefused(
            "A quote is not closed: close it, or leave it out."
        ) from None
    return asked_words(words)


def asked_words(words: Sequence[str]) -> Asked:
    """Read the words that follow ``/policy``, or ``agent permissions policy <agent>``.

    Parameters
    ----------
    words : sequence of str
        The words, unquoted.

    Returns
    -------
    Asked
        The part read, or the change.

    Raises
    ------
    PolicyRefused
        The first word names no part and no change.
    """
    yes = any(word in ("--yes", "-y") for word in words)
    said = [word for word in words if word not in ("--yes", "-y")]
    if not said:
        return Asked(yes=yes)
    if said[0] == "help":
        return Asked(help=True)
    if said[0] in VERBS:
        return Asked(change=tuple(said), yes=yes)
    whole = said[0] == "all"
    rest = said[1:] if whole else said
    if not rest:
        return Asked(whole=whole)
    part, only = rest[0], " ".join(rest[1:])
    if part not in PARTS:
        raise PolicyRefused(
            f"A policy's parts are {', '.join(PARTS)} or all, and it is changed with "
            f"{', '.join(VERBS)}, not {part!r}: `{IN_A_CHAT} help` says each."
        )
    if only and part != "tools":
        raise PolicyRefused(f"`{part}` takes nothing else.")
    return Asked(part=part, only=only, whole=whole)


def draw_help(out: Any, ask: str = IN_A_CHAT, agent_uid: str = "") -> None:
    """Draw what reads a policy and what changes it, under the sections of the page.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    ask : str
        What is typed before each.
    agent_uid : str
        The agent, for its page in the Studio.
    """
    _say(out, "Read", "bold")
    for usage, says in (
        ("", "the whole at a glance"),
        ("|".join(part for part in PARTS if part != "tools"), "one part, exactly"),
        ("tools [server]", "each tool's decision, and the level that decided"),
        ("all [part]", "nothing left out"),
    ):
        _text(out, [(f"{ask} {usage}".rstrip(), ""), (f"  {says}", "dim")], 2, 6)
    for title, changes in CHANGES:
        _say(out, title, "bold")
        for usage, says in changes:
            _text(out, [(f"{ask} {usage}", ""), (f"  {says}", "dim")], 2, 6)
    _text(
        out,
        [
            (
                "Its owner changes all of it; whoever they let update the agent changes its "
                "rules and its permissions. What you approve in advance is yours. Each change is shown, before and after, and "
                "asked first (--yes answers).",
                "dim",
            )
        ],
    )
    _text(out, [(IN_THE_STUDIO, "dim")])
    if agent_uid:
        _link(out, studio_policy_url(agent_uid))


# --- what is typed --------------------------------------------------------------------


def _options(
    words: Sequence[str], allowed: Sequence[str]
) -> Tuple[List[str], Dict[str, List[str]]]:
    """Part the words from the options; a value takes every word up to the next option."""
    plain: List[str] = []
    found: Dict[str, List[str]] = {}
    at = ""
    for word in words:
        if word.startswith("--"):
            name, given, value = word[2:].partition("=")
            if name not in allowed:
                raise PolicyRefused(
                    f"--{name} is not an option here"
                    + (
                        f": {', '.join(f'--{one}' for one in allowed)}."
                        if allowed
                        else "."
                    )
                )
            at = name
            found.setdefault(name, []).append(value if given else "")
        elif at:
            found[at][-1] = f"{found[at][-1]} {word}".strip()
        else:
            plain.append(word)
    for name, values in found.items():
        if not all(values):
            raise PolicyRefused(f"Say it after --{name}.")
    return plain, found


def _usage(verb: str) -> PolicyRefused:
    """The refusal of a change that is not said whole: how it is typed."""
    usages = [
        f"`{IN_A_CHAT} {usage}`"
        for _, changes in CHANGES
        for usage, _ in changes
        if usage.split()[0] == verb
    ]
    return PolicyRefused(f"Type {' or '.join(usages)}.")


# --- reading what a change needs ------------------------------------------------------


@dataclass(frozen=True)
class _Level:
    """The agent's own level as it was read, with those above it and, when asked, the tools."""

    uid: str
    name: str
    rules: Dict[str, Any]
    version: int
    above: Tuple[Mapping[str, Any], ...]
    tools: Tuple[Mapping[str, Any], ...]
    #: Why some tools are not among them.
    tools_unlisted: str = ""


def _own_level(
    uid: str, read: Readers, *, above: bool = False, tools: bool = False
) -> _Level:
    """Read the agent and its own level, the levels above and the tools when needed: at once."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        asked = pool.submit(read.agent, uid)
        own = pool.submit(read.layer, "agent", uid)
        listed = pool.submit(read.inventory) if tools else None
        agent = {**asked.result()}
        agent["uid"] = str(agent.get("uid") or uid)
        name = str(agent.get("name") or uid)
        if agent.get("access") != "owner":
            # IAM takes an agent's own level from its owner alone.
            raise PolicyRefused(
                updater_says(name)
                if agent.get("access") in UPDATERS
                else read_only_says(name)
            )
        over = (
            [
                pool.submit(read_level, read.layer, level)
                for level in chain_of(agent)[:-1]
            ]
            if above
            else []
        )
        rules, version, refusal = own.result()
        if rules is None:
            raise PolicyRefused(f"IAM refused: {refusal}.")
        inventory = listed.result() if listed else {}
        return _Level(
            uid,
            name,
            dict(rules),
            version,
            tuple(level.result() for level in over),
            tuple(
                item
                for item in inventory.get("items") or []
                if isinstance(item, Mapping)
            ),
            str(inventory.get("sourcesError") or ""),
        )


def write_level(uid: str, rules: Mapping[str, Any], version: int) -> int:
    """Write the agent's own level over the version it was read at.

    Parameters
    ----------
    uid : str
        The agent's uid.
    rules : Mapping
        Its whole level from now.
    version : int
        The version read, ``0`` when none was written.

    Returns
    -------
    int
        The new version.

    Raises
    ------
    PolicyRefused
        Somebody saved another meanwhile, or IAM's sentence.
    """
    from agent_shield.saas.layers import (
        AGENT,
        LayerRefused,
        Layers,
        LayersUnavailable,
        Subject,
    )

    from agent_runtimes.agent.launch import NotSignedIn, make_client

    try:
        client, token = make_client()
        layers = Layers(str(client.urls.iam_url), str(token))
        # A first version is held to there being none: no version is -1.
        return int(
            layers.write(Subject(AGENT, uid), dict(rules), replaces=version or -1)
        )
    except NotSignedIn as error:
        raise PolicyRefused(f"{error} Sign in with `datalayer sign in`.") from None
    except LayerRefused as refused:
        raise PolicyRefused(f"Not saved: {refused}.") from None
    except LayersUnavailable as refused:
        if refused.status == 409:
            raise PolicyRefused(CONFLICT) from None
        raise PolicyRefused(f"IAM refused: {refused}.") from None


def _level_change(level: _Level, rules: Mapping[str, Any], says: str) -> Change:
    after, held = (
        {key: value for key, value in of.items() if value not in (None, {}, [])}
        for of in (rules, level.rules)
    )
    if after == held:
        raise PolicyRefused(f"Nothing to change: {says.rpartition(' → ')[0]} already.")

    def save() -> str:
        write_level(level.uid, after, level.version)
        return SAVED

    return Change(level.name, says, model.KEPT_OWN.format(name=level.name), save)


# --- its own policy: the tools and the company ------------------------------------------


def tool_choice(
    rules: Optional[Mapping[str, Any]], tool: str, destructive: bool = False
) -> str:
    """What one level itself says of a tool: ``allow``, ``ask`` or ``deny``; unnamed, it is allowed."""
    from agent_shield.policy.tools import layer_says

    held = rules or {}
    listed = model.only_these(held)
    if listed is not None and tool not in listed:
        return "deny"
    said = layer_says(tool, held, layer="level", destructive=destructive)
    return said.decision if said else "allow"


def said_above(
    above: Sequence[Mapping[str, Any]], tool: str, destructive: bool = False
) -> Tuple[str, str]:
    """The strictest word of the levels above on a tool, and the first that said it."""
    found, by = "allow", ""
    for level in above:
        choice = tool_choice(level.get("rules"), tool, destructive)
        if _STRICTNESS[choice] > _STRICTNESS[found]:
            found, by = choice, model.level_words(level)
    return found, by


def with_tool_choice(
    rules: Mapping[str, Any], tool: str, choice: str, destructive: bool = False
) -> Dict[str, Any]:
    """Give a level's rules with one tool's word, and nothing else changed.

    Parameters
    ----------
    rules : Mapping
        The level's rules.
    tool : str
        The tool.
    choice : str
        ``allow``, ``ask``, ``deny``, or ``inherit`` to take the level's word back.
    destructive : bool
        Whether the tool says it destroys.

    Returns
    -------
    dict
        The rules to save.
    """
    from agent_shield.policy.tools import edited_rules

    listed = model.only_these(rules)
    others = [name for name in listed or () if name != tool]
    # Its own words cleared first: what it says next is said once.
    cleared = edited_rules(rules, tool, "inherit")
    if choice == "inherit":
        return cleared
    if choice == "deny":
        if listed is not None:
            return {**cleared, "toolAllowlist": others}
        return edited_rules(cleared, tool, "deny")
    offered = (
        {**cleared, "toolAllowlist": sorted([*others, tool])}
        if listed is not None
        else cleared
    )
    # *Allow* is the absence of a word, unless the level asks before every tool that destroys.
    if tool_choice(offered, tool, destructive) == choice:
        return offered
    return edited_rules(offered, tool, choice)


def _still_restricted(rules: Mapping[str, Any]) -> None:
    """Refuse an edit that leaves no tool in the list: the gateway would offer every one."""
    if model.only_these(rules) is None:
        raise PolicyRefused(TOOLS_EMPTY)


def _tool(uid: str, words: Sequence[str], read: Readers) -> Change:
    """One tool allowed, asked first or not offered at the agent's own level."""
    plain, _ = _options(words, ())
    if len(plain) != 2 or plain[1] not in (*DECISION_WORDS, "inherit"):
        raise _usage("tool")
    tool, choice = plain
    level = _own_level(uid, read, above=True, tools=True)
    item = next((one for one in level.tools if one.get("name") == tool), None)
    before = tool_choice(level.rules, tool)
    if item is None and before == "allow":
        raise PolicyRefused(
            f"You reach no tool {tool!r} at the gateway: `{IN_A_CHAT} tools` lists them."
        )
    destructive = destroys(item or {})
    before = tool_choice(level.rules, tool, destructive)
    over, by = said_above(level.above, tool, destructive)
    if choice != "inherit" and _STRICTNESS[choice] < _STRICTNESS[over]:
        said = "Asked first" if over == "ask" else "Not offered"
        raise PolicyRefused(f"{tool}: {said} by {by}. {NEVER_LOOSENED}")
    after = with_tool_choice(level.rules, tool, choice, destructive)
    if model.only_these(level.rules) is not None:
        _still_restricted(after)
    now = tool_choice(after, tool, destructive)
    return _level_change(
        level, after, f"{tool}: {DECISION_WORDS[before]} → {DECISION_WORDS[now]}"
    )


def _only(uid: str, words: Sequence[str], read: Readers) -> Change:
    """Only the tools offered now, or every tool again."""
    if len(words) != 1 or words[0] not in ("on", "off"):
        raise _usage("only")
    on = words[0] == "on"
    level = _own_level(uid, read, above=on, tools=on)
    was = model.only_these(level.rules) is not None
    rest = {key: said for key, said in level.rules.items() if key != "toolAllowlist"}
    before = "On" if was else "Off"
    if on == was:
        raise PolicyRefused(f"Nothing to change: Only these tools: {before} already.")
    if not on:
        return _level_change(
            level,
            rest,
            "Only these tools: On → Off: a tool added later is offered.",
        )
    if level.tools_unlisted:
        raise PolicyRefused(
            f"Not every tool could be listed ({level.tools_unlisted}), and a tool left "
            "out would no longer be offered: try again."
        )
    offered = sorted(
        {
            str(item["name"])
            for item in level.tools
            if tool_choice(rest, str(item["name"]), destroys(item)) != "deny"
            and said_above(level.above, str(item["name"]), destroys(item))[0] != "deny"
        }
    )
    after = {**rest, "toolAllowlist": offered}
    _still_restricted(after)
    return _level_change(
        level,
        after,
        f"Only these tools: Off → On, with the {model.counted(len(offered), 'tool', 'tools')} "
        "offered now: a tool added later is not offered until you allow it here.",
    )


def with_company(rules: Mapping[str, Any], company: Any) -> Dict[str, Any]:
    """Give a level's rules with their Odoo company set, or left out (``None``); every other kept."""
    after = {key: said for key, said in rules.items() if key != "connectionSettings"}
    settings = {
        str(server): dict(said)
        for server, said in (rules.get("connectionSettings") or {}).items()
    }
    odoo = settings.pop("odoo", {})
    odoo.pop("company", None)
    if company is not None:
        odoo["company"] = company
    if odoo:
        settings["odoo"] = odoo
    return {**after, "connectionSettings": settings} if settings else after


def _company(uid: str, words: Sequence[str], read: Readers) -> Change:
    """The one Odoo company its sessions work in, or none."""
    from agent_shield.policy.connections import (
        SETTING_MAX,
        is_setting_id,
        same_setting,
    )

    typed = " ".join(words).strip()
    if not typed:
        raise _usage("company")
    company: Any = None if typed == "none" else typed
    if is_setting_id(typed):
        company = int(typed)
        if company < 1:
            raise PolicyRefused("A company id is a positive number.")
    elif len(typed) > SETTING_MAX:
        raise PolicyRefused(f"A company name is {SETTING_MAX} characters at most.")
    level = _own_level(uid, read, above=company is not None)
    inherited, by = model.inherited_company(level.above)
    if inherited is not None and not same_setting(company, inherited):
        raise PolicyRefused(
            f"This level names another company than {model.company_words(inherited)}, set "
            f"by {by}: name the same one, or none."
        )
    held = model.company_of(level.rules)

    def said(one: Any) -> str:
        return "Not set" if one is None else model.company_words(one)

    return _level_change(
        level,
        with_company(level.rules, company),
        f"Odoo company: {said(held)} → {said(company)}",
    )


# --- its own policy: the Shield's document ----------------------------------------------


def with_shield(
    rules: Mapping[str, Any], section: str, value: Any, key: str = ""
) -> Dict[str, Any]:
    """Give a level's rules with one section of its Shield document, or one key of it, changed.

    Everything else the document says is kept as written: its rules in time,
    what needs an authorizer, its expiry. What is empty is left out, and a
    document that says nothing any more goes.

    Parameters
    ----------
    rules : Mapping
        The level's rules.
    section : str
        ``rules``, ``limits``, ``network``, ``mcp`` or ``harnesses``.
    value : Any
        What it holds from now.
    key : str
        The key of the section that holds it, when it is one.

    Returns
    -------
    dict
        The rules to save.
    """
    from agent_shield.saas.layers import AGENT, SHIELD_SCOPE

    document = dict(rules.get("shield") or {})
    held = dict(document.get(section) or {}) if key else {}
    if key:
        held[key] = value
        value = {name: said for name, said in held.items() if said}
    document[section] = value
    document["scope"] = SHIELD_SCOPE[AGENT]
    document = {name: said for name, said in document.items() if said}
    after = {name: said for name, said in rules.items() if name != "shield"}
    return after if set(document) == {"scope"} else {**after, "shield": document}


def _shield(uid: str, words: Sequence[str], read: Readers) -> Change:
    """A Shield rule written, replaced by its name, or taken away."""
    plain, options = _options(words, ("name", "where", "path", "command", "reason"))
    if len(plain) >= 2 and plain[0] == "remove" and not options:
        name = " ".join(plain[1:])
        level = _own_level(uid, read)
        held = list((level.rules.get("shield") or {}).get("rules") or [])
        kept = [rule for rule in held if str(rule.get("name")) != name]
        if len(kept) == len(held):
            known = ", ".join(f"“{rule.get('name')}”" for rule in held)
            raise PolicyRefused(
                f"Its own policy has no rule “{name}”"
                + (f": it has {known}." if known else ".")
            )
        gone = next(rule for rule in held if rule not in kept)
        return _level_change(
            level,
            with_shield(level.rules, "rules", kept),
            f"Shield rule “{name}”: {_rule_words(gone)} → removed",
        )
    if len(plain) < 2 or plain[0] not in _STRICTNESS:
        raise _usage("shield")
    decision = plain[0]
    classes = [one for word in plain[1:] for one in word.lower().split(",") if one]
    if classes == ["any"]:
        classes = []
    for one in classes:
        if one not in SHIELD_CLASSES:
            raise PolicyRefused(
                f"A Shield rule is on {', '.join(SHIELD_CLASSES)} or any, not {one!r}."
            )
    name = options.get("name", [""])[-1].strip()
    if not name:
        raise PolicyRefused("The rule has no name: --name <name>.")
    where = options.get("where", [""])[-1]
    if where not in ("", "any", "inside", "outside"):
        raise PolicyRefused(
            f"Rule “{name}” applies nowhere: --where inside or outside."
        )
    rule: Dict[str, Any] = {"name": name, "decision": decision}
    if classes:
        rule["classes"] = list(dict.fromkeys(classes))
    if where not in ("", "any"):
        rule["where"] = where
    for option, field in (("path", "paths"), ("command", "commands")):
        if options.get(option):
            rule[field] = options[option]
    if options.get("reason"):
        rule["reason"] = options["reason"][-1]
    level = _own_level(uid, read)
    held = [dict(one) for one in (level.rules.get("shield") or {}).get("rules") or []]
    at = next((at for at, one in enumerate(held) if one.get("name") == name), None)
    before = "none" if at is None else _rule_words(held[at])
    if at is None:
        held.append(rule)
    else:
        held[at] = rule
    return _level_change(
        level,
        with_shield(level.rules, "rules", held),
        f"Shield rule “{name}”: {before} → {_rule_words(rule)}",
    )


def _rule_words(rule: Mapping[str, Any]) -> str:
    """A Shield rule in words: *Asks you first (Send, Delete · outside the workspace)*."""
    detail = model.level_detail({"shield": {"rules": [rule]}})["rules"][0]
    return f"{detail['decides']} ({detail['covers'] or 'any action'})"


def _limit(uid: str, words: Sequence[str], read: Readers) -> Change:
    """One limit of a session, its two thresholds or none."""
    if len(words) not in (2, 3):
        raise _usage("limit")
    name = words[0]
    if name not in model.LIMIT_WORDS:
        raise PolicyRefused(
            f"A limit is one of {', '.join(model.LIMIT_WORDS)}, not {name!r}."
        )
    says, unit = model.LIMIT_WORDS[name]
    threshold: Optional[Dict[str, int]] = None
    if list(words[1:]) != ["none"]:
        if len(words) != 3 or not all(
            word.isascii() and word.isdigit() for word in words[1:]
        ):
            raise PolicyRefused(
                f"{says} needs a soft and a hard threshold, whole numbers of {unit}."
            )
        soft, hard = int(words[1]), int(words[2])
        if hard < soft:
            raise PolicyRefused(
                f"{says}: the hard threshold ({hard}) is below the soft one ({soft})."
            )
        threshold = {"soft": soft, "hard": hard}
    level = _own_level(uid, read)
    held = ((level.rules.get("shield") or {}).get("limits") or {}).get(name)

    def said(one: Any) -> str:
        return (
            f"warns at {one['soft']}, stops at {one['hard']} {unit}"
            if one
            else "no limit"
        )

    return _level_change(
        level,
        with_shield(level.rules, "limits", threshold, name),
        f"{says}: {said(held)} → {said(threshold)}",
    )


#: The lists of the Shield's document: where each is held, and what it is called.
_LISTS: Dict[str, Tuple[str, str, str]] = {
    "host": ("network", "fetch", "Fetches only from"),
    "server": ("mcp", "allow", "Only these MCP servers"),
    "admit": ("harnesses", "admit", "Native agents admitted"),
}


def _checked_harnesses(named: Sequence[str]) -> None:
    """A native agent is admitted by its id in the catalogue, as the Studio lists them."""
    from agent_runtimes.specs.harnesses import list_harnesses

    known = sorted(harness.id for harness in list_harnesses())
    for one in named:
        if one not in known:
            raise PolicyRefused(
                f"There is no native agent {one!r}: one of {', '.join(known)}."
            )


def _listed(verb: str) -> Callable[[str, Sequence[str], Readers], Change]:
    section, key, title = _LISTS[verb]

    def change(uid: str, words: Sequence[str], read: Readers) -> Change:
        if len(words) < 2 or words[0] not in ("add", "remove"):
            raise _usage(verb)
        named = list(dict.fromkeys(words[1:]))
        level = _own_level(uid, read)
        held = list(
            ((level.rules.get("shield") or {}).get(section) or {}).get(key) or []
        )
        if words[0] == "add":
            if verb == "admit":
                _checked_harnesses(named)
            after = [*held, *(one for one in named if one not in held)]
        else:
            for one in named:
                if one not in held:
                    raise PolicyRefused(f"{title}: {one} is not among them.")
            after = [one for one in held if one not in named]
        return _level_change(
            level,
            with_shield(level.rules, section, after, key),
            f"{title}: {', '.join(held) or 'not set'} → {', '.join(after) or 'not set'}",
        )

    return change


def _credentials(uid: str, words: Sequence[str], read: Readers) -> Change:
    """Whose credentials run an admitted native agent."""
    if len(words) != 1 or words[0] not in (*model.CREDENTIALS_WORDS, "none"):
        raise _usage("credentials")
    level = _own_level(uid, read)
    held = ((level.rules.get("shield") or {}).get("harnesses") or {}).get("credentials")
    wanted = None if words[0] == "none" else words[0]

    def said(one: Any) -> str:
        return model.CREDENTIALS_WORDS.get(str(one), "not set")

    return _level_change(
        level,
        with_shield(level.rules, "harnesses", wanted, "credentials"),
        f"Credentials of a native agent: {said(held)} → {said(wanted)}",
    )


# --- its permissions and its rules ------------------------------------------------------


def _store() -> Any:
    from agent_runtimes.commands import policy_rules

    return policy_rules._agent_store()


def _spec_change(
    uid: str,
    edit: Callable[[Dict[str, Any], Any], Dict[str, Any]],
    says: Callable[[Any], str],
) -> Change:
    """A change of the agent's draft, by its owner or an updater, said once it is worked out."""
    from agent_runtimes.commands.policy_rules import (
        RulesRefused,
        saved_words,
        spec_change,
    )

    def updated(spec: Dict[str, Any], item: Any) -> Dict[str, Any]:
        if not item.updates:
            raise PolicyRefused(read_only_says(item.name))
        return edit(spec, item)

    try:
        planned_change = spec_change(_store(), uid, updated)
    except RulesRefused as refused:
        raise PolicyRefused(str(refused)) from None
    if planned_change.after == planned_change.before:
        raise PolicyRefused("Nothing to change: it says so already.")

    def save() -> str:
        try:
            return saved_words(uid, planned_change.save())
        except RulesRefused as refused:
            raise PolicyRefused(str(refused)) from None

    return Change(
        planned_change.agent.name, says(planned_change), model.KEPT_DRAFT, save
    )


def _remove(uid: str, words: Sequence[str], read: Readers) -> Change:
    """A permission taken away, one level at a time, by its number."""
    from agent_runtimes.commands.policy_rules import (
        RulesRefused,
        with_new_rule,
        with_rule_at,
    )

    if len(words) != 1 or not words[0].isdigit():
        raise _usage("remove")
    number = int(words[0])
    found: List[model.Line] = []

    def edit(spec: Dict[str, Any], item: Any) -> Dict[str, Any]:
        spaces: Mapping[str, str] = {}
        if (spec.get("permissions") or {}).get("spaces"):
            spaces = read.spaces()
        lines = model.permission_lines(spec, item.model.get("state"), spaces)
        if not 1 <= number <= len(lines):
            raise PolicyRefused(
                f"It has no permission {number}: `{IN_A_CHAT} permissions` numbers them."
            )
        found.append(lines[number - 1])
        if found[0].lent and not item.owned:
            raise PolicyRefused(
                f"“{found[0].says}”: its owner lends it this connection, and takes it back alone."
            )
        try:
            return model.without_line(spec, found[0], with_rule_at, with_new_rule)
        except (model.NothingToRemove, RulesRefused) as refused:
            raise PolicyRefused(str(refused)) from None

    return _spec_change(uid, edit, lambda _: f"“{found[0].says}” → {found[0].removes}")


def _rule(uid: str, words: Sequence[str], read: Readers) -> Change:
    """A rule's behaviour or words changed, by its number or its action, or the rule taken away."""
    from agent_runtimes.commands.policy_rules import (
        AGENT_DECISIONS,
        RULE_ACTIONS,
        RulesRefused,
        _spec_with_rules,
        rules_with,
        rules_without,
        with_rule_at,
    )

    plain, options = _options(words, ("words",))
    named = options.get("words", [""])[-1].strip()
    target = plain[0].lower() if plain else ""
    numbered = target.isdigit()
    decision = plain[1] if len(plain) > 1 else ""
    renames = numbered and named and not decision
    if len(plain) > 2 or not (renames or decision in (*AGENT_DECISIONS, "unset")):
        raise _usage("rule")
    if not numbered and target not in RULE_ACTIONS:
        raise PolicyRefused(
            f"A rule is one of its own by its number, or on {', '.join(RULE_ACTIONS)}, "
            f"not {plain[0]!r}. One on a tool: `agent permissions rules set <tool>`."
        )

    def at_number(rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        at = int(target) - 1
        if not 0 <= at < len(rules):
            raise PolicyRefused(f"There is no rule {target}.")
        if decision == "unset":
            return [rule for place, rule in enumerate(rules) if place != at]
        after = [dict(rule) for rule in rules]
        if named:
            after[at]["action"] = named
        if not decision:
            return after
        return with_rule_at(after, at, AGENT_DECISIONS[decision])

    def edit(spec: Dict[str, Any], _: Any) -> Dict[str, Any]:
        rules = [dict(rule) for rule in spec.get("rules") or []]
        try:
            if numbered:
                changed = at_number(rules)
            elif decision == "unset":
                changed = rules_without(rules, target)
            else:
                changed = rules_with(rules, target, AGENT_DECISIONS[decision], named)
        except RulesRefused as refused:
            raise PolicyRefused(str(refused)) from None
        return _spec_with_rules(spec, changed)

    def says(change: Any) -> str:
        before, after = (model.rule_rows(of) for of in (change.before, change.after))

        def row_words(row: Mapping[str, Any]) -> str:
            return f"“{row['action']}”: {row['says']}"

        was: Optional[Mapping[str, Any]]
        now: Optional[Mapping[str, Any]]
        if numbered:
            was = before[int(target) - 1]
            now = None if decision == "unset" else after[int(target) - 1]
        else:
            was, now = (
                next((row for row in rows if target in row["appliesTo"]), None)
                for rows in (before, after)
            )
        none = "no rule of its own, its default decides"
        return (
            f"{row_words(was) if was else f'{model.cover_of(target)}: {none}'} → "
            f"{row_words(now) if now else none}"
        )

    return _spec_change(uid, edit, says)


def _approve(uid: str, words: Sequence[str], read: Readers) -> Change:
    """An action approved in advance, by whoever types it, for themselves."""
    from agent_runtimes.commands.policy_grants import (
        GrantsRefused,
        _approvals,
        approval_line,
        checked_approval,
    )

    plain, options = _options(words, ("until", "words", "to"))
    if len(plain) != 1:
        raise _usage("approve")
    try:
        wanted = checked_approval(
            plain[0],
            options.get("to", []),
            options.get("until", [""])[-1],
            options.get("words", [""])[-1],
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            asked = pool.submit(read.agent, uid)
            held = pool.submit(read.definition, uid)
            agent, spec = asked.result(), held.result().get("spec")
        wanted.for_agent(uid, spec)
    except GrantsRefused as refused:
        raise PolicyRefused(str(refused)) from None

    def save() -> str:
        try:
            given = _approvals().give(
                uid, wanted.action, wanted.to, wanted.until, wanted.words
            )
        except GrantsRefused as refused:
            raise PolicyRefused(str(refused)) from None
        return f"Approved in advance: {approval_line(given)} ({given.get('uid')})."

    line = approval_line(
        {"action": wanted.action, "to": wanted.to, "until": wanted.until}
    )
    return Change(
        str(agent.get("name") or uid),
        f"asks you each time → {line}, without asking",
        model.KEPT_IN_ADVANCE.format(name=agent.get("name") or uid),
        save,
    )


def _withdraw(uid: str, words: Sequence[str], read: Readers) -> Change:
    """What the person approved in advance withdrawn."""
    from agent_runtimes.commands.policy_grants import (
        GrantsRefused,
        _approvals,
        approval_line,
    )

    if len(words) != 1:
        raise _usage("withdraw")
    with ThreadPoolExecutor(max_workers=2) as pool:
        asked = pool.submit(read.agent, uid)
        given = pool.submit(read.approvals, uid)
        agent, approvals = asked.result(), given.result()
    one = next(
        (item for item in approvals if str(item.get("uid")) == words[0]),
        None,
    )
    if one is None or one.get("state") != "standing":
        raise PolicyRefused(
            f"Nothing you approved in advance stands as {words[0]!r}: `{IN_A_CHAT} rules` lists them."
        )

    def save() -> str:
        try:
            gone = _approvals().withdraw(words[0])
        except GrantsRefused as refused:
            raise PolicyRefused(str(refused)) from None
        return f"Withdrawn: {approval_line(gone)}. From now, it asks you again."

    return Change(
        str(agent.get("name") or uid),
        f"{approval_line(one)}, without asking → asks you each time",
        model.KEPT_IN_ADVANCE.format(name=agent.get("name") or uid),
        save,
    )


_PLANS: Dict[str, Callable[[str, Sequence[str], Readers], Change]] = {
    "remove": _remove,
    "tool": _tool,
    "only": _only,
    "company": _company,
    "shield": _shield,
    "limit": _limit,
    "host": _listed("host"),
    "server": _listed("server"),
    "admit": _listed("admit"),
    "credentials": _credentials,
    "rule": _rule,
    "approve": _approve,
    "withdraw": _withdraw,
}


def planned(
    agent_uid: str, words: Sequence[str], read: Optional[Readers] = None
) -> Change:
    """Work out a change of an agent's policy; nothing is written until it is saved.

    Parameters
    ----------
    agent_uid : str
        The agent's uid.
    words : sequence of str
        The change, as it follows ``/policy``: one of :data:`VERBS`, then its words.
    read : Readers or None
        What reads the policy; Datalayer with the person's sign-in when unsaid.

    Returns
    -------
    Change
        What it changes on one line, and what writes it.

    Raises
    ------
    PolicyRefused
        It is not theirs to change, it loosens a level above, it changes
        nothing, or it is not said whole.
    """
    return _PLANS[words[0]](agent_uid, words[1:], read or readers())


__all__ = [
    "Asked",
    "CHANGES",
    "CONFLICT",
    "Change",
    "IN_THE_STUDIO",
    "NOTHING_CHANGED",
    "SAVED",
    "VERBS",
    "asked_of",
    "asked_words",
    "draw_help",
    "planned",
    "said_above",
    "tool_choice",
    "with_company",
    "with_shield",
    "with_tool_choice",
    "write_level",
]
