# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent --debug` dumps each model call: what is sent, then what is answered."""

from __future__ import annotations

from typing import Any, List

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.capabilities.debug import (
    DEBUG_DUMP_ENV,
    SUBTLE,
    ModelRequestDumpCapability,
    ModelResponseDumpCapability,
    build_debug_dump_capabilities,
    subtle,
)
from agent_runtimes.capabilities.factory import build_capabilities_from_agent_spec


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
