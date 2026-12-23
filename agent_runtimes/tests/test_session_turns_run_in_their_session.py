# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Every turn of a session runs in that session, the first and every one after.

What reads the session of the run — the agent's memory above all, which
belongs to the session it was made in — has it on each turn. An agent made
with no record of its own (a catalogue agent run as such) has nothing in its
run that says the session: the turn does. On run1 a session's second turn
was run in none, and its memory answered that nothing is remembered outside
a session.
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Dict, List

from fastapi.testclient import TestClient
from pydantic_ai import Agent as PydanticAgent
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.agents import plugins
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.record import (
    AgentRecorder,
    current_session,
    keep_agent_recorder,
)
from agent_runtimes.routes import agents
from agent_runtimes.routes.agui import register_agui_agent
from agent_runtimes.sessions import new_sessions
from agent_runtimes.sessions.stores import MemoryConversationStore
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    Said,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)

AGENT = "notes-assistant"


class InSession(Said):
    """A model that notes the session each of its calls runs in."""

    def __init__(self) -> None:
        super().__init__()
        self.sessions: List[str] = []

    def said(self, messages: List[ModelMessage]) -> str:
        self.sessions.append(current_session())
        return super().said(messages)

    async def stream(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        async for piece in super().stream(messages, info):
            yield piece


def _made_as_such(made: Runtime) -> InSession:
    """The agent made with its sessions and nothing else: no record of its own in its run."""
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.transports import AGUITransport

    instance: Dict[str, Any] = {"agentspec_uid": "app-1", "version": 3}
    app = load_agent(ASSISTANT)
    plugins.register_app(app)
    recorder = AgentRecorder(app=app, agentspec_uid="app-1", version=3)
    made.recorders[AGENT] = recorder
    kept = new_sessions(AGENT, app.id, store=MemoryConversationStore())
    model = InSession()
    agent = PydanticAgent(
        FunctionModel(model, stream_function=model.stream), capabilities=[kept]
    )
    register_agui_agent(
        AGENT, AGUITransport(PydanticAIAdapter(agent, agent_id=AGENT), agent_id=AGENT)
    )
    agents._agentspecs[AGENT] = {"agentspec": ASSISTANT, "agentspec_instance": instance}
    keep_agent_recorder(AGENT, recorder)
    made.models[AGENT] = model
    return model


def test_every_turn_of_a_session_runs_in_it(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    model = _made_as_such(runtime)
    session = uid("session-t001")
    events_of(
        remote.post(
            S(),
            headers=as_("ada"),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": "My cat is called Miso.",
                "session_uid": session,
                "title": "Given before the first turn",
            },
        )
    )
    for said in ("What is my cat called?", "And again?"):
        events_of(
            remote.post(
                f"{S()}/{session}/messages", headers=as_("ada"), json={"text": said}
            )
        )
    assert model.sessions and set(model.sessions) == {session}
    assert len(model.prompts) == 3
