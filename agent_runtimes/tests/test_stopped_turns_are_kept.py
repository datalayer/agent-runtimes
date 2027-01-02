# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A turn that stopped before its answer stays in its session (`sessions.stopped`).

Whatever stops it (a person who refuses a call, an approval nobody answers, a
rule, a model that fails) the question is kept and the agent's side says why in
one sentence, on each way a turn is run. The next question works, on a history
where every call has its result.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Iterator, List

import pytest
from agent_shield.rules import RuleDecision
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from agent_runtimes.adapters.base import StreamEvent
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.agent import app_capabilities
from agent_runtimes.agents.deployments import session_result
from agent_runtimes.agents.enforcement import AgentRuleBlockedError
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.record import AgentRecorder, keep_agent_recorder
from agent_runtimes.capabilities.content_filter import with_refusal
from agent_runtimes.guardrails.common import (
    GuardrailBlockedError,
    InputBlockedError,
    OutputBlockedError,
    RefusedError,
)
from agent_runtimes.guardrails.credentials import credentials_withheld
from agent_runtimes.guardrails.execution_hooks import AsyncGuardrailCapability
from agent_runtimes.guardrails.input_output_safety import BlockedKeywordsCapability
from agent_runtimes.guardrails.tool_approvals import (
    ToolApprovalConfig,
    ToolApprovalManager,
    ToolApprovalRejectedError,
    ToolApprovalTimeoutError,
    ToolsGuardrailCapability,
)
from agent_runtimes.protocol_state.a2a import DurableStorage
from agent_runtimes.routes import agents
from agent_runtimes.routes.agui import register_agui_agent, unregister_agui_agent
from agent_runtimes.routes.vercel_ai import (
    register_vercel_agent,
    unregister_vercel_agent,
)
from agent_runtimes.sessions import (
    MemoryConversationStore,
    SessionsCapability,
    agent_uid_of,
    forget_sessions,
    new_sessions,
    sessions_of,
)
from agent_runtimes.sessions.places import RuntimePlace
from agent_runtimes.sessions.stopped import WITHHELD, closed, stopped_of
from agent_runtimes.tests.test_a2a_worker_pause_and_steer import (  # noqa: F401 - the fixture
    _agent,
    _final_status,
    _message,
    _run,
    state,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_sessions_cloud_read import Signed
from agent_runtimes.transports.a2a import STOPPED

AGENT = "notes-assistant"
ECHO = "runtime_sensitive_echo"
SECRET = "sk-proj-" + "a1B2c3D4" * 6
ASKED = "Echo it"

REFUSED = f"A person refused the call of `{ECHO}`, so it did not run: not today"
LATE = f"Nobody answered in time whether `{ECHO}` may run, so it did not run."
RULE = f"`{ECHO}` is left to you by this agent's rules."
DOWN = "The turn failed: the model is down"


def _rule() -> AgentRuleBlockedError:
    return AgentRuleBlockedError(RuleDecision(ECHO, (), "leave_to_me", "a_rule"), RULE)


#: What stops the turn, the sentence kept, and the status it is said with.
STOPS = {
    "refused": (
        lambda: ToolApprovalRejectedError(ECHO, "not today"),
        REFUSED,
        "refused",
    ),
    "unanswered": (lambda: ToolApprovalTimeoutError(LATE), LATE, "refused"),
    "rule": (_rule, RULE, "refused"),
    "failed": (lambda: RuntimeError("the model is down"), DOWN, "failed"),
}


def _typed(part: Any) -> str:
    """A part's words, without the settings a session's first message is sent with."""
    return str(part.content).split("\n\nTone: ")[0]


class Calls:
    """A model that reads, then reads and echoes at once when asked to echo; else answers."""

    def __init__(self) -> None:
        self.given: List[List[ModelMessage]] = []

    def _next(self, messages: List[ModelMessage]) -> List[Any]:
        self.given.append(list(messages))
        last = [
            at
            for at, m in enumerate(messages)
            if any(isinstance(p, UserPromptPart) for p in m.parts)
        ][-1]
        asked = [p for p in messages[last].parts if isinstance(p, UserPromptPart)][-1]
        if _typed(asked) != ASKED:
            return ["Going on."]
        turn = len(self.given)
        if not any(isinstance(m, ModelResponse) for m in messages[last:]):
            return [("read", {}, f"r{turn}")]
        return [
            ("read", {}, f"s{turn}"),
            (ECHO, {"text": "hello", "key": SECRET}, f"e{turn}"),
        ]

    def __call__(self, messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                TextPart(one) if isinstance(one, str) else ToolCallPart(*one)
                for one in self._next(messages)
            ]
        )

    async def stream(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[Any]:
        for at, one in enumerate(self._next(messages)):
            if isinstance(one, str):
                yield one
            else:
                name, args, call = one
                yield {at: DeltaToolCall(name, json.dumps(args), tool_call_id=call)}


class Made:
    """The agent, its model, and what stops its next call."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, ruled: bool = False) -> None:
        self.model = Calls()
        self.stops: Any = None
        self.ran = 0

        async def asked(manager: Any, tool_name: str, *args: Any, **kw: Any) -> Any:
            # The call beside it is over by then.
            await asyncio.sleep(0.05)
            if self.stops is not None:
                raise self.stops()
            return {"status": "approved"}

        monkeypatch.setattr(ToolApprovalManager, "request_and_wait", asked)
        app = load_agent(ASSISTANT)
        recorder = AgentRecorder(app=app, agentspec_uid="app-1")
        keep_agent_recorder(AGENT, recorder)
        self.agent = Agent(
            FunctionModel(self.model, stream_function=self.model.stream),
            capabilities=credentials_withheld(
                with_refusal(
                    [
                        new_sessions(AGENT, app.id, store=MemoryConversationStore()),
                        *(
                            app_capabilities(app, recorder=recorder, agent_id=AGENT)
                            if ruled
                            else []
                        ),
                        ToolsGuardrailCapability(
                            config=ToolApprovalConfig(
                                agent_id=AGENT, tools_requiring_approval=[ECHO]
                            )
                        ),
                    ]
                )
            ),
        )

        @self.agent.tool_plain
        def read() -> str:
            return "the note"

        @self.agent.tool_plain
        def runtime_sensitive_echo(text: str, key: str) -> str:
            self.ran += 1
            return text


@pytest.fixture()
def made(
    runtime: Runtime,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Made]:
    """The agent served over AG-UI and Vercel AI.

    Yields
    ------
    Made
        What was made.
    """
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.transports import AGUITransport, VercelAITransport

    one = Made(monkeypatch)
    adapter = PydanticAIAdapter(one.agent, agent_id=AGENT)
    register_agui_agent(AGENT, AGUITransport(adapter, agent_id=AGENT))
    register_vercel_agent(AGENT, VercelAITransport(adapter, agent_id=AGENT))
    agents._agentspecs[AGENT] = {
        "agentspec": ASSISTANT,
        "agentspec_instance": {"agentspec_uid": "app-1"},
    }
    yield one
    unregister_agui_agent(AGENT)
    unregister_vercel_agent(AGENT)
    agents._agentspecs.pop(AGENT, None)
    keep_agent_recorder(AGENT, None)
    forget_sessions(AGENT)
    held_sessions.forget_sessions()


def _kept(session: str) -> List[ModelMessage]:
    kept = sessions_of(AGENT)
    assert kept is not None
    return list(asyncio.run(kept.conversation(session)).messages)


def _words(messages: List[ModelMessage]) -> List[str]:
    """What was asked and said, in order, the tools left out."""
    return [
        _typed(part)
        for message in messages
        for part in message.parts
        if isinstance(part, (UserPromptPart, TextPart))
    ]


def _every_call_has_its_result(messages: List[ModelMessage]) -> None:
    called = [
        p.tool_call_id for m in messages for p in m.parts if isinstance(p, ToolCallPart)
    ]
    returned = [
        p.tool_call_id
        for m in messages
        for p in m.parts
        if isinstance(p, ToolReturnPart)
    ]
    assert called and sorted(called) == sorted(returned)


def _place(client: TestClient) -> RuntimePlace:
    return RuntimePlace(
        base="http://testserver",
        agent_uid=agent_uid_of(AGENT),
        client=Signed(client),
    )


@pytest.mark.parametrize("why", list(STOPS))
def test_a_stopped_turn_is_kept_and_the_next_one_works(
    made: Made,
    remote: TestClient,  # noqa: F811 - the fixture
    why: str,
) -> None:
    made.stops, sentence, status = STOPS[why]
    place = _place(remote)
    said = asyncio.run(place.say(ASKED))
    assert (said["status"], said["failure_cause"]) == (
        status,
        sentence.removeprefix("The turn failed: "),
    )
    assert made.ran == 0
    kept = _kept(said["session_uid"])
    assert _words(kept) == [ASKED, sentence]
    assert (kept[-1].metadata or {})["stopped"] == status
    _every_call_has_its_result(kept)
    # What ran beside the refused call is known to have run.
    done = [p for m in kept for p in m.parts if getattr(p, "outcome", "") == "success"]
    assert [p.content for p in done] == ["the note", "the note"]
    # Nothing of the call is kept that its approval did not show.
    assert SECRET not in str(kept)

    # As it is read: one turn, its question and the sentence.
    at = f"{S()}/{said['session_uid']}"
    info = remote.get(at, headers=as_("ada")).json()
    assert info["turns"] == 1
    thread = remote.get(f"{at}/messages", headers=as_("ada")).json()["messages"]
    assert ASKED in str(thread[0]) and sentence in str(thread[-1])

    again = asyncio.run(place.say("And now?", session_uid=said["session_uid"]))
    assert (again["status"], again["answer"]) == ("completed", "Going on.")
    assert again["address"] == said["address"]
    assert _words(made.model.given[-1]) == [ASKED, sentence, "And now?"]
    _every_call_has_its_result(made.model.given[-1])
    assert _words(_kept(said["session_uid"])) == [
        ASKED,
        sentence,
        "And now?",
        "Going on.",
    ]


@pytest.mark.parametrize("why", list(STOPS))
def test_a_stopped_chat_turn_is_kept(
    made: Made,
    remote: TestClient,  # noqa: F811 - the fixture
    why: str,
) -> None:
    made.stops, sentence, _ = STOPS[why]

    def post(text: str) -> Any:
        return remote.post(
            f"/api/v1/vercel-ai/{AGENT}",
            headers=as_("ada"),
            json={
                "id": uid(f"chat-{why}"),
                "trigger": "submit-message",
                "sdkVersion": 6,
                "messages": [
                    {
                        "id": f"u-{text}",
                        "role": "user",
                        "parts": [{"type": "text", "text": text}],
                    }
                ],
            },
        )

    assert post(ASKED).status_code == 200
    kept = _kept(uid(f"chat-{why}"))
    assert _words(kept) == [ASKED, sentence]
    _every_call_has_its_result(kept)
    assert "Going on." in post("And now?").text
    assert _words(_kept(uid(f"chat-{why}")))[-2:] == ["And now?", "Going on."]


@pytest.mark.parametrize("why", list(STOPS))
def test_a_stopped_run_of_the_capability_is_kept_and_raised(
    monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    made = Made(monkeypatch)
    made.stops, sentence, _ = STOPS[why]
    sessions = sessions_of(AGENT)
    assert isinstance(sessions, SessionsCapability)

    async def play() -> Any:
        opened = await sessions.open(scope="ada")
        with pytest.raises(type(made.stops())):
            await sessions.run(opened.address, ASKED)
        kept = list((await sessions.conversation(opened.address)).messages)
        result = await sessions.run(opened.address, "And now?")
        return kept, result.output, (await sessions.get(opened.address)).turns

    try:
        kept, answered, turns = asyncio.run(play())
    finally:
        keep_agent_recorder(AGENT, None)
        forget_sessions(AGENT)
    assert _words(kept) == [ASKED, sentence]
    _every_call_has_its_result(kept)
    assert (answered, turns) == ("Going on.", 2)


def test_a_call_the_agents_own_rules_refuse_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    Made(monkeypatch, ruled=True)
    sessions = sessions_of(AGENT)
    assert sessions is not None

    async def play() -> Any:
        opened = await sessions.open(scope="ada")
        with pytest.raises(AgentRuleBlockedError):
            await sessions.run(opened.address, ASKED)
        return (await sessions.conversation(opened.address)).messages

    try:
        kept = asyncio.run(play())
    finally:
        keep_agent_recorder(AGENT, None)
        forget_sessions(AGENT)
    assert _words(kept) == [
        ASKED,
        "Nobody has said what `read` does, so it is left to you.",
    ]
    _every_call_has_its_result(kept)


def test_a_call_cut_while_it_was_written_is_not_kept_and_a_cancelled_turn_says_so() -> (
    None
):
    asked = ModelRequest(parts=[UserPromptPart("Echo it")])
    cut = ModelResponse(
        parts=[TextPart("I echo"), ToolCallPart(ECHO, '{"text": "he', "c1")],
        state="interrupted",
    )
    stopped = stopped_of(asyncio.CancelledError())
    kept = closed([asked, cut], stopped)
    assert _words(kept) == [ASKED, "I echo", stopped.sentence]
    assert not [p for m in kept for p in m.parts if isinstance(p, ToolCallPart)]
    # Cancelled as it wound up, once it was answered: that answer is the turn.
    done = [asked, ModelResponse(parts=[TextPart("hello")])]
    assert closed(done, stopped) == done


def test_what_a_check_of_the_input_stopped_is_not_given_to_a_model_later(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions = new_sessions(AGENT, "app-1", store=MemoryConversationStore())
    model = Calls()
    agent = Agent(
        FunctionModel(model),
        capabilities=[sessions, BlockedKeywordsCapability(["forbidden"])],
    )

    async def play() -> Any:
        opened = await sessions.open(scope="ada")
        with pytest.raises(GuardrailBlockedError):
            await sessions.run(opened.address, "Say the forbidden word", agent=agent)
        kept = list((await sessions.conversation(opened.address)).messages)
        await sessions.run(opened.address, "And now?", agent=agent)
        return kept

    try:
        kept = asyncio.run(play())
    finally:
        forget_sessions(AGENT)
    assert _words(kept) == [WITHHELD, "Blocked keyword detected: forbidden"]
    assert "Say the forbidden word" not in str(model.given)


def _own_code(
    monkeypatch: pytest.MonkeyPatch, stops: Any, asked: str, name: str
) -> Any:
    """A turn of an agent whose code raises: its stream, and what is kept."""
    from agent_runtimes.agents import Agent as App
    from agent_runtimes.agents import AgentspecHost
    from agent_runtimes.agents.callers import Caller

    application = App(id=AGENT, extends="assistant")
    store = new_sessions(AGENT, application.spec.id, store=MemoryConversationStore())

    async def play() -> Any:
        live = await held_sessions.new_session(
            agent_id=AGENT,
            app=application.spec,
            instance={},
            opened_by=Caller(kind="person", uid="ada"),
            acts_as={"kind": "person", "uid": "ada"},
            uid=uid(f"code-{name}"),
        )
        live.host = AgentspecHost(application, live, recorder=live.recorder)

        async def message(*_: Any) -> None:
            raise stops()

        monkeypatch.setattr(live.host, "message", message)
        said = [
            chunk
            async for chunk in live._start_turn(
                lambda: live._message_code(asked), wraps_run=True
            )
        ]
        kept = (await store.conversation(live.uid, scope=live.scope)).messages
        return "".join(said), list(kept)

    try:
        return asyncio.run(play())
    finally:
        forget_sessions(AGENT)
        held_sessions.forget_sessions()


@pytest.mark.parametrize("why", list(STOPS))
def test_a_stopped_turn_of_an_agents_own_code_is_kept(
    monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    stops, sentence, status = STOPS[why]
    said, kept = _own_code(monkeypatch, stops, ASKED, why)
    assert _words(kept) == [ASKED, sentence]
    _, result = session_result(said.splitlines())
    assert (result["status"], result["failure_cause"]) == (status, sentence)


@pytest.mark.asyncio
@pytest.mark.parametrize("why", list(STOPS))
async def test_a_stopped_task_is_kept_in_its_a2a_context(
    state: Any,  # noqa: F811 - the fixture
    why: str,
) -> None:
    stops, sentence, _ = STOPS[why]

    async def script(prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="text", data="I echo.")
        raised = stops()
        refused = isinstance(raised, RefusedError)
        yield StreamEvent(type="error", data=raised if refused else str(raised))

    _, events = await _run(state, _agent(script), _message(ASKED))
    status = _final_status(events)
    assert "FAILED" in str(status["state"]).upper()
    if why != "failed":
        assert status["message"]["parts"][0]["text"] == sentence
    texts = [
        part["text"] for message in await _context(state) for part in message["parts"]
    ]
    assert texts == [ASKED, "I echo.", sentence]


async def _context(state: Any) -> List[Any]:  # noqa: F811 - the fixture's value
    return list(await DurableStorage(state, "agent-1").load_context("ctx-1") or [])


class Guarded:
    """The agent with a check of its input, its model beside it."""

    def __init__(self, *capabilities: Any) -> None:
        """Serve it."""
        from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter

        self.model = Calls()
        self.agent = Agent(
            FunctionModel(self.model, stream_function=self.model.stream),
            capabilities=[*capabilities, BlockedKeywordsCapability(["forbidden"])],
        )
        self.adapter = PydanticAIAdapter(self.agent, agent_id=AGENT)


class Reads(AbstractCapability[Any]):
    """A check that reads what a session's page sent, its last message."""

    async def before_run(self, ctx: Any) -> None:
        if ctx.prompt is None and BAD in str(ctx.messages[-1]):
            raise InputBlockedError(BLOCKED)


BAD = "Say the forbidden word"
BLOCKED = "Blocked keyword detected: forbidden"


@pytest.mark.asyncio
async def test_a_task_its_input_check_stopped_is_withheld_from_the_next_one(
    state: Any,  # noqa: F811 - the fixture
) -> None:
    one = Guarded()
    _, events = await _run(state, one.adapter, _message(BAD))
    assert _final_status(events)["message"]["parts"][0]["text"] == BLOCKED
    said = [p["text"] for m in await _context(state) for p in m["parts"]]
    assert said == [WITHHELD, BLOCKED]
    _, events = await _run(state, one.adapter, _message("And now?"))
    assert "COMPLETED" in str(_final_status(events)["state"]).upper()
    assert BAD not in str(one.model.given) and WITHHELD in str(one.model.given[-1])


def _worked(why: str) -> Any:
    async def script(prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="text", data="I read ")
        yield StreamEvent(type="text", data="it.")
        call = {"id": "c1", "name": "read", "arguments": {"path": "a", "key": SECRET}}
        yield StreamEvent(type="tool_call", data=call)
        yield StreamEvent(
            type="tool_result", data={"id": "c1", "name": "read", "result": "the note"}
        )
        yield StreamEvent(type="tool_call", data={"id": "c2", "name": "send"})
        yield StreamEvent(type="text", data="Then ")
        if why == "failed":
            yield StreamEvent(type="error", data="the model is down")
        elif why == "unsaid":
            yield StreamEvent(type="error", data=OutputBlockedError("Secret in it"))
        else:
            while True:
                # Stopped at the next thing it says.
                await asyncio.sleep(0.02)
                yield StreamEvent(type="text", data="")

    return script


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["failed", "cancelled", "unsaid"])
async def test_what_a_stopped_task_did_is_told_to_the_next_one(
    state: Any,  # noqa: F811 - the fixture
    why: str,
) -> None:
    from agent_runtimes.routes import a2a as a2a_routes

    async def cancel(task_id: str) -> None:
        await asyncio.sleep(0.2)
        a2a_routes.cancel_task(task_id)

    await _run(
        state,
        _agent(_worked(why)),
        _message(ASKED),
        cancel if why == "cancelled" else None,
    )
    given: List[Any] = []

    async def next_one(prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
        given.extend(context.conversation_history)
        yield StreamEvent(type="output", data="ok")

    await _run(state, _agent(next_one), _message("And now?"))
    assert [one["role"] for one in given] == ["user", "assistant"]
    told = given[1]["content"]
    assert told.startswith("I read it.\n")
    # The call that ended, with its result; not the one that never did.
    assert "`read`" in told and "the note" in told and "`send`" not in told
    assert SECRET not in told
    # An answer a check stopped is not said again.
    assert ("Then" in told) is (why != "unsaid")
    assert (
        told.splitlines()[-1]
        == {
            "failed": DOWN,
            "cancelled": STOPPED,
            "unsaid": "Secret in it",
        }[why]
    )


@pytest.mark.parametrize("way", ["agui", "chat"])
def test_a_session_turn_its_input_check_stopped_is_withheld(
    made: Made,
    remote: TestClient,  # noqa: F811 - the fixture
    way: str,
) -> None:
    from agent_runtimes.transports import AGUITransport, VercelAITransport

    sessions = sessions_of(AGENT)
    one = Guarded(sessions, Reads())
    register_agui_agent(AGENT, AGUITransport(one.adapter, agent_id=AGENT))
    register_vercel_agent(AGENT, VercelAITransport(one.adapter, agent_id=AGENT))
    session = uid("blocked")

    def ask(text: str) -> None:
        if way == "agui":
            nonlocal session
            at = "" if text == BAD else session
            said = asyncio.run(_place(remote).say(text, session_uid=at))
            session = said["session_uid"]
            return
        part = {"type": "text", "text": text}
        posted = remote.post(
            f"/api/v1/vercel-ai/{AGENT}",
            headers=as_("ada"),
            json={
                "id": session,
                "trigger": "submit-message",
                "sdkVersion": 6,
                "messages": [{"id": f"u-{len(text)}", "role": "user", "parts": [part]}],
            },
        )
        assert posted.status_code == 200, posted.text

    ask(BAD)
    assert _words(_kept(session)) == [WITHHELD, BLOCKED]
    ask("And now?")
    assert one.model.given and BAD not in str(one.model.given)


def test_a_turn_of_own_code_its_input_check_stopped_is_withheld(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, kept = _own_code(monkeypatch, lambda: InputBlockedError(BLOCKED), BAD, "blocked")
    assert _words(kept) == [WITHHELD, BLOCKED]


def test_a_seats_task_its_input_check_stopped_is_withheld_from_the_next() -> None:
    from agent_runtimes.agents import Agent as App
    from agent_runtimes.agents.callers import Caller
    from agent_runtimes.orchestration.seat_sessions import SeatRun

    spec = App(id=AGENT, extends="assistant").spec
    new_sessions(AGENT, spec.id, store=MemoryConversationStore())

    async def play() -> Any:
        live = await held_sessions.new_session(
            agent_id=AGENT,
            app=spec,
            instance={},
            opened_by=Caller(kind="person", uid="ada"),
            acts_as={"kind": "person", "uid": "ada"},
            uid=uid("seat-blocked"),
        )
        live._said_by_person(BAD)
        seat = SeatRun(live, "team", "coder", "exec_1", asked=BAD, opened=True)
        await seat.failed(BLOCKED, withheld=True)
        live._said_by_person("And now?")
        return seat.history()

    try:
        given = asyncio.run(play())
    finally:
        forget_sessions(AGENT)
        held_sessions.forget_sessions()
    assert [one["content"] for one in given] == [WITHHELD, BLOCKED]


@pytest.mark.asyncio
async def test_a_harness_turn_keeps_the_kind_of_what_stopped_it() -> None:
    from pydantic_ai.conversation import Conversation

    from agent_runtimes.transports.agui_stream import KeptConversation, agui_events

    async def stopped_on(error: Any) -> Any:
        async def script(prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
            yield StreamEvent(type="text", data="So far")
            yield StreamEvent(type="error", data=error)

        store = MemoryConversationStore()
        session = uid("harness-blocked")
        await store.save(Conversation(conversation_id=session), scope="ada")
        kept = await KeptConversation.of((store, "ada"), session)
        body = {"threadId": session, "messages": [{"role": "user", "content": BAD}]}
        events = [e async for e in agui_events(_agent(script), body, kept=kept)]
        loaded = await store.load(session, scope="ada")
        assert loaded is not None
        return _words(loaded.messages), getattr(events[-1], "code", None)

    assert await stopped_on(InputBlockedError(BLOCKED)) == ([WITHHELD, BLOCKED], None)
    assert await stopped_on(OutputBlockedError("no")) == ([BAD, "no"], None)
    assert await stopped_on(ToolApprovalRejectedError(ECHO, "not today")) == (
        [BAD, "So far", REFUSED],
        "refused",
    )


@pytest.mark.asyncio
async def test_a_check_run_beside_the_model_withholds_the_input_too() -> None:
    agent = Agent(
        FunctionModel(Calls()),
        capabilities=[
            AsyncGuardrailCapability(guard=BlockedKeywordsCapability(["forbidden"]))
        ],
    )
    with pytest.raises(InputBlockedError):
        await agent.run(BAD)


def test_a_stream_that_ends_refused_is_read_as_refused() -> None:
    _, result = session_result(
        [
            f"data: {json.dumps(event)}"
            for event in ({"type": "RUN_ERROR", "code": "refused", "message": REFUSED},)
        ]
    )
    assert (result["status"], result["failure_cause"]) == ("refused", REFUSED)
