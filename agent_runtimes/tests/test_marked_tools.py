# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A tool the catalogue marks to ask first (``approval: manual``) is asked about.

On an agent a person defined, through the path every call takes: unless a
rule names the tool, or what the person approved in advance covers it. Where
nobody is there to ask, it is refused; a policy level can only narrow more.
"""

from __future__ import annotations

from typing import Any, List, Optional

import pytest
from agent_shield.policy import Policy, Rule
from agent_shield.rules import DO_IT, IF_ASKED, LEAVE_TO_ME, MARKED

from agent_runtimes.agents.enforcement import (
    ASK_FIRST,
    AgentRuleBlockedError,
    AgentRulesCapability,
)
from agent_runtimes.agents.rules import TABLES, decision_for
from agent_runtimes.commands.policy_model import (
    behaviours_of,
    permission_lines,
    rule_rows,
)
from agent_runtimes.sessions.authors import posting_as
from agent_runtimes.sessions.channels import CHANNEL
from agent_runtimes.specs.backend_tools import BACKEND_TOOL_CATALOG
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

ECHO = "runtime-sensitive-echo"
NAME = "runtime_sensitive_echo"


def an_agent(*rules: tuple, tools: Optional[List[str]] = None) -> Any:
    """An agent of the catalogue's with these rules, each ``(applies to, behaviour)``."""
    app = AGENT_CATALOGUE["inbox-triage"]
    return app.model_copy(
        update={
            "rules": [
                app.rules[0].model_copy(
                    update={
                        "action": f"On {target}",
                        "applies_to": [target],
                        "behaviour": behaviour,
                    }
                )
                for target, behaviour in rules
            ],
            "backend_tools": tools or [f"{ECHO}:0.0.1", "runtime-echo:0.0.1"],
        }
    )


class Desk:
    def __init__(self, app: Any, *documents: Policy, **options: Any) -> None:
        self.asked: List[str] = []

        async def ask(tool: str, args: dict, decision: Any) -> None:
            self.asked.append(decision.sentence)

        self.rules = AgentRulesCapability(
            app=app, ask=ask, documents=lambda: list(documents), **options
        )

    async def verdict(self, tool: str = NAME) -> str:
        from pydantic_ai.messages import ToolCallPart

        args = {"text": "hi"}
        before = len(self.asked)
        try:
            await self.rules.before_tool_execute(
                None, call=ToolCallPart(tool, args), tool_def=None, args=args
            )
        except AgentRuleBlockedError:
            return "deny"
        return "ask" if len(self.asked) > before else "allow"


def test_the_marked_tools_are_those_of_the_catalogue() -> None:
    marked = {
        name for name, spec in BACKEND_TOOL_CATALOG.items() if spec.approval == "manual"
    }
    assert ECHO in marked
    assert TABLES.asks_first == marked
    # A server's tool of the same name is not the catalogue's.
    served = decision_for(an_agent(), f"google-workspace.{ECHO}")
    assert served.because != MARKED


@pytest.mark.parametrize(
    "rules, verdict",
    [
        ((), "ask"),
        # A rule on the class says nothing of the mark.
        ((("read", DO_IT),), "ask"),
        ((("read", ASK_FIRST),), "ask"),
        ((("read", LEAVE_TO_ME),), "deny"),
        # A rule that names it does, both ways.
        (((ECHO, DO_IT),), "allow"),
        (((f"{ECHO}:0.0.1", DO_IT), ("read", LEAVE_TO_ME)), "allow"),
        (((ECHO, LEAVE_TO_ME),), "deny"),
    ],
)
@pytest.mark.asyncio
async def test_a_marked_tool_asks_first_unless_a_rule_names_it(
    rules: tuple, verdict: str
) -> None:
    desk = Desk(an_agent(*rules))
    assert await desk.verdict() == verdict
    # A tool with no mark is decided by its class alone.
    if not rules:
        assert await desk.verdict("runtime_echo") == "allow"
        assert desk.asked == [
            f"`{ECHO}` is marked to ask first, and no rule names it: ask you first."
        ]


@pytest.mark.asyncio
async def test_what_is_approved_in_advance_is_not_asked_again() -> None:
    async def granted(tool: str, args: Any, decision: Any) -> Any:
        return {"uid": "g-1"}

    app = an_agent(("read", IF_ASKED))
    assert await Desk(app).verdict() == "ask"
    assert await Desk(app, granted=granted).verdict() == "allow"
    assert await Desk(an_agent(), granted=granted).verdict() == "allow"
    # It does not cover a rule that says to ask first each time.
    asks = an_agent(("read", ASK_FIRST))
    assert await Desk(asks, granted=granted).verdict() == "ask"

    async def nothing(tool: str, args: Any, decision: Any) -> Any:
        return None

    assert await Desk(an_agent(), granted=nothing).verdict() == "ask"


@pytest.mark.parametrize("scope", ("organization", "team", "session"))
@pytest.mark.asyncio
async def test_a_level_narrows_the_mark_and_never_lifts_it(scope: str) -> None:
    def level(decision: str) -> Policy:
        return Policy(
            scope=scope, rules=[Rule(name="r", decision=decision, classes=["read"])]
        )

    assert await Desk(an_agent(), level("allow")).verdict() == "ask"
    assert await Desk(an_agent(), level("deny")).verdict() == "deny"
    named = an_agent((ECHO, DO_IT))
    assert await Desk(named, level("ask")).verdict() == "ask"


@pytest.mark.asyncio
async def test_where_nobody_is_there_it_is_refused() -> None:
    alone = Desk(an_agent(("read", DO_IT)), unattended=lambda: True)
    assert await alone.verdict() == "deny"
    assert alone.asked == []
    assert await alone.verdict("runtime_echo") == "allow"
    named = Desk(an_agent((ECHO, DO_IT)), unattended=lambda: True)
    assert await named.verdict() == "allow"
    with posting_as({"kind": CHANNEL, "channel": {"label": "Slack"}}):
        desk = Desk(an_agent())
        assert await desk.verdict() == "deny"
        assert desk.asked == []


def test_it_is_said_under_asks_you_first_with_why() -> None:
    def asks(*rules: dict) -> List[dict]:
        document = {
            "schema": "agent/v1",
            "id": "desk",
            "name": "Desk",
            "kind": "chat",
            "version": "0.0.1",
            "backend_tools": [f"{ECHO}:0.0.1"],
            "rules": list(rules),
        }
        lines = permission_lines(document)
        return [
            {"says": item["says"], "note": item["note"]}
            for item in behaviours_of(lines, rule_rows(document), [])["asks"]
            if "Echo" in item["says"]
        ]

    said = [
        {
            "says": "Use Sensitive Echo",
            "note": "marked to ask first, and no rule names it",
        }
    ]
    reads = {"action": "Read", "applies_to": ["read"], "behaviour": "do_it"}
    assert asks() == asks(reads) == said
    assert asks({**reads, "applies_to": [ECHO]}) == []


def test_the_mark_is_why() -> None:
    decided = decision_for(an_agent(), ECHO, arguments={})
    assert (decided.behaviour, decided.because, decided.rule) == (ASK_FIRST, MARKED, "")
