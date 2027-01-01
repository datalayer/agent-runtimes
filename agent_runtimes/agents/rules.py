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
- the tools of the catalogue marked to ask first (``approval: manual``), which
  only a rule that names them lets go unasked;
- of two rules on the same class, or on the same tool, the strictest is the
  one read, wherever it is written.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, FrozenSet, Optional, Set, Tuple

from agent_shield.rules import (
    BEHAVIOURS,
    DEFAULT_BEHAVIOURS,
    ActionTables,
    Forwarding,
    OwnTool,
    RuleDecision,
    RuleSpec,
    RulesSpec,
    split_ref,
)
from agent_shield.rules import decision_for as decided_by_the_rules
from agent_shield.rules import rule_on_tool as named_by_a_rule

from agent_runtimes.specs.actions import BACKEND_TOOL_ACTIONS, SERVER_ACTIONS
from agent_runtimes.specs.backend_tools import BACKEND_TOOL_CATALOG

__all__ = [
    "TABLES",
    "as_read",
    "behaviour_for",
    "decision_for",
    "rule_on_tool",
]

#: The tools of the catalogue marked to ask first (``approval: manual``), by id.
_ASKS_FIRST: FrozenSet[str] = frozenset(
    split_ref(name)[1]
    for name, spec in BACKEND_TOOL_CATALOG.items()
    if spec.approval == "manual"
)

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
    asks_first=_ASKS_FIRST,
)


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
    return decided_by_the_rules(
        as_read(app),
        tool,
        tables=TABLES,
        arguments=arguments,
        classes=classes,
        besides=besides or (),
    )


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
    return named_by_a_rule(as_read(app), tool)
