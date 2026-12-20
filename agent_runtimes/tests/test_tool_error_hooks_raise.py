# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# Copyright (c) 2023-2026 Datalayer, Inc.
# Datalayer License

"""A tool's failure seen by a capability's ``on_tool_execute_error`` is raised
again, never returned: Pydantic AI takes a returned value as the tool's result,
and the exception object itself, as a tool's return, failed the next model
request with "Unable to serialize unknown type" (the Shopper's demo, run1,
3 December 2026).
"""

from __future__ import annotations

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.monitoring.otel import OTelHooksCapability


class ShopClosed(RuntimeError):
    pass


def _model(messages, info: AgentInfo) -> ModelResponse:
    for message in messages:
        for part in getattr(message, "parts", []):
            if isinstance(part, ToolReturnPart):
                # The exception object reached the model as the tool's return.
                return ModelResponse(
                    parts=[TextPart(f"returned {type(part.content).__name__}")]
                )
    return ModelResponse(parts=[ToolCallPart("find", {"q": "racket"})])


def _agent() -> Agent:
    agent = Agent(
        FunctionModel(_model), capabilities=[OTelHooksCapability(enabled=False)]
    )

    @agent.tool_plain
    def find(q: str) -> str:
        raise ShopClosed("the shop's catalogue is not reachable")

    return agent


@pytest.mark.asyncio
async def test_a_failing_tool_fails_the_run_with_its_own_error():
    with pytest.raises(ShopClosed, match="not reachable"):
        await _agent().run("Find a racket.")


@pytest.mark.asyncio
async def test_the_otel_hook_counts_and_raises():
    error = ShopClosed("closed")
    with pytest.raises(ShopClosed) as raised:
        await OTelHooksCapability(enabled=False).on_tool_execute_error(
            None, call=ToolCallPart("find", {}), tool_def=None, args={}, error=error
        )
    assert raised.value is error
