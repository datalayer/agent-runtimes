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
    """The ai-agents service, as a transport: every event posted, kept."""

    def __init__(self, status: int = 200) -> None:
        self.posted: List[Dict[str, Any]] = []
        self.status = status

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.posted.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
                "headers": {k.lower(): v for k, v in request.headers.items()},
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
        (
            "tool.called",
            {
                "tool": "execute_code",
                "outcome": "against_rules",
                "decision": "leave_to_me",
                "because": "rule_on_class",
                "command": "rm -rf build",
                "run": "run-4",
            },
        ),
        ("tool.called", {"tool": "search", "outcome": "ran", "run": "run-5"}),
    ],
)
def test_each_kind_is_posted_to_the_agents_sessions_events_with_the_bearer(
    ai_agents: AiAgents, kind: str, fields: Dict[str, Any]
) -> None:
    taken = asyncio.run(events.send_event(ADDRESS, kind, bearer="ada-token", **fields))
    assert taken is True
    [posted] = ai_agents.posted
    assert (
        posted["url"]
        == f"https://ai-agents.test/api/ai-agents/v1/agents/sessions/{ADDRESS}/events"
    )
    assert posted["authorization"] == "Bearer ada-token"
    # A person's bearer proves the call: the runtime's proof is not sent beside it.
    assert "x-datalayer-runtime-proof" not in posted["headers"]
    assert posted["body"]["kind"] == kind
    assert posted["body"]["at"].endswith("Z")
    for key, value in fields.items():
        assert posted["body"][key] == value


def test_a_kind_that_is_none_is_refused(ai_agents: AiAgents) -> None:
    with pytest.raises(ValueError, match="There is no session event 'turn.started'"):
        asyncio.run(events.send_event(ADDRESS, "turn.started"))
    assert ai_agents.posted == []


def test_an_outcome_that_is_none_is_refused(ai_agents: AiAgents) -> None:
    with pytest.raises(ValueError, match="There is no outcome 'success'"):
        asyncio.run(
            events.send_event(ADDRESS, "tool.called", tool="search", outcome="success")
        )
    assert ai_agents.posted == []
    assert events.OUTCOMES == ("ran", "refused", "failed", "against_rules")


def test_without_a_bearer_the_runtime_s_proof_goes_beside_its_token(
    ai_agents: AiAgents, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents import principal

    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    monkeypatch.setattr(
        principal,
        "_PROOF",
        {
            "token": "proof-of-launch",
            "pod_secret": "s",
            "deployment_uid": "dep-1",
            "ai_agents_url": "https://ai-agents.test",
        },
    )
    asyncio.run(events.send_event(ADDRESS, "run.finished", run="run-6"))
    assert (
        ai_agents.posted[0]["headers"]["x-datalayer-runtime-proof"] == "proof-of-launch"
    )
    # A proof given for another ai-agents proves nothing here.
    ai_agents.posted.clear()
    principal._PROOF["ai_agents_url"] = "https://other.test"
    asyncio.run(events.send_event(ADDRESS, "run.finished", run="run-7"))
    assert "x-datalayer-runtime-proof" not in ai_agents.posted[0]["headers"]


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


def test_a_send_left_on_a_loop_that_is_gone_is_forgotten(
    ai_agents: AiAgents,
) -> None:
    # A send another loop left unsettled (an earlier run, a test) is dropped
    # when this loop settles its own, not iterated while it is removed.
    async def left() -> None:
        events.emit(ADDRESS, "run.finished", run="run-left")

    other = asyncio.new_event_loop()
    other.run_until_complete(left())  # its send is still pending there

    async def turn() -> None:
        events.emit(ADDRESS, "run.finished", run="run-ours")
        await events.settled()

    asyncio.run(turn())
    assert "run-ours" in [p["body"].get("run") for p in ai_agents.posted]

    async def again() -> None:
        await events.settled()

    asyncio.run(again())
    for task in asyncio.all_tasks(other):
        task.cancel()
    other.run_until_complete(asyncio.sleep(0))
    other.close()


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


# --- tool.called, where the call is decided ------------------------------------------


@pytest.fixture()
def held_session(monkeypatch: pytest.MonkeyPatch) -> Any:
    """A session this runtime holds, at ADDRESS, for a run of conversation ``c-1``."""
    from types import SimpleNamespace

    from agent_runtimes.agents import sessions as live_sessions

    monkeypatch.setattr(
        live_sessions,
        "_SESSIONS",
        {"c-1": SimpleNamespace(address=ADDRESS, deployment_uid="")},
    )
    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    return SimpleNamespace(conversation_id="c-1", run_id="run-8")


def _desk(behaviour: str) -> Any:
    from agent_runtimes.types import AgentSpec

    return AgentSpec.model_validate(
        {
            "id": "desk",
            "name": "Desk",
            "kind": "chat",
            "extends": "crawler:0.0.1",
            "mcp_servers": [{"server": "google-workspace", "access": "write"}],
            "rules": [
                {"action": "Send", "applies_to": ["send"], "behaviour": behaviour}
            ],
        }
    )


SEND = "google-workspace__send_gmail_message"


def _rules(behaviour: str, ask: Any = None) -> Any:
    from agent_runtimes.agents.enforcement import AgentRulesCapability
    from agent_runtimes.agents.record import AgentRecorder

    pytest.importorskip("agentspecs.agents")
    recorder = AgentRecorder(app=_desk(behaviour), agentspec_uid="01J9APP")
    return (
        AgentRulesCapability(
            app=recorder.app,
            agentspec_uid="01J9APP",
            ask=ask,
            record=recorder.decided,
            known_mcp_tools=lambda: {SEND},
        ),
        recorder,
    )


def test_a_call_a_rule_leaves_to_the_person_is_told_against_the_rules(
    ai_agents: AiAgents, held_session: Any
) -> None:
    from pydantic_ai.messages import ToolCallPart

    from agent_runtimes.agents.enforcement import AgentRuleBlockedError

    rules, _ = _rules("leave_to_me")

    async def turn() -> None:
        with pytest.raises(AgentRuleBlockedError):
            await rules.before_tool_execute(
                held_session,
                call=ToolCallPart(SEND, {"to": "ana@example.com"}),
                tool_def=None,
                args={"to": "ana@example.com"},
            )
        await events.settled()

    asyncio.run(turn())
    [posted] = ai_agents.posted
    body = posted["body"]
    assert body["kind"] == "tool.called" and body["run"] == "run-8"
    assert body["tool"] == SEND and body["outcome"] == "against_rules"
    assert body["decision"] == "leave_to_me" and body["because"]
    assert "command" not in body


def test_a_call_the_person_declines_is_told_refused(
    ai_agents: AiAgents, held_session: Any
) -> None:
    from pydantic_ai.messages import ToolCallPart

    from agent_runtimes.agents.enforcement import AgentRuleBlockedError

    async def declines(tool: str, args: dict, decision: Any) -> None:
        raise AgentRuleBlockedError(decision, f"You refused {tool}: it was not run.")

    rules, _ = _rules("ask_first", ask=declines)

    async def turn() -> None:
        with pytest.raises(AgentRuleBlockedError):
            await rules.before_tool_execute(
                held_session,
                call=ToolCallPart(SEND, {"to": "ana@example.com"}),
                tool_def=None,
                args={"to": "ana@example.com"},
            )
        await events.settled()

    asyncio.run(turn())
    [posted] = ai_agents.posted
    body = posted["body"]
    assert body["outcome"] == "refused" and body["decision"] == "ask_first"


def test_a_call_that_ran_is_told_with_the_rules_decision_and_its_command(
    ai_agents: AiAgents, held_session: Any
) -> None:
    from pydantic_ai.messages import ToolCallPart

    from agent_runtimes.agents.record import AgentRecordCapability

    rules, recorder = _rules("do_it")
    capability = AgentRecordCapability(recorder=recorder)
    args = {"to": "ana@example.com", "command": "echo hello"}

    async def turn() -> None:
        assert (
            await rules.before_tool_execute(
                held_session, call=ToolCallPart(SEND, args), tool_def=None, args=args
            )
            == args
        )
        assert (
            await capability.after_tool_execute(
                held_session,
                call=ToolCallPart(SEND, args),
                tool_def=None,
                args=args,
                result="sent",
            )
            == "sent"
        )
        await events.settled()

    asyncio.run(turn())
    [posted] = ai_agents.posted
    body = posted["body"]
    assert body["tool"] == SEND and body["outcome"] == "ran"
    assert body["decision"] == "do_it" and body["because"]
    assert body["command"] == "echo hello"
    # The decision was taken by the call's event: the next call's is its own.
    assert recorder.decision_of(SEND) == {}


def test_a_call_that_failed_is_told_failed_and_a_run_of_no_session_tells_nothing(
    ai_agents: AiAgents, held_session: Any
) -> None:
    from types import SimpleNamespace

    from pydantic_ai.messages import ToolCallPart

    from agent_runtimes.agents.record import AgentRecordCapability, AgentRecorder

    capability = AgentRecordCapability(
        recorder=AgentRecorder(app=_desk("do_it"), agentspec_uid="01J9APP")
    )

    async def turn() -> None:
        with pytest.raises(RuntimeError):
            await capability.on_tool_execute_error(
                held_session,
                call=ToolCallPart("search", {}),
                tool_def=None,
                args={},
                error=RuntimeError("down"),
            )
        with pytest.raises(RuntimeError):
            await capability.on_tool_execute_error(
                SimpleNamespace(conversation_id="nobody", run_id="run-9"),
                call=ToolCallPart("search", {}),
                tool_def=None,
                args={},
                error=RuntimeError("down"),
            )
        await events.settled()

    asyncio.run(turn())
    [posted] = ai_agents.posted
    assert posted["body"]["tool"] == "search" and posted["body"]["outcome"] == "failed"
    assert "decision" not in posted["body"]
