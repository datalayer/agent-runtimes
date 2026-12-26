# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""One session's context: ``GET …/sessions/<uid>/context-table``.

What `/context` prints in a session: its agent's own part (instructions,
tool definitions, context window) and that session's conversation and usage
alone. An agent that serves a deployment refuses its agent-wide context —
every visitor's at once — and answers each session's to whoever reads that
session's messages: its own person, the agent's owner, held or kept; 404 for
anybody else.

Launch the tests:

```
$ pytest agent_runtimes/tests/test_session_context_table.py -v
```
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.usage import RequestUsage

from agent_runtimes.agents.principal import serves_a_deployment
from agent_runtimes.context import session as context_session
from agent_runtimes.context.session import (
    SessionUsage,
    get_agent_context_snapshot,
    register_agent,
    unregister_agent,
)
from agent_runtimes.context.usage import get_usage_tracker
from agent_runtimes.models.models import remember_agentspec_instance
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    as_,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    DEPLOYED,
    _keep,
    _open,
    owned,
)

AGENT = "notes-assistant"
INSTRUCTIONS = "You keep the notes of whoever talks to you."


@pytest.fixture()
def described(owned: Runtime) -> Iterator[Runtime]:  # noqa: F811 - the fixture
    """The deployment's agent, known to the context snapshots by its
    instructions, served here as the deployment's (`serves_a_deployment`):
    the runtime answers only the agent's own routes.

    Yields
    ------
    Runtime
        The deployment's runtime.
    """
    register_agent(AGENT, SimpleNamespace(_system_prompts=[INSTRUCTIONS], toolsets=[]))
    remember_agentspec_instance(AGENT, DEPLOYED)
    assert serves_a_deployment(AGENT)
    yield owned
    remember_agentspec_instance(AGENT, None)
    unregister_agent(AGENT)


@pytest.fixture()
def snapshots(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    """What each session's snapshot was built from, as the route asked it."""
    asked: List[Dict[str, Any]] = []

    def spied(agent_id: str, **given: Any) -> Any:
        asked.append({"agent_id": agent_id, **given})
        return get_agent_context_snapshot(agent_id, **given)

    monkeypatch.setattr(context_session, "get_agent_context_snapshot", spied)
    return asked


def _prompts(messages: List[Any]) -> List[str]:
    return [
        str(part.content)
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]


def test_a_person_reads_their_own_sessions_context_on_a_deployments_agent(
    described: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
    snapshots: List[Dict[str, Any]],
) -> None:
    _open(remote, "ctx-ada", "ada")
    _open(remote, "ctx-bob", "bob")
    # The agent-wide grid is every visitor's: refused.
    whole = remote.get(
        f"/api/v1/configure/agents/{AGENT}/context-table", headers=as_("bob")
    )
    assert whole.status_code == 404
    bob = uid("ctx-bob")
    said = remote.get(f"{S()}/{bob}/context-table", headers=as_("bob"))
    assert said.status_code == 200, said.text
    answer = said.json()
    assert answer["address"].endswith(f":{bob}")
    assert answer["joinable"] is False
    assert answer["contextWindow"] > 0
    assert "CONTEXT" in answer["table"] and "SESSION" in answer["table"]
    # Built from Bob's conversation alone.
    assert [asked["agent_id"] for asked in snapshots] == [AGENT]
    prompts = _prompts(snapshots[0]["session_messages"])
    assert prompts and all(p.startswith("Hello from bob") for p in prompts)
    assert snapshots[0]["session_usage"].turns == 1


def test_the_owner_reads_a_visitors_session_context_and_nobody_else_does(
    described: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
    snapshots: List[Dict[str, Any]],
) -> None:
    _open(remote, "ctx-bob", "bob")
    _keep("ctx-carol", "carol")
    bob, carol = uid("ctx-bob"), uid("ctx-carol")
    held = remote.get(f"{S()}/{bob}/context-table", headers=as_("ada"))
    assert held.status_code == 200 and held.json()["joinable"] is True
    assert all(
        p.startswith("Hello from bob")
        for p in _prompts(snapshots[-1]["session_messages"])
    )
    # A paused one the store keeps: read from the store, its conversation empty.
    kept = remote.get(f"{S()}/{carol}/context-table", headers=as_("ada"))
    assert kept.status_code == 200 and kept.json()["joinable"] is True
    assert snapshots[-1]["session_messages"] == []
    # Another visitor never reads it, held or kept: as the messages route says.
    for person, session in (("carol", bob), ("bob", carol), ("dave", bob)):
        refused = remote.get(f"{S()}/{session}/context-table", headers=as_(person))
        assert (
            refused.status_code
            == remote.get(f"{S()}/{session}/messages", headers=as_(person)).status_code
        )
        assert refused.status_code == 404
    assert (
        remote.get(
            f"{S()}/{uid('ctx-nobody')}/context-table", headers=as_("ada")
        ).status_code
        == 404
    )


def test_the_route_is_the_agents_own_on_a_deployments_runtime() -> None:
    from agent_runtimes.agents.own_routes import path_answered

    assert path_answered("GET", "/api/v1/agents/01A/sessions/01B/context-table")


# ---------------------------------------------------------------------------
# The snapshot of one session.
# ---------------------------------------------------------------------------

AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _conversation(person: str) -> List[Any]:
    """Two turns of ``person``'s: the second calls a tool."""
    return [
        ModelRequest(
            parts=[UserPromptPart(content=f"First from {person}", timestamp=AT)]
        ),
        ModelResponse(
            parts=[TextPart(content="Noted.")],
            usage=RequestUsage(input_tokens=100, output_tokens=10),
            timestamp=AT + timedelta(seconds=1),
        ),
        ModelRequest(
            parts=[
                UserPromptPart(
                    content=f"Second from {person}", timestamp=AT + timedelta(seconds=5)
                )
            ]
        ),
        ModelResponse(
            parts=[ToolCallPart(tool_name="search_notes", args={"q": "x"})],
            usage=RequestUsage(input_tokens=200, output_tokens=20),
            timestamp=AT + timedelta(seconds=6),
        ),
        ModelRequest(parts=[ToolReturnPart(tool_name="search_notes", content="none")]),
        ModelResponse(
            parts=[TextPart(content="Nothing found.")],
            usage=RequestUsage(input_tokens=300, output_tokens=30),
            timestamp=AT + timedelta(seconds=8),
        ),
    ]


@pytest.fixture()
def tracked() -> Iterator[str]:
    """An agent whose tracker holds another person's conversation in memory.

    Yields
    ------
    str
        The agent's id.
    """
    agent = "ctx-snapshot-agent"
    register_agent(agent, SimpleNamespace(_system_prompts=[INSTRUCTIONS], toolsets=[]))
    tracker = get_usage_tracker()
    stats = tracker.register_agent(agent)
    stats.message_history = _conversation("somebody-else")
    stats.input_tokens, stats.output_tokens = 99_999, 9_999
    yield agent
    unregister_agent(agent)
    tracker.unregister_agent(agent)


def test_a_sessions_snapshot_holds_its_conversation_alone(tracked: str) -> None:
    whole = get_agent_context_snapshot(tracked)
    assert whole is not None
    assert any("somebody-else" in m.content for m in whole.messages)

    mine = get_agent_context_snapshot(
        tracked,
        session_messages=_conversation("ada"),
        session_usage=SessionUsage(
            input_tokens=600, output_tokens=60, requests=3, tool_calls=1, turns=2
        ),
    )
    assert mine is not None
    users = [m.content for m in mine.messages if m.role == "user"]
    assert users == ["First from ada", "Second from ada"]
    assert not any("somebody-else" in m.content for m in mine.messages)
    # The agent's own part.
    assert mine.system_prompts == [INSTRUCTIONS]
    assert mine.system_prompt_tokens > 0
    # The last turn: two answers, one tool, from the prompt to the last answer.
    assert mine.turn_usage is not None
    assert (
        mine.turn_usage.requests,
        mine.turn_usage.input_tokens,
        mine.turn_usage.output_tokens,
        mine.turn_usage.tool_names,
        mine.turn_usage.duration_seconds,
    ) == (2, 500, 50, ["search_notes"], 3.0)
    # The session's usage, as its store counted it, never the tracker's.
    assert mine.session_usage is not None
    assert (mine.session_usage.input_tokens, mine.session_usage.turns) == (600, 2)
    assert mine.history_user_tokens > 0 and mine.current_user_tokens > 0
    text = mine.to_text()
    assert "600" in text and "99999" not in text


def test_a_session_before_its_first_message_has_the_agents_part_alone(
    tracked: str,
) -> None:
    empty = get_agent_context_snapshot(
        tracked, session_messages=[], session_usage=SessionUsage()
    )
    assert empty is not None
    assert empty.messages == [] and empty.get_history_total() == 0
    assert empty.get_context_total() == empty.system_prompt_tokens + empty.tool_tokens
    assert empty.turn_usage is not None and empty.turn_usage.requests == 0
