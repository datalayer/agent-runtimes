# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Which way a turn came, and what no session event can say: a session's
events carry ``via``; a visitor's turns, the turns with no session (MCP, the
API, A2A, ACP) and the feedback a caller reports are counted a minute at a
time and sent once a minute with the runtime's proof.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List, cast

import httpx
import pytest

from agent_runtimes.addresses.access import AddressPolicy
from agent_runtimes.addresses.operations import OperationError
from agent_runtimes.agents.switches import ConversationSwitches
from agent_runtimes.sessions import events, traffic
from agent_runtimes.sessions.traffic import (
    CREDITS,
    KEEP_MINUTES,
    FeedbackRefused,
    TrafficCounter,
)
from agent_runtimes.tests.test_addresses import (
    Answers,
    _uid_of,
    addressed,
    connected,
    served,
)
from agent_runtimes.utils.ulid import new_ulid

#: 2026-12-15 10:30:20 UTC.
T0 = 1797330620.0


class Clock:
    def __init__(self, at: float = T0) -> None:
        self.at = at

    def __call__(self) -> float:
        return self.at


class Sent:
    """The sender to ai-agents: what it was sent, answered with ``status``."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.batches: List[tuple[str, List[Dict[str, Any]]]] = []

    async def __call__(self, deployment: str, minutes: List[Dict[str, Any]]) -> int:
        self.batches.append((deployment, minutes))
        return self.status


def _counter(sent: Sent, clock: Clock, deployment: str = "dep-1") -> TrafficCounter:
    return TrafficCounter(
        sent, clock=clock, deployment=lambda: deployment, sends_itself=False
    )


# --- the vocabulary ------------------------------------------------------------------


def test_the_ways_a_turn_comes_are_one_closed_vocabulary() -> None:
    assert events.VIAS == (
        "chat",
        "embed",
        "host",
        "voice",
        "trigger",
        "mcp",
        "a2a",
        "api",
        "web",
        "pap",
        "acp",
        "unknown",
    )
    assert events.FEEDBACK == ("worked", "partly", "failed")
    assert events.AUDIENCES == ("visitor", "signed_in")
    # What a caller came for is known on the ways that call an operation.
    assert events.OPERATION_VIAS == ("mcp", "api", "web", "pap")
    assert events.OTHER_OPERATION == "(other)"
    assert events.operation_named("getProduct") and events.operation_named("a.b-c_1")
    assert events.operation_named(events.OTHER_OPERATION)
    for unnamed in ("", "x" * 65, "two words", 'q"uote', "-quote", "quote\n", None, 3):
        assert not events.operation_named(unnamed)


def test_an_event_that_says_a_way_out_of_the_vocabulary_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(events.AI_AGENTS_URL_VARIABLE, "https://ai-agents.test")
    with pytest.raises(ValueError, match="There is no way 'telegraph'"):
        asyncio.run(
            events.send_event(
                f"{new_ulid()}:{new_ulid()}", "turn.completed", turn=1, via="telegraph"
            )
        )


def test_the_runtimes_proof_goes_beside_a_persons_bearer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents import principal

    posted: List[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        posted.append(request)
        return httpx.Response(200, json={})

    monkeypatch.setenv(events.AI_AGENTS_URL_VARIABLE, "https://ai-agents.test")
    monkeypatch.setattr(
        principal,
        "_PROOF",
        {
            "token": "proof-of-launch",
            "deployment_uid": "dep-1",
            "ai_agents_url": "https://ai-agents.test",
        },
    )
    events.use_events_transport(httpx.MockTransport(handler))
    try:
        asyncio.run(
            events.send_event(
                f"{new_ulid()}:{new_ulid()}",
                "turn.completed",
                bearer="ada-token",
                turn=1,
                via="chat",
            )
        )
    finally:
        events.use_events_transport(None)
    [request] = posted
    assert request.headers["authorization"] == "Bearer ada-token"
    assert request.headers["x-datalayer-runtime-proof"] == "proof-of-launch"
    assert json.loads(request.content)["via"] == "chat"


# --- the counter ---------------------------------------------------------------------


def test_turns_are_counted_by_minute_way_and_audience_and_sent_once_the_minute_is_over() -> (
    None
):
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock)
    counter.turn("chat", "visitor", opened=True)
    counter.turn("chat", "visitor")
    counter.turn("chat", "visitor", failed=True)
    counter.turn("mcp", "signed_in")
    # The minute is not over: nothing is sent.
    assert asyncio.run(counter.flush()) == 0 and sent.batches == []
    clock.at += 60
    counter.turn("a2a", "visitor")
    assert asyncio.run(counter.flush()) == 2
    [(deployment, minutes)] = sent.batches
    assert deployment == "dep-1"
    nothing = {"worked": 0, "partly": 0, "failed": 0}
    assert minutes == [
        {
            "minute": "2026-12-15T10:30:00Z",
            "via": "chat",
            "audience": "visitor",
            "turns": 2,
            "failed": 1,
            "conversations": 1,
            "feedback": nothing,
        },
        {
            "minute": "2026-12-15T10:30:00Z",
            "via": "mcp",
            "audience": "signed_in",
            "turns": 1,
            "failed": 0,
            "conversations": 0,
            "feedback": nothing,
        },
    ]
    # Nothing of who or what: the counts alone.
    assert set(minutes[0]) == {
        "minute",
        "via",
        "audience",
        "turns",
        "failed",
        "conversations",
        "feedback",
    }
    # The minute under way waits for its own end.
    assert [key[1] for key in counter.minutes] == ["a2a"]


def test_a_flood_of_visitors_is_one_row_per_way_and_audience_a_minute() -> None:
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock)
    for _ in range(10_000):
        counter.turn("chat", "visitor", opened=True)
    clock.at += 60
    asyncio.run(counter.flush())
    [(_, minutes)] = sent.batches
    assert len(minutes) == 1 and minutes[0]["turns"] == 10_000


def test_a_way_or_an_audience_out_of_the_vocabulary_is_refused() -> None:
    counter = _counter(Sent(), Clock())
    with pytest.raises(ValueError, match="no way 'fax'"):
        counter.turn("fax", "visitor")
    with pytest.raises(ValueError, match="not 'everyone'"):
        counter.turn("chat", "everyone")


def test_nothing_is_counted_on_a_runtime_launched_for_no_deployment() -> None:
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock, deployment="")
    counter.turn("chat", "visitor")
    assert counter.minutes == {}
    clock.at += 60
    assert asyncio.run(counter.flush()) == 0 and sent.batches == []


def test_minutes_not_taken_are_sent_with_the_next_and_a_refusal_is_dropped() -> None:
    clock = Clock()
    unavailable = Sent(503)
    counter = _counter(unavailable, clock)
    counter.turn("api", "signed_in")
    clock.at += 60
    assert asyncio.run(counter.flush()) == 0
    counter.turn("api", "signed_in")
    clock.at += 60
    taken = Sent()
    counter.send = taken
    assert asyncio.run(counter.flush()) == 2
    assert [row["turns"] for row in taken.batches[0][1]] == [1, 1]
    refused = Sent(422)
    counter.send = refused
    counter.turn("api", "signed_in")
    clock.at += 60
    asyncio.run(counter.flush())
    assert counter.minutes == {}
    # Minutes held longer than KEEP_MINUTES are dropped, not sent.
    counter.send = Sent(503)
    counter.turn("web", "visitor")
    clock.at += 60
    asyncio.run(counter.flush())
    clock.at += (KEEP_MINUTES + 5) * 60
    late = Sent()
    counter.send = late
    asyncio.run(counter.flush())
    assert late.batches == []


def test_a_caller_reports_once_for_each_call_answered_and_an_anonymous_one_never() -> (
    None
):
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock)
    with pytest.raises(FeedbackRefused) as anonymous:
        counter.report("", "failed")
    assert anonymous.value.status == 403
    with pytest.raises(FeedbackRefused) as unanswered:
        counter.report("uid:ada", "failed")
    assert unanswered.value.status == 429
    for _ in range(CREDITS + 3):
        counter.answered("uid:ada", "mcp")
    for _ in range(CREDITS):
        counter.report("uid:ada", "worked")
    with pytest.raises(FeedbackRefused):
        counter.report("uid:ada", "failed")
    with pytest.raises(FeedbackRefused) as word:
        counter.report("uid:ada", "terrible")
    assert word.value.status == 422
    clock.at += 60
    asyncio.run(counter.flush())
    [row] = sent.batches[0][1]
    assert (row["audience"], row["feedback"]) == (
        "signed_in",
        {"worked": CREDITS, "partly": 0, "failed": 0},
    )


def test_the_minutes_go_to_the_ai_agents_of_the_proof_with_the_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents import principal

    posted: List[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        posted.append(request)
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(
        principal,
        "_PROOF",
        {
            "token": "proof-of-launch",
            "deployment_uid": "dep-1",
            "ai_agents_url": "https://ai-agents.test",
        },
    )
    traffic.use_traffic_transport(httpx.MockTransport(handler))
    try:
        status = asyncio.run(
            traffic.ai_agents_sender("dep-1", [{"minute": "2026-12-15T10:30:00Z"}])
        )
    finally:
        traffic.use_traffic_transport(None)
    assert status == 200
    [request] = posted
    assert (
        str(request.url)
        == "https://ai-agents.test/api/ai-agents/v1/agents/internal/traffic/deployments/dep-1"
    )
    assert request.headers["x-datalayer-runtime-proof"] == "proof-of-launch"
    assert "authorization" not in request.headers
    assert json.loads(request.content) == {
        "minutes": [{"minute": "2026-12-15T10:30:00Z"}]
    }


# --- a session's turn ------------------------------------------------------------------


def _live(kind: str, **caller: Any) -> Any:
    from agent_runtimes.agents import sessions

    live = SimpleNamespace(
        opened_by=SimpleNamespace(kind=kind, deployment_uid="", **caller),
        _turn_via="",
        turn="idle",
        turns=1,
        address="A:S",
        deployment_uid="dep-1",
        _run_id="run-1",
        info=SimpleNamespace(usage={"requests": 1}),
        name="Opening hours",
    )
    # Its events go as any session's do (`LiveSession._platform_event`).
    as_session: Any = live
    live._platform_event = lambda kind, **fields: sessions.LiveSession._platform_event(
        as_session, kind, **fields
    )
    return live


@pytest.fixture()
def counted(monkeypatch: pytest.MonkeyPatch):
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock)
    before = traffic.use_counter(counter)
    yield counter
    traffic.use_counter(before)


def test_a_visitors_turn_is_counted_and_no_event_is_emitted(
    counted: TrafficCounter, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents import sessions

    emitted: List[tuple] = []
    monkeypatch.setattr(
        sessions.session_events,
        "emit",
        lambda *args, **kwargs: emitted.append((args, kwargs)),
    )
    sessions.LiveSession._turn_events(_live("visitor"), "", 0, "visitor-token")
    sessions.LiveSession._turn_events(_live("embed"), "The turn failed.", 1, "")
    assert emitted == []
    rows = {(key[1], key[2]): value for key, value in counted.minutes.items()}
    assert rows[("chat", "visitor")]["turns"] == 1
    assert rows[("chat", "visitor")]["conversations"] == 1
    assert rows[("embed", "visitor")]["failed"] == 1


def test_a_persons_turn_says_which_way_it_came(
    counted: TrafficCounter, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents import sessions

    emitted: List[tuple] = []
    monkeypatch.setattr(
        sessions.session_events,
        "emit",
        lambda *args, **kwargs: emitted.append((args, kwargs)),
    )
    person = _live("person")
    sessions.LiveSession._turn_events(person, "", 0, "ada-token")
    spoken = _live("person")
    spoken._turn_via = "voice"
    sessions.LiveSession._turn_events(spoken, "", 0, "ada-token")
    sessions.LiveSession._turn_events(_live("principal"), "It failed.", 0, "")
    sessions.LiveSession._turn_events(_live("host"), "", 0, "")
    said = [(args[1], kwargs.get("via")) for args, kwargs in emitted]
    assert said == [
        ("run.finished", None),
        ("turn.completed", "chat"),
        ("run.finished", None),
        ("turn.completed", "voice"),
        ("run.failed", "trigger"),
        ("run.finished", None),
        ("turn.completed", "host"),
    ]
    # Said once: the next turn of the spoken session is its opener's way again.
    assert spoken._turn_via == ""
    assert counted.minutes == {}


# --- the agent's addresses -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_call_of_its_addresses_is_counted_and_a_refused_one_is_not(
    counted: TrafficCounter,
) -> None:
    agent = addressed(Answers({"total": 3.0}, {"total": 4.0}), key_checker=_uid_of)
    anonymous = await agent.access.admit({"x-forwarded-for": "203.0.113.9"})
    await agent.call("quote", {"items": [1]}, interface="mcp", caller=anonymous)
    owner = await agent.access.admit({"X-API-Key": "key-owner"})
    await agent.call("quote", {"items": [1]}, interface="api", caller=owner)
    with pytest.raises(OperationError):
        await agent.call("quote", {"items": "none"}, interface="api", caller=owner)
    rows = {key[1:]: value["turns"] for key, value in counted.minutes.items()}
    # Each under the operation of its spec it called.
    assert rows == {("mcp", "visitor", "quote"): 1, ("api", "signed_in", "quote"): 1}
    # The caller who said who they are may now report how it went, once, on
    # the way their call came.
    assert counted.credits == {"uid:owner": ["api"]}


@pytest.mark.asyncio
async def test_the_mcp_server_takes_a_report_from_a_caller_it_answered_alone(
    counted: TrafficCounter,
) -> None:
    from agent_runtimes.addresses.mcp import REPORT_OUTCOME, mcp_app

    agent = addressed(
        Answers({"total": 2}),
        policy=AddressPolicy("public"),
        key_checker=_uid_of,
    )
    async with served(mcp_app(agent)) as url:
        async with connected(f"{url}/mcp") as session:
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert tools[REPORT_OUTCOME].input_schema["properties"]["outcome"][
                "enum"
            ] == ["worked", "partly", "failed"]
            refused = await session.call_tool(REPORT_OUTCOME, {"outcome": "failed"})
            assert refused.is_error and "403" in refused.content[0].text
        async with connected(f"{url}/mcp", {"X-API-Key": "key-owner"}) as session:
            early = await session.call_tool(REPORT_OUTCOME, {"outcome": "failed"})
            assert early.is_error and "429" in early.content[0].text
            answered = await session.call_tool("quote", {"items": [1]})
            assert not answered.is_error
            taken = await session.call_tool(REPORT_OUTCOME, {"outcome": "partly"})
            assert not taken.is_error, taken
            again = await session.call_tool(REPORT_OUTCOME, {"outcome": "failed"})
            assert again.is_error and "429" in again.content[0].text
            wrong = await session.call_tool(REPORT_OUTCOME, {"outcome": "awful"})
            assert wrong.is_error
    feedback = {
        (key[1], key[2]): value["feedback"] for key, value in counted.minutes.items()
    }
    assert feedback[("mcp", "signed_in")] == {"worked": 0, "partly": 1, "failed": 0}


def test_an_operation_that_takes_the_reports_name_is_refused_when_the_spec_is_read() -> (
    None
):
    """Refused by `load_agent`, with why, before any MCP server is built."""
    from agent_runtimes.agents.loading import AgentNotRunnable, load_agent
    from agent_runtimes.tests.test_addresses import APP, OPENAPI

    paths = json.loads(
        json.dumps(OPENAPI["paths"]).replace('"quote"', '"report_outcome"')
    )
    with pytest.raises(AgentNotRunnable) as refused:
        load_agent({**APP, "openapi": {**OPENAPI, "paths": paths}})
    [problem] = refused.value.problems
    assert "`report_outcome`" in problem and "rename the operation" in problem
    # The spec as it is, is read.
    assert load_agent(APP).openapi is not None


# --- what a caller came for ----------------------------------------------------------


def test_a_call_is_counted_under_its_operation_and_a_chat_turn_under_none() -> None:
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock)
    counter.turn("mcp", "signed_in", operation="quote")
    counter.turn("mcp", "signed_in", operation="quote")
    counter.turn("mcp", "signed_in", operation="getProduct", failed=True)
    counter.turn("api", "visitor", operation="quote")
    counter.turn("chat", "visitor")
    # A chat's turn is words: it is no operation's.
    with pytest.raises(ValueError, match="is an operation's"):
        counter.turn("chat", "visitor", operation="quote")
    clock.at += 60
    asyncio.run(counter.flush())
    [(_, minutes)] = sent.batches
    said = {
        (row["via"], row["audience"], row.get("operation")): (
            row["turns"],
            row["failed"],
        )
        for row in minutes
    }
    assert said == {
        ("api", "visitor", "quote"): (1, 0),
        ("chat", "visitor", None): (1, 0),
        ("mcp", "signed_in", "getProduct"): (0, 1),
        ("mcp", "signed_in", "quote"): (2, 0),
    }
    # A row of no operation says none: the key is not sent.
    assert all("operation" not in row for row in minutes if row["via"] == "chat")


def test_the_operations_of_a_minute_are_bounded_and_the_rest_is_other() -> None:
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock)
    for index in range(events.OPERATIONS_A_MINUTE + 30):
        counter.turn("mcp", "visitor", operation=f"op{index}")
    # A name that is not written as one is never a row of its own.
    counter.turn("mcp", "visitor", operation='evil" OR *:*')
    counter.turn("mcp", "visitor", operation="x" * 200)
    # One already named this minute stays itself.
    counter.turn("api", "visitor", operation="op0")
    clock.at += 60
    # The next minute names its own.
    counter.turn("mcp", "visitor", operation="op49")
    clock.at += 60
    asyncio.run(counter.flush())
    [(_, minutes)] = sent.batches
    first = [row for row in minutes if row["minute"] == "2026-12-15T10:30:00Z"]
    named = {row["operation"] for row in first}
    assert len(named - {events.OTHER_OPERATION}) == events.OPERATIONS_A_MINUTE
    assert all(events.operation_named(name) for name in named)
    [other] = [
        row
        for row in first
        if row["operation"] == events.OTHER_OPERATION and row["via"] == "mcp"
    ]
    assert other["turns"] == 32
    assert sum(row["turns"] for row in first) == events.OPERATIONS_A_MINUTE + 33
    [later] = [row for row in minutes if row["minute"] == "2026-12-15T10:31:00Z"]
    assert later["operation"] == "op49"
    assert counter.operations == {}


def test_a_send_carries_a_bounded_number_of_rows_and_the_rest_goes_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(traffic, "MINUTE_ROWS_A_SEND", 3)
    sent, clock = Sent(), Clock()
    counter = _counter(sent, clock)
    for via in ("chat", "embed", "host", "a2a", "acp"):
        counter.turn(via, "visitor")
    clock.at += 60
    assert asyncio.run(counter.flush()) == 3
    assert asyncio.run(counter.flush()) == 2
    assert [len(rows) for _, rows in sent.batches] == [3, 2]
    assert counter.minutes == {}


def test_each_runtime_sends_a_few_seconds_into_the_minute_its_own_delay() -> None:
    clock = Clock(T0)  # 20 seconds into its minute.
    assert _counter(Sent(), clock).jitter <= traffic.FLUSH_JITTER_SECONDS
    drawn = {
        TrafficCounter(Sent(), clock=clock, deployment=lambda: "d").jitter
        for _ in range(20)
    }
    assert len(drawn) > 1 and all(
        0 <= jitter <= traffic.FLUSH_JITTER_SECONDS for jitter in drawn
    )
    counter = TrafficCounter(Sent(), clock=clock, deployment=lambda: "d", jitter=7.5)
    assert counter.until_next_send() == pytest.approx(40.0 + 1.0 + 7.5)


# --- counting never fails what it counts ---------------------------------------------


def test_counting_a_turn_never_raises(caplog: pytest.LogCaptureFixture) -> None:
    class Broken(TrafficCounter):
        def turn(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("the counter broke")

    before = traffic.use_counter(Broken(Sent(), sends_itself=False))
    try:
        traffic.count_turn("a2a", "visitor")
        traffic.count_turn("fax", "everyone", failed=True)
    finally:
        traffic.use_counter(before)
    # A way out of the vocabulary is said in the log, not raised to the turn.
    traffic.count_turn("fax", "visitor")
    assert "was not counted" in caplog.text


@pytest.mark.asyncio
async def test_a_call_is_answered_and_recorded_whatever_becomes_of_its_count(
    counted: TrafficCounter,
) -> None:
    from agent_runtimes.addresses.calls import CallRecord

    recorded: List[CallRecord] = []
    agent = addressed(Answers({"total": 3.0}, {"total": 4.0}), key_checker=_uid_of)
    agent.calls = SimpleNamespace(record=recorded.append)  # type: ignore[assignment]
    owner = await agent.access.admit({"X-API-Key": "key-owner"})
    # An interface the counting knows no way for.
    answer = await agent.call("quote", {"items": [1]}, interface="pigeon", caller=owner)
    assert answer == {"total": 3.0}
    # A counter that breaks.
    counted.turn = None  # type: ignore[method-assign,assignment]
    assert await agent.call("quote", {"items": [1]}, interface="api", caller=owner) == {
        "total": 4.0
    }
    assert [(record.interface, record.status) for record in recorded] == [
        ("pigeon", 200),
        ("api", 200),
    ]


def test_a_turn_is_told_and_ends_whatever_becomes_of_its_events(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from agent_runtimes.agents import sessions

    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the platform could not be told")

    live = _live("person")
    live.uid = "S"
    live._turn_events = broken
    sessions.LiveSession._told_of_turn(live, "", 0, "ada-token")
    assert "was not told of its turn" in caplog.text


@pytest.mark.asyncio
async def test_an_answer_that_did_not_fit_after_the_agent_ran_is_a_turn_that_failed(
    counted: TrafficCounter,
) -> None:
    agent = addressed(
        Answers({"sum": 1}, {"sum": 2}, {"total": 3.0}), key_checker=_uid_of
    )
    owner = await agent.access.admit({"X-API-Key": "key-owner"})
    with pytest.raises(OperationError) as unfit:
        await agent.call("quote", {"items": [1]}, interface="api", caller=owner)
    assert unfit.value.status == 422 and unfit.value.asked
    # Inputs refused before the agent was asked are no turn.
    with pytest.raises(OperationError) as refused:
        await agent.call("quote", {"items": "none"}, interface="api", caller=owner)
    assert not refused.value.asked
    [(key, row)] = counted.minutes.items()
    assert key[1:] == ("api", "signed_in", "quote")
    assert (row["turns"], row["failed"]) == (0, 1)
    # A turn that failed earns no report.
    assert counted.credits == {}


# --- a report is counted on the way of the call it is about --------------------------


@pytest.mark.asyncio
async def test_a_report_is_counted_on_the_way_its_call_came(
    counted: TrafficCounter,
) -> None:
    from agent_runtimes.addresses.mcp import REPORT_OUTCOME, mcp_app

    agent = addressed(
        Answers({"total": 2}, {"total": 3}),
        policy=AddressPolicy("public"),
        key_checker=_uid_of,
    )
    owner = await agent.access.admit({"X-API-Key": "key-owner"})
    await agent.call("quote", {"items": [1]}, interface="api", caller=owner)
    await agent.call("quote", {"items": [1]}, interface="web", caller=owner)
    async with served(mcp_app(agent)) as url:
        async with connected(f"{url}/mcp", {"X-API-Key": "key-owner"}) as session:
            # The newest answer first: the web page's, then the API's.
            for outcome in ("failed", "worked"):
                taken = await session.call_tool(REPORT_OUTCOME, {"outcome": outcome})
                assert not taken.is_error, taken
    feedback = {
        key[1]: value["feedback"]
        for key, value in counted.minutes.items()
        if any(value["feedback"].values())
    }
    assert feedback == {
        "web": {"worked": 0, "partly": 0, "failed": 1},
        "api": {"worked": 1, "partly": 0, "failed": 0},
    }


# --- a spoken turn cancelled ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_spoken_turn_cancelled_does_not_make_the_next_turn_spoken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents import sessions

    async def nothing(*args: Any, **kwargs: Any) -> None:
        return None

    ended: List[bool] = []
    live = SimpleNamespace(
        opened_by=SimpleNamespace(
            kind="person", uid="ada", battle="", visit="", deployment_uid=""
        ),
        _may_go_on=lambda: None,
        _open_stream=lambda run_id: asyncio.Queue(),
        _drain=lambda queue, head: queue,
        _end_stream=lambda: ended.append(True),
        _told_of_turn=lambda *args: None,
        _sync=nothing,
        memory_token=lambda bearer: bearer,
        said_ids=lambda: set(),
        tell_said=lambda before, author: None,
        # Who posted is seen in the session: its presence is not what this tests.
        seen_posting=lambda author: None,
        # The turn runs in its session: the recorder is told of it, with the session's facts.
        recorder=SimpleNamespace(settled=nothing, start=lambda *args, **kwargs: None),
        facts=lambda: {},
        emit=lambda event: None,
        turn="idle",
        turns=0,
        uid="S",
        agent_id="A",
        switches=ConversationSwitches(),
        _run_id="run-1",
        _turn_via="",
        _task=None,
        _question=None,
        _answer=None,
        _asked=None,
    )
    # The turn enters its session as a session's does.
    live._enter_turn = lambda *args, **kwargs: sessions.LiveSession._enter_turn(
        cast(Any, live), *args, **kwargs
    )
    monkeypatch.setattr("agent_runtimes.agents.memory.remember_for", lambda *args: None)
    heard = asyncio.Event()

    async def spoken() -> None:
        live._turn_via = "voice"
        heard.set()
        await asyncio.sleep(3600)

    sessions.LiveSession._start_turn(cast(Any, live), spoken, wraps_run=False)
    # A turn that failed before it spoke fails this test: it is never waited on for ever.
    await asyncio.wait_for(heard.wait(), timeout=10)
    assert live._turn_via == "voice"
    # The person speaks over the agent: what runs is cancelled.
    live._task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await live._task
    assert ended == [True]
    assert live._turn_via == ""


# --- whose a turn is, from who was verified alone -------------------------------------


def _a2a_message(metadata: Dict[str, Any] | None = None) -> bytes:
    message: Dict[str, Any] = {"role": "user", "parts": [{"text": "Hello"}]}
    if metadata is not None:
        message["metadata"] = metadata
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "message/send",
            "params": {"message": message},
        }
    ).encode()


def _metadata(body: bytes) -> Any:
    return json.loads(body)["params"]["message"].get("metadata")


def test_an_a2a_turn_is_signed_in_only_when_the_gate_verified_its_caller() -> None:
    from agent_runtimes.agents import a2a as gate
    from agent_runtimes.agents.visitors import (
        A2A_VERIFIED_FIELD,
        A2A_VISITOR_FIELD,
        verified_a2a,
    )
    from agent_runtimes.context.delegation import DELEGATION_META_KEY

    assert gate._RUN_METHODS and "message/send" in gate._RUN_METHODS
    # Nobody verified it: a message that reached the worker as it was sent.
    assert not verified_a2a(None)
    assert not verified_a2a(_metadata(_a2a_message()))
    # What the message says of itself is its sender's word.
    for claimed in (True, "true", "verified", 1, "", "vérifié", "\ud800"):
        said = {DELEGATION_META_KEY: {A2A_VERIFIED_FIELD: claimed}}
        assert not verified_a2a(_metadata(_a2a_message(said)))
    # The gate verified the caller's key: marked with this process's own mark.
    marked = _metadata(gate._with_credential(_a2a_message(), "a-granted-key"))
    assert verified_a2a(marked)
    forged = {DELEGATION_META_KEY: {A2A_VERIFIED_FIELD: "guessed"}}
    assert verified_a2a(
        _metadata(gate._with_credential(_a2a_message(forged), "a-granted-key"))
    )
    # A visitor's run is a visitor's, whatever its message carries.
    stolen = {DELEGATION_META_KEY: dict(marked[DELEGATION_META_KEY])}
    visitors = _metadata(gate.as_visitors_run(_a2a_message(stolen), "v-1", None))
    assert A2A_VERIFIED_FIELD not in visitors[DELEGATION_META_KEY]
    assert not verified_a2a(visitors)
    both = {
        DELEGATION_META_KEY: {
            **marked[DELEGATION_META_KEY],
            A2A_VISITOR_FIELD: "v-1",
        }
    }
    assert not verified_a2a(both)


def test_an_acp_turn_is_a_visitors_whatever_its_prompt_says_of_its_sender() -> None:
    """The ACP route verifies nobody: no hint of the caller's makes a turn signed in."""
    import inspect

    from agent_runtimes.routes import acp

    source = inspect.getsource(acp._handle_prompt)
    counted_as = source[source.index("count_turn(") :].split(")", 1)[0]
    assert '"acp", VISITOR' in counted_as
    assert "session_user_id" not in counted_as and "SIGNED_IN" not in counted_as
