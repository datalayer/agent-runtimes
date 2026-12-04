# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""No tool result the model reads is larger than the limit.

An Earthdata granule search that answered NASA's full CMR records put ~100k
tokens in a specialist's context, sent again with every later request of its
turn: 100 to 400 credits a turn. A result over the limit is cut as the tool
returns, with a marker the model reads, and the conversation keeps the cut.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, List

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.context.eviction import (
    DEFAULT_TOOL_RESULT_TOKENS,
    ToolResultsBoundedCapability,
    bound,
    tool_result_limit,
)
from agent_runtimes.guardrails.credentials import (
    CredentialsWithheldCapability,
    credentials_withheld,
)

#: A granule as NASA's CMR answers it: every band file twice, attributes, footprint.
GRANULE = {
    "meta": {
        "concept-id": "G1-LPCLOUD",
        "native-id": "HLS.S30.T10SEH.2024154T184921.v2.0",
    },
    "umm": {
        "RelatedUrls": [
            {
                "URL": f"https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/"
                f"HLSS30.020/HLS.S30.T10SEH.2024154T184921.v2.0.B{band:02d}.tif",
                "Type": kind,
            }
            for band in range(18)
            for kind in ("GET DATA", "GET DATA VIA DIRECT ACCESS")
        ],
        "AdditionalAttributes": [
            {"Name": f"ATTRIBUTE_{index}", "Values": ["0.123456789"] * 3}
            for index in range(40)
        ],
    },
}


def _searched(granules: int) -> list[dict[str, Any]]:
    return [GRANULE for _ in range(granules)]


@pytest.fixture(autouse=True)
def _default_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_CONTEXT_EVICTION_LIMIT", raising=False)


def test_the_limit_is_ten_thousand_tokens_unless_the_environment_says_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert tool_result_limit() == DEFAULT_TOOL_RESULT_TOKENS * 4 == 40_000
    monkeypatch.setenv("AGENT_CONTEXT_EVICTION_LIMIT", "2000")
    assert tool_result_limit() == 8_000


def test_a_small_result_is_kept_as_it_is() -> None:
    value = {"granules": [{"id": "g1"}], "returned": 1}
    assert bound(value, 1_000) is value


def test_a_text_keeps_its_start_and_its_end_and_says_it_was_cut() -> None:
    text = "start " + "x" * 100_000 + " end"
    cut = bound(text, 2_000)
    assert len(cut) <= 2_000
    assert cut.startswith("start ") and cut.endswith(" end")
    assert "tool result cut:" in cut and "Ask for less" in cut


def test_a_mapping_keeps_every_key_and_its_small_values_whole() -> None:
    # The shape of codemode's execute_code result: its output said twice.
    printed = json.dumps(_searched(20))
    result = {
        "success": True,
        "stdout": printed,
        "output": printed,
        "exit_code": 0,
        "error": None,
    }
    cut = bound(result, 10_000)
    assert set(cut) == set(result)
    assert cut["success"] is True and cut["exit_code"] == 0 and cut["error"] is None
    assert len(json.dumps(cut)) <= 10_000
    assert "tool result cut:" in cut["stdout"]


def test_a_long_list_keeps_its_first_items_and_counts_the_others() -> None:
    cut = bound(_searched(50), 4_000)
    assert isinstance(cut, list)
    assert "more items not shown" in cut[-1]
    assert len(json.dumps(cut)) <= 4_000


def _agent_returning(result: Any) -> tuple[Agent, List[List[ModelMessage]]]:
    seen: List[List[ModelMessage]] = []

    def model(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(list(messages))
        if len(seen) == 1:
            return ModelResponse(
                parts=[ToolCallPart("search_earth_datagranules", {}, tool_call_id="c1")]
            )
        return ModelResponse(parts=[TextPart("done")])

    agent = Agent(FunctionModel(model), capabilities=credentials_withheld([]))

    @agent.tool_plain
    def search_earth_datagranules() -> Any:
        return result

    return agent, seen


def _returned(messages: List[ModelMessage]) -> Any:
    return [
        part.content
        for message in messages
        for part in getattr(message, "parts", [])
        if isinstance(part, ToolReturnPart)
    ][0]


def test_an_earthdata_search_of_full_records_reaches_the_model_bounded() -> None:
    full = _searched(20)
    assert len(json.dumps(full)) > 150_000  # ~40k tokens, as the Stage's searches were

    agent, seen = _agent_returning(full)
    result = asyncio.run(agent.run("Find the granules after the flood."))

    assert result.output == "done"
    read = _returned(seen[1])
    shown = json.dumps(read)
    assert len(shown) <= tool_result_limit()
    assert "more items not shown" in shown or "tool result cut:" in shown
    # The conversation keeps the bounded result, not the full one: every
    # later request sends what was read.
    kept = ModelMessagesTypeAdapter.dump_json(result.all_messages()).decode()
    assert len(kept) < 60_000


def test_a_result_under_the_limit_reaches_the_model_whole() -> None:
    small = {"granules": [{"id": "g1", "cloud_cover": 9.0}], "returned": 1}
    agent, seen = _agent_returning(small)
    asyncio.run(agent.run("Find one granule."))
    assert _returned(seen[1]) == small


def test_every_agent_ends_bounded_then_withheld_each_once() -> None:
    built = credentials_withheld([])
    assert isinstance(built[-2], ToolResultsBoundedCapability)
    assert isinstance(built[-1], CredentialsWithheldCapability)
    again = credentials_withheld(built)
    assert sum(isinstance(c, ToolResultsBoundedCapability) for c in again) == 1
    assert sum(isinstance(c, CredentialsWithheldCapability) for c in again) == 1
