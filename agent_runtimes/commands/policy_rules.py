# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's own rules, and the rules of one running session: `agent permissions rules …`.

Two places hold rules, and the verbs name which one they act on:

- **the agent's own rules** (its spec's ``rules``), named by the agent's uid.
  They are read and saved the way the Studio's Rules card does: the agent's
  draft definition (``GET|PUT /api/runtimes/v1/agents/{uid}/definition``), its
  spec and the text it was written as changed together, the save naming the
  draft it read so one saved meanwhile is never written over. A saved draft is
  the next version: what is deployed keeps the version it has until the agent
  is deployed again.
- **the rules of one running session**, named by ``--session ADDRESS``. They
  are the runtime's (``GET|POST …/sessions/{uid}/rules``, ``DELETE
  …/rules/{name}``): in force at once, kept with the session, and they may
  only tighten what the organization's policy says.

Who may is decided where the rules are kept: an agent's draft is its owner's,
a session's rules are whoever the runtime lets act on it. Every refusal is the
service's sentence, and the command exits 1 on it.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import typer
import yaml
from typer.core import TyperGroup

from agent_runtimes.agents.rules import (
    ASK_FIRST,
    DEFAULT_BEHAVIOURS,
    DO_IT,
    IF_ASKED,
    LEAVE_TO_ME,
    classes_of,
    split_ref,
)


class RulesRefused(RuntimeError):
    """Why a rule was not read or changed, in a sentence."""


#: What is typed for each behaviour of an agent's own rule.
AGENT_DECISIONS: Dict[str, str] = {
    "allow": DO_IT,
    "if-asked": IF_ASKED,
    "ask": ASK_FIRST,
    "deny": LEAVE_TO_ME,
}

#: What is typed for a session's rule: the runtime's own words.
SESSION_DECISIONS: Tuple[str, ...] = ("allow", "ask", "deny")

#: The actions an agent's own rule covers, in the order a person asks about them.
RULE_ACTIONS: Tuple[str, ...] = ("send", "buy", "delete", "publish", "write", "read")

#: The classes a session's rule names.
SESSION_CLASSES: Tuple[str, ...] = ("read", "write", "send", "buy", "delete", "execute")

#: The words a rule added on an action is given, as the Rules card gives them.
DEFAULT_RULE_WORDS: Dict[str, str] = {
    "send": "Send anything",
    "buy": "Buy anything",
    "delete": "Delete anything",
    "publish": "Share anything",
    "write": "Create or change anything",
    "read": "Read anything",
}

#: Each behaviour as a person reads it.
BEHAVIOUR_SAYS: Dict[str, str] = {
    DO_IT: "Do it",
    IF_ASKED: "Do it if I asked",
    ASK_FIRST: "Ask me first",
    LEAVE_TO_ME: "Leave it to me",
}

_CREDENTIAL_WORDS = frozenset(
    "password passwords passwd passphrase credential credentials secret secrets "
    "apikey apikeys token tokens mfa 2fa otp totp".split()
)
#: A key is a credential beside one of these: ``api_key``, ``access_key``, ``ssh_key``.
_KEY_KINDS = frozenset("api access private ssh signing secret".split())
_CHANGE_WORDS = frozenset(
    "set change update reset rotate create add remove delete revoke regenerate "
    "generate manage replace edit disable enable".split()
)

#: The actions an agent never takes alone, with the behaviours that keep them with a person.
ALWAYS_A_PERSON: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "credential": ("Change a password, a key or a sign-in", (LEAVE_TO_ME,)),
    "payment": ("Pay more than its limit", (ASK_FIRST, LEAVE_TO_ME)),
}


def changes_a_credential(tool: str) -> bool:
    """Tell whether a tool, by its name, changes a password, a key or a sign-in.

    Parameters
    ----------
    tool : str
        The tool, ``server.tool`` or its name alone.

    Returns
    -------
    bool
        Whether its name says so, as the Rules card reads it.
    """
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", split_ref(tool)[1]).lower()
    words = [word for word in re.split(r"[^a-z0-9]+", name) if word]
    credential = any(
        word in _CREDENTIAL_WORDS
        or (word in ("key", "keys") and at > 0 and words[at - 1] in _KEY_KINDS)
        for at, word in enumerate(words)
    )
    return credential and any(word in _CHANGE_WORDS for word in words)


def targets_of(rule: Mapping[str, Any]) -> List[str]:
    """Read what a rule of a spec covers.

    Parameters
    ----------
    rule : Mapping
        The rule, as its file writes it: ``applies_to`` one class or a list.

    Returns
    -------
    list of str
        Its classes and tools.
    """
    said = rule.get("applies_to")
    if isinstance(said, str):
        return [said]
    return [str(item) for item in said or []]


def checked_target(action: str) -> str:
    """Check what a rule of an agent is set on.

    Parameters
    ----------
    action : str
        An action (send, buy, delete, publish, write, read) or a tool, ``server.tool``.

    Returns
    -------
    str
        The action, or the tool as written.

    Raises
    ------
    RulesRefused
        It is neither.
    """
    given = action.strip()
    if given.lower() in RULE_ACTIONS:
        return given.lower()
    if split_ref(given)[0] is not None:
        return given
    raise RulesRefused(
        f"A rule is on an action ({', '.join(RULE_ACTIONS)}) or on a tool "
        f"(server.tool), not {action!r}."
    )


def always_a_person(rule: Mapping[str, Any]) -> str:
    """Say why a rule would let the agent take alone what always stays with a person.

    Parameters
    ----------
    rule : Mapping
        The rule as it would be saved.

    Returns
    -------
    str
        The refusal, or ``""`` when the rule keeps it with a person.
    """
    targets = targets_of(rule)
    covered = []
    if any(item not in RULE_ACTIONS and changes_a_credential(item) for item in targets):
        covered.append("credential")
    if any(item == "buy" or "buy" in classes_of(item) for item in targets):
        covered.append("payment")
    behaviour = str(rule.get("behaviour") or "")
    for entry in covered:
        says, allowed = ALWAYS_A_PERSON[entry]
        if behaviour not in allowed:
            make = " or ".join(f"“{BEHAVIOUR_SAYS[item]}”" for item in allowed)
            return (
                f"“{says}” always stays with a person: the rule "
                f"“{str(rule.get('action') or '').strip() or 'with no words'}” cannot say "
                f"“{BEHAVIOUR_SAYS.get(behaviour, behaviour)}”. Make it {make}."
            )
    return ""


def _shared_rule(rule: Mapping[str, Any], action: str) -> RulesRefused:
    return RulesRefused(
        f"The rule “{rule.get('action')}” covers {', '.join(targets_of(rule))} together: "
        f"change it in the agent's file (`agent specs pull`, then `agent specs push`), "
        f"so {action} is not decided apart from the others by accident."
    )


def rules_with(
    rules: Sequence[Mapping[str, Any]], action: str, behaviour: str, words: str = ""
) -> List[Dict[str, Any]]:
    """Give a spec's rules with one action set to a behaviour.

    The rule that covers the action alone is changed; with none, one is added
    in the Rules card's default words.

    Parameters
    ----------
    rules : sequence of Mapping
        The rules the spec holds.
    action : str
        The action or tool (`checked_target`).
    behaviour : str
        ``do_it``, ``if_asked``, ``ask_first`` or ``leave_to_me``.
    words : str
        The rule in a person's words; the ones it has, or the default, unsaid.

    Returns
    -------
    list of dict
        The rules to save.

    Raises
    ------
    RulesRefused
        The action is covered by a rule with others, or always stays with a person.
    """
    found = [dict(rule) for rule in rules]
    made: Optional[Dict[str, Any]] = None
    for rule in found:
        targets = targets_of(rule)
        if action not in targets:
            continue
        if targets != [action]:
            raise _shared_rule(rule, action)
        rule["behaviour"] = behaviour
        if words:
            rule["action"] = words
        made = rule
        break
    if made is None:
        server, name = split_ref(action)
        made = {
            "action": words
            or DEFAULT_RULE_WORDS.get(action)
            or f"Use {name} ({server})",
            # One class is written alone, as the Studio writes it.
            "applies_to": action if action in RULE_ACTIONS else [action],
            "behaviour": behaviour,
        }
        found.append(made)
    refused = always_a_person(made)
    if refused:
        raise RulesRefused(refused)
    return found


def rules_without(
    rules: Sequence[Mapping[str, Any]], action: str
) -> List[Dict[str, Any]]:
    """Give a spec's rules without the one on an action: its default decides again.

    Parameters
    ----------
    rules : sequence of Mapping
        The rules the spec holds.
    action : str
        The action or tool (`checked_target`).

    Returns
    -------
    list of dict
        The rules to save.

    Raises
    ------
    RulesRefused
        No rule covers the action, or one covers it with others.
    """
    kept: List[Dict[str, Any]] = []
    removed = False
    for rule in rules:
        targets = targets_of(rule)
        if action in targets and not removed:
            if targets != [action]:
                raise _shared_rule(rule, action)
            removed = True
            continue
        kept.append(dict(rule))
    if not removed:
        raise RulesRefused(f"It has no rule of its own on {action}.")
    return kept


#: A key at the first column of a YAML file: where the block before it ends.
_KEY = re.compile(r"^[^\s#\-][^#]*:(\s|$)")
_RULES_KEY = re.compile(r"^rules\s*:")


def _rule_lines(rule: Mapping[str, Any]) -> List[str]:
    dumped = yaml.safe_dump(
        dict(rule),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=1000,
    ).splitlines()
    return [f"  - {dumped[0]}\n", *(f"    {line}\n" for line in dumped[1:])]


def source_with_rules(text: str, rules: Sequence[Mapping[str, Any]]) -> str:
    """Rewrite an agent's file with other rules, everything else as it was written.

    Only the ``rules`` block is replaced (added at the end when the file has
    none, removed when no rule is left): comments and the order of the other
    keys stay.

    Parameters
    ----------
    text : str
        The agent spec, as it was written.
    rules : sequence of Mapping
        The rules it holds from now.

    Returns
    -------
    str
        The file to save.

    Raises
    ------
    RulesRefused
        The file is not an agent, or the rewritten file would not read as the
        same agent with these rules.
    """
    before = yaml.safe_load(text)
    if not isinstance(before, dict):
        raise RulesRefused("The agent's file is not an agent.")
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    block = ["rules:\n"] if rules else []
    for rule in rules:
        block.extend(_rule_lines(rule))
    start = next((at for at, line in enumerate(lines) if _RULES_KEY.match(line)), None)
    if start is None:
        written = [*lines, *block]
    else:
        end = start + 1
        while end < len(lines) and not (
            _KEY.match(lines[end]) or lines[end].startswith(("---", "..."))
        ):
            end += 1
        # The blank lines and comments above the next key are that key's.
        while end > start + 1 and (
            not lines[end - 1].strip() or lines[end - 1].startswith("#")
        ):
            end -= 1
        written = [*lines[:start], *block, *lines[end:]]
    after = "".join(written)
    wanted = {key: value for key, value in before.items() if key != "rules"}
    if rules:
        wanted["rules"] = [dict(rule) for rule in rules]
    try:
        read_back = yaml.safe_load(after)
    except yaml.YAMLError:
        read_back = None
    if read_back != wanted:
        raise RulesRefused(
            "The agent's file could not be rewritten with this rule alone changed: "
            "change it in the file (`agent specs pull`, then `agent specs push`)."
        )
    return after


def problems_of(text: str) -> List[str]:
    """Run the instant checks `agent specs push` runs, on a spec's text.

    Parameters
    ----------
    text : str
        The agent spec.

    Returns
    -------
    list of str
        What keeps it from being saved; none when it is ready.
    """
    import tempfile
    from pathlib import Path

    from agent_runtimes.commands.agentspecs import NOT_READY, validate_file

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "agent.yaml"
        path.write_text(text)
        report = validate_file(path)
    return list(report.problems) if report.verdict == NOT_READY else []


def agent_rules(store: Any, uid: str) -> Dict[str, Any]:
    """Read an agent's own rules from its draft.

    Parameters
    ----------
    store : AgentStore
        The caller's agents on Datalayer.
    uid : str
        The agent's uid.

    Returns
    -------
    dict
        ``agent`` (uid, name, version), ``rules`` (each with ``action``,
        ``appliesTo``, ``behaviour``) and ``defaults`` (what decides an
        action no rule covers).

    Raises
    ------
    RulesRefused
        The platform's sentence: no such agent, or not the caller's to read.
    """
    from agent_runtimes.agents.deployments import DeployRefused

    try:
        item = store.item(uid)
    except DeployRefused as refused:
        raise RulesRefused(str(refused)) from None
    spec = item.model.get("spec")
    rules = (spec.get("rules") or []) if isinstance(spec, dict) else []
    return {
        "agent": {"uid": uid, "name": item.name, "version": item.version},
        "rules": [
            {
                "action": str(rule.get("action") or ""),
                "appliesTo": targets_of(rule),
                "behaviour": str(rule.get("behaviour") or ""),
            }
            for rule in rules
            if isinstance(rule, Mapping)
        ],
        "defaults": dict(DEFAULT_BEHAVIOURS),
    }


def change_agent_rules(
    store: Any,
    uid: str,
    edit: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]],
    check: Optional[Callable[[str], List[str]]] = None,
) -> Dict[str, Any]:
    """Change an agent's own rules as the Studio's Rules card saves them.

    Its draft is read once; its rules are edited in the text it was written
    as; the text is checked as `agent specs push` checks a file; spec and text
    are saved together, the save naming the draft that was read.

    Parameters
    ----------
    store : AgentStore
        The caller's agents on Datalayer.
    uid : str
        The agent's uid.
    edit : callable
        The rules to save, from the rules it holds.
    check : callable or None
        What keeps a text from being saved (`problems_of` unsaid).

    Returns
    -------
    dict
        ``name``, ``version`` (the draft's), ``done`` (``saved``, ``rewritten``
        or ``unchanged``) and ``rules`` (those saved).

    Raises
    ------
    RulesRefused
        The platform's sentence, a rule that cannot be, a spec that is not
        ready, or an agent written in Python: its rules are its code's.
    """
    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import drafted, push

    try:
        item = store.item(uid)
        text, _, code = drafted(item)
    except DeployRefused as refused:
        raise RulesRefused(str(refused)) from None
    if code is not None:
        raise RulesRefused(
            f"{item.name} is written in Python: its rules are those its {code['file']} "
            f"builds. Change them there, then `agent specs push {code['file']} --agent {uid}`."
        )
    held = yaml.safe_load(text)
    if not isinstance(held, dict):
        raise RulesRefused("The agent's file is not an agent.")
    rules = edit([dict(rule) for rule in held.get("rules") or []])
    after = source_with_rules(text, rules)
    problems = (check or problems_of)(after)
    if problems:
        raise RulesRefused("; ".join(problems))
    try:
        version, done = push(store, uid, after, expected=item.said)
    except DeployRefused as refused:
        raise RulesRefused(str(refused)) from None
    return {"name": item.name, "version": version, "done": done, "rules": rules}


# --- the rules of one running session -------------------------------------------------


def session_rule_of(
    action: str,
    decision: str,
    *,
    name: str = "",
    where: str = "",
    paths: Sequence[str] = (),
    commands: Sequence[str] = (),
    reason: str = "",
) -> Dict[str, Any]:
    """Build a session's rule as the runtime takes it.

    Parameters
    ----------
    action : str
        The class it names: read, write, send, buy, delete or execute.
    decision : str
        ``allow``, ``ask`` or ``deny``.
    name : str
        Its name, quoted in every sentence it decides; ``<decision> <action>`` unsaid.
    where : str
        ``inside`` or ``outside`` the workspace; anywhere unsaid.
    paths : sequence of str
        The paths it names.
    commands : sequence of str
        The commands it names.
    reason : str
        Why, said with every decision of it.

    Returns
    -------
    dict
        The rule to post.

    Raises
    ------
    RulesRefused
        A class or a decision that is none.
    """
    given = action.strip().lower()
    if given not in SESSION_CLASSES:
        raise RulesRefused(
            f"A session's rule is on one of {', '.join(SESSION_CLASSES)}, not {action!r}."
        )
    if decision not in SESSION_DECISIONS:
        raise RulesRefused(
            f"A session's rule says {', '.join(SESSION_DECISIONS)}, not {decision!r}."
        )
    if where and where not in ("inside", "outside", "any"):
        raise RulesRefused(f"--where is inside, outside or any, not {where!r}.")
    return {
        "name": name.strip() or f"{decision} {given}",
        "decision": decision,
        "classes": [given],
        **({"where": where} if where else {}),
        **({"paths": list(paths)} if paths else {}),
        **({"commands": list(commands)} if commands else {}),
        **({"reason": reason} if reason else {}),
    }


def session_rule_named(said: Mapping[str, Any], wanted: str) -> str:
    """Find the rule of a session a person means: by its name, else the one on that action.

    Parameters
    ----------
    said : Mapping
        What decides the session now, as the runtime answers it.
    wanted : str
        A rule's name, or an action.

    Returns
    -------
    str
        The rule's name.

    Raises
    ------
    RulesRefused
        No rule of the session is meant, or several are.
    """
    rules = [
        rule for rule in said.get("session_rules") or [] if isinstance(rule, Mapping)
    ]
    for rule in rules:
        if str(rule.get("name")) == wanted:
            return wanted
    on = [
        str(rule.get("name"))
        for rule in rules
        if list(rule.get("classes") or []) == [wanted.strip().lower()]
    ]
    if len(on) == 1:
        return on[0]
    if on:
        raise RulesRefused(
            f"Several rules of this session are on {wanted}: name one of "
            f"{', '.join(repr(name) for name in on)}."
        )
    raise RulesRefused(f"This session has no rule named or on {wanted!r}.")


async def session_rules(
    place: Any,
    session_uid: str,
    *,
    add: Optional[Mapping[str, Any]] = None,
    remove: str = "",
) -> Dict[str, Any]:
    """Read what decides a running session, add a rule to it or take one back.

    Parameters
    ----------
    place : RuntimePlace
        The runtime that holds the session.
    session_uid : str
        The session's uid.
    add : Mapping or None
        A rule to add or tighten (`session_rule_of`).
    remove : str
        The name of a rule to take back.

    Returns
    -------
    dict
        What is in force now: ``policies``, ``session_rules``, ``unavailable``.

    Raises
    ------
    SessionsRefused
        The runtime's sentence, with its status.
    RulesRefused
        A session that is not on a runtime.
    """
    from urllib.parse import quote

    ask = getattr(place, "_ask", None)
    if ask is None:
        raise RulesRefused(
            "The rules of one session are kept by the runtime that runs it: this "
            "session is read from this machine's files."
        )
    path = f"/{quote(session_uid, safe='')}/rules"
    if add is not None:
        return dict(await ask("POST", path, json=dict(add)))
    if remove:
        return dict(await ask("DELETE", f"{path}/{quote(remove, safe='')}"))
    return dict(await ask("GET", path))


def _covers(rule: Mapping[str, Any]) -> str:
    parts = [
        ", ".join(str(item) for item in rule.get("classes") or []),
        ", ".join(str(item) for item in rule.get("kinds") or []),
        f"{rule['where']} the workspace"
        if rule.get("where") in ("inside", "outside")
        else "",
        ", ".join(str(item) for item in rule.get("paths") or []),
        ", ".join(f"`{item}`" for item in rule.get("commands") or []),
    ]
    return "; ".join(part for part in parts if part) or "everything"


def draw_session_rules(out: Any, said: Mapping[str, Any]) -> None:
    """Draw what decides a session: its own rules, then the policies above them.

    Parameters
    ----------
    out : Console
        Where it is drawn: tables in a terminal, markdown tables piped.
    said : Mapping
        The runtime's answer.
    """
    from agent_runtimes.commands.policy_view import DECISION_STYLES, _say, _table

    own = [
        rule for rule in said.get("session_rules") or [] if isinstance(rule, Mapping)
    ]
    if not own:
        _say(out, "This session's rules: none", "bold")
    else:
        _table(
            out,
            f"This session's rules ({len(own)})",
            ("Rule", "Decision", "On", "Why"),
            [
                (
                    str(rule.get("name") or ""),
                    str(rule.get("decision") or ""),
                    _covers(rule),
                    str(rule.get("reason") or "-"),
                )
                for rule in own
            ],
            [DECISION_STYLES.get(str(rule.get("decision"))) for rule in own],
        )
    if said.get("unavailable"):
        _say(out, f"  Nothing is decided: {said['unavailable']}")
    above = [
        (str(policy.get("scope") or ""), rule)
        for policy in said.get("policies") or []
        if isinstance(policy, Mapping)
        for rule in policy.get("rules") or []
        if isinstance(rule, Mapping)
    ]
    if above:
        _table(
            out,
            f"In force for it, strictest first ({len(above)})",
            ("Rule", "Decision", "On", "From"),
            [
                (
                    str(rule.get("name") or ""),
                    str(rule.get("decision") or ""),
                    _covers(rule),
                    scope,
                )
                for scope, rule in above
            ],
            [DECISION_STYLES.get(str(rule.get("decision"))) for _, rule in above],
        )
    _say(out, "  A session's rule may only tighten what these say.")


def draw_agent_rules(out: Any, found: Mapping[str, Any]) -> None:
    """Draw an agent's own rules, and what decides an action none covers.

    Parameters
    ----------
    out : Console
        Where it is drawn.
    found : Mapping
        `agent_rules`' answer.
    """
    from agent_runtimes.commands.policy_view import _draw_rules, _say

    agent = found["agent"]
    _say(
        out, f"{agent['name'] or agent['uid']}, version {agent['version']} (its draft)."
    )
    _draw_rules(out, found)


# --- the verbs ------------------------------------------------------------------------


class ListByDefault(TyperGroup):
    """`rules AGENT` is `rules ls AGENT`; `rules --session ADDRESS` lists a session's."""

    def parse_args(self, ctx: Any, args: List[str]) -> List[str]:
        """Read the arguments, `ls` first when no verb leads them.

        Returns
        -------
        list of str
            What is left once the group's own options are read.
        """
        if args and args[0] not in self.commands and args[0] not in ("--help", "-h"):
            args = ["ls", *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    name="rules",
    cls=ListByDefault,
    help="An agent's own rules, or one running session's: list them, `set` one, `unset` one.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

_AGENT = typer.Argument("", metavar="[AGENT]", help="The agent's uid: its own rules.")
_SESSION = typer.Option(
    "", "--session", metavar="ADDRESS", help="A running session's address: its rules."
)
_SERVER = typer.Option(
    None, "--server", help="The runtime that holds the session, when not Datalayer's."
)
_JSON = typer.Option(False, "--json", help="Print what is in force as JSON.")


def _refuse(refused: Exception) -> typer.Exit:
    typer.echo(str(refused), err=True)
    return typer.Exit(1)


def _one_of(agent: str, session: str) -> None:
    if bool(agent.strip()) == bool(session.strip()):
        typer.echo(
            "Name the agent (its own rules) or --session ADDRESS (one running "
            "session's rules): one of the two.",
            err=True,
        )
        raise typer.Exit(2)


def _out() -> Any:
    import sys

    from rich.console import Console

    return Console(soft_wrap=not sys.stdout.isatty())


def _agent_store() -> Any:
    """The caller's agents on Datalayer, or a said exit."""
    from agent_runtimes.commands.agentspecs import _store

    return _store()


def session_rules_at(
    address: str,
    token: str,
    *,
    server: Optional[str] = None,
    add: Optional[Mapping[str, Any]] = None,
    remove: str = "",
) -> Dict[str, Any]:
    """Reach the runtime that holds a session and read or change its rules.

    Parameters
    ----------
    address : str
        The session's address (``<agent>:<session>``).
    token : str
        The person's token.
    server : str or None
        A runtime named, when not Datalayer's.
    add : Mapping or None
        A rule to add or tighten.
    remove : str
        A rule to take back: its name, or the action it is on.

    Returns
    -------
    dict
        What decides the session now.

    Raises
    ------
    RulesRefused
        The session is not running, or the runtime's sentence.
    """
    from agent_runtimes.commands.sessions import SessionsRefused, _run, reached_session
    from agent_runtimes.sessions.addresses import parse_address

    try:
        place, _ = reached_session(address, server=server, token=token, live=True)
        if place is None:
            raise RulesRefused(
                "This session is not running: a rule is added to a running session, "
                "in force at once. `agent sessions resume` brings a paused one back."
            )
        uid = parse_address(address).session_uid
        if remove:
            remove = session_rule_named(_run(session_rules(place, uid)), remove)
        return dict(_run(session_rules(place, uid, add=add, remove=remove)))
    except SessionsRefused as refused:
        raise RulesRefused(str(refused)) from None


def _session_token() -> str:
    from agent_runtimes.commands.sessions import _token

    return _token()


def _saved_words(uid: str, made: Mapping[str, Any]) -> str:
    version, done = made["version"], made["done"]
    if done == "unchanged":
        return f"Nothing to save: version {version} of {made['name']} says so already."
    kept = (
        "the version before is kept"
        if done == "saved"
        else "which was not deployed yet"
    )
    return (
        f"Saved as version {version} of {made['name']} ({kept}). What is deployed keeps "
        f"its version until you deploy this one: `agent specs deploy {uid}`."
    )


@app.command("ls")
def rules_ls(
    agent: str = _AGENT,
    session: str = _SESSION,
    server: Optional[str] = _SERVER,
    as_json: bool = _JSON,
) -> None:
    """List an agent's own rules, or with --session what decides one running session."""
    _one_of(agent, session)
    try:
        if session:
            said = session_rules_at(session, _session_token(), server=server)
        else:
            said = agent_rules(_agent_store(), agent.strip().upper())
    except RulesRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps(said, indent=2))
    elif session:
        draw_session_rules(_out(), said)
    else:
        draw_agent_rules(_out(), said)


@app.command("set")
def rules_set(
    action: str = typer.Argument(
        ...,
        help="An action (send, buy, delete, publish, write, read) or a server.tool.",
    ),
    decision: str = typer.Argument(
        ..., help="allow, ask or deny; for an agent's own rule, if-asked as well."
    ),
    agent: str = _AGENT,
    session: str = _SESSION,
    server: Optional[str] = _SERVER,
    words: str = typer.Option(
        "", "--words", help="The rule in your words; a session's rule is named by them."
    ),
    where: str = typer.Option(
        "", "--where", help="A session's rule: inside or outside the workspace."
    ),
    path: List[str] = typer.Option(
        [], "--path", help="A session's rule: a path it names; repeat for several."
    ),
    command: List[str] = typer.Option(
        [],
        "--command",
        help="A session's rule: a command it names; repeat for several.",
    ),
    reason: str = typer.Option("", "--reason", help="A session's rule: why."),
    as_json: bool = _JSON,
) -> None:
    """Set a rule: on an agent it is saved as its draft, on a session it is in force at once."""
    _one_of(agent, session)
    try:
        if session:
            said = session_rules_at(
                session,
                _session_token(),
                server=server,
                add=session_rule_of(
                    action,
                    decision,
                    name=words,
                    where=where,
                    paths=path,
                    commands=command,
                    reason=reason,
                ),
            )
            if as_json:
                typer.echo(json.dumps(said, indent=2))
                return
            typer.echo(f"✓ In force on this session now: {action} {decision}.")
            draw_session_rules(_out(), said)
            return
        if where or path or command or reason:
            raise RulesRefused(
                "--where, --path, --command and --reason are a session's rule's: an "
                "agent's own rule is on an action or a tool."
            )
        if decision not in AGENT_DECISIONS:
            raise RulesRefused(
                f"An agent's rule says {', '.join(AGENT_DECISIONS)}, not {decision!r}."
            )
        target, behaviour = checked_target(action), AGENT_DECISIONS[decision]
        uid = agent.strip().upper()
        made = change_agent_rules(
            _agent_store(),
            uid,
            lambda rules: rules_with(rules, target, behaviour, words.strip()),
        )
    except RulesRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps(made, indent=2))
        return
    typer.echo(f"✓ {target}: {BEHAVIOUR_SAYS[behaviour]}. {_saved_words(uid, made)}")
    if behaviour == IF_ASKED:
        typer.echo(
            "  It then does only what is approved in advance: "
            f"`agent permissions grants add {target} {uid} --until YYYY-MM-DD --words …`."
        )


@app.command("unset")
def rules_unset(
    action: str = typer.Argument(
        ...,
        help="The action or tool of an agent's rule; a session's rule by name or action.",
    ),
    agent: str = _AGENT,
    session: str = _SESSION,
    server: Optional[str] = _SERVER,
    as_json: bool = _JSON,
) -> None:
    """Take a rule back: what it covered is decided by the default, or the policies above."""
    _one_of(agent, session)
    try:
        if session:
            said = session_rules_at(
                session, _session_token(), server=server, remove=action
            )
            if as_json:
                typer.echo(json.dumps(said, indent=2))
                return
            typer.echo("✓ Taken back from this session.")
            draw_session_rules(_out(), said)
            return
        target = checked_target(action)
        uid = agent.strip().upper()
        made = change_agent_rules(
            _agent_store(), uid, lambda rules: rules_without(rules, target)
        )
    except RulesRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps(made, indent=2))
        return
    default = DEFAULT_BEHAVIOURS.get(target)
    falls = (
        f"its default decides again ({BEHAVIOUR_SAYS[default]})"
        if default
        else "what the tool does decides again"
    )
    typer.echo(f"✓ {target}: no rule of its own, {falls}. {_saved_words(uid, made)}")


__all__ = [
    "AGENT_DECISIONS",
    "ListByDefault",
    "RULE_ACTIONS",
    "RulesRefused",
    "SESSION_CLASSES",
    "SESSION_DECISIONS",
    "agent_rules",
    "always_a_person",
    "app",
    "change_agent_rules",
    "changes_a_credential",
    "checked_target",
    "draw_agent_rules",
    "draw_session_rules",
    "problems_of",
    "rules_with",
    "rules_without",
    "session_rule_named",
    "session_rule_of",
    "session_rules",
    "session_rules_at",
    "source_with_rules",
    "targets_of",
]
