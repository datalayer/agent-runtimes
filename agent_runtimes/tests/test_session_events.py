# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Session events: what a runtime tells ai-agents of a session, one event
per kind, fire-and-forget, on a fake transport; nothing on a runtime with
no platform URL.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, Iterator, List

import httpx
import pytest

from agent_runtimes.sessions import events
from agent_runtimes.utils.ulid import new_ulid

ADDRESS = f"{new_ulid()}:{new_ulid()}"


class AiAgents:
    """ai-agents, as a transport: every event posted, kept."""

    def __init__(self, status: int = 200) -> None:
        self.posted: List[Dict[str, Any]] = []
        self.status = status

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.posted.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
                "body": json.loads(request.content),
            }
        )
        return httpx.Response(self.status, json={"kept": self.status == 200})


@pytest.fixture()
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> Iterator[AiAgents]:
    monkeypatch.setenv(events.AI_AGENTS_URL_VARIABLE, "https://ai-agents.test")
    fake = AiAgents()
    events.use_events_transport(httpx.MockTransport(fake.handler))
    try:
        yield fake
    finally:
        events.use_events_transport(None)


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        (
            "turn.completed",
            {"turn": 3, "usage": {"input_tokens": 12}, "title": "Billing"},
        ),
        ("question.asked", {"question": {"kind": "choice", "text": "Which?"}}),
        ("question.answered", {"question": {"kind": "choice", "text": "Which?"}}),
        ("run.failed", {"error": "The turn failed: the model did not answer."}),
        ("run.finished", {"run": "run-1"}),
        ("tool.called", {"tool": {"name": "search", "outcome": "success"}}),
    ],
)
def test_each_kind_is_posted_to_the_sessions_events_with_the_bearer(
    ai_agents: AiAgents, kind: str, fields: Dict[str, Any]
) -> None:
    taken = asyncio.run(events.send_event(ADDRESS, kind, bearer="ada-token", **fields))
    assert taken is True
    [posted] = ai_agents.posted
    assert (
        posted["url"]
        == f"https://ai-agents.test/api/ai-agents/v1/sessions/{ADDRESS}/events"
    )
    assert posted["authorization"] == "Bearer ada-token"
    assert posted["body"]["kind"] == kind
    assert posted["body"]["at"].endswith("Z")
    for key, value in fields.items():
        assert posted["body"][key] == value


def test_a_kind_that_is_none_is_refused(ai_agents: AiAgents) -> None:
    with pytest.raises(ValueError, match="There is no session event 'turn.started'"):
        asyncio.run(events.send_event(ADDRESS, "turn.started"))
    assert ai_agents.posted == []


def test_emit_is_fire_and_forget_and_a_refusal_is_one_warning(
    ai_agents: AiAgents, caplog: pytest.LogCaptureFixture
) -> None:
    ai_agents.status = 503

    async def turn() -> None:
        events.emit(ADDRESS, "run.finished", bearer="ada-token", run="run-2")
        # The session goes on at once: the send is a task of its own.
        assert ai_agents.posted == []
        await events.settled()

    asyncio.run(turn())
    assert [p["body"]["kind"] for p in ai_agents.posted] == ["run.finished"]
    assert any("was refused (503)" in record.message for record in caplog.records)


def test_without_the_runtime_s_own_token_the_runtime_s_is_sent(
    ai_agents: AiAgents, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents.callers import runtime_token

    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    asyncio.run(events.send_event(ADDRESS, "run.finished", run="run-3"))
    assert ai_agents.posted[0]["authorization"] == f"Bearer {runtime_token()}"


def test_a_runtime_with_no_platform_url_emits_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(events.AI_AGENTS_URL_VARIABLE, raising=False)
    fake = AiAgents()
    events.use_events_transport(httpx.MockTransport(fake.handler))
    try:
        assert asyncio.run(events.send_event(ADDRESS, "run.finished")) is False

        async def turn() -> None:
            events.emit(ADDRESS, "turn.completed", turn=1)
            await events.settled()

        asyncio.run(turn())
    finally:
        events.use_events_transport(None)
    assert fake.posted == []
