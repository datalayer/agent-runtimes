# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a session did is counted for as long as it lasts, and each document warns for itself."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, Iterator, List

import pytest
from agent_shield.policy import Dogwood, Limits, Policy, Threshold
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from agent_runtimes.agents.record import _SESSION
from agent_runtimes.guardrails import session_use
from agent_runtimes.guardrails.session_use import session_uses
from agent_runtimes.guardrails.shield_budget import (
    ShieldBudgetCapability,
    ShieldBudgetExceeded,
)

from .test_app_sessions import (  # noqa: F401 - the fixtures
    ASSISTANT,
    Runtime,
    S,
    events_of,
    local,
    runtime,
    sessions,
    uid,
)
from .test_every_level_tightens import ECHO, READS, SEARCH, Desk, level, native

_ACTION = 'Datalayer::Action::"google-workspace___search_gmail_messages"'
ONCE_AN_HOUR = Dogwood(
    policies=f"""
@id("all") permit (principal, action, resource);
@id("searched once an hour") forbid (principal, action == {_ACTION}, resource)
when temporal {{ formerly within 1h {_ACTION}::response{{ eventResource: resource }} }};
"""
)


@pytest.fixture(autouse=True)
def nothing_used() -> Iterator[None]:
    """Start and end with no session known.

    Yields
    ------
    None
        While the test runs.
    """
    session_uses().clear()
    yield
    session_uses().clear()


@contextmanager
def within(session: str) -> Iterator[None]:
    """Run in a session.

    Parameters
    ----------
    session : str
        The session to run in.

    Yields
    ------
    None
        While the block runs.
    """
    before = _SESSION.set(session)
    try:
        yield
    finally:
        _SESSION.reset(before)


def calls(soft: int, hard: int) -> Limits:
    return Limits(tool_calls=Threshold(soft=soft, hard=hard))


# --- for as long as the session lasts --------------------------------------------------


@pytest.mark.asyncio
async def test_a_session_come_back_to_after_512_others_is_still_held() -> None:
    limited = level("organization", limits=calls(2, 2))
    desk = Desk("allow", limited, level("team", dogwood=ONCE_AN_HOUR))
    with within("first"):
        assert await desk.verdict(SEARCH) == "allow"
        # The rule in time refuses the second search, and nothing else.
        assert await desk.verdict(SEARCH) == "deny"
    for number in range(512):
        with within(f"session-{number}"):
            assert await desk.verdict() == "allow"
    with within("first"):
        assert await desk.verdict(SEARCH) == "deny"
        assert await desk.verdict(ECHO) == "allow"
        assert await desk.verdict(ECHO) == "deny"


@pytest.mark.asyncio
async def test_a_session_whose_events_were_let_go_is_refused_with_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents.enforcement import AgentRuleBlockedError

    monkeypatch.setattr(session_use, "SESSIONS_HELD", 2)
    timed = Desk("allow", level("team", dogwood=ONCE_AN_HOUR))
    limited = Desk("allow", level("team", limits=calls(1, 1)))
    for desk in (timed, limited):
        with within("first"):
            assert await desk.verdict(SEARCH) == "allow"
        for other in ("second", "third"):
            with within(other):
                assert await desk.verdict() == "allow"
        with within("first"):
            with pytest.raises(AgentRuleBlockedError) as refused:
                await desk.call(SEARCH)
        session_uses().clear()
        if desk is timed:
            assert "history" in str(refused.value)
        else:
            assert "hard limit of 1" in str(refused.value)


@pytest.mark.asyncio
async def test_an_agent_made_again_goes_on_from_what_the_session_did() -> None:
    limited = level("session", limits=calls(1, 1))
    with within("s"):
        assert await Desk("allow", limited).verdict() == "allow"
        assert await Desk("allow", limited).verdict() == "deny"


def test_a_paused_session_carries_what_it_used_and_an_ended_one_leaves_nothing(
    runtime: Runtime,  # noqa: F811
    local: TestClient,  # noqa: F811
) -> None:
    from agent_runtimes.sessions import sessions_of
    from agent_runtimes.sessions.agents import forget_sessions

    def made(**options: Any) -> None:
        runtime.make(
            "notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"}, **options
        )

    made()
    for name in ("session-0001", "session-0002"):
        opening = {"session_uid": uid(name), "opener": "Hello"}
        events_of(local.post(S(), json=opening))
    first, other = uid("session-0001"), uid("session-0002")
    use = session_uses().of(first, "notes-assistant")
    use.limits.tool_calls, use.limits.spend = 7, 3
    use.limits.soft_asked.add(("team:5:9", "tool_calls"))
    use.labels.add("sensitive")
    session_uses().of(first, "helper").limits.tool_calls = 2
    use.history.lost = moment = session_use.datetime.now().astimezone()
    assert local.post(f"{S()}/{first}/stop").status_code == 200
    held = sessions_of("notes-assistant")
    assert held is not None
    # The runtime started again: the store alone knows the session.
    sessions.forget_sessions()
    forget_sessions("notes-assistant")
    assert first not in session_uses()
    made(store=held.store)
    events_of(local.post(f"{S()}/{first}/resume", json={}))
    again = session_uses().of(first, "notes-assistant")
    assert (again.limits.tool_calls, again.limits.spend) == (7, 3)
    assert again.limits.soft_asked == {("team:5:9", "tool_calls")}
    assert "sensitive" in again.labels
    assert session_uses().of(first, "helper").limits.tool_calls == 2
    # Its events did not go with it: what reads back to them refuses.
    assert again.history.lost == moment
    # Ended, held or only kept by the store, nothing of it stays.
    assert local.delete(f"{S()}/{first}").status_code == 200
    session_uses().of(other, "notes-assistant")
    assert sessions.session_of(other) is None
    assert local.delete(f"{S()}/{other}").status_code == 200
    assert first not in session_uses()
    assert other not in session_uses()
    assert not session_uses()._whole


def test_what_is_carried_never_lowers_what_is_known_here() -> None:
    uses = session_use.SessionUses()
    uses.of("s", "a").limits.tool_calls = 9
    uses.restore("s", "a", {"": {"tool_calls": 4, "bytes_written": 6}})
    limits = uses.of("s", "a").limits
    assert (limits.tool_calls, limits.bytes_written) == (9, 6)


def test_what_a_session_spent_is_read_from_outside_it() -> None:
    budget = ShieldBudgetCapability(
        session=lambda: "s", policies=lambda: [], agent_id="a"
    )
    with within("s"):
        budget.state_of("s").limits.model_tokens = 40
    assert budget.spent("s") == {"model_tokens": 40, "spend": 0}
    # One never met leaves nothing behind for being read.
    assert budget.spent("t") == {"model_tokens": 0, "spend": 0}
    assert "t" not in session_uses()


# --- each document warns for itself ------------------------------------------------------


@pytest.mark.asyncio
async def test_two_teams_warnings_are_each_asked_about() -> None:
    teams = [level("team", limits=calls(1, 9)), level("team", limits=calls(2, 9))]
    desk = Desk("allow", *teams)
    with within("s"):
        said = [await desk.verdict() for _ in range(4)]
    assert said == ["allow", "ask", "ask", "allow"]


@pytest.mark.asyncio
async def test_a_warning_moved_is_asked_about_again() -> None:
    documents: List[Policy] = [level("team", limits=calls(0, 9))]
    desk = Desk("allow")
    desk.rules.documents = lambda: list(documents)
    with within("s"):
        assert [await desk.verdict() for _ in range(2)] == ["ask", "allow"]
        documents[:] = [level("team", limits=calls(1, 9))]
        assert [await desk.verdict() for _ in range(2)] == ["ask", "allow"]


@pytest.mark.asyncio
async def test_a_person_asked_by_the_agent_s_rules_reads_the_warning_too() -> None:
    asked: List[str] = []
    desk = Desk(
        "ask", level("team", limits=calls(0, 9)), level("team", limits=calls(0, 8))
    )

    async def ask(tool: str, args: dict, decision: Any, sentence: str) -> None:
        asked.append(sentence)

    setattr(desk.rules, "_ask", ask)
    with within("s"):
        await desk.call()
        await desk.call()
    assert "the hard limit is 9" in asked[0] and "the hard limit is 8" in asked[0]
    assert "limit" not in asked[1]


@pytest.mark.asyncio
async def test_two_teams_warnings_on_the_model_budget_are_each_asked_about() -> None:
    def tokens(soft: int, hard: int = 10_000) -> Policy:
        return level(
            "team", limits=Limits(model_tokens=Threshold(soft=soft, hard=hard))
        )

    asked: List[str] = []

    async def ask(sentence: str) -> None:
        asked.append(sentence)

    policies = [tokens(1), tokens(2), tokens(2)]
    budget = ShieldBudgetCapability(
        policies=lambda: policies, session=_SESSION.get, ask=ask
    )
    model = FunctionModel(lambda *_: ModelResponse(parts=[TextPart("a few words")]))
    agent = Agent(model, capabilities=[budget])
    with within("s"):
        await agent.run("one")
        await agent.run("two")
        assert ["of 1 " in asked[0], "of 2 " in asked[1], len(asked)] == [True, True, 2]
        await agent.run("three")
        assert len(asked) == 2
        policies[:] = [tokens(3)]
        await agent.run("four")
        assert len(asked) == 3
        # Made again, the budget goes on from what the session spent.
        policies[:] = [tokens(1, 1)]
        again = ShieldBudgetCapability(
            policies=lambda: policies, session=_SESSION.get, ask=ask
        )
        with pytest.raises(ShieldBudgetExceeded):
            await Agent(model, capabilities=[again]).run("five")


@pytest.mark.asyncio
async def test_a_native_agent_s_warnings_and_sessions_too() -> None:
    from acp.schema import (
        AllowedOutcome,
        PermissionOption,
        RequestPermissionResponse,
        ToolCallUpdate,
    )
    from agent_shield.policy import Action

    reads = Action(
        kind="fs_read", action_class="read", title="Read", path="a", inside=True
    )
    options = [PermissionOption(option_id="yes", name="Allow", kind="allow_once")]
    organization = level("organization", "allow")

    async def request_permission(**_: Any) -> Any:
        return RequestPermissionResponse(
            outcome=AllowedOutcome(outcome="selected", option_id="yes")
        )

    def ready(agent: Any) -> None:
        agent.unavailable = None
        agent.lent_files = SimpleNamespace(protects=lambda _: False)
        agent.pinned_workspace = agent.harness_permissions = None
        agent.audit = SimpleNamespace(write=lambda *_, **__: None)
        agent._face = SimpleNamespace(request_permission=request_permission)

    async def call(agent: Any, session: Any, key: str) -> str:
        decision = agent.decide(session, reads, key=key)
        if decision.verdict == "ask":
            update = ToolCallUpdate(tool_call_id=key)
            await agent.ask_person(session, reads, decision, update, options, key=key)
        agent.count(session, reads, decision, key)
        return str(decision.verdict)

    teams = [level("team", limits=calls(1, 4)), level("team", limits=calls(2, 4))]
    agent, session = native(organization, *teams)
    ready(agent)
    said = [await call(agent, session, key) for key in "1234"]
    assert said == ["allow", "ask", "ask", "allow"]
    # Another session of the harness for the same one of the runtime.
    _, other = native(organization, *teams)
    agent._governed(other, "01SESSION")
    other.rules_from = None
    assert await call(agent, other, "5") == "deny"
    # Ended: the harness's session goes, its terminals with it.
    released: List[bool] = []

    async def release_all() -> None:
        released.append(True)

    session.terminals = SimpleNamespace(release_all=release_all)
    agent.sessions, agent._acp_of = {"s": session}, {"01SESSION": "s"}
    agent._lent_authority, agent._since, agent._queues = {}, {}, {}
    await agent.forget_session("01SESSION")
    assert (agent.sessions, agent._acp_of, released) == ({}, {}, [True])


def test_a_native_agent_is_decided_on_the_events_still_held() -> None:
    agent, session = native(level("organization", "allow"))
    agent.unavailable = agent.harness_permissions = None
    agent.lent_files = SimpleNamespace(protects=lambda _: False)
    read: List[Any] = []
    evaluate = session.mediator.evaluate

    def spied(action: Any, context: Any, *args: Any, **options: Any) -> Any:
        read.append(context.history)
        return evaluate(action, context, *args, **options)

    session.mediator.evaluate = spied
    agent.decide(session, READS, key="1")
    use = session_uses().of("01SESSION", agent.agent_id)
    use.let_events_go()
    assert use.history.lost is not None
    # The very next call reads the log that says what was lost, not the old one.
    agent.decide(session, READS, key="2")
    assert read[1] is use.history and read[1] is not read[0]


@pytest.mark.parametrize(
    "said", [10**400, float("inf"), float("nan"), -1, True, "1", None]
)
def test_dollars_a_file_says_that_are_no_amount_are_not_counted(said: Any) -> None:
    from agent_runtimes.guardrails.session_use import _counted

    assert "usd_pending" not in _counted({"usd_pending": said})
    assert _counted({"usd_pending": 0.004}) == {"usd_pending": 0.004}


def test_runs_outside_a_session_are_forgotten_the_longest_unused_first() -> None:
    from agent_runtimes.guardrails.session_use import SessionUses

    uses = SessionUses(held=2)
    first = uses.of("a")
    uses.of("b")
    assert uses.of("a") is first
    uses.of("c")
    assert "b" not in uses and "a" in uses and "c" in uses
    assert len(uses._whole) == 2
    kept = SessionUses()
    for name in "abc":
        kept.of(name)
    assert "a" in kept
