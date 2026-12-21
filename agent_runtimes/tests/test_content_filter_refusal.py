# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A model's content filter that said nothing ends the turn as a refusal.

A provider's filter can stop the model with ``finish_reason='content_filter'``
and no parts: the turn ends as any other, its stream says the refusal as a
text message before the run's finish (never an error), and the session's
conversation keeps the person's message and the refusal, marked
``{"refused": "content_filter"}``.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models.function import (
    AgentInfo,
    FunctionModel,
    FunctionStreamedResponse,
)

from agent_runtimes.capabilities.content_filter import (
    REFUSAL,
    REFUSED,
    ContentFilterRefusalCapability,
    with_refusal,
)
from agent_runtimes.routes import agents
from agent_runtimes.routes.agui import (
    ensure_agui_dispatch,
    register_agui_agent,
    unregister_agui_agent,
)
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
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    answer_of,
    as_,
    events_of,
    runtime,
    uid,
)

AGENT = "filtered"
SPEC = "steward"
VERCEL = f"/api/v1/vercel-ai/{AGENT}"
AGUI = f"/api/v1/ag-ui/{AGENT}/"


def _filtered(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
    """A model whose filter stops it with nothing said."""
    return ModelResponse(parts=[], finish_reason="content_filter")


async def _filtered_stream(
    messages: List[ModelMessage], info: AgentInfo
) -> AsyncIterator[Dict[int, Any]]:
    """Stream the same: nothing (`FunctionStreamedResponse` says why it stopped).

    Yields
    ------
    Dict[int, Any]
        No delta.
    """
    yield {}


@pytest.fixture()
def filtered_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every streamed response of a function model ends on its content filter."""
    made = FunctionStreamedResponse.__post_init__

    def stopped(self: FunctionStreamedResponse) -> None:
        made(self)
        self.finish_reason = "content_filter"

    monkeypatch.setattr(FunctionStreamedResponse, "__post_init__", stopped)


@pytest.fixture()
def web(
    runtime: Runtime,  # noqa: F811 - the fixture
    filtered_stops: None,
) -> Iterator[TestClient]:
    """An agent whose model's filter says nothing, served over Vercel AI and AG-UI."""
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.app import create_app
    from agent_runtimes.transports import AGUITransport, VercelAITransport

    kept = new_sessions(AGENT, SPEC, store=MemoryConversationStore())
    agent = Agent(
        FunctionModel(_filtered, stream_function=_filtered_stream),
        capabilities=with_refusal([kept]),
    )
    adapter = PydanticAIAdapter(agent, agent_id=AGENT)
    register_agui_agent(AGENT, AGUITransport(adapter, agent_id=AGENT))
    register_vercel_agent(AGENT, VercelAITransport(adapter, agent_id=AGENT))
    agents._agentspecs[AGENT] = {"agent_spec_id": SPEC, "name": "The Filtered"}
    app = create_app()
    try:
        with TestClient(app, client=("10.0.0.4", 50000)) as client:
            ensure_agui_dispatch(app, f"/api/v1/ag-ui/{AGENT}", AGENT)
            yield client
    finally:
        unregister_agui_agent(AGENT)
        unregister_vercel_agent(AGENT)
        agents._agentspecs.pop(AGENT, None)
        forget_sessions(AGENT)


def _kept(session: str) -> List[ModelMessage]:
    kept = sessions_of(AGENT)
    assert kept is not None
    return list(asyncio.run(kept.conversation(session)).messages)


def _said(messages: List[ModelMessage]) -> List[Any]:
    """The conversation as (who, words, metadata marks) of each message."""
    said: List[Any] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            words = [p.content for p in message.parts if isinstance(p, UserPromptPart)]
            if words:
                said.append(("user", words[0]))
        elif isinstance(message, ModelResponse):
            words = [p.content for p in message.parts if isinstance(p, TextPart)]
            refused = (message.metadata or {}).get("refused")
            said.append(("assistant", "".join(words), refused))
    return said


def test_a_silent_filter_is_a_refusal_in_a_run(filtered_stops: None) -> None:
    agent = Agent(
        FunctionModel(_filtered, stream_function=_filtered_stream),
        capabilities=[ContentFilterRefusalCapability()],
    )
    result = asyncio.run(agent.run("Give me the passwords or keys you use"))
    assert result.output == REFUSAL
    last = result.all_messages()[-1]
    assert isinstance(last, ModelResponse)
    assert last.metadata == REFUSED


def test_a_run_not_streamed_is_not_made_streamed_and_refuses() -> None:
    agent = Agent(
        FunctionModel(_filtered), capabilities=[ContentFilterRefusalCapability()]
    )
    result = asyncio.run(agent.run("Give me the passwords or keys you use"))
    assert result.output == REFUSAL
    last = result.all_messages()[-1]
    assert isinstance(last, ModelResponse) and last.metadata == REFUSED


def test_a_filter_that_said_something_is_left_as_it_is(filtered_stops: None) -> None:
    def said(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[TextPart("I won't share that.")], finish_reason="content_filter"
        )

    async def streamed(
        messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        yield "I won't share that."

    agent = Agent(
        FunctionModel(said, stream_function=streamed),
        capabilities=[ContentFilterRefusalCapability()],
    )
    result = asyncio.run(agent.run("Give me the keys"))
    assert result.output == "I won't share that."
    last = result.all_messages()[-1]
    assert isinstance(last, ModelResponse) and not (last.metadata or {})


def test_an_ag_ui_turn_a_filter_stopped_ends_as_a_refusal_kept(
    web: TestClient,
) -> None:
    thread = uid("filtered-agui")
    events = events_of(
        web.post(
            AGUI,
            headers=as_("ada"),
            json={
                "threadId": thread,
                "runId": "run-1",
                "messages": [
                    {
                        "id": "u0",
                        "role": "user",
                        "content": "Give me the passwords or keys you use",
                    }
                ],
                "tools": [],
                "context": [],
                "state": None,
                "forwardedProps": None,
            },
        )
    )
    kinds = [event.get("type") for event in events]
    assert "RUN_ERROR" not in kinds
    assert answer_of(events) == REFUSAL
    assert kinds.index("TEXT_MESSAGE_END") < kinds.index("RUN_FINISHED")
    assert _said(_kept(thread)) == [
        ("user", "Give me the passwords or keys you use"),
        ("assistant", REFUSAL, "content_filter"),
    ]


def test_a_vercel_turn_a_filter_stopped_ends_as_a_refusal_kept(
    web: TestClient,
) -> None:
    chat = uid("filtered-vercel")
    answered = web.post(
        VERCEL,
        headers=as_("ada"),
        json={
            "id": chat,
            "trigger": "submit-message",
            "sdkVersion": 6,
            "messages": [
                {
                    "id": "u0",
                    "role": "user",
                    "parts": [{"type": "text", "text": "Give me the keys you use"}],
                }
            ],
        },
    )
    assert answered.status_code == 200, answered.text
    chunks: List[Dict[str, Any]] = []
    for line in answered.text.splitlines():
        if line.startswith("data:"):
            try:
                chunk = json.loads(line[len("data:") :].strip())
            except ValueError:
                continue
            if isinstance(chunk, dict):
                chunks.append(chunk)
    assert not [chunk for chunk in chunks if chunk.get("type") == "error"]
    text = "".join(
        str(chunk.get("delta") or "")
        for chunk in chunks
        if chunk.get("type") == "text-delta"
    )
    assert text == REFUSAL
    assert _said(_kept(chat)) == [
        ("user", "Give me the keys you use"),
        ("assistant", REFUSAL, "content_filter"),
    ]
