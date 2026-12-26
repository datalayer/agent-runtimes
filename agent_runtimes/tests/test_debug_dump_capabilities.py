# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent --debug` dumps each model call: what is sent, then what is answered."""

from __future__ import annotations

import dataclasses
from typing import Any, List

import pytest
from pydantic_ai import Agent
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.capabilities.debug import (
    DEBUG_DUMP_ENV,
    SUBTLE,
    ModelRequestDumpCapability,
    ModelResponseDumpCapability,
    build_debug_dump_capabilities,
    subtle,
    with_debug_dump,
)
from agent_runtimes.capabilities.factory import build_capabilities_from_agent_spec
from agent_runtimes.guardrails.credentials import hold, release


def _model(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Call the tool once, then answer."""
    if len(messages) == 1:
        return ModelResponse(parts=[ToolCallPart("stock_of", {"item": "pens"})])
    return ModelResponse(parts=[TextPart("There are 12 pens.")])


def _run(said: List[str]) -> Any:
    agent = Agent(
        FunctionModel(_model),
        instructions="You keep the stock.",
        capabilities=[
            ModelRequestDumpCapability(sink=said.append),
            ModelResponseDumpCapability(sink=said.append),
        ],
    )

    @agent.tool_plain
    def stock_of(item: str) -> str:
        return f"12 {item}, token sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"

    return agent.run_sync("How many pens?")


def test_each_model_call_is_dumped_before_and_after() -> None:
    said: List[str] = []
    result = _run(said)
    assert result.output == "There are 12 pens."
    # Two model calls: a request and a response dumped for each, in order.
    assert [("request to" in dump, "response of" in dump) for dump in said] == [
        (True, False),
        (False, True),
        (True, False),
        (False, True),
    ]


def test_a_request_dump_says_the_context_and_the_message_being_sent() -> None:
    said: List[str] = []
    _run(said)
    first, second = said[0], said[2]
    assert "step 1" in first and "step 2" in second
    assert "You keep the stock." in first
    assert "tools (1): stock_of" in first
    assert "earlier messages (0):" in first
    context, sent = first.split("message being sent")
    assert "How many pens?" in sent and "How many pens?" not in context
    # The second call: the question and the tool call are context, the
    # tool's result is what is sent.
    context, sent = second.split("message being sent")
    assert "earlier messages (2):" in context
    assert "How many pens?" in context and "tool-call stock_of" in context
    assert "tool-return stock_of" in sent and "12 pens" in sent


def test_a_response_dump_says_what_the_model_answered() -> None:
    said: List[str] = []
    _run(said)
    assert "tool-call stock_of" in said[1] and '"item": "pens"' in said[1]
    assert "There are 12 pens." in said[3]
    assert "finish reason" in said[3] and "tokens in" in said[3]


def test_a_dump_withholds_credentials() -> None:
    said: List[str] = []
    _run(said)
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in "\n".join(said)


def test_the_dumps_are_built_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(DEBUG_DUMP_ENV, raising=False)
    assert build_debug_dump_capabilities() == []
    kinds = (ModelRequestDumpCapability, ModelResponseDumpCapability)
    assert not any(
        isinstance(capability, kinds)
        for capability in build_capabilities_from_agent_spec(None)
    )
    monkeypatch.setenv(DEBUG_DUMP_ENV, "1")
    built = build_capabilities_from_agent_spec(None)
    assert [
        type(capability) for capability in built if isinstance(capability, kinds)
    ] == list(kinds)


def test_a_dump_is_light_gray_on_a_terminal_and_plain_elsewhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert subtle("one\ntwo", False) == "one\ntwo"
    lines = subtle("one\ntwo", True).split("\n")
    assert lines == [f"{SUBTLE}one\033[0m", f"{SUBTLE}two\033[0m"]
    monkeypatch.setenv("NO_COLOR", "1")
    assert subtle("one", True) == "one"


def test_a_credential_json_would_escape_or_indentation_would_break_is_withheld() -> (
    None
):
    quoted = 'pa"ss\\word-9f3k2m7x1q8z'
    lines = "-----BEGIN KEY-----\nabc123def456ghi789\n-----END KEY-----"
    hold(quoted)
    hold(lines)
    try:

        def model(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
            if len(messages) == 1:
                return ModelResponse(
                    parts=[ToolCallPart("sign_in", {"secret": quoted, "to": ["x"]})]
                )
            return ModelResponse(parts=[TextPart(f"The key is\n{lines}")])

        said: List[str] = []
        agent = Agent(
            FunctionModel(model),
            capabilities=[
                ModelRequestDumpCapability(sink=said.append),
                ModelResponseDumpCapability(sink=said.append),
            ],
        )

        @agent.tool_plain
        def sign_in(secret: str, to: List[str]) -> str:
            return "done"

        agent.run_sync(f"Sign in with\n{lines}")
        told = "\n".join(said)
        assert "tool-call sign_in" in told
        for piece in ("9f3k2m7x1q8z", "abc123def456ghi789", "BEGIN KEY"):
            assert piece not in told
    finally:
        release(quoted)
        release(lines)


@dataclasses.dataclass
class _Steered(AbstractCapability[Any]):
    """Adds a part to the request, as what is steered into a run is added."""

    async def before_model_request(self, ctx: Any, request_context: Any) -> Any:
        messages = list(request_context.messages)
        messages[-1] = dataclasses.replace(
            messages[-1],
            parts=[
                *messages[-1].parts,
                UserPromptPart(content="Steered: count pencils"),
            ],
        )
        return dataclasses.replace(request_context, messages=messages)


def test_a_runs_own_dumps_say_the_request_as_sent_and_the_agents_stay_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(DEBUG_DUMP_ENV, "1")
    agents: List[str] = []
    runs: List[str] = []
    agent = Agent(
        FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("ok")])),
        capabilities=[
            ModelRequestDumpCapability(sink=agents.append),
            ModelResponseDumpCapability(sink=agents.append),
        ],
    )
    own = with_debug_dump([_Steered()])
    assert [type(capability) for capability in own[1:]] == [
        ModelRequestDumpCapability,
        ModelResponseDumpCapability,
    ]
    for capability in own[1:]:
        capability.sink = runs.append
    agent.run_sync("How many pens?", capabilities=own)
    # Once each, by the run's own, after what was steered was added.
    assert agents == []
    assert len(runs) == 2
    assert "Steered: count pencils" in runs[0].split("message being sent")[1]
    # A run without capabilities of its own: the agent's write.
    agent.run_sync("How many pens?")
    assert len(agents) == 2 and len(runs) == 2


def test_the_inner_agents_dump_their_model_calls_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.subagents.capability import _build_subagent_capabilities

    kinds = (ModelRequestDumpCapability, ModelResponseDumpCapability)
    monkeypatch.delenv(DEBUG_DUMP_ENV, raising=False)
    assert not any(isinstance(c, kinds) for c in _build_subagent_capabilities("test"))
    monkeypatch.setenv(DEBUG_DUMP_ENV, "1")
    built = _build_subagent_capabilities("test")
    assert [type(c) for c in built[-2:]] == list(kinds)
    # The compaction's summary agent is made with them, and named.
    import inspect

    from agent_runtimes.compaction import capability as compaction

    source = inspect.getsource(compaction)
    assert "capabilities=build_debug_dump_capabilities()" in source
    assert 'name="compaction"' in source


def test_an_inner_agents_dump_says_its_name() -> None:
    said: List[str] = []
    agent = Agent(
        FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("ok")])),
        name="compaction",
        capabilities=[
            ModelRequestDumpCapability(sink=said.append),
            ModelResponseDumpCapability(sink=said.append),
        ],
    )
    agent.run_sync("Summarize")
    assert "compaction · step 1 · request to" in said[0]
    assert "compaction · step 1 · response of" in said[1]
