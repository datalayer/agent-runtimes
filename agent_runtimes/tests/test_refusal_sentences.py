# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The sentences a refused call is said in, for the pages that read them.

`fixtures/refusal_sentences.json` holds each one and what a card of a call
shows for it. This test says the sentences are those the runtime emits;
`accounting-actions.test.tsx` reads the same file and says the card tells each
apart. A sentence reworded here fails until the file, and so the card, follow.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, cast

import pytest
from agent_shield.rules import (
    ASK_FIRST,
    LEAVE_TO_ME,
    MARKED,
    SESSION_RULE,
    UNCLASSED,
    RuleDecision,
)
from agent_shield.rules.engine import (
    BY_DEFAULT,
    LEFT_OUT,
    NOT_CONNECTED,
    READ_ONLY,
    RULE_ON_TOOL,
)

from agent_runtimes.agents import enforcement
from agent_runtimes.agents.session import Session
from agent_runtimes.agents.visitors import enter_visitor_run, leave_visitor_run
from agent_runtimes.agents.visitors import visitor_refusal as visitor_refused
from agent_runtimes.guardrails.tool_approvals import (
    ToolApprovalRejectedError,
    unanswered,
)
from agent_runtimes.sessions import channels

TOOL = "odoo_accounting_post_invoice"
SAID = Path(__file__).parent / "fixtures" / "refusal_sentences.json"


def _decided(because: str, rule: str = "", classes: Any = ("write",)) -> str:
    return enforcement.sentence_of(
        RuleDecision(LEAVE_TO_ME, TOOL, classes, because, rule)
    )


def _refused_to_code(decision: RuleDecision) -> str:
    async def refuses(sentence: str) -> bool:
        return False

    asked = Session._ask_rule(
        cast(Any, SimpleNamespace(_allowed=refuses)), TOOL, {"invoice_id": 7}, decision
    )
    with pytest.raises(enforcement.AgentRuleBlockedError) as refused:
        asyncio.run(asked)
    return str(refused.value)


def _emitted(monkeypatch: pytest.MonkeyPatch) -> Dict[str, str]:
    """Each refusal of a call, said by what says it."""
    marked = RuleDecision(LEAVE_TO_ME, TOOL, ("write",), MARKED)
    writes = RuleDecision(LEAVE_TO_ME, TOOL, ("write",), BY_DEFAULT)
    visiting = enter_visitor_run("visitor-1")
    try:
        visitor_writes = visitor_refused(TOOL, ("write",), LEAVE_TO_ME)
        visitor_asks = visitor_refused(TOOL, ("read",), ASK_FIRST)
    finally:
        leave_visitor_run(visiting)

    class Posting:
        author = {"kind": channels.CHANNEL, "channel": {"label": "Slack"}}

    monkeypatch.setattr("agent_runtimes.sessions.authors.posting", Posting)
    return {
        "a person, with a note": str(ToolApprovalRejectedError(TOOL, "not this one")),
        "a person": str(ToolApprovalRejectedError(TOOL)),
        "the person, in a session of code": _refused_to_code(writes),
        "a policy": str(
            ToolApprovalRejectedError(TOOL, "outside office hours", by="A policy")
        ),
        "nobody answered": unanswered(TOOL),
        "no rule": _decided(BY_DEFAULT),
        "nothing said of it": _decided(UNCLASSED, classes=()),
        "a rule": _decided(RULE_ON_TOOL, "Posting is mine"),
        "a rule of the session": _decided(SESSION_RULE, "Post nothing"),
        "a connection that reads": _decided(READ_ONLY),
        "left out of the connection": _decided(LEFT_OUT),
        "not connected": _decided(NOT_CONNECTED),
        "nobody here": enforcement.unattended_sentence(writes),
        "nobody here to ask": enforcement.unattended_sentence(marked),
        "a test": enforcement.TESTING_SENTENCE.format(tool=TOOL),
        "no code running": enforcement.NO_CODE_RUNNING_SENTENCE.format(tool=TOOL),
        "code of several runs": enforcement.SEVERAL_RUNS_SENTENCE.format(tool=TOOL),
        "undecided": str(
            enforcement._undecided(writes, TOOL, RuntimeError("no answer"))
        ),
        "a visitor's write": visitor_writes,
        "a visitor's ask": visitor_asks,
        "a channel's ask": channels.channel_refusal(TOOL, ASK_FIRST),
    }


def test_the_sentences_pages_read_are_those_the_runtime_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    told = json.loads(SAID.read_text())
    assert {why: one["sentence"] for why, one in told.items()} == _emitted(monkeypatch)
