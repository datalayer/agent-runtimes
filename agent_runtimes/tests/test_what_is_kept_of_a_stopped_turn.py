# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What is kept of a turn that stopped, by every saver, for every cause.

One function says it (`sessions.stopped.what_is_kept`). Each way a turn runs
is played here with the same agent, its real checks and its model, and
everything the turn left is read at once: the conversation, the record, the
session's name and its listing.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from typing import Any, AsyncIterator, Dict, Iterator, List
from uuid import uuid4

import pytest
from pydantic_ai import Agent, ToolOutput
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    PartDeltaEvent,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.agents.callers import Caller
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.session_kinds import agentspec_uid_of_runtime_agent
from agent_runtimes.guardrails.common import (
    STOPPED_KEY,
    WITHHELD,
    InputBlockedError,
    OutputBlockedError,
    imported,
)
from agent_runtimes.guardrails.execution_hooks import (
    InputGuardCapability,
    OutputGuardCapability,
)
from agent_runtimes.routes.agui import register_agui_agent, unregister_agui_agent
from agent_runtimes.sessions import (
    MemoryConversationStore,
    forget_sessions,
    new_sessions,
)
from agent_runtimes.sessions.stopped import (
    CANCELLED,
    NO_RESULT,
    Progress,
    Stopped,
    question_to_name,
    stopped_of,
    what_is_kept,
    words_of,
)
from agent_runtimes.tests.test_a2a_worker_pause_and_steer import (
    _agent as _a2a_agent,
)
from agent_runtimes.tests.test_a2a_worker_pause_and_steer import (  # noqa: F401 - the fixture
    _message,
    _run,
    state,
)
from agent_runtimes.tests.test_acp_route_pause_and_steer import (  # noqa: F401 - the fixture
    _prompt,
    client,
    session,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - the fixture
    ASSISTANT,
    Runtime,
    runtime,
    uid,
)
from agent_runtimes.transports import AGUITransport, VercelAITransport

AGENT = "kept-assistant"
BLOCKED_QUESTION = "marzipan please"
BLOCKED_ANSWER = "pralines for you"
FIRST, NEXT = "Good morning", "And now"
SO_FAR = "So far"
#: A credential an exception says, built so that no scan takes it for one.
KEY = "sk-" + "a1B2c3D4" * 4

#: What each cause is asked, and what of the turn is kept in words.
CAUSES: Dict[str, str] = {
    "question": BLOCKED_QUESTION,
    "earlier": FIRST,
    "answer": "Answer wrongly",
    "answer cut": "Answer wrongly, cut",
    "failure": "Break down",
    "cancel": "Hang on",
}


class Cuts(AbstractCapability[Any]):
    """A check of the answer as it is streamed: it stops it midway."""

    async def wrap_run_event_stream(self, ctx: Any, *, stream: Any) -> Any:
        """Pass the answer on, up to its second piece when asked to cut it."""
        async for event in stream:
            yield event
            if isinstance(event, PartDeltaEvent) and "cut" in str(ctx.messages):
                raise OutputBlockedError("Output blocked by guard function")


class Played:
    """The agent, its checks, its model, and every question its check read."""

    def __init__(self, *savers: Any) -> None:
        self.read: List[str] = []
        self.given: List[str] = []
        self.down = False
        self.hangs = asyncio.Event()
        self._resumed = asyncio.Event()
        store = new_sessions(AGENT, "assistant", store=MemoryConversationStore())
        self.sessions = store
        self.agent = Agent(
            FunctionModel(self._answer, stream_function=self._stream),
            # The checks last: a saver before them is given nothing early.
            capabilities=[
                store,
                *savers,
                Cuts(),
                OutputGuardCapability(guard=lambda text: BLOCKED_ANSWER not in text),
                InputGuardCapability(guard=self._check),
            ],
        )
        self.adapter = PydanticAIAdapter(self.agent, agent_id=AGENT)

    def _check(self, text: str) -> bool:
        if self.down:
            raise RuntimeError("the guard is down")
        self.read.append(text.split("\n")[0])
        return BLOCKED_QUESTION not in text

    def _pieces(self, messages: List[ModelMessage]) -> List[str]:
        self.given.append(str(messages))
        asked = [
            str(part.content)
            for message in messages
            for part in message.parts
            if isinstance(part, UserPromptPart)
        ][-1]
        for cause, pieces in (
            ("Answer wrongly", BLOCKED_ANSWER.partition(" ")[::2]),
            ("Break down", (SO_FAR, "!fail")),
            ("Hang on", (SO_FAR, "!hang")),
        ):
            if asked.startswith(cause):
                return [
                    f"{pieces[0]} " if pieces[1][0] != "!" else pieces[0],
                    pieces[1],
                ]
        return ["Fine."]

    async def _stream(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        for piece in self._pieces(messages):
            if piece == "!fail":
                raise RuntimeError(f"the model is down: {KEY}")
            if piece == "!hang":
                self.hangs.set()
                await self._resumed.wait()
                piece = "."
            yield piece

    def goes_on(self) -> None:
        """Say the next thing, where it hung."""
        self._resumed.set()

    async def _answer(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        said = [piece async for piece in self._stream(messages, info)]
        return ModelResponse(parts=[TextPart("".join(said))])


class Route:
    """One way a turn runs: how it is asked, and all it left."""

    #: Whether what the agent said before it stopped is kept.
    keeps_what_was_said = True
    records = False

    def __init__(self, played: Played) -> None:
        self.played = played
        self.heard: List[str] = []

    async def ask(self, text: str) -> None:
        """Run a turn to its end, whatever that is."""
        raise NotImplementedError

    async def cancel(self, text: str) -> None:
        """Run a turn, and cancel it once its agent said something."""
        asked = asyncio.ensure_future(self.ask(text))
        await asyncio.wait_for(self.played.hangs.wait(), 10)
        await asyncio.sleep(0.05)
        asked.cancel()
        with suppress(asyncio.CancelledError):
            await asked

    async def saved(self) -> str:
        """Everything kept, as one text."""
        raise NotImplementedError


class OfTheCapability(Route):
    """`SessionsCapability.run`, the one call of an agent's own code."""

    async def ask(self, text: str) -> None:
        """Run it in one session."""
        if not await self.played.sessions.list():
            await self.played.sessions.open(scope="ada", session_uid=uid("kept"))
        with suppress(Exception):
            await self.played.sessions.run(uid("kept"), text)

    async def saved(self) -> str:
        """The conversation and its listing."""
        kept = await self.played.sessions.conversation(uid("kept"))
        return f"{kept.messages} {await self.played.sessions.list()}"


class OfASession(Route):
    """A session's turn over AG-UI: the chat, `ask_agent`, a channel."""

    records = True
    live: Any = None

    def app(self) -> Any:
        """The agent it is a session of."""
        return load_agent(ASSISTANT)

    async def open(self) -> Any:
        """Hold the session, once."""
        if self.live is None:
            self.live = await held_sessions.new_session(
                agent_id=AGENT,
                app=self.app(),
                instance={"agentspec_uid": agentspec_uid_of_runtime_agent("assistant")},
                opened_by=Caller(kind="person", uid="ada"),
                acts_as={"kind": "person", "uid": "ada"},
                uid=uid("kept"),
            )
        return self.live

    async def ask(self, text: str) -> None:
        """Send it as a chat does."""
        live = await self.open()
        body = {"messages": [{"id": str(uuid4()), "role": "user", "content": text}]}
        async for event in live.run_agui(body, agent_props={}, bearer=""):
            self.heard.append(str(event))

    async def cancel(self, text: str) -> None:
        """Speak over it."""
        asked = asyncio.ensure_future(self.ask(text))
        await asyncio.wait_for(self.played.hangs.wait(), 10)
        await asyncio.sleep(0.05)
        await self.live.interrupt()
        await self.live._sync()
        await asked

    async def saved(self) -> str:
        """The store, its record, its name, what is told of it."""
        live = self.live
        kept = await self.played.sessions.conversation(live.uid)
        recorder = live.recorder
        record = [*recorder.entries_of(live.uid), *recorder._pending.get(live.uid, [])]
        listed = await self.played.sessions.list()
        return f"{kept.messages} {record} {live.describe()} {live.thread()} {listed}"


class OfAChat(OfASession):
    """A session's turn over Vercel AI."""

    async def ask(self, text: str) -> None:
        """Send it as the route does."""
        from starlette.requests import Request

        live = await self.open()
        part = {"type": "text", "text": text}
        body = {
            "id": live.uid,
            "trigger": "submit-message",
            "sdkVersion": 6,
            "messages": [{"id": str(uuid4()), "role": "user", "parts": [part]}],
        }

        async def receive() -> Any:
            return {"type": "http.request", "body": json.dumps(body).encode()}

        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/",
                "headers": [(b"content-type", b"application/json")],
            },
            receive,
        )
        turn = live.chat_turn(text, "")
        response: Any = await VercelAITransport(
            self.played.adapter, agent_id=AGENT
        ).handle_vercel_request(request, conversation=turn.conversation)
        async for chunk in turn.stream(response.body_iterator):
            self.heard.append(str(chunk))


class OfItsCode(OfASession):
    """A session whose agent is code that asks the agent."""

    records = False
    # What it says is its code's to say: nothing was, before it stopped.
    keeps_what_was_said = False

    def app(self) -> Any:
        """The agent its code is."""
        from agent_runtimes.agents import Agent as App

        return App(id=AGENT, extends="assistant").spec

    async def ask(self, text: str) -> None:
        """Ask the agent from its code, as a turn of the session."""
        live = await self.open()
        if live.host is None:
            from agent_runtimes.agents import Agent as App
            from agent_runtimes.agents import AgentspecHost

            live.host = AgentspecHost(
                App(id=AGENT, extends="assistant"), live, recorder=live.recorder
            )

            async def message(_: Any, said: str) -> None:
                kept = await self.played.sessions.conversation(live.uid)
                await self.played.agent.run(said, message_history=kept.messages)
                live._said_by_agent("fine", "Fine.")

            live.host.message = message
        async for event in live._start_turn(
            lambda: live._message_code(text), wraps_run=True
        ):
            self.heard.append(str(event))


class OfATask(Route):
    """A task over A2A."""

    def __init__(self, played: Played, store: Any) -> None:
        super().__init__(played)
        self.store = store

    async def ask(self, text: str, during: Any = None) -> None:
        """Send it."""
        await _run(self.store, self.played.adapter, _message(text), during)

    async def cancel(self, text: str) -> None:
        """Cancel it, as the route does."""
        from agent_runtimes.routes import a2a as a2a_routes

        async def during(task_id: str) -> None:
            await asyncio.wait_for(self.played.hangs.wait(), 10)
            await asyncio.sleep(0.05)
            a2a_routes.cancel_task(task_id)
            # It is heard at the next thing the agent says.
            self.played.goes_on()

        await self.ask(text, during)

    async def saved(self) -> str:
        """The context."""
        from agent_runtimes.tests.test_stopped_turns_are_kept import _context

        return str(await _context(self.store))


class OfASeat(OfATask):
    """A seat's task, which has a session beside its context."""

    def __init__(self, played: Played, store: Any, patch: Any) -> None:
        super().__init__(played, store)
        self.session = OfASession(played)
        from agent_runtimes.orchestration import seat_sessions

        async def seat_run(_: Any, __: Any, ___: Any, ____: Any, prompt: str) -> Any:
            live = await self.session.open()
            live._said_by_person(prompt)
            return seat_sessions.SeatRun(
                live, "team", "coder", "exec_1", asked=prompt, opened=True
            )

        patch.setattr(seat_sessions, "seat_run", seat_run)

    async def saved(self) -> str:
        """The context, its session and the record of both."""
        return f"{await super().saved()} {await self.session.saved()}"


class OfAHarness(Route):
    """A turn over AG-UI whose transport keeps the conversation as words."""

    def __init__(self, played: Played) -> None:
        super().__init__(played)
        self.store = MemoryConversationStore()
        self.opened = False

    async def ask(self, text: str) -> None:
        """Run it on its kept conversation."""
        from agent_runtimes.transports.agui_stream import KeptConversation, agui_events

        if not self.opened:
            self.opened = True
            await self.store.save(Conversation(conversation_id=uid("kept")), scope="a")
        kept = await KeptConversation.of((self.store, "a"), uid("kept"))
        body = {
            "threadId": uid("kept"),
            "messages": [{"role": "user", "content": text}],
        }
        async for event in agui_events(self.played.adapter, body, kept=kept):
            self.heard.append(str(event))

    async def saved(self) -> str:
        """The conversation."""
        kept = await self.store.load(uid("kept"), scope="a")
        assert kept is not None
        return str(kept.messages)


ROUTES = ("capability", "session", "chat", "code", "a2a", "seat", "harness")


@pytest.fixture()
def played(runtime: Runtime) -> Iterator[Played]:  # noqa: F811 - the fixture
    """
    Serve the agent.

    Yields
    ------
    Played
        What its check read, and its model.
    """
    one = Played()
    register_agui_agent(AGENT, AGUITransport(one.adapter, agent_id=AGENT))
    yield one
    unregister_agui_agent(AGENT)
    forget_sessions(AGENT)
    held_sessions.forget_sessions()


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", list(CAUSES))
@pytest.mark.parametrize("way", ROUTES)
async def test_nothing_a_check_blocked_is_left_anywhere(
    played: Played,
    state: Any,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    way: str,
    cause: str,
) -> None:
    route: Any = {
        "capability": lambda: OfTheCapability(played),
        "session": lambda: OfASession(played),
        "chat": lambda: OfAChat(played),
        "code": lambda: OfItsCode(played),
        "a2a": lambda: OfATask(played, state),
        "seat": lambda: OfASeat(played, state, monkeypatch),
        "harness": lambda: OfAHarness(played),
    }[way]()
    asked = CAUSES[cause]
    if cause == "earlier":
        # It stopped before its check read it.
        played.down = True
        await route.ask(BLOCKED_QUESTION)
        played.down = False
    if cause == "cancel":
        if way == "harness":
            pytest.skip("its session keeps a cancelled turn, not its transport")
        await route.cancel(asked)
    else:
        await route.ask(asked)

    saved = await route.saved()
    if cause == "earlier" and route.records:
        # The record is never rewritten: it has the turn that stopped first,
        # whose question no check had read.
        recorder = route.live.recorder
        saved = saved.replace(str(recorder.entries_of(route.live.uid)[:-1])[1:-1], "")
    for blocked in (BLOCKED_QUESTION, *BLOCKED_ANSWER.split(" ")[:1], KEY):
        assert blocked not in saved, saved
    # Nor was a credential told to whoever reads the turn's stream.
    assert KEY not in "".join(route.heard)
    # What no check stopped is kept, with what the agent said before it.
    assert (WITHHELD in saved) is (cause in ("question", "earlier"))
    if cause != "question":
        assert asked in saved
    if cause in ("failure", "cancel") and route.keeps_what_was_said:
        assert SO_FAR in saved

    # The next turn: what no check had read is read, and nothing else is.
    played.read.clear()
    await route.ask(NEXT)
    assert [one for one in played.read if one == NEXT] == [NEXT]
    assert BLOCKED_QUESTION not in played.read
    assert BLOCKED_QUESTION not in str(played.given)
    assert BLOCKED_ANSWER not in played.given[-1]
    # Its next turn names a session its first one did not.
    live = getattr(route, "live", None)
    if live is not None:
        assert live.name == (NEXT if cause == "question" else asked)


@pytest.mark.asyncio
@pytest.mark.parametrize("way", ROUTES)
async def test_a_question_no_check_read_is_read_at_the_next_turn(
    played: Played,
    state: Any,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    way: str,
) -> None:
    route: Any = {
        "capability": lambda: OfTheCapability(played),
        "session": lambda: OfASession(played),
        "chat": lambda: OfAChat(played),
        "code": lambda: OfItsCode(played),
        "a2a": lambda: OfATask(played, state),
        "seat": lambda: OfASeat(played, state, monkeypatch),
        "harness": lambda: OfAHarness(played),
    }[way]()
    played.down = True
    await route.ask(FIRST)
    played.down = False
    assert played.read == []
    await route.ask(NEXT)
    assert played.read == [FIRST, NEXT]
    await route.ask("Thanks")
    assert played.read == [FIRST, NEXT, "Thanks"]


ASKED = ModelRequest(parts=[UserPromptPart(FIRST)])
BEFORE = ModelRequest(parts=[UserPromptPart(BLOCKED_QUESTION)])


def _said(*parts: Any, **more: Any) -> ModelResponse:
    return ModelResponse(
        parts=[TextPart(p) if isinstance(p, str) else p for p in parts], **more
    )


@pytest.mark.parametrize(
    "error,turn,kept",
    [
        (InputBlockedError("no", (FIRST,)), [], [WITHHELD, "no"]),
        # What was said after a question that is withheld goes with it.
        (InputBlockedError("no", (FIRST,)), [_said("You said")], [WITHHELD, "no"]),
        (
            InputBlockedError("no", (BLOCKED_QUESTION,), asked=False),
            [],
            [FIRST, "no"],
        ),
        (OutputBlockedError("no"), [_said("pralines")], [FIRST, "no"]),
        (
            OutputBlockedError("no"),
            [_said("pralines", state="interrupted")],
            [FIRST, "no"],
        ),
        (
            OutputBlockedError("no"),
            [
                _said("Reading", ToolCallPart("read", {}, "c1")),
                ModelRequest(parts=[ToolReturnPart("read", "a note", "c1")]),
                _said("pralines", state="interrupted"),
            ],
            [FIRST, "Reading", "no"],
        ),
        (
            RuntimeError("down"),
            [_said("Fine")],
            [FIRST, "Fine", "The turn failed: down"],
        ),
        (asyncio.CancelledError(), [_said("Fine")], [FIRST, "Fine"]),
    ],
)
def test_one_function_says_what_is_kept(error: Any, turn: Any, kept: Any) -> None:
    stopped = stopped_of(error)
    given = [ASKED, *turn]
    one = what_is_kept(stopped, given, [BEFORE])
    assert [words_of(m) for m in one.turn if words_of(m)] == kept
    assert one.asked == kept[0] and one.answered == "\n\n".join(kept[1:])
    blocked = BLOCKED_QUESTION in stopped.texts
    assert words_of(one.earlier[0]) == (WITHHELD if blocked else BLOCKED_QUESTION)
    # What it was given is not changed; the turn says it stopped, and how.
    assert words_of(BEFORE) == BLOCKED_QUESTION and given == [ASKED, *turn]
    if stopped.kind != CANCELLED:
        assert (one.turn[-1].metadata or {})[STOPPED_KEY] == stopped.kind


def test_a_structured_answer_a_check_stopped_is_not_kept() -> None:
    answer = ToolCallPart("final_result", {"text": BLOCKED_ANSWER}, "c1")
    turn = [
        ASKED,
        _said(answer),
        ModelRequest(parts=[ToolReturnPart("final_result", "Done.", "c1")]),
    ]
    kept = what_is_kept(Stopped("no", unsaid=True), turn)
    assert BLOCKED_ANSWER not in str(kept.messages)
    assert NO_RESULT not in str(kept.messages)
    assert [words_of(m) for m in kept.turn] == [FIRST, "no"]


def test_what_a_blocked_answer_came_with_is_kept() -> None:
    """The calls finished in the response that gave it, and nothing it says."""
    given_by = frozenset({"final_result", "other_result", "c1"})
    turn = [
        ASKED,
        _said(
            TextPart(BLOCKED_ANSWER),
            ToolCallPart("look", {"at": "note"}, "c0"),
            ToolCallPart("final_result", {"text": BLOCKED_ANSWER}, "c1"),
            ToolCallPart("other_result", {"text": BLOCKED_ANSWER}, "c2"),
            ToolCallPart("late", {}, "c3"),
        ),
        ModelRequest(
            parts=[
                ToolReturnPart("final_result", "Done.", "c1"),
                ToolReturnPart("other_result", "Not used.", "c2"),
                ToolReturnPart("look", "a note", "c0"),
            ]
        ),
    ]
    kept = what_is_kept(Stopped("no", unsaid=True, given_by=given_by), turn)
    assert BLOCKED_ANSWER not in str(kept.messages)
    _, called, answered, why = kept.turn
    assert [part.tool_call_id for part in called.parts] == ["c0"]
    assert [part.content for part in answered.parts] == ["a note"]
    assert words_of(why) == "no"


def test_a_session_is_named_once_its_question_was_read() -> None:
    sentence = _said("no", metadata={STOPPED_KEY: "failed"})
    withheld = what_is_kept(Stopped("no", withheld=True), [ASKED]).turn[0]
    typed = ModelRequest(parts=[UserPromptPart(WITHHELD)])
    after = ModelRequest(parts=[UserPromptPart(NEXT)])
    assert question_to_name([]) is None
    assert question_to_name([ASKED]) is None
    assert question_to_name([ASKED, sentence]) is None
    assert question_to_name([ASKED, _said("Fine")]) is ASKED
    assert question_to_name(imported([ASKED, _said("Fine")])) is None
    assert question_to_name([ASKED, sentence, after, _said("Fine")]) is ASKED
    assert question_to_name([withheld, sentence, after, _said("Fine")]) is after
    # Known by its mark: a person may type the same words.
    assert question_to_name([typed, _said("Fine")]) is typed


def test_a_withheld_question_leaves_the_results_it_came_with() -> None:
    """Each call of the turns before it has its result still."""
    called = _said(ToolCallPart("read", {}, "c1"))
    result = ToolReturnPart("read", "a note", "c1")
    question = UserPromptPart(BLOCKED_QUESTION)
    blocked = stopped_of(InputBlockedError("no", (BLOCKED_QUESTION,)))
    earlier = stopped_of(InputBlockedError("no", (BLOCKED_QUESTION,), asked=False))
    together = ModelRequest(parts=[result, question], metadata={"id": "q"})
    apart = [ModelRequest(parts=[result]), ModelRequest(parts=[question])]
    for kept in (
        what_is_kept(blocked, [together], [called]),
        what_is_kept(blocked, apart, [called]),
        what_is_kept(earlier, [ASKED], [called, together]),
    ):
        parts = [part for message in kept.messages[1:] for part in message.parts]
        assert parts[0] is result and BLOCKED_QUESTION not in str(kept)
        assert WITHHELD in str(kept) and NO_RESULT not in str(kept)
    assert what_is_kept(blocked, [together]).turn[0].metadata == {
        "id": "q",
        "withheld": True,
    }


@pytest.mark.parametrize("way", ["capability", "session", "chat"])
@pytest.mark.parametrize("cause", ["whole", "beside", "cut"])
@pytest.mark.asyncio
async def test_an_answer_given_by_a_tool_is_left_out_and_work_done_is_not(
    played: Played, way: str, cause: str
) -> None:
    """Stopped whole, it is in the run's conversation, alone or beside the
    call it came with; cut, it is not yet.
    """

    async def model(
        messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[Any]:
        done = sum(isinstance(m, ModelResponse) for m in messages)
        name = info.output_tools[0].name
        args = json.dumps({"response": BLOCKED_ANSWER})
        looks = DeltaToolCall("look", "{}", tool_call_id="c1")
        if cause == "beside":
            yield {0: looks}
            yield {1: DeltaToolCall(name, args, tool_call_id="c2")}
        elif done == 0:
            yield {0: looks}
        elif cause == "whole":
            yield {0: DeltaToolCall(name, args, tool_call_id="c2")}
        else:
            raise OutputBlockedError("no")

    async def whole(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        parts: List[Any] = []
        async for calls in model(messages, info):
            one = next(iter(calls.values()))
            parts.append(ToolCallPart(one.name, one.json_args, one.tool_call_id))
        return ModelResponse(parts=parts)

    played.agent = Agent(
        FunctionModel(whole, stream_function=model),
        output_type=ToolOutput(str, name="give"),
        end_strategy="exhaustive",
        capabilities=[
            played.sessions,
            OutputGuardCapability(guard=lambda text: BLOCKED_ANSWER not in text),
        ],
    )

    @played.agent.tool_plain
    def look() -> str:
        return "a note"

    played.adapter = PydanticAIAdapter(played.agent, agent_id=AGENT)
    register_agui_agent(AGENT, AGUITransport(played.adapter, agent_id=AGENT))
    route: Any = {
        "capability": OfTheCapability,
        "session": OfASession,
        "chat": OfAChat,
    }[way](played)
    if way == "capability":
        await played.sessions.open(scope="ada", session_uid=uid("kept"))
        with suppress(Exception):
            await played.sessions.run(uid("kept"), FIRST, agent=played.agent)
    else:
        await route.ask(FIRST)
    saved = await route.saved()
    assert "pralines" not in saved, saved
    assert "a note" in saved and FIRST in saved


@pytest.mark.parametrize("ends", ["raised", "cancelled"])
@pytest.mark.asyncio
async def test_a_chat_whose_run_raises_is_recorded_as_it_is_kept(
    played: Played, ends: str
) -> None:
    route = OfAChat(played)
    live = await route.open()
    started = asyncio.Event()

    async def body() -> AsyncIterator[str]:
        started.set()
        if ends == "raised":
            raise InputBlockedError("no", (BLOCKED_QUESTION,))
        await asyncio.Event().wait()
        yield ""  # pragma: no cover - a stream

    asked = BLOCKED_QUESTION if ends == "raised" else FIRST
    turn = live.chat_turn(asked, "")

    async def read() -> None:
        async for _ in turn.stream(body()):
            pass

    reading = asyncio.ensure_future(read())
    await asyncio.wait_for(started.wait(), 5)
    if ends == "cancelled":
        reading.cancel()
    with suppress(InputBlockedError, asyncio.CancelledError):
        await reading
    with suppress(asyncio.CancelledError):
        await turn._run
    assert turn.kept is not None
    assert turn.kept.asked == (WITHHELD if ends == "raised" else FIRST)
    saved = await route.saved()
    assert BLOCKED_QUESTION not in saved and turn.kept.asked in saved


@pytest.mark.parametrize("seated", [True, False])
@pytest.mark.asyncio
async def test_a_task_whose_worker_is_cancelled_keeps_what_was_done(
    played: Played,
    state: Any,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    seated: bool,
) -> None:
    """In its context, and in the session of its seat when it has one."""
    seat = OfASeat(played, state, monkeypatch) if seated else None
    route = seat or OfATask(played, state)
    working = asyncio.ensure_future(route.ask(CAUSES["cancel"]))
    await asyncio.wait_for(played.hangs.wait(), 10)
    await asyncio.sleep(0.05)
    working.cancel()
    with suppress(asyncio.CancelledError):
        await working
    for saved in [
        await OfATask(played, state).saved(),
        *([await seat.session.saved()] if seat else []),
    ]:
        assert CAUSES["cancel"] in saved and SO_FAR in saved
        assert "stopped before it was answered" in saved
        assert "CancelledError" not in saved


def test_a_call_that_gave_no_result_is_said_to_have_started() -> None:
    """Before the answer it was giving; one it was writing is not one."""
    progress = Progress()
    progress.called({"id": "c0", "name": "look"})
    progress.answered({"id": "c0", "result": "a note"})
    progress.called({"id": "c1", "name": "send", "arguments": {"key": KEY}})
    progress.called({"id": "c2", "name": "half"}, started=False)
    # Told again once it ended: it is not a second one.
    progress.called({"id": "c0", "name": "look", "status": "completed"})
    started = '`send` with {"key": "[redacted]"} was started. ' + NO_RESULT
    done = "`look` answered: a note"
    assert [words_of(m) for m in progress.messages()] == [done, started, ""]
    progress.text(SO_FAR)
    assert [words_of(m) for m in progress.messages()] == [done, started, SO_FAR]
    kept = what_is_kept(Stopped("no"), [ASKED, *progress.messages()])
    assert kept.said == [done, started, SO_FAR, "no"]
    # Nor is it what an answer a check stopped goes with.
    kept = what_is_kept(Stopped("no", unsaid=True), [ASKED, *progress.messages()])
    assert kept.said == [done, started, "no"]


@pytest.mark.parametrize(
    "result,said",
    [
        (0, "answered: 0"),
        (False, "answered: False"),
        ([], "answered: []"),
        ({}, "answered: {}"),
        (None, "answered: nothing"),
        ("", "answered: nothing"),
    ],
)
def test_a_result_is_said_as_it_is(result: Any, said: str) -> None:
    progress = Progress()
    progress.called({"id": "c1", "name": "count"})
    progress.answered({"id": "c1", "result": result})
    assert words_of(progress.messages()[0]) == f"`count` {said}"


def test_a_call_that_failed_without_words_is_said_failed() -> None:
    progress = Progress()
    progress.answered({"id": "c1", "name": "count", "result": None, "error": ""})
    assert "failed" in words_of(progress.messages()[0])


@pytest.mark.asyncio
async def test_a_run_that_is_not_streamed_says_no_credential(played: Played) -> None:
    from agent_runtimes.adapters.base import AgentContext

    answer = await played.adapter.run(CAUSES["failure"], AgentContext(session_id="s"))
    assert "the model is down" in answer.content
    assert KEY not in f"{answer.content} {answer.metadata}"


@pytest.mark.parametrize("raised", [True, False])
@pytest.mark.asyncio
async def test_a_harness_turn_that_stops_keeps_the_calls_that_ended(
    raised: bool,
) -> None:
    """The next turn is told what was done, and does not do it again."""
    from agent_runtimes.adapters.base import StreamEvent
    from agent_runtimes.transports.agui_stream import KeptConversation, agui_events

    async def script(prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="text", data="Writing")
        call = {"id": "c1", "name": "write_file", "arguments": {"path": "a.txt"}}
        yield StreamEvent(type="tool_call", data=call)
        # Told again as it goes on, with less.
        yield StreamEvent(type="tool_call", data={**call, "arguments": {}})
        yield StreamEvent(
            type="tool_result", data={"id": "c1", "result": f"wrote {KEY}"}
        )
        yield StreamEvent(type="text", data="Next")
        if raised:
            raise RuntimeError(f"it broke: {KEY}")
        yield StreamEvent(type="error", data=f"it broke: {KEY}")

    store = MemoryConversationStore()
    await store.save(Conversation(conversation_id=uid("calls")), scope="a")
    kept = await KeptConversation.of((store, "a"), uid("calls"))
    body = {"threadId": uid("calls"), "messages": [{"role": "user", "content": "Go"}]}
    ran = [e async for e in agui_events(_a2a_agent(script), body, kept=kept)]
    told = (await KeptConversation.of((store, "a"), uid("calls"))).history()
    said = [str(one["content"]) for one in told]
    assert said[:2] == ["Go", "Writing"] and said[3] == "Next"
    assert said[2].startswith('`write_file` with {"path": "a.txt"} answered: wrote '), (
        said
    )
    assert "it broke" in said[4] and len(said) == 5
    # The id a client has each message under is the one it is kept under.
    ids = [e.message_id for e in ran if e.type.value == "TEXT_MESSAGE_START"]
    loaded = await store.load(uid("calls"), scope="a")
    assert loaded is not None
    assert [(m.metadata or {}).get("id") for m in loaded.messages][1::2] == ids
    last: Any = ran[-1]
    assert "it broke" in last.message and KEY not in f"{said}{last}"


def test_a_session_cancelled_under_a_harness_keeps_the_calls_that_ended() -> None:
    from agent_runtimes.agents.sessions import _follow

    progress = Progress()
    call = {"id": "c1", "name": "write_file", "arguments": {"path": "a.txt"}}
    for event in (
        {"type": "TOOL_CALL_START", "toolCallId": "c1", "toolCallName": "write_file"},
        {"type": "CUSTOM", "name": "datalayer.harness.tool_call", "value": call},
        {
            "type": "TOOL_CALL_RESULT",
            "toolCallId": "c1",
            "content": '{"result": "wrote it", "status": "completed"}',
        },
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m1", "delta": "So"},
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m1", "delta": " far"},
    ):
        _follow(progress, event)
    kept = what_is_kept(
        stopped_of(asyncio.CancelledError()), [ASKED, *progress.messages()]
    )
    assert kept.said[:2] == [
        '`write_file` with {"path": "a.txt"} answered: wrote it',
        SO_FAR,
    ]


@pytest.mark.parametrize("cause", list(CAUSES))
def test_an_acp_session_keeps_nothing_a_check_blocked(
    client: Any,  # noqa: F811 - the fixture
    cause: str,
) -> None:
    from agent_runtimes.adapters.base import StreamEvent
    from agent_runtimes.protocol_state import acp as acp_sessions
    from agent_runtimes.tests.test_acp_route_pause_and_steer import GatedAgent

    class Stops(GatedAgent):
        async def stream(self, prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
            if prompt == BLOCKED_QUESTION and cause == "earlier":
                raise RuntimeError("the guard is down")
            if cause == "question":
                raise InputBlockedError("no", (prompt,))
            if cause == "earlier":
                raise InputBlockedError("no", (BLOCKED_QUESTION,), asked=False)
            wrong = cause.startswith("answer")
            yield StreamEvent(type="text", data=BLOCKED_ANSWER if wrong else SO_FAR)
            if cause == "cancel":
                self.reached.set()
                await asyncio.Event().wait()
            error = OutputBlockedError("no") if wrong else RuntimeError(f"no {KEY}")
            yield StreamEvent(type="error", data=error)

    agent = Stops()
    with session(client, f"stops-{cause.replace(' ', '-')}", agent) as (wire, at, _):
        if cause == "earlier":
            wire.request("session/prompt", _prompt(at, BLOCKED_QUESTION))
        prompted = wire.send("session/prompt", _prompt(at, CAUSES[cause]))
        if cause == "cancel":
            assert agent.reached.wait(5)
            wire.notify("session/cancel", {"sessionId": at})
        answered = str(wire.answer(prompted))
        saved = [turn["text"] for turn in asyncio.run(acp_sessions.turns(at))]
    assert BLOCKED_QUESTION not in saved and BLOCKED_ANSWER not in str(saved)
    assert KEY not in f"{saved}{answered}"
    assert (WITHHELD in saved) is (cause in ("question", "earlier"))
    if cause != "question":
        assert CAUSES[cause] in saved
    if cause in ("failure", "cancel"):
        assert SO_FAR in str(saved)


@pytest.mark.parametrize("ends", ["fails", "cancelled", "budget"])
def test_an_acp_session_keeps_the_calls_of_a_stopped_prompt(
    client: Any,  # noqa: F811 - the fixture
    ends: str,
) -> None:
    """Those that ended, with their results, and those that did not."""
    from agent_runtimes.adapters.base import StreamEvent
    from agent_runtimes.guardrails.model_budget import ModelBudgetReached
    from agent_runtimes.protocol_state import acp as acp_sessions
    from agent_runtimes.tests.test_acp_route_pause_and_steer import GatedAgent

    class Works(GatedAgent):
        async def stream(self, prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
            yield StreamEvent(type="text", data="Writing")
            call = {"id": "c1", "name": "write_file", "arguments": {"path": "a.txt"}}
            yield StreamEvent(type="tool_call", data=call)
            yield StreamEvent(
                type="tool_result", data={"tool_call_id": "c1", "result": "wrote it"}
            )
            yield StreamEvent(type="tool_call", data={"id": "c2", "name": "send"})
            if ends == "cancelled":
                self.reached.set()
                await asyncio.Event().wait()
            if ends == "budget":
                error: Any = ModelBudgetReached("The budget is spent.", "tokens")
            else:
                error = RuntimeError("it broke")
            yield StreamEvent(type="error", data=error)

    agent = Works()
    with session(client, f"works-{ends}", agent) as (wire, at, _):
        prompted = wire.send("session/prompt", _prompt(at, FIRST))
        if ends == "cancelled":
            assert agent.reached.wait(5)
            wire.notify("session/cancel", {"sessionId": at})
        wire.answer(prompted)
        saved = [turn["text"] for turn in asyncio.run(acp_sessions.turns(at))]
    why = {
        "fails": "it broke",
        "cancelled": "stopped before it was answered",
        "budget": "The budget is spent.",
    }
    assert len(saved) == 2 and saved[0] == FIRST
    wrote, called, send, sentence = saved[1].split("\n\n")
    assert wrote == "Writing"
    assert called == '`write_file` with {"path": "a.txt"} answered: wrote it'
    assert send == f"`send` was started. {NO_RESULT}"
    assert why[ends] in sentence


@pytest.mark.asyncio
@pytest.mark.parametrize("streamed", [True, False])
@pytest.mark.parametrize("cause", list(CAUSES))
async def test_an_agents_record_keeps_nothing_a_check_blocked(
    runtime: Runtime,  # noqa: F811 - the fixture
    cause: str,
    streamed: bool,
) -> None:
    from agent_runtimes.agents.record import AgentRecordCapability, AgentRecorder
    from agent_runtimes.tests.test_apps_record import Kept, app

    recorder = AgentRecorder(app=app(["conversations", "outputs"]), agentspec_uid="a")
    sent = Kept(recorder)
    played = Played(AgentRecordCapability(recorder=recorder))
    asked = CAUSES[cause]
    history: List[ModelMessage] = []
    if cause == "earlier":
        history = [BEFORE, _said("down", metadata={STOPPED_KEY: "failed"})]

    async def run() -> None:
        if not streamed:
            await played.agent.run(asked, message_history=history)
            return
        async with played.agent.run_stream_events(
            asked, message_history=history
        ) as events:
            async for _ in events:
                pass

    running = asyncio.ensure_future(run())
    if cause == "cancel":
        await asyncio.wait_for(played.hangs.wait(), 10)
        running.cancel()
    with suppress(Exception, asyncio.CancelledError):
        await running
    await asyncio.sleep(0.05)
    saved = str(sent.bodies())
    assert BLOCKED_QUESTION not in saved and "pralines" not in saved
    assert KEY not in saved
    [end] = [e for e in sent[0]["entries"] if e["kind"] == "output"]
    if cause != "cancel":
        assert end["payload"]["status"] == "stopped"
        assert (asked in saved) is (cause != "question")
