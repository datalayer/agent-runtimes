# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The input checks of an agent whose model this runtime does not call.

A harness (Claude Code, Codex…) and a framework run their own model: what a
person asks is put to the checks the agent's spec turns on before it is handed
to them, whatever transport it came by.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent_runtimes.adapters import acp_agent
from agent_runtimes.adapters.acp_agent import ACPAgent, HarnessRefused
from agent_runtimes.agents import Agent
from agent_runtimes.capabilities import build_input_checks
from agent_runtimes.guardrails.common import WITHHELD, InputBlockedError
from agent_runtimes.guardrails.new_input import PlatformPrompt
from agent_runtimes.protocol_state import store as state_store
from agent_runtimes.protocol_state.store import SqliteProtocolStateStore
from agent_runtimes.routes.agents import CreateAgentRequest, _guardrails_asked
from agent_runtimes.tests.test_a2a_harness_worker import _message, _run, _statuses
from agent_runtimes.tests.test_acp_agent import (
    SESSION,
    Recorder,
    an_agent,
    fake_harness,
    texts,
    turn,
)
from agent_runtimes.tests.test_acp_agent_transports import catalogued_fake
from agent_runtimes.tests.test_app_frameworks import AGENT, entries, hosted, steps

BAD = "a forbidden word"
GUARDRAILS = [{"blocked_keywords": {"keywords": ["forbidden"]}}]


def guarded(workspace: Path, **kwargs: Any) -> ACPAgent:
    agent = an_agent(workspace, **kwargs)
    agent.input_checks = build_input_checks(GUARDRAILS)
    return agent


def test_the_checks_are_those_the_spec_turns_on() -> None:
    every = build_input_checks(
        [
            {"data_handling": {"pii_detection": True, "pii_action": "block"}},
            {"prompt_injection": {"sensitivity": "high"}},
            {"blocked_keywords": {"keywords": ["x"]}},
            {"async_guardrail": {"timing": "monitoring"}},
            {"id": "a-capability"},
            "not-an-entry",
        ]
    )
    assert [type(check).__name__ for check in every] == [
        "PiiDetectorCapability",
        "PromptInjectionCapability",
        "BlockedKeywordsCapability",
    ]
    assert build_input_checks([{"token_limits": {}}]) == []


def test_the_spec_read_is_the_one_the_agent_is_made_from(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    given = {"id": "x", "name": "x", "guardrails": GUARDRAILS}
    request = CreateAgentRequest(name="a", agent_spec=given)
    assert _guardrails_asked(request) == GUARDRAILS
    assert _guardrails_asked(CreateAgentRequest(name="a")) == []
    monkeypatch.setattr(
        "agent_runtimes.routes.agents.get_library_agent_spec",
        lambda _: SimpleNamespace(guardrails=[], capabilities=GUARDRAILS),
    )
    named = CreateAgentRequest(name="a", agent_spec_id="library")
    assert _guardrails_asked(named) == GUARDRAILS


@pytest.mark.asyncio
async def test_a_harness_is_not_handed_what_a_check_stops(tmp_path: Path) -> None:
    recorder = Recorder()
    agent = guarded(tmp_path, recorder=recorder)
    try:
        events = await turn(agent, BAD, session=SESSION)
        assert [event.type for event in events] == ["error"]
        assert isinstance(events[0].data, InputBlockedError)
        # Not even started for it; and the record says why, not what.
        assert not agent.started
        assert BAD not in str(recorder.entries) and WITHHELD in str(recorder.entries)
        assert recorder.entries[-1][2]["status"] == "stopped"
        assert recorder.flushed == [SESSION]

        assert "done" in texts(await turn(agent, "hello", session=SESSION))
    finally:
        await agent.cleanup()


@pytest.mark.asyncio
async def test_an_earlier_question_no_check_read_stops_the_turn_too(
    tmp_path: Path,
) -> None:
    agent = guarded(tmp_path)
    history: list[dict[str, Any]] = [
        {"role": "user", "content": BAD},
        {"role": "tool", "content": "forbidden, in what a tool gave"},
    ]
    events = await turn(agent, "And now?", conversation_history=history)
    [error] = events
    assert error.data.texts == (BAD,) and not error.data.asked
    assert not agent.started
    # An agent that answered after it: it was read then.
    history.append({"role": "assistant", "content": "Hello"})
    try:
        again = await turn(agent, "And now?", conversation_history=history)
        assert "done" in texts(again)
        said = PlatformPrompt("The platform says forbidden.")
        assert "done" in texts(await turn(agent, said))
    finally:
        await agent.cleanup()


@pytest.mark.asyncio
async def test_an_agent_with_no_check_looks_at_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*_: Any) -> Any:
        raise AssertionError("no check, nothing to read")

    monkeypatch.setattr(acp_agent, "check_asked", never)
    monkeypatch.setattr(acp_agent, "model_messages", never)
    agent = an_agent(tmp_path)
    try:
        assert "done" in texts(await turn(agent, BAD))
    finally:
        await agent.cleanup()


@pytest.mark.asyncio
async def test_over_a2a_the_blocked_question_is_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = SqliteProtocolStateStore(tmp_path / "state.sqlite")
    monkeypatch.setattr(state_store, "_store", state)
    agent = guarded(tmp_path)
    _, events, storage = await _run(state, agent, _message(BAD))
    assert _statuses(events)[-1]["state"] in ("failed", "rejected")
    assert not agent.started
    context = await storage.load_context("ctx-1")
    assert BAD not in json.dumps(context, default=str)


@pytest.mark.asyncio
async def test_the_create_route_gives_a_harness_its_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx
    from fastapi import FastAPI

    from agent_runtimes.routes import agents as agents_route

    catalogued_fake(monkeypatch)
    monkeypatch.setenv(acp_agent.WORKSPACE_VARIABLE, str(tmp_path))
    app = FastAPI()
    app.state.codemode_workspace_path = str(tmp_path)
    app.state.codemode_generated_path = str(tmp_path / "generated")
    app.state.codemode_skills_path = str(tmp_path / "skills")
    app.state.durable_lifecycle = None
    app.include_router(agents_route.router, prefix="/api/v1")

    def asked(name: str, guardrails: list[Any]) -> dict[str, Any]:
        spec = {"id": "fake", "name": "fake", "harness": "fake"}
        return {
            "name": name,
            "transport": "ag-ui",
            "agent_spec": {**spec, "guardrails": guardrails},
        }

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://r") as client:
        unread = [{"prompt_injection": {"sensitivity": "extreme"}}]
        refused = await client.post("/api/v1/runtime-agents", json=asked("no", unread))
        assert refused.status_code == 422 and "extreme" in refused.text
        made = await client.post(
            "/api/v1/runtime-agents", json=asked("yes", GUARDRAILS)
        )
        assert made.status_code < 300, made.text
        agent = agents_route._agents["yes"][0]
        assert isinstance(agent, ACPAgent)
        try:
            [check] = agent.input_checks
            assert type(check).__name__ == "BlockedKeywordsCapability"
            body = {
                "threadId": "t",
                "runId": "r",
                "messages": [{"role": "user", "content": BAD}],
            }
            answer = await client.post("/api/v1/ag-ui/yes/", json=body)
            assert "RUN_ERROR" in answer.text and "done" not in answer.text
        finally:
            await client.delete("/api/v1/runtime-agents/yes")
            await agent.cleanup()


def test_an_adapter_that_cannot_run_them_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from reactor import PluginManifest, PluginPlatform, hookimpl

    from agent_runtimes.agents import plugins as runtime_plugins
    from agent_runtimes.plugins.points import HARNESSES, HarnessContribution

    platform = PluginPlatform(extension_group="agent-runtimes.tests.extensions")
    monkeypatch.setattr(runtime_plugins, "PLATFORM", platform)

    class Other:
        @hookimpl
        def provide_contributions(self, contributions: Any) -> None:
            contributions.contribute(
                HARNESSES,
                HarnessContribution(
                    spec=fake_harness(), adapter=lambda *_, **__: object()
                ),
                contribution_id="fake",
            )

    platform.register_plugin(PluginManifest(name="other", version="0.0.1"), Other())
    acp_agent.harness_agent("a", "fake", workspace=tmp_path)
    with pytest.raises(HarnessRefused, match="does not put what a person asks"):
        acp_agent.harness_agent(
            "a",
            "fake",
            workspace=tmp_path,
            input_checks=build_input_checks(GUARDRAILS),
        )


def test_an_agent_of_ones_own_code_is_not_given_what_a_check_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "agent_runtimes.specs.agents.get_agent_spec",
        lambda _: SimpleNamespace(guardrails=GUARDRAILS, capabilities=[]),
    )
    app = Agent(id="echo", kind="chat", extends=AGENT)
    given: list[str] = []

    @app.agent
    async def answer(text: str, history: list) -> str:
        given.append(text)
        return f"You said {text}"

    async def scenario() -> None:
        host, channel, sent = hosted(app)
        session = await host.open()
        try:
            await host.message(session, BAD)
        except InputBlockedError:
            pass
        assert given == [] and steps(channel) == []
        assert BAD not in str(entries(sent))
        await host.message(session, "hello")
        assert given == ["hello"]

    asyncio.run(scenario())


@pytest.mark.asyncio
async def test_a_harness_is_given_what_is_asked_without_its_personal_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = Recorder()
    agent = an_agent(tmp_path, recorder=recorder)
    agent.input_checks = build_input_checks(
        [{"data_handling": {"pii_detection": True, "pii_action": "redact"}}]
    )
    given: list[str] = []
    blocks = agent._prompt_blocks

    def seen(prompt: str, acp_session: str) -> Any:
        made = blocks(prompt, acp_session)
        given.append(str(made))
        return made

    monkeypatch.setattr(agent, "_prompt_blocks", seen)
    history = [
        {"role": "user", "content": "I am ada@example.org"},
        {"role": "assistant", "content": "Hello"},
    ]
    try:
        await turn(
            agent, "call 06 12 34 56 78", session=SESSION, conversation_history=history
        )
    finally:
        await agent.cleanup()
    [told] = given
    assert "call [phone]" in told and "I am [email]" in told
    assert "06 12" not in told and "ada@" not in told
    assert "06 12" not in str(recorder.entries) and "[phone]" in str(recorder.entries)


def test_an_agent_of_ones_own_code_is_given_it_without_its_personal_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redacting = [{"data_handling": {"pii_detection": True, "pii_action": "redact"}}]
    monkeypatch.setattr(
        "agent_runtimes.specs.agents.get_agent_spec",
        lambda _: SimpleNamespace(guardrails=redacting, capabilities=[]),
    )
    app = Agent(id="echo", kind="chat", extends=AGENT)

    @app.agent
    async def answer(text: str, history: list) -> str:
        return f"{text} after {history}"

    async def scenario() -> None:
        host, channel, sent = hosted(app)
        session = await host.open()
        await host.message(session, "I am ada@example.org")
        await host.message(session, "And?")
        answered = channel.messages[-1].text
        assert "I am [email]" in answered and "ada@" not in answered
        assert steps(channel)[0].input == "I am [email]"
        assert "ada@" not in str(entries(sent))

    asyncio.run(scenario())
