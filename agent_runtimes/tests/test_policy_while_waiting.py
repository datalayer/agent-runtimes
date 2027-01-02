# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A yes lifts nothing the policy refuses by the time it comes.

A call that waits, for a person or for a resolver outside the session, is
held to the documents and the session's rules as they are when the answer
comes, not as they were when it was asked about.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import pytest
from agent_shield.aarm import FileDeferrals
from agent_shield.policy import Policy, Rule
from agent_shield.policy.aarm import Aarm, ContextRule, Timeouts
from agent_shield.rules.bridge import SHIELD_LABEL
from agent_shield.saas.policies import PolicyUnavailable

from agent_runtimes.agents.enforcement import AgentRuleBlockedError
from agent_runtimes.guardrails.session_rules import (
    forget_session_rules,
    session_rules,
)
from agent_runtimes.guardrails.session_use import session_uses

from .test_every_level_tightens import ECHO, READS, SEARCH, Desk, level, native
from .test_session_use import ONCE_AN_HOUR, within


@pytest.fixture(autouse=True)
def nothing_kept() -> Iterator[None]:
    """Start and end with no session known.

    Yields
    ------
    None
        While the test runs.
    """
    session_uses().clear()
    forget_session_rules()
    yield
    session_uses().clear()
    forget_session_rules()


def asked_while(desk: Desk, meanwhile: Any) -> None:
    """Have the person say yes only after something happened."""

    async def ask(tool: str, args: dict, decision: Any, *said: Any) -> None:
        desk.asked.append(tool)
        meanwhile()

    setattr(desk.rules, "_ask", ask)


def deferring() -> Policy:
    return level(
        "organization",
        aarm=Aarm(
            context=[
                ContextRule(
                    name="a resolver reads it",
                    decision="defer",
                    after=[SHIELD_LABEL],
                    classes=["read"],
                )
            ],
            timeouts=Timeouts(defer_seconds=60),
        ),
    )


def resolutions(desk: Desk) -> List[tuple]:
    return [
        (said["outcome"], said["by"], said["method"], said.get("allowed_by"))
        for receipt in desk.receipts
        if (said := receipt.get("resolution"))
    ]


@pytest.mark.parametrize("scope", ("organization", "team", "session"))
@pytest.mark.asyncio
async def test_a_document_written_while_the_person_is_asked_wins_over_their_yes(
    scope: str,
) -> None:
    documents: List[Policy] = [level(scope, "allow")]
    desk = Desk("ask")
    desk.rules.documents = lambda: list(documents)
    asked_while(desk, lambda: documents.__setitem__(0, level(scope, "deny")))
    with pytest.raises(AgentRuleBlockedError, match="a yes given while it waited"):
        await desk.call()
    assert desk.asked == [ECHO]
    assert [receipt["decision"] for receipt in desk.receipts] == ["STEP_UP", "DENY"]
    assert resolutions(desk) == [("deny", "shield", "policy", "person")]


@pytest.mark.asyncio
async def test_a_document_that_loosens_meanwhile_leaves_the_yes_as_it_was() -> None:
    documents: List[Policy] = [level("organization", "ask")]
    desk = Desk("allow")
    desk.rules.documents = lambda: list(documents)
    asked_while(desk, documents.clear)
    assert await desk.verdict() == "ask"
    assert resolutions(desk) == [("allow", "person", "person", None)]


@pytest.mark.asyncio
async def test_a_session_rule_added_while_the_person_is_asked_wins_too() -> None:
    desk = Desk("ask")
    refuses = Rule(name="stop reading", decision="deny", classes=["read"])
    asked_while(desk, lambda: session_rules().add("s", refuses, agent=None, above=[]))
    with within("s"), pytest.raises(AgentRuleBlockedError):
        await desk.call()
    assert resolutions(desk) == [("deny", "shield", "policy", "person")]


NO_CODE = Rule(name="no code", decision="deny", classes=["execute"])


@pytest.mark.asyncio
async def test_a_session_rule_on_running_code_is_read_for_code() -> None:
    desk = Desk("allow")
    session_rules().add("s", NO_CODE, agent=None, above=[])
    with within("s"):
        assert await desk.verdict("execute_code", code="print(1)") == "deny"
        assert await desk.verdict() == "allow"


@pytest.mark.asyncio
async def test_a_session_rule_on_running_code_added_while_asked_wins_too() -> None:
    asks = Rule(name="ask to run code", decision="ask", classes=["execute"])
    desk = Desk("allow", Policy(scope="organization", rules=[asks]))
    asked_while(desk, lambda: session_rules().add("s", NO_CODE, agent=None, above=[]))
    with within("s"), pytest.raises(AgentRuleBlockedError):
        await desk.call("execute_code", code="print(1)")
    assert desk.asked == ["execute_code"]


@pytest.mark.asyncio
async def test_a_yes_is_not_taken_when_the_documents_cannot_be_read() -> None:
    desk = Desk("ask")

    def unreadable() -> List[Policy]:
        raise PolicyUnavailable("IAM does not answer")

    asked_while(desk, lambda: setattr(desk.rules, "documents", unreadable))
    with pytest.raises(AgentRuleBlockedError):
        await desk.call()
    assert [receipt["decision"] for receipt in desk.receipts] == ["STEP_UP", "DENY"]


@pytest.mark.asyncio
async def test_a_rule_in_time_reads_what_the_session_did_meanwhile() -> None:
    desk = Desk("ask", level("team", dogwood=ONCE_AN_HOUR))
    both = asyncio.Event()

    async def ask(tool: str, args: dict, decision: Any, *said: Any) -> None:
        desk.asked.append(tool)
        if len(desk.asked) == 2:
            both.set()
        await both.wait()

    setattr(desk.rules, "_ask", ask)
    with within("s"):
        said = await asyncio.gather(
            desk.call(SEARCH, query="a"),
            desk.call(SEARCH, query="b"),
            return_exceptions=True,
        )
    # Both were asked about, and approved; whichever comes second finds the other done.
    assert len(desk.asked) == 2
    assert sorted(isinstance(each, AgentRuleBlockedError) for each in said) == [
        False,
        True,
    ]


@pytest.mark.asyncio
async def test_a_person_s_yes_is_not_a_resolver_s() -> None:
    documents: List[Policy] = [level("organization", "allow")]
    desk = Desk("ask")
    desk.rules.documents = lambda: list(documents)
    asked_while(desk, lambda: documents.append(deferring()))
    with pytest.raises(AgentRuleBlockedError, match="a resolver has to look at it"):
        await desk.call()
    assert resolutions(desk) == [("deny", "shield", "policy", "person")]


@pytest.mark.asyncio
async def test_a_document_written_while_a_resolver_is_waited_for_wins() -> None:
    documents = [deferring()]
    desk = Desk("allow")
    desk.rules.documents = lambda: list(documents)

    async def resolver() -> None:
        store = FileDeferrals()
        while not store.pending():
            await asyncio.sleep(0.02)
        documents.append(level("team", "deny"))
        store.resolve(store.pending()[0]["id"], "allow", by="ana", method="cli")

    resolving = asyncio.create_task(resolver())
    with pytest.raises(AgentRuleBlockedError):
        await desk.call()
    await resolving
    assert resolutions(desk) == [("deny", "shield", "policy", "ana")]


@pytest.mark.asyncio
async def test_a_resolver_s_yes_is_receipted_as_refused_when_nothing_can_be_read() -> (
    None
):
    desk = Desk("allow", deferring())

    def unreadable() -> List[Policy]:
        raise PolicyUnavailable("IAM does not answer")

    async def resolver() -> None:
        store = FileDeferrals()
        while not store.pending():
            await asyncio.sleep(0.02)
        setattr(desk.rules, "documents", unreadable)
        store.resolve(store.pending()[0]["id"], "allow", by="ana", method="cli")

    resolving = asyncio.create_task(resolver())
    with pytest.raises(AgentRuleBlockedError):
        await desk.call()
    await resolving
    assert [receipt["decision"] for receipt in desk.receipts] == ["DEFER", "DENY"]


@pytest.mark.asyncio
async def test_a_yes_is_for_the_call_made_not_for_what_was_shown_of_it() -> None:
    desk = Desk("ask")
    bound: List[Any] = []

    async def shown(args: Any) -> Dict[str, Any]:
        return {"channel": "general"}

    async def ask(
        tool: str, args: dict, decision: Any, sentence: str, called: Any, *noted: Any
    ) -> None:
        bound.append((args, dict(called)))

    desk.rules.shown[ECHO] = shown
    setattr(desk.rules, "_ask", ask)
    await desk.call(text="hi", channel_id="C1")
    assert bound == [({"channel": "general"}, {"text": "hi", "channel_id": "C1"})]


@pytest.mark.asyncio
async def test_a_native_agent_is_held_to_the_document_written_meanwhile() -> None:
    from acp.schema import (
        AllowedOutcome,
        PermissionOption,
        RequestPermissionResponse,
        ToolCallUpdate,
    )

    agent, session = native(level("organization", "ask"))

    async def request_permission(**_: Any) -> Any:
        # As `replace_policies` gives a running session its documents.
        session.policies = [level("organization", "deny")]
        return RequestPermissionResponse(
            outcome=AllowedOutcome(outcome="selected", option_id="yes")
        )

    agent.unavailable = agent.pinned_workspace = agent.harness_permissions = None
    agent.lent_files = SimpleNamespace(protects=lambda _: False)
    agent.audit = SimpleNamespace(write=lambda *_, **__: None)
    agent._face = SimpleNamespace(request_permission=request_permission)
    options = [
        PermissionOption(option_id="yes", name="Allow", kind="allow_once"),
        PermissionOption(option_id="no", name="Refuse", kind="reject_once"),
    ]
    decision = agent.decide(session, READS, key="1")
    assert decision.verdict == "ask"
    answer = await agent.ask_person(
        session, READS, decision, ToolCallUpdate(tool_call_id="1"), options, key="1"
    )
    assert getattr(answer.outcome, "option_id", None) != "yes"
    assert agent.held_back(session, "1").verdict == "deny"
