# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The record of an agent, written for every session."""

import time
from typing import Any

import pytest
from pydantic_ai import Agent

from agent_runtimes.agents.guards import (
    AgentCheckBlockedError,
    AgentChecks,
    AgentChecksCapability,
)
from agent_runtimes.agents.record import (
    AgentRecordCapability,
    AgentRecorder,
    RecordNotSent,
    invoked,
    recorder_of,
)
from agent_runtimes.tests.test_apps_guards import AWS, scripted
from agent_runtimes.types import AgentSpec


def app(include: list[str]) -> AgentSpec:
    return AgentSpec.model_validate(
        {
            "id": "desk",
            "name": "Desk",
            "kind": "chat",
            "extends": "crawler:0.0.1",
            "record": {"keep_for": "90_days", "include": include},
        }
    )


def app_suggesting(include: list[str]) -> AgentSpec:
    """An agent that lets its conversations suggest tests."""
    return AgentSpec.model_validate(
        {
            **app(include).model_dump(),
            "record": {
                "keep_for": "90_days",
                "include": include,
                "suggest_tests": True,
            },
        }
    )


def kept_by_session(sent: list) -> Any:
    """A send that keeps what ai-agents keeps: each session's entries in one
    body, in the order sent — a run's start is sent at once, the
    rest as it ends.
    """

    async def send(body: dict) -> None:
        for held in sent:
            if held["session_uid"] == body["session_uid"]:
                held["entries"] = [*held["entries"], *body["entries"]]
                return
        sent.append({**body, "entries": list(body["entries"])})

    return send


def recorded(spec: AgentSpec, *turns: Any, **instance: Any) -> tuple[Agent, list]:
    sent: list = []

    send = kept_by_session(sent)

    instance = {"deployment_uid": "dep-1", **instance}
    recorder = AgentRecorder(app=spec, agentspec_uid="app-1", version=3, send=send, **instance)
    agent: Agent = Agent(
        scripted(*turns),
        capabilities=[
            AgentChecksCapability(checks=AgentChecks.of(spec), record=recorder.checked),
            AgentRecordCapability(recorder=recorder),
        ],
    )

    @agent.tool_plain
    def search(q: str) -> str:
        return f"results for {q}"

    return agent, sent


async def test_a_session_is_sent_with_what_it_did():
    spec = app(["actions", "outputs", "checks"])
    agent, sent = recorded(spec, ("search", {"q": "news"}), "Here is the news.")
    await agent.run("news?")
    assert len(sent) == 1
    body = sent[0]
    assert (
        body["agentspec_uid"],
        body["deployment_uid"],
        body["version"],
        body["keep_days"],
    ) == (
        "app-1",
        "dep-1",
        3,
        90,
    )
    assert [entry["kind"] for entry in body["entries"]] == [
        "session",
        "run",
        "tool_call",
        "output",
    ]
    assert body["entries"][2]["payload"]["tool"] == "search"
    assert body["entries"][3]["summary"] == "Here is the news."
    # Real use: no purpose named, and a person opened it: nothing woke it.
    assert (body["purpose"], body["launch_uid"]) == ("", "")
    assert body["woken_by"] == {}
    assert "woken_by" not in body["entries"][0]["payload"]


async def test_a_session_a_run_opens_names_its_applications_agent():
    """A hosted page's chat runs before its session is opened: the record's
    ``session`` entry still names the agent, without its version, or the
    record lists the session nowhere (27 November 2026)."""
    agent, sent = recorded(app(["conversations"]), "Hello.")
    await agent.run("hi")
    opened = sent[0]["entries"][0]
    assert opened["kind"] == "session"
    assert opened["payload"]["agent"] == "crawler"
    assert opened["payload"]["state"] == "open"


async def test_a_test_session_says_it_is_a_test_and_of_which_launch():
    agent, sent = recorded(
        app(["outputs"]),
        "An answer.",
        deployment_uid="",
        purpose="test",
        launch_uid="launch-1",
    )
    await agent.run("hi")
    body = sent[0]
    assert (body["deployment_uid"], body["version"]) == ("", 3)
    assert (body["purpose"], body["launch_uid"]) == ("test", "launch-1")


async def test_a_session_nobody_opened_says_what_woke_it():
    woken = {"kind": "schedule", "schedule_uid": "sch-1", "cron": "0 9 * * 1"}
    agent, sent = recorded(app(["outputs"]), "The digest.", woken_by=woken)
    await agent.run("Write the Monday digest.")
    body = sent[0]
    assert body["woken_by"] == woken
    opening = body["entries"][0]
    assert opening["kind"] == "session"
    assert opening["summary"] == "A session of Desk started, woken by its schedule"
    assert opening["payload"]["woken_by"] == woken


async def test_only_what_the_application_keeps_is_kept():
    agent, sent = recorded(app([]), ("search", {"q": "news"}), "Here is the news.")
    await agent.run("news?")
    assert [entry["kind"] for entry in sent[0]["entries"]] == [
        "session",
        "run",
        "output",
    ]


async def test_a_runs_end_is_kept_without_its_words_when_outputs_are_not():
    """Decided 2026-10-13: a session whose run has no end
    reads *In progress* and never *Completed*; its end is kept whatever
    `include` says — how and when it ended, never what it answered."""
    agent, sent = recorded(app([]), "Here is the news.")
    await agent.run("news?")
    end = sent[0]["entries"][-1]
    assert end["kind"] == "output"
    assert end["summary"] == ""
    assert sorted(end["payload"]) == ["ended_at", "status"]
    assert end["payload"]["status"] == "answered"
    assert "news" not in str(end)


async def test_a_stopped_runs_end_is_kept_without_its_error_when_outputs_are_not():
    agent, sent = recorded(app([]), ("search", {"q": AWS}), "done")
    with pytest.raises(AgentCheckBlockedError):
        await agent.run("search my key")
    end = sent[0]["entries"][-1]
    assert (end["kind"], end["summary"]) == ("output", "")
    assert sorted(end["payload"]) == ["ended_at", "status"]
    assert end["payload"]["status"] == "stopped"


async def test_a_runs_end_says_how_it_ended_beside_its_output():
    agent, sent = recorded(app(["outputs"]), "Here is the news.")
    await agent.run("news?")
    end = sent[0]["entries"][-1]
    assert end["summary"] == "Here is the news."
    assert end["payload"]["status"] == "answered"
    assert end["payload"]["length"] == len("Here is the news.")
    assert end["payload"]["ended_at"].endswith("Z")


async def test_a_runs_end_carries_the_invocation_that_called_it():
    """On a platform that invokes the runtime once per turn (AgentCore), the
    run's end says when the invocation arrived, when the run ended, the wall
    time between, and when the process answering it started; never elsewhere."""
    agent, sent = recorded(app([]), "Here is the news.")
    started = time.time() - 2.5
    with invoked("agentcore", started, microvm_started=started - 60):
        await agent.run("news?")
    invocation = sent[0]["entries"][-1]["payload"]["invocation"]
    assert sorted(invocation) == [
        "ended_at",
        "microvm_started_at",
        "seconds",
        "started_at",
        "target",
    ]
    assert invocation["target"] == "agentcore"
    assert invocation["started_at"].endswith("Z")
    assert invocation["ended_at"] == sent[0]["entries"][-1]["payload"]["ended_at"]
    assert 2.5 <= invocation["seconds"] < 30
    assert invocation["microvm_started_at"] < invocation["started_at"]

    # Outside an invocation, nothing is said of one.
    agent, sent = recorded(app([]), "Here is the news.")
    await agent.run("news?")
    assert "invocation" not in sent[0]["entries"][-1]["payload"]


async def test_a_runs_end_carries_its_trace_id(monkeypatch):
    trace = "4bf92f3577b34da6a3ce929d0e0e4736"
    monkeypatch.setattr(
        "agent_runtimes.mcp.tracing.trace_headers",
        lambda: {"traceparent": f"00-{trace}-00f067aa0ba902b7-01"},
    )
    agent, sent = recorded(app([]), "Here is the news.")
    await agent.run("news?")
    assert sent[0]["entries"][-1]["payload"]["trace_id"] == trace


async def test_a_stopped_run_is_recorded_with_its_check():
    spec = app(["actions", "outputs", "checks"])
    agent, sent = recorded(spec, ("search", {"q": AWS}), "done")
    with pytest.raises(AgentCheckBlockedError):
        await agent.run("search my key")
    kinds = [entry["kind"] for entry in sent[0]["entries"]]
    assert kinds == ["session", "run", "check", "output"]
    assert "AWS access key" in sent[0]["entries"][2]["summary"]
    assert sent[0]["entries"][3]["summary"].startswith("Stopped:")
    # What is recorded withholds what it records.
    assert AWS not in str(sent[0])


async def test_a_record_that_cannot_be_sent_never_fails_the_run():
    async def fail(body: dict) -> None:
        raise ConnectionError("ai-agents is away")

    spec = app(["outputs"])
    recorder = AgentRecorder(app=spec, send=fail)
    agent: Agent = Agent(
        scripted("hello"), capabilities=[AgentRecordCapability(recorder=recorder)]
    )
    assert (await agent.run("hi")).output == "hello"


async def test_a_client_that_goes_once_it_has_its_answer_leaves_a_record():
    import asyncio

    from pydantic_ai.messages import PartDeltaEvent, PartStartEvent

    spec = app(["outputs"])
    agent, sent = recorded(spec, ["The news ", "is good."])
    async with agent.run_stream_events("news?") as events:
        async for event in events:
            if isinstance(event, (PartStartEvent, PartDeltaEvent)):
                break  # the client has what it came for, and goes
    for _ in range(20):
        if sent and sent[0]["entries"][-1]["kind"] == "output":
            break
        await asyncio.sleep(0.05)
    assert [entry["kind"] for entry in sent[0]["entries"]] == [
        "session",
        "run",
        "output",
    ]


async def test_an_ag_ui_client_that_stops_at_run_finished_leaves_a_record():
    """The terminal stops reading at RUN_FINISHED, and stops its runtime."""
    import asyncio

    import httpx

    # AG-UI is the `ui` extra: without it there is no AG-UI client to drill.
    pytest.importorskip("ag_ui")
    from pydantic_ai.ui.ag_ui._adapter import AGUIAdapter
    from starlette.applications import Starlette
    from starlette.routing import Route

    spec = app(["outputs"])
    agent, sent = recorded(spec, ["Python is ", "a language."])

    async def endpoint(request: Any) -> Any:
        return await AGUIAdapter.dispatch_request(request, agent=agent)

    server = Starlette(routes=[Route("/", endpoint, methods=["POST"])])
    body = {
        "threadId": "t-1",
        "runId": "r-1",
        "state": {},
        "messages": [{"id": "m1", "role": "user", "content": "What is Python?"}],
        "tools": [],
        "context": [],
        "forwardedProps": {},
    }
    transport = httpx.ASGITransport(app=server)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://runtime"
    ) as client:
        async with client.stream("POST", "/", json=body) as response:
            async for line in response.aiter_lines():
                if "RUN_FINISHED" in line:
                    break
    for _ in range(20):
        if sent and sent[0]["entries"][-1]["kind"] == "output":
            break
        await asyncio.sleep(0.05)
    assert [entry["kind"] for entry in sent[0]["entries"]] == [
        "session",
        "run",
        "output",
    ]
    assert sent[0]["session_uid"] == "t-1"
    assert sent[0]["entries"][2]["summary"] == "Python is a language."


async def test_a_stream_whose_closing_raises_still_sends_the_record():
    """Closing an MCP server's stream from another task raises (anyio)."""
    import asyncio
    from types import SimpleNamespace

    from pydantic_ai.messages import FinalResultEvent, PartStartEvent, TextPart

    sent: list = []

    send = kept_by_session(sent)

    capability = AgentRecordCapability(
        recorder=AgentRecorder(app=app(["outputs"]), send=send)
    )
    ctx: Any = SimpleNamespace(
        run_id="r-1", conversation_id="t-1", prompt=None, messages=[]
    )
    await capability.before_run(ctx)

    class Stream:
        def __init__(self) -> None:
            self.events = iter(
                [
                    FinalResultEvent(tool_name=None, tool_call_id=None),
                    PartStartEvent(index=0, part=TextPart(content="An answer.")),
                ]
            )

        def __aiter__(self) -> "Stream":
            return self

        async def __anext__(self) -> Any:
            try:
                return next(self.events)
            except StopIteration:
                raise StopAsyncIteration from None

        async def aclose(self) -> None:
            raise RuntimeError("Attempted to exit cancel scope in a different task")

    with pytest.raises(RuntimeError):
        async for _ in capability.wrap_run_event_stream(ctx, stream=Stream()):
            pass
    for _ in range(20):
        if sent and sent[0]["entries"][-1]["kind"] == "output":
            break
        await asyncio.sleep(0.05)
    assert [entry["summary"] for entry in sent[0]["entries"]][-1] == "An answer."


# --- feedback ---------------------------------------------------------


def feedback_recorder(include: list[str]) -> tuple[AgentRecorder, list]:
    sent: list = []

    send = kept_by_session(sent)

    recorder = AgentRecorder(app=app(include), agentspec_uid="app-1", version=3, send=send)
    return recorder, sent


async def test_a_thumb_and_a_comment_are_kept_in_the_sessions_record():
    recorder, sent = feedback_recorder(["outputs", "feedback"])
    recorder.start("thread-1")
    assert recorder_of("thread-1") is recorder
    entry = await recorder.feedback(
        "thread-1", liked=False, comment="  It missed the second question. ", by="u-9"
    )
    assert entry == {
        "kind": "feedback",
        "summary": "Did not like it: It missed the second question.",
        "payload": {
            "liked": False,
            "comment": "It missed the second question.",
            "by": "u-9",
        },
    }
    # Sent at once, alone, under the session and the version it was about.
    assert len(sent) == 1
    assert (sent[0]["session_uid"], sent[0]["agentspec_uid"], sent[0]["version"]) == (
        "thread-1",
        "app-1",
        3,
    )
    assert sent[0]["entries"] == [entry]
    up = await recorder.feedback("thread-1", liked=True)
    assert up["summary"] == "Liked it"


async def test_feedback_is_refused_where_it_cannot_be_kept():
    recorder, sent = feedback_recorder(["outputs"])
    recorder.start("thread-2")
    with pytest.raises(ValueError, match="keeps no feedback"):
        await recorder.feedback("thread-2", liked=True)
    keeping, _ = feedback_recorder(["feedback"])
    with pytest.raises(ValueError, match="No session 'elsewhere'"):
        await keeping.feedback("elsewhere", liked=True)
    assert sent == []


async def test_feedback_that_cannot_be_sent_is_said():
    async def refuse(body: dict) -> None:
        raise RecordNotSent("The record of app-1 was refused (403): no.")

    recorder = AgentRecorder(app=app(["feedback"]), agentspec_uid="app-1", send=refuse)
    recorder.start("thread-3")
    with pytest.raises(RecordNotSent, match="refused"):
        await recorder.feedback("thread-3", liked=True)


# --- each turn of a conversation ----------------------------------------


async def test_a_turn_keeps_what_was_asked_and_answered_under_conversations():
    agent, sent = recorded(app(["conversations", "outputs"]), "Here is the news.")
    await agent.run("news?")
    kinds = [entry["kind"] for entry in sent[0]["entries"]]
    assert kinds == ["session", "run", "turn", "output"]
    turn = sent[0]["entries"][2]
    assert turn["summary"] == "news?"
    # Not used to suggest tests unless the agent said so when it was had.
    assert turn["payload"] == {
        "asked": "news?",
        "answered": "Here is the news.",
        "suggest_tests": False,
    }


async def test_a_turn_says_its_conversation_may_suggest_tests_when_it_may():
    agent, sent = recorded(app_suggesting(["conversations"]), "Here is the news.")
    await agent.run("news?")
    turn = next(entry for entry in sent[0]["entries"] if entry["kind"] == "turn")
    assert turn["payload"]["suggest_tests"] is True


async def test_no_turn_is_kept_unless_conversations_are():
    agent, sent = recorded(app_suggesting(["outputs"]), "Here is the news.")
    await agent.run("news?")
    assert [entry["kind"] for entry in sent[0]["entries"]] == [
        "session",
        "run",
        "output",
    ]


async def test_a_stopped_run_keeps_its_turn_said_stopped():
    """A refused turn is a turn: a session whose only turn was refused lists and resumes."""
    spec = app(["conversations", "outputs", "checks"])
    agent, sent = recorded(spec, ("search", {"q": AWS}), "done")
    with pytest.raises(AgentCheckBlockedError):
        await agent.run("go")
    [turn] = [entry for entry in sent[0]["entries"] if entry["kind"] == "turn"]
    assert turn["payload"]["asked"] == "go"
    assert turn["payload"]["answered"].startswith("Stopped: ")


async def test_an_ag_ui_turn_keeps_the_question_from_its_messages():
    import asyncio

    import httpx

    pytest.importorskip("ag_ui")
    from pydantic_ai.ui.ag_ui._adapter import AGUIAdapter
    from starlette.applications import Starlette
    from starlette.routing import Route

    agent, sent = recorded(app(["conversations"]), ["Python is ", "a language."])

    async def endpoint(request: Any) -> Any:
        return await AGUIAdapter.dispatch_request(request, agent=agent)

    server = Starlette(routes=[Route("/", endpoint, methods=["POST"])])
    body = {
        "threadId": "t-2",
        "runId": "r-2",
        "state": {},
        "messages": [{"id": "m1", "role": "user", "content": "What is Python?"}],
        "tools": [],
        "context": [],
        "forwardedProps": {},
    }
    transport = httpx.ASGITransport(app=server)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://runtime"
    ) as client:
        async with client.stream("POST", "/", json=body) as response:
            async for _ in response.aiter_lines():
                pass
    for _ in range(20):
        if sent and sent[0]["entries"][-1]["kind"] == "output":
            break
        await asyncio.sleep(0.05)
    turn = next(entry for entry in sent[0]["entries"] if entry["kind"] == "turn")
    assert turn["payload"]["asked"] == "What is Python?"
    assert turn["payload"]["answered"] == "Python is a language."


# --- the checks of a session's start, and a credential stopped ----


def app_checked(**fields: Any) -> AgentSpec:
    """An agent keeping its checks, naming the preflight Guards, with more fields."""
    from agent_runtimes.tests.test_apps_guards import (
        CONFIGURATION_CHECK,
        PREFLIGHT_GUARDS,
    )

    return AgentSpec.model_validate(
        {
            **app(["actions", "outputs", "checks"]).model_dump(
                by_alias=True, exclude_defaults=True
            ),
            "checks": {"guards": PREFLIGHT_GUARDS, "gates": CONFIGURATION_CHECK},
            **fields,
        }
    )


async def test_a_session_whose_instructions_hold_a_token_fails_preflight_with_its_checks():
    from agent_runtimes.tests.test_apps_guards import GITHUB

    spec = app_checked(system_prompt_append=f"Call GitHub with {GITHUB}.")
    agent, sent = recorded(spec, "done")
    with pytest.raises(AgentCheckBlockedError, match="GitHub token"):
        await agent.run("hello")
    entries = sent[0]["entries"]
    assert [entry["kind"] for entry in entries] == [
        "session",
        "run",
        "check",
        "check",
        "check",
        "check",
        "output",
    ]
    checks = [entry for entry in entries if entry["kind"] == "check"]
    assert checks[0]["payload"] == {
        "stage": "preflight",
        "action": "stop",
        "gate": "built-in",
        "guard": "built-in",
        "passed": False,
    }
    assert "GitHub token" in checks[0]["summary"]
    assert [
        (c["payload"]["guard"], c["payload"]["passed"], c["payload"]["stage"])
        for c in checks[1:]
    ] == [
        ("required-frame-guard", True, "preflight"),
        ("permission-guard", True, "preflight"),
        ("data-source-authorization-guard", True, "preflight"),
    ]
    assert entries[-1]["summary"].startswith("Stopped:")
    assert GITHUB not in str(sent[0])


async def test_a_sound_session_records_each_preflight_guard_passed_then_answers():
    spec = app_checked(context=["datalayer:0.0.1"])
    agent, sent = recorded(spec, "done")
    assert (await agent.run("hello")).output == "done"
    entries = sent[0]["entries"]
    assert [entry["kind"] for entry in entries] == [
        "session",
        "run",
        "check",
        "check",
        "check",
        "output",
    ]
    assert all(
        entry["payload"]["passed"] is True
        for entry in entries
        if entry["kind"] == "check"
    )
    # Preflighted once: the next turn of the session records no check again.
    assert (await agent.run("and again")).output == "done"


async def test_a_call_carrying_a_github_token_is_stopped_and_recorded():
    from agent_runtimes.tests.test_apps_guards import GITHUB

    spec = app(["actions", "outputs", "checks"])
    agent, sent = recorded(spec, ("search", {"q": f"with {GITHUB}"}), "done")
    with pytest.raises(AgentCheckBlockedError, match="GitHub token"):
        await agent.run("search with my token")
    entries = sent[0]["entries"]
    assert [entry["kind"] for entry in entries] == ["session", "run", "check", "output"]
    assert entries[2]["payload"] == {
        "stage": "in_flight",
        "action": "stop",
        "gate": "built-in",
        "guard": "built-in",
        "passed": False,
    }
    assert "The arguments of `search` hold a GitHub token" in entries[2]["summary"]
    assert GITHUB not in str(sent[0])


async def test_a_call_after_its_first_words_is_kept_in_the_record():
    """Words and a call in one response ("let me check…", then the search) do
    not end the turn: the run goes on, and the search and the answer after it
    are on the record — closed at the first words, the call was lost and the
    judge read the answer as not from its sources (2026-10-10)."""
    import asyncio
    import json

    from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

    turns = 0

    async def stream(messages: Any, info: AgentInfo):
        nonlocal turns
        turns += 1
        if turns == 1:
            yield "Let me check the documents."
            yield {
                1: DeltaToolCall(name="search", json_args=json.dumps({"q": "refunds"}))
            }
        else:
            yield "Refunds are handled by a person."

    def whole(
        messages: Any, info: AgentInfo
    ) -> Any:  # pragma: no cover - streamed only
        raise AssertionError("streamed")

    sent: list = []
    recorder = AgentRecorder(
        app=app(["actions", "outputs"]),
        agentspec_uid="app-1",
        version=3,
        send=kept_by_session(sent),
        deployment_uid="dep-1",
    )
    agent: Agent = Agent(
        FunctionModel(whole, stream_function=stream),
        capabilities=[AgentRecordCapability(recorder=recorder)],
    )

    @agent.tool_plain
    def search(q: str) -> str:
        return f"results for {q}"

    async with agent.run_stream_events("A refund?") as events:
        async for _ in events:
            pass
    for _ in range(20):
        if sent and sent[0]["entries"][-1]["kind"] == "output":
            break
        await asyncio.sleep(0.05)
    kinds = [entry["kind"] for entry in sent[0]["entries"]]
    assert "tool_call" in kinds, kinds
    assert sent[0]["entries"][-1]["summary"] == "Refunds are handled by a person."
