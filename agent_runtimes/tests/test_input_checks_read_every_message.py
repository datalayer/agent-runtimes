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
from typing import Any, AsyncIterator, Iterator, List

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
from agent_runtimes.guardrails.common import InputBlockedError, RefusedError
from agent_runtimes.guardrails.execution_hooks import (
    AsyncGuardrailCapability,
    InputGuardCapability,
)
from agent_runtimes.guardrails.input_output_safety import (
    BlockedKeywordsCapability,
    PiiDetectorCapability,
)
from agent_runtimes.routes.agui import register_agui_agent
from agent_runtimes.routes.vercel_ai import (
    register_vercel_agent,
    unregister_vercel_agent,
)
from agent_runtimes.sessions import sessions_of
from agent_runtimes.sessions.stopped import WITHHELD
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
from agent_runtimes.tests.test_stopped_turns_are_kept import _place, _words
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

    def __init__(self) -> None:
        """Serve it in place of the fixture's."""
        self.seen = Seen()
        self.model = Said()
        agent = Agent(
            FunctionModel(self.model, stream_function=self.model.stream),
            capabilities=[
                sessions_of(AGENT),
                BlockedKeywordsCapability(["forbidden"]),
                InputGuardCapability(guard=self.seen),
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


def _chat(client: TestClient, session: str, *parts: Any) -> Any:
    said = [{"type": "text", "text": p} if isinstance(p, str) else p for p in parts]
    return client.post(
        f"/api/v1/vercel-ai/{AGENT}",
        headers=as_("ada"),
        json={
            "id": session,
            "trigger": "submit-message",
            "sdkVersion": 6,
            "messages": [{"id": f"u-{len(str(parts))}", "role": "user", "parts": said}],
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
    assert stopped["failure_cause"] == BLOCKED
    # Only what was blocked is taken from what waited.
    assert (earlier in _words(_kept(session))) is (earlier != BAD)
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
