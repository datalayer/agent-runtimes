# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What an agent of this runtime does when it calls a tool.

The engine is the Shield's (:mod:`agent_shield.rules`): four behaviours, the
classes of what a call does, the connections, the rules that name a tool or a
class, and the reason of each decision. It owns no catalogue. This module is
what the runtime gives it, and what it adds:

- the catalogue, as the engine reads it (:data:`TABLES`): what every tool of
  every MCP server and of the runtime does (`agent_runtimes.specs.actions`),
  and the tools that forward a message;
- a tool of the catalogue marked to ask first (``approval: manual``) that no
  rule names is asked about first where its classes say *do it*: a rule on
  its class does not lift the mark, a rule that names it does;
- what the arguments of a call make a classed tool do *besides* its own
  classes (a post that notifies everyone publishes) is decided by its class,
  even under a rule that names the tool;
- of two rules on the same class, or on the same tool, the strictest is the
  one read, wherever it is written.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any, FrozenSet, Optional, Set, Tuple

from agent_shield.rules import (
    ASK_FIRST,
    BEHAVIOURS,
    DEFAULT_BEHAVIOURS,
    DO_IT,
    RULE_ON_TOOL,
    ActionTables,
    Forwarding,
    OwnTool,
    PlainRule,
    PlainSpec,
    RuleDecision,
    RuleSpec,
    RulesSpec,
    split_ref,
)
from agent_shield.rules import decision_for as decided_by_the_rules

from agent_runtimes.specs.actions import BACKEND_TOOL_ACTIONS, SERVER_ACTIONS

__all__ = [
    "MARKED",
    "TABLES",
    "MarkedDecision",
    "as_read",
    "behaviour_for",
    "decision_for",
    "is_marked",
    "rule_on_tool",
]

#: The catalogue, as the Shield's engine reads it.
TABLES = ActionTables(
    servers=SERVER_ACTIONS,
    backend=BACKEND_TOOL_ACTIONS,
    # As `agentspecs.actions.FORWARDING`.
    forwarding={
        ("google-workspace", "send_gmail_message"): Forwarding(
            message="forward_message_id",
            mailbox="user_google_email",
            recipients=("to", "cc", "bcc"),
        ),
    },
)

#: Why a call was decided as it was: the catalogue marks the tool to ask first, and no rule names it.
MARKED = "marked"


@dataclass(frozen=True)
class MarkedDecision(RuleDecision):
    """A call of a tool the catalogue marks to ask first, which no rule names."""

    @property
    def sentence(self) -> str:
        """The decision as a sentence a person reads."""
        if self.because != MARKED:
            # Tightened since, by a rule of the session.
            return str(super().sentence)
        return f"`{self.tool}` is marked to ask first, and no rule names it: ask you first."


@lru_cache(maxsize=1)
def _marked_tools() -> FrozenSet[str]:
    from agent_runtimes.specs.backend_tools import BACKEND_TOOL_CATALOG

    return frozenset(
        split_ref(name)[1]
        for name, spec in BACKEND_TOOL_CATALOG.items()
        if spec.approval == "manual"
    )


def is_marked(tool: str) -> bool:
    """Whether the catalogue marks one of its tools to ask first (``approval: manual``)."""
    server, name = split_ref(tool)
    return server is None and name in _marked_tools()


def _named(target: str) -> str:
    """What a rule applies to, versions aside."""
    if target in DEFAULT_BEHAVIOURS:
        return target
    server, name = split_ref(target)
    return f"{server}.{name}" if server is not None else name


def _strictness(behaviour: str) -> int:
    return BEHAVIOURS.index(behaviour)


@dataclass(frozen=True)
class _StrictestFirst:
    """An agent whose rules are read strictest first: the engine reads the first of two that name the same."""

    agent: RulesSpec
    rules: Tuple[RuleSpec, ...]

    @property
    def mcp_servers(self) -> Any:
        return self.agent.mcp_servers

    def tool(self, name: str) -> Optional[OwnTool]:
        return self.agent.tool(name)


def as_read(app: RulesSpec) -> RulesSpec:
    """The agent as its rules are read: as it is, unless two of its rules name the same thing."""
    seen: Set[str] = set()
    for rule in app.rules:
        for target in rule.applies_to:
            name = _named(target)
            if name in seen and rule.behaviour in BEHAVIOURS:
                known = [item for item in app.rules if item.behaviour in BEHAVIOURS]
                if len(known) != len(app.rules):
                    # A rule that cannot be read: the engine refuses it, in its sentence.
                    return app
                known.sort(key=lambda item: -_strictness(item.behaviour))
                return _StrictestFirst(app, tuple(known))
            seen.add(name)
    return app


def _classes_only(app: RulesSpec) -> PlainSpec:
    """The agent with its rules on classes alone, whatever they name besides."""
    return PlainSpec(
        rules=tuple(
            PlainRule(
                rule.action,
                tuple(item for item in rule.applies_to if item in DEFAULT_BEHAVIOURS),
                rule.behaviour,
            )
            for rule in app.rules
        )
    )


def decision_for(
    app: RulesSpec,
    tool: str,
    *,
    arguments: Optional[Mapping[str, Any]] = None,
    classes: Optional[Sequence[str]] = None,
    besides: Optional[Sequence[str]] = None,
) -> RuleDecision:
    """What an agent does when it calls a tool, and why (see the module).

    Parameters
    ----------
    app : AgentSpec
        The agent.
    tool : str
        ``server.tool`` for a tool of an MCP server, the id of a tool of the
        catalogue, or the name of one of the agent's own tools.
    arguments : Mapping, optional
        The arguments of the call: the decision is then for that call.
        Without them it is for the worst the tool can do.
    classes : Sequence, optional
        What the tool does, in place of what the catalogue, or the agent's
        own tool, says.
    besides : Sequence, optional
        With ``classes``, what the arguments of this call make the tool do
        more than its own.

    Returns
    -------
    RuleDecision
        The behaviour, and why.

    Raises
    ------
    agent_shield.rules.RuleError
        A rule, or a class, that cannot be read: nothing is decided from it.
    """
    app = as_read(app)
    if classes is None:
        found = decided_by_the_rules(app, tool, tables=TABLES, arguments=arguments)
        if (
            found.behaviour == DO_IT
            and found.because != RULE_ON_TOOL
            and is_marked(tool)
            and app.tool(split_ref(tool)[1]) is None
        ):
            return MarkedDecision(ASK_FIRST, found.tool, found.classes, MARKED)
        return found
    more = [item for item in besides or [] if item not in classes]
    if not more:
        return decided_by_the_rules(app, tool, tables=TABLES, classes=classes)
    every = [*classes, *more]
    found = decided_by_the_rules(app, tool, tables=TABLES, classes=every)
    if found.because != RULE_ON_TOOL:
        return found
    # A rule names the tool: what the call does besides is still decided by its class.
    other = decided_by_the_rules(
        _classes_only(app), split_ref(tool)[1], tables=TABLES, classes=more
    )
    if _strictness(other.behaviour) > _strictness(found.behaviour):
        return replace(other, tool=found.tool, classes=found.classes)
    return found


def behaviour_for(
    app: RulesSpec,
    tool: str,
    *,
    arguments: Optional[Mapping[str, Any]] = None,
    classes: Optional[Sequence[str]] = None,
) -> str:
    """What an agent does when it calls a tool: see `decision_for`."""
    return decision_for(app, tool, arguments=arguments, classes=classes).behaviour


def rule_on_tool(app: RulesSpec, tool: str) -> Optional[Tuple[str, str]]:
    """The behaviour of the rule that names a tool, with the rule's own words.

    None when no rule names it, the strictest when several do. `tool` is
    `server.tool` or a tool id.
    """
    wanted = _named(tool)
    found = [
        (rule.behaviour, rule.action)
        for rule in app.rules
        if any(
            target not in DEFAULT_BEHAVIOURS and _named(target) == wanted
            for target in rule.applies_to
        )
    ]
    return max(found, key=lambda pair: _strictness(pair[0])) if found else None
