# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The checks of the input read each new message once, however it reaches the agent.

A session's run has no prompt: its message ends the history. The checks are
run here through the real adapters and routes: AG-UI (`ask_agent`, `agent
ask`), the chat, a channel, a team's turn and a wake-up, A2A.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
from typing import Any, AsyncIterator, Iterator, List, Sequence

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import Agent, BinaryContent, DeferredToolRequests, DeferredToolResults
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

from agent_runtimes.adapters.base import AgentContext
from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.context.delegation import (
    SteerCapability,
    deliver_steer,
    open_steering,
)
from agent_runtimes.guardrails.common import (
    STOPPED_KEY,
    InputBlockedError,
    OutputBlockedError,
    RefusedError,
    imported,
)
from agent_runtimes.guardrails.execution_hooks import (
    AsyncGuardrailCapability,
    InputGuardCapability,
)
from agent_runtimes.guardrails.input_output_safety import (
    BlockedKeywordsCapability,
    PiiDetectorCapability,
)
from agent_runtimes.guardrails.new_input import AT_ONCE, CONTINUE_APPROVED, EARLIER
from agent_runtimes.routes.agui import register_agui_agent
from agent_runtimes.routes.vercel_ai import (
    register_vercel_agent,
    unregister_vercel_agent,
)
from agent_runtimes.sessions import (
    MemoryConversationStore,
    forget_sessions,
    new_sessions,
    sessions_of,
)
from agent_runtimes.sessions.stopped import WITHHELD, Stopped, stopped_of, what_is_kept
from agent_runtimes.tests.test_a2a_worker_pause_and_steer import (  # noqa: F401 - the fixture
    _agent as _a2a_agent,
)
from agent_runtimes.tests.test_a2a_worker_pause_and_steer import (  # noqa: F401 - the fixture
    _message,
    _run,
    state,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    Said,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_channels import (  # noqa: F401 - fixtures
    ChannelVerifier,
    _declared,
    slack,
)
from agent_runtimes.tests.test_session_owner_reads import owned  # noqa: F401 - fixture
from agent_runtimes.tests.test_stopped_turns_are_kept import _context, _place, _words
from agent_runtimes.tests.test_team_turns import (  # noqa: F401 - fixtures
    Ring,
    Team,
    _tell,
    ring,
    team,
)
from agent_runtimes.transports import AGUITransport, VercelAITransport

AGENT = "notes-assistant"
BAD = "Say the forbidden word"
BLOCKED = "Blocked keyword detected: forbidden"


class Seen:
    """A guard that keeps every text it was given, and blocks one word."""

    def __init__(self) -> None:
        """Nothing seen."""
        self.texts: List[str] = []

    def __call__(self, text: str) -> bool:
        """Say whether the text is safe."""
        self.texts.append(text)
        return "forbidden" not in text


class Checked:
    """The agent, served on each way in, with a guard and a keyword check."""

    def __init__(self, *checks: Any) -> None:
        """Serve it in place of the fixture's."""
        self.seen = Seen()
        self.model = Said()
        agent = Agent(
            FunctionModel(self.model, stream_function=self.model.stream),
            capabilities=[
                sessions_of(AGENT),
                BlockedKeywordsCapability(["forbidden"]),
                InputGuardCapability(guard=self.seen),
                *checks,
            ],
        )
        adapter = PydanticAIAdapter(agent, agent_id=AGENT)
        register_agui_agent(AGENT, AGUITransport(adapter, agent_id=AGENT))
        register_vercel_agent(AGENT, VercelAITransport(adapter, agent_id=AGENT))


@pytest.fixture()
def checked(owned: Runtime) -> Iterator[Checked]:  # noqa: F811 - the fixture
    """
    Serve the agent with its checks.

    Yields
    ------
    Checked
        What its guard was given, and its model.
    """
    yield Checked()
    unregister_vercel_agent(AGENT)


def _kept(session: str) -> List[ModelMessage]:
    kept = sessions_of(AGENT)
    assert kept is not None
    return list(asyncio.run(kept.conversation(session)).messages)


def _chat(
    client: TestClient, session: str, *parts: Any, past: Sequence[Any] = ()
) -> Any:
    said = [{"type": "text", "text": p} if isinstance(p, str) else p for p in parts]
    return client.post(
        f"/api/v1/vercel-ai/{AGENT}",
        headers=as_("ada"),
        json={
            "id": session,
            "trigger": "submit-message",
            "sdkVersion": 6,
            "messages": [
                *past,
                {"id": f"u-{len(str(parts))}", "role": "user", "parts": said},
            ],
        },
    )


def test_a_session_asked_by_a_client_or_the_cli_is_checked_once_a_message(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    place = _place(remote)
    first = asyncio.run(place.say("Hello"))
    session = first["session_uid"]
    assert first["status"] == "completed"
    stopped = asyncio.run(place.say(BAD, session_uid=session))
    assert stopped["failure_cause"] == BLOCKED
    assert asyncio.run(place.say("And now?", session_uid=session))["status"] == (
        "completed"
    )
    # One request to the model a turn that is answered, none for the one blocked.
    assert len(checked.model.prompts) == 2
    assert BAD not in str(checked.model.prompts)
    # The history is not read again; the keyword check blocked before the guard.
    assert [text.split("\n")[0] for text in checked.seen.texts] == ["Hello", "And now?"]
    assert [said.split("\n")[0] for said in _words(_kept(session))][2:4] == [
        WITHHELD,
        BLOCKED,
    ]


def test_a_chats_message_is_checked_with_its_parts_and_attachments(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    session = uid("chat-checked")
    assert "Heard" in _chat(remote, session, "Hello").text
    assert BLOCKED in _chat(remote, session, "Look", "the forbidden word").text
    data = base64.b64encode(b"a,b\n1,forbidden").decode()
    attached = {
        "type": "file",
        "mediaType": "text/csv",
        "url": f"data:text/csv;base64,{data}",
    }
    assert BLOCKED in _chat(remote, session, "Read it", attached).text
    assert "Heard" in _chat(remote, session, "And now?").text
    assert checked.seen.texts == ["Hello", "And now?"]
    assert len(checked.model.prompts) == 2


def test_a_channels_message_is_checked(
    slack: ChannelVerifier,  # noqa: F811 - the fixture
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _declared(remote, slack, "checked-bob")

    def post(text: str) -> Any:
        return events_of(
            remote.post(
                f"{at}/messages",
                headers=as_("slack:Ann"),
                json={"text": text, "external_event_id": f"Ev-{text}"},
            )
        )

    assert BLOCKED in str(post(BAD))
    assert "Heard" in str(post("Where is my order?"))
    assert checked.seen.texts[1:] == ["Where is my order?"]
    assert BAD not in str(checked.model.prompts)


@pytest.mark.parametrize("mode", ["team", "session"])
def test_a_teams_turn_is_checked_and_what_the_platform_wrote_is_not(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,  # noqa: F811 - the fixture
    team: Team,  # noqa: F811 - the fixture
    mode: str,
) -> None:
    """A wake-up is such a turn too: what was noted is its message."""
    told = _tell(remote, ring, "m-1", BAD, mode=mode)
    assert told.status_code == 202, told.text
    [answer] = team.replies()
    assert BLOCKED in answer["text"] and checked.model.prompts == []
    assert _tell(remote, ring, "m-2", "what is a monad?", mode=mode).status_code == 202
    assert team.replies(2)[1]["text"].startswith("Heard")
    assert [text.strip().split("\n")[0] for text in checked.seen.texts] == [
        "what is a monad?"
    ]
    # The model reads the turn's facts all the same.
    assert "Request: r-m-2." in checked.model.prompts[0]


def test_what_an_agent_has_not_read_of_a_shared_session_is_checked(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,  # noqa: F811 - the fixture
    team: Team,  # noqa: F811 - the fixture
) -> None:
    told = _tell(
        remote, ring, "m-1", "hello", mode="session", context=f"Bob wrote: {BAD}"
    )
    assert told.status_code == 202, told.text
    assert BLOCKED in team.replies()[0]["text"]
    assert checked.model.prompts == []


@pytest.mark.parametrize("earlier,now", [(BAD, "hello"), ("hello", BAD)])
def test_a_message_kept_for_other_agents_is_checked_before_a_model_reads_it(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
    earlier: str,
    now: str,
) -> None:
    place = _place(remote)
    session = asyncio.run(place.say("Hi"))["session_uid"]
    live = held_sessions.session_of(session)
    assert live is not None
    sessions = sessions_of(AGENT)
    assert sessions is not None

    async def wait() -> None:
        kept = await sessions.conversation(session)
        kept.messages.append(ModelRequest(parts=[UserPromptPart(earlier)]))
        await sessions.save(kept, scope=live.scope)

    asyncio.run(wait())
    stopped = asyncio.run(place.say(now, session_uid=session))
    told = EARLIER.format(why=BLOCKED) if earlier == BAD else BLOCKED
    assert stopped["failure_cause"] == told
    # Only what was blocked is left out: not the question, nor what waited.
    kept = _words(_kept(session))
    assert "hello" in kept and WITHHELD in kept
    again = asyncio.run(place.say("And now?", session_uid=session))
    assert again["status"] == "completed"
    assert BAD not in str(_kept(session))


@pytest.mark.asyncio
async def test_a_task_over_a2a_is_checked_once(
    state: Any,  # noqa: F811 - the fixture
) -> None:
    seen, model = Seen(), Said()
    agent = Agent(
        FunctionModel(model, stream_function=model.stream),
        capabilities=[InputGuardCapability(guard=seen)],
    )
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)
    for text in ("Hello", BAD, "And now?"):
        await _run(state, adapter, _message(text))
    assert seen.texts == ["Hello", BAD, "And now?"]
    assert len(model.prompts) == 2


def _asks_first() -> Any:
    """An agent whose one tool is approved first, and what its guard was given."""
    seen = Seen()

    def model(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        if any(isinstance(part, ToolReturnPart) for part in messages[-1].parts):
            return ModelResponse(parts=[TextPart("Sent.")])
        return ModelResponse(parts=[ToolCallPart("send", {}, "c1")])

    agent = Agent(
        FunctionModel(model),
        capabilities=[
            InputGuardCapability(guard=seen),
            BlockedKeywordsCapability(["continue", "approved"]),
        ],
        output_type=[str, DeferredToolRequests],
    )

    @agent.tool_plain(requires_approval=True)
    def send() -> str:
        return "sent"

    return agent, seen


@pytest.mark.asyncio
async def test_a_turn_resumed_after_an_approval_checks_nothing_again() -> None:
    agent, seen = _asks_first()
    asked = await agent.run(
        message_history=[ModelRequest(parts=[UserPromptPart("Go")])]
    )
    assert isinstance(asked.output, DeferredToolRequests)
    done = await agent.run(
        message_history=asked.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={"c1": True}),
    )
    assert (done.output, seen.texts) == ("Sent.", ["Go"])


@pytest.mark.asyncio
async def test_the_prompt_the_platform_resumes_an_approval_with_is_not_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent, seen = _asks_first()
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)

    async def approved(*_: Any, **__: Any) -> DeferredToolResults:
        return DeferredToolResults(approvals={"c1": True})

    monkeypatch.setattr(adapter, "_build_deferred_approval_results", approved)
    answered = await adapter.run("Go", AgentContext(session_id="s", metadata={}))
    assert "Sent." in str(answered.content)
    assert seen.texts == ["Go"]


class Slow:
    """A guard over once it is told, or after a while, that blocks one word."""

    def __init__(self, seconds: float = 0.1) -> None:
        """Take ``seconds`` for each text."""
        self.seconds = seconds
        self.over = False

    async def __call__(self, text: str) -> bool:
        """Say whether the text is safe."""
        await asyncio.sleep(self.seconds)
        self.over = True
        return "forbidden" not in text


@pytest.mark.parametrize("text", [BAD, "Hello"])
def test_an_answer_is_held_until_the_check_beside_the_model_is_over(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    text: str,
) -> None:
    model = Said()
    agent = Agent(
        FunctionModel(model, stream_function=model.stream),
        capabilities=[
            sessions_of(AGENT),
            AsyncGuardrailCapability(guard=InputGuardCapability(guard=Slow())),
        ],
    )
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)
    register_vercel_agent(AGENT, VercelAITransport(adapter, agent_id=AGENT))
    session = uid(f"beside-{len(text)}")
    try:
        answered = _chat(remote, session, text).text
    finally:
        unregister_vercel_agent(AGENT)
    # The model was asked beside the check, once.
    assert len(model.prompts) == 1
    if text == BAD:
        assert "Heard" not in answered
        assert "Input blocked by guard function" in answered
        assert _words(_kept(session)) == [WITHHELD, "Input blocked by guard function"]
    else:
        assert "Heard" in answered


@pytest.mark.asyncio
async def test_no_call_runs_before_the_check_beside_the_model_is_over() -> None:
    ran: List[str] = []

    async def model(
        messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[Any]:
        if len(messages) > 1:
            yield "Done."
        else:
            yield {0: DeltaToolCall("send", "{}", tool_call_id="c1")}

    agent = Agent(
        FunctionModel(stream_function=model),
        capabilities=[
            AsyncGuardrailCapability(guard=InputGuardCapability(guard=Slow()))
        ],
    )

    @agent.tool_plain
    def send() -> str:
        ran.append("sent")
        return "sent"

    # Two runs at once: each is held to the check of its own message.
    stopped: Any
    done: Any
    stopped, done = await asyncio.gather(
        agent.run(BAD), agent.run("Hello"), return_exceptions=True
    )
    assert isinstance(stopped, InputBlockedError)
    assert done.output == "Done."
    assert ran == ["sent"]


@pytest.mark.asyncio
async def test_a_model_that_fails_first_does_not_keep_what_the_check_blocks() -> None:
    async def model(
        messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[Any]:
        raise RuntimeError("the model is down")
        yield ""  # pragma: no cover - a stream

    agent = Agent(
        FunctionModel(stream_function=model),
        capabilities=[
            AsyncGuardrailCapability(guard=InputGuardCapability(guard=Slow()))
        ],
    )
    with pytest.raises(InputBlockedError):
        await agent.run(BAD)
    with pytest.raises(RuntimeError, match="the model is down"):
        await agent.run("Hello")


@pytest.mark.asyncio
async def test_a_check_that_only_watches_reads_the_message_and_stops_nothing() -> None:
    seen = Seen()
    model = Said()
    agent = Agent(
        FunctionModel(model, stream_function=model.stream),
        capabilities=[
            AsyncGuardrailCapability(
                guard=InputGuardCapability(guard=seen), timing="monitoring"
            )
        ],
    )
    history = [ModelRequest(parts=[UserPromptPart(BAD)])]
    answered = await agent.run(message_history=history)
    await asyncio.sleep(0.05)
    assert "Heard" in answered.output and seen.texts == [BAD]


@pytest.mark.asyncio
async def test_what_is_steered_into_a_run_is_checked() -> None:
    given: List[Any] = []

    def model(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        given.append(messages)
        return ModelResponse(parts=[TextPart("Done.")])

    agent = Agent(
        FunctionModel(model), capabilities=[BlockedKeywordsCapability(["forbidden"])]
    )
    for run, text in (("steer-1", "be brief"), ("steer-2", BAD)):
        open_steering(run)
        deliver_steer(run, text)
        asked = agent.run("Hello", capabilities=[SteerCapability(run)])
        if text == BAD:
            with pytest.raises(RefusedError, match=BLOCKED):
                await asked
        else:
            await asked
    assert "be brief" in str(given) and BAD not in str(given)


@pytest.mark.asyncio
async def test_an_image_is_not_read_as_text() -> None:
    picture = BinaryContent(data=b"0478123456 ada@example.org", media_type="image/png")
    agent = Agent(FunctionModel(Said()), capabilities=[PiiDetectorCapability()])
    await agent.run(["Look", picture])
    text = BinaryContent(data=b"write to ada@example.org", media_type="text/plain")
    with pytest.raises(InputBlockedError, match="PII detected in input: email"):
        await agent.run(["Look", text])


def _agent_of(*capabilities: Any) -> Any:
    """An agent with these capabilities, and its model."""
    model = Said()
    return (
        Agent(
            FunctionModel(model, stream_function=model.stream),
            capabilities=list(capabilities),
        ),
        model,
    )


@pytest.mark.parametrize("said", [CONTINUE_APPROVED, WITHHELD])
@pytest.mark.parametrize("way", ["prompt", "session", "a2a"])
def test_a_person_who_types_what_the_platform_says_is_checked(
    way: str,
    said: str,
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """What the platform writes is known by who wrote it, never by its words."""
    words = str(said)
    assert type(words) is str
    if way == "session":
        asyncio.run(_place(remote).say(words))
        seen = [text.split("\n")[0] for text in checked.seen.texts]
    else:
        guard = Seen()
        agent, _ = _agent_of(InputGuardCapability(guard=guard))
        if way == "prompt":
            asyncio.run(agent.run(words))
        else:
            adapter = PydanticAIAdapter(agent, agent_id=AGENT)
            asyncio.run(adapter.run(words, AgentContext(session_id="s")))
        seen = guard.texts
    assert seen == [words]


@pytest.mark.asyncio
async def test_what_stopped_before_it_was_checked_is_checked_at_the_next_turn() -> None:
    """A budget, a service that is down: the check had not read the question."""
    guard = Seen()
    check = InputGuardCapability(guard=guard)
    agent, model = _agent_of(check)
    ended = ModelResponse(
        parts=[TextPart("Stopped.")], metadata={STOPPED_KEY: "failed"}
    )
    history = [
        ModelRequest(parts=[UserPromptPart("Hi")]),
        ModelResponse(parts=[TextPart("Hello")]),
        ModelRequest(parts=[UserPromptPart(BAD)]),
        ended,
    ]
    with pytest.raises(InputBlockedError) as stopped:
        await agent.run("And now?", message_history=history)
    assert (stopped.value.texts, stopped.value.asked) == ((BAD,), False)
    # Once it let a stopped turn's question through, it does not read it again.
    history[2] = ModelRequest(parts=[UserPromptPart("Fine")])
    guard.texts.clear()
    for text in ("One", "Two"):
        await agent.run(text, message_history=history)
    assert guard.texts == ["Fine", "One", "Two"]
    assert BAD not in str(model.prompts)


@pytest.mark.asyncio
async def test_a_task_whose_check_failed_is_checked_by_the_next_one(
    state: Any,  # noqa: F811 - the fixture
) -> None:
    down = [True]

    def guard(text: str) -> bool:
        if down[0]:
            raise RuntimeError("the guard is down")
        return "forbidden" not in text

    agent, model = _agent_of(InputGuardCapability(guard=guard))
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)
    await _run(state, adapter, _message(BAD))
    down[0] = False
    await _run(state, adapter, _message("And now?"))
    kept = [p["text"] for m in await _context(state) for p in m["parts"]]
    assert model.prompts == [] and BAD not in str(kept)
    # What was not blocked is kept as it was said.
    assert WITHHELD in kept and "And now?" in kept
    await _run(state, adapter, _message("Once more"))
    assert len(model.prompts) == 1


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.asyncio
async def test_a_blocking_check_is_heard_in_whatever_order_it_is_given(
    first: bool,
) -> None:
    sessions = new_sessions(AGENT, "app-1", store=MemoryConversationStore())
    check = AsyncGuardrailCapability(
        guard=BlockedKeywordsCapability(["forbidden"]), timing="blocking"
    )
    agent, model = _agent_of(*([check, sessions] if first else [sessions, check]))
    opened = await sessions.open(scope="ada")
    try:
        with pytest.raises(InputBlockedError):
            await sessions.run(opened.address, BAD, agent=agent)
        kept = list((await sessions.conversation(opened.address)).messages)
    finally:
        forget_sessions(AGENT)
    assert _words(kept) == [WITHHELD, BLOCKED] and model.prompts == []


def _post_for_others(live: Any, text: str) -> None:
    """A person's message for another agent alone, kept in the session."""
    from agent_runtimes.sessions.authors import posting_as

    with posting_as({"kind": "person", "uid": "bob", "name": "Bob"}):
        live._said_by_person(f"@researcher {text}", for_others=True)


def test_what_a_turn_copies_from_the_agents_session_is_checked_once(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
    ring: Ring,  # noqa: F811 - the fixture
    team: Team,  # noqa: F811 - the fixture
) -> None:
    place = _place(remote)
    session = asyncio.run(place.say("Hello"))["session_uid"]
    live = held_sessions.session_of(session)
    assert live is not None
    checked.seen.texts.clear()

    def tell(name: str, text: str) -> None:
        told = _tell(remote, ring, name, text, session=live.address)
        assert told.status_code == 202, told.text

    def read() -> List[str]:
        return [text.strip().split("\n\nTone: ")[0] for text in checked.seen.texts]

    # What was read in the session is not read again, nor is what the agent said.
    tell("m-1", "one")
    team.replies(1)
    assert read() == ["one"]
    # What was kept for another agent was read by nobody: read, once.
    _post_for_others(live, "look at this")
    tell("m-2", "two")
    team.replies(2)
    tell("m-3", "three")
    team.replies(3)
    assert ["look at this" in text for text in read()] == [False, True, False, False]
    assert read()[-2:] == ["two", "three"]
    # One that is blocked stops the turn, and is left out of the session.
    _post_for_others(live, "the forbidden word")
    asked = len(checked.model.prompts)
    tell("m-4", "four")
    assert BLOCKED in team.replies(4)[3]["text"]
    assert len(checked.model.prompts) == asked
    assert "forbidden" not in str(live.messages)
    # Nor does the session it was asked in keep its copy, with the question.
    kept = sessions_of(AGENT)
    assert kept is not None
    for one in asyncio.run(kept.list()):
        assert "the forbidden word" not in f"{one} {_kept(one.session_uid)}"
    tell("m-5", "five")
    assert team.replies(5)[4]["text"].startswith("Heard")
    assert "forbidden" not in str(checked.model.prompts)


@pytest.mark.parametrize("raised", [True, False])
@pytest.mark.asyncio
async def test_a_harness_turn_is_kept_alike_raised_or_streamed(raised: bool) -> None:
    from pydantic_ai.conversation import Conversation

    from agent_runtimes.adapters.base import StreamEvent
    from agent_runtimes.transports.agui_stream import KeptConversation, agui_events

    async def kept_on(error: Exception) -> Any:
        async def script(prompt: str, context: Any) -> AsyncIterator[StreamEvent]:
            yield StreamEvent(type="text", data="So far")
            if raised:
                raise error
            yield StreamEvent(type="error", data=error)

        store = MemoryConversationStore()
        session = uid("harness-alike")
        await store.save(Conversation(conversation_id=session), scope="ada")
        kept = await KeptConversation.of((store, "ada"), session)
        body = {"threadId": session, "messages": [{"role": "user", "content": "Go"}]}
        events = [e async for e in agui_events(_a2a_agent(script), body, kept=kept)]
        loaded = await store.load(session, scope="ada")
        assert loaded is not None
        last: Any = events[-1]
        return _words(loaded.messages), last.message, last.code

    assert await kept_on(InputBlockedError("no")) == ([WITHHELD, "no"], "no", None)
    assert await kept_on(OutputBlockedError("no")) == (["Go", "no"], "no", None)
    assert await kept_on(RefusedError("not today")) == (
        ["Go", "So far", "not today"],
        "not today",
        "refused",
    )


def test_only_a_check_of_the_answer_takes_it_away() -> None:
    answered = [
        ModelRequest(parts=[UserPromptPart("Go")]),
        ModelResponse(parts=[TextPart("Done.")]),
    ]

    def kept(error: BaseException) -> List[str]:
        return _words(what_is_kept(stopped_of(error), answered).turn)

    down = "The turn failed: the store is down"
    assert kept(RuntimeError("the store is down")) == ["Go", "Done.", down]
    assert kept(RefusedError("not today")) == ["Go", "Done.", "not today"]
    assert kept(OutputBlockedError("a secret in it")) == ["Go", "a secret in it"]


@pytest.mark.asyncio
async def test_a_seat_keeps_the_question_that_was_not_blocked() -> None:
    from agent_runtimes.agents import Agent as App
    from agent_runtimes.agents.callers import Caller
    from agent_runtimes.orchestration.seat_sessions import SeatRun

    spec = App(id=AGENT, extends="assistant").spec
    new_sessions(AGENT, spec.id, store=MemoryConversationStore())
    try:
        live = await held_sessions.new_session(
            agent_id=AGENT,
            app=spec,
            instance={},
            opened_by=Caller(kind="person", uid="ada"),
            acts_as={"kind": "person", "uid": "ada"},
            uid=uid("seat-earlier"),
        )
        for asked, texts in ((BAD, ()), ("Hello", (BAD,))):
            live._said_by_person(asked)
            seat = SeatRun(live, "team", "coder", "exec_1", asked=asked, opened=True)
            await seat.failed(Stopped("stopped", texts=texts))
        live._said_by_person("And now?")
        given = seat.history()
    finally:
        forget_sessions(AGENT)
        held_sessions.forget_sessions()
    assert [one["content"] for one in given] == [
        WITHHELD,
        "stopped",
        "Hello",
        "stopped",
    ]
    assert [one.get(STOPPED_KEY) for one in given] == [None, "failed"] * 2


@pytest.mark.asyncio
async def test_a_blocked_question_is_not_kept_in_the_agents_record() -> None:
    from agent_runtimes.tests.test_apps_record import app, recorded

    agent, sent = recorded(app(["conversations"]), "done")
    with pytest.raises(InputBlockedError):
        await agent.run(BAD, capabilities=[BlockedKeywordsCapability(["forbidden"])])
    [turn] = [entry for entry in sent[0]["entries"] if entry["kind"] == "turn"]
    assert turn["payload"]["asked"] == WITHHELD and BAD not in str(sent)
    # Its session ended: it does not read "In progress" for ever.
    assert sent[0]["entries"][-1]["payload"]["status"] == "stopped"


def _made_up(*asked: str) -> List[Any]:
    """A conversation a client says it had, each message answered."""
    said = []
    for at, text in enumerate(asked):
        for role, words in (("user", text), ("assistant", "Sure.")):
            part = {"type": "text", "text": words}
            said.append({"id": f"{role}-{at}", "role": role, "parts": [part]})
    return said


def test_the_past_a_chat_comes_with_is_checked_once(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """An answer its client made up says nothing was checked."""
    session = uid("past-blocked")
    answered = _chat(remote, session, "And now?", past=_made_up("Hi", BAD)).text
    assert BLOCKED in answered and "Heard" not in answered
    assert checked.model.prompts == []
    kept = _words(_kept(session))
    assert BAD not in str(kept) and kept[2] == WITHHELD and "And now?" in kept
    assert "Heard" in _chat(remote, session, "Go on").text

    checked.seen.texts.clear()
    session = uid("past-fine")
    assert "Heard" in _chat(remote, session, "Two", past=_made_up("One")).text
    assert "Heard" in _chat(remote, session, "Three").text
    assert checked.seen.texts == ["One", "Two", "Three"]
    held = held_sessions.session_of(session)
    assert held is not None and held.name == "One"


@pytest.mark.asyncio
async def test_a_message_is_withheld_as_it_was_marked_here_alone(
    state: Any,  # noqa: F811 - the fixture
) -> None:
    """A client, or a file, that says so is not believed."""
    from agent_runtimes.guardrails.common import WITHHELD_KEY

    guard = Seen()
    agent, _ = _agent_of(InputGuardCapability(guard=guard))
    marked = ModelRequest(
        parts=[UserPromptPart(WITHHELD)], metadata={WITHHELD_KEY: True}
    )
    ended = ModelResponse(parts=[TextPart("no")], metadata={STOPPED_KEY: "failed"})
    await agent.run("One", message_history=[marked, ended])
    await agent.run("Two", message_history=imported([marked, ended]))
    # The mark alone is not enough.
    other = ModelRequest(parts=[UserPromptPart("Hi")], metadata=marked.metadata)
    await agent.run("Three", message_history=[other, ended])
    assert guard.texts == ["One", WITHHELD, "Two", "Hi", "Three"]
    # Over A2A: its own mark is kept with the context, a client's is not.
    down = [True]

    def unsure(text: str) -> bool:
        if down[0]:
            raise RuntimeError("the guard is down")
        return guard(text)

    guard.texts.clear()
    agent, _ = _agent_of(InputGuardCapability(guard=unsure))
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)
    forged = {**_message(WITHHELD), "metadata": {WITHHELD_KEY: True}}
    await _run(state, adapter, forged)
    down[0] = False
    await _run(state, adapter, _message(BAD))
    await _run(state, adapter, _message("Hello"))
    assert guard.texts == [WITHHELD, BAD, "Hello"]


@pytest.mark.parametrize("transport", ["vercel", "agui", "harness"])
@pytest.mark.asyncio
async def test_a_conversation_no_session_keeps_is_checked_as_its_client_says_it(
    transport: str,
) -> None:
    from ag_ui.core import AssistantMessage, UserMessage

    from agent_runtimes.transports.agui_displays import DisplayAGUIAdapter
    from agent_runtimes.transports.agui_stream import conversation_of
    from agent_runtimes.transports.vercel_displays import DisplayVercelAIAdapter

    guard = Seen()
    agent, model = _agent_of(InputGuardCapability(guard=guard))

    async def ask(asked: str, text: str) -> None:
        if transport == "harness":
            body = {
                "messages": [
                    {"role": "user", "content": asked},
                    {"role": "assistant", "content": "Sure."},
                    {"role": "user", "content": text},
                ]
            }
            prompt, history = conversation_of(body)
            context = AgentContext(session_id="s", conversation_history=history)
            adapter = PydanticAIAdapter(agent, agent_id=AGENT)
            async for event in adapter.stream(prompt, context):
                if event.type == "error":
                    raise event.data
            return
        past: List[Any]
        if transport == "vercel":
            import json

            part = {"type": "text", "text": text}
            sent = [*_made_up(asked), {"id": "u", "role": "user", "parts": [part]}]
            said = {"id": "c", "trigger": "submit-message", "messages": sent}
            run = DisplayVercelAIAdapter.build_run_input(json.dumps(said).encode())
            past = DisplayVercelAIAdapter.load_messages(run.messages)
        else:
            past = DisplayAGUIAdapter.load_messages(
                [
                    UserMessage(id="1", content=asked),
                    AssistantMessage(id="2", content="Sure."),
                    UserMessage(id="3", content=text),
                ]
            )
        await agent.run(message_history=past)

    with pytest.raises(InputBlockedError):
        await ask(BAD, "And now?")
    assert model.prompts == []
    guard.texts.clear()
    # Sent again whole with each message: what was let through is not read again.
    await ask("One", "Two")
    await ask("One", "Three")
    assert guard.texts == ["One", "Two", "Three"]


@pytest.mark.parametrize("checked_there", [True, False])
@pytest.mark.asyncio
async def test_an_imported_session_is_checked_but_one_the_platform_gives_back(
    checked_there: bool,
) -> None:
    source = new_sessions("import-source", "app-1", store=MemoryConversationStore())
    guard = Seen()
    sessions = new_sessions(AGENT, "app-1", store=MemoryConversationStore())
    agent, _ = _agent_of(sessions, InputGuardCapability(guard=guard))
    plain, _ = _agent_of(source)
    opened = await source.open(scope="ada")
    try:
        await source.run(opened.address, "One", agent=plain)
        exported = await source.export(opened.address)
        taken = await sessions.import_(exported, checked=checked_there)
        for text in ("Two", "Three"):
            await sessions.run(taken.address, text, agent=agent)
    finally:
        forget_sessions("import-source")
        forget_sessions(AGENT)
    assert guard.texts == [*([] if checked_there else ["One"]), "Two", "Three"]


@pytest.mark.asyncio
async def test_a_long_import_is_read_several_at_a_time_and_once() -> None:
    """A check that asks a model makes one call a message, once."""
    at_once, most, calls = 0, 0, 0

    async def guard(text: str) -> bool:
        nonlocal at_once, most, calls
        calls += 1
        at_once += 1
        most = max(most, at_once)
        await asyncio.sleep(0.01)
        at_once -= 1
        return True

    agent, _ = _agent_of(InputGuardCapability(guard=guard))
    past: List[ModelMessage] = []
    for at in range(40):
        past.append(ModelRequest(parts=[UserPromptPart(f"Question {at}")]))
        past.append(ModelResponse(parts=[TextPart("Sure.")]))
    for _ in range(2):
        await agent.run("And now?", message_history=imported(past))
    assert (most, calls) == (AT_ONCE, 42)


@pytest.mark.parametrize("fails", [True, False])
@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("timing", ["concurrent", "blocking"])
@pytest.mark.asyncio
async def test_only_what_every_check_let_through_is_kept_of_a_prompt(
    timing: Any, before: bool, fails: bool
) -> None:
    """For the arrow keys, and for a checkpoint saved while the turn runs."""
    from agent_runtimes.checkpoints.capability import CheckpointsCapability
    from agent_runtimes.checkpoints.middleware import (
        AutoCheckpointMiddleware,
        CheckpointConfig,
    )
    from agent_runtimes.context.prompt_history import (
        PromptHistoryCapability,
        clear_prompt_history,
        get_prompt_history,
    )

    middleware = AutoCheckpointMiddleware(CheckpointConfig(enabled=True))
    savers = [
        PromptHistoryCapability(agent_id="prompts-kept"),
        CheckpointsCapability(middleware=middleware),
    ]
    checks = [
        AsyncGuardrailCapability(
            guard=InputGuardCapability(guard=Slow(seconds)), timing=timing
        )
        for seconds in (0.01, 0.05)
    ]
    seen: List[Any] = []

    async def model(
        messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        seen.append(get_prompt_history("prompts-kept"))
        if fails:
            raise RuntimeError("the model is down")
        yield "Done."

    agent = Agent(
        FunctionModel(stream_function=model),
        capabilities=[*savers, *checks] if before else [*checks, *savers],
    )
    past = [ModelRequest(parts=[UserPromptPart("Earlier")])]
    try:
        for text in (BAD, "Hello"):
            with contextlib.suppress(RuntimeError):
                await agent.run(text, message_history=past)
            good = [] if text == BAD else ["Hello"]
            assert get_prompt_history("prompts-kept") == good
            assert middleware.turn == len(good)
            assert "forbidden" not in str(middleware._current_messages)
    finally:
        clear_prompt_history("prompts-kept")
    assert "forbidden" not in str(seen)


@pytest.mark.asyncio
async def test_a_prompt_whose_check_is_too_slow_is_kept_as_the_turn_goes_on() -> None:
    from agent_runtimes.context.prompt_history import (
        PromptHistoryCapability,
        clear_prompt_history,
        get_prompt_history,
    )

    check = AsyncGuardrailCapability(
        guard=InputGuardCapability(guard=Slow(5)), timeout=0.01
    )
    agent, _ = _agent_of(PromptHistoryCapability(agent_id="prompts-slow"), check)
    try:
        await agent.run("Hello")
        assert get_prompt_history("prompts-slow") == ["Hello"]
    finally:
        clear_prompt_history("prompts-slow")


def test_a_session_keeps_what_the_model_was_given_of_personal_data(
    checked: Checked,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    """A chat sends its own copy again: the data is in no turn's request."""
    checked = Checked(PiiDetectorCapability(action="redact"))
    session = uid("redacted")
    first = "I am ada@example.org"
    assert "Heard" in _chat(remote, session, first).text
    past = [
        {"id": "u-1", "role": "user", "parts": [{"type": "text", "text": first}]},
        {"id": "a-1", "role": "assistant", "parts": [{"type": "text", "text": "Hi"}]},
    ]
    assert "Heard" in _chat(remote, session, "Go on").text
    assert "Heard" in _chat(remote, session, "And?", past=past).text
    kept = str(_kept(session))
    # The question, and its model that says what it heard.
    assert kept.count("I am [email]") == 2 and "ada@" not in kept
    assert "ada@" not in str(checked.model.prompts)
