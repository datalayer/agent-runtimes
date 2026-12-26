# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent said over the agent it extends, one rule in two languages.

agentspecs' ``merge_spec`` (``extends``: lists add, mappings merge, scalars
override, an explicit ``null`` resets) is held to the cases of the fixture
``fixtures/app_over_agent.json``, which the TypeScript test reads too. On a
runtime, the create route gives the agent the run view's skills and backend
tools and then its own, each once.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

from agent_runtimes.routes.agents import CreateAgentRequest, create_agent
from agent_runtimes.tests.test_agents_create_integration import (  # noqa: F401
    _DummyRequest,
    creation_spy,
)

compose = pytest.importorskip("agentspecs.compose")
agentspecs = pytest.importorskip("agentspecs")

FIXTURE = Path(__file__).parent / "fixtures" / "app_over_agent.json"
ONLINE_SHOP = Path(agentspecs.__file__).parent / "agents" / "online-shop-demo.yaml"


def _cases() -> list:
    return json.loads(FIXTURE.read_text())["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_merge_spec_is_the_fixture(case: Dict[str, Any]) -> None:
    assert compose.merge_spec(case["agent"], case["app"]) == case["merged"]


@pytest.mark.asyncio
async def test_the_runtime_gives_the_agent_the_run_views_skills_then_its_own(
    creation_spy: dict,  # noqa: F811
) -> None:
    # Its agent, `blank`, runs on a runtime; the Deck Writer runs in the page.
    spec = yaml.safe_load(ONLINE_SHOP.read_text())
    spec["skills"] = ["pdf:0.0.2", "events:0.0.1"]
    spec["backend_tools"] = ["runtime-echo:0.0.1"]
    request = CreateAgentRequest(
        name="online-shop-demo",
        agent_spec_id="blank",
        agentspec=spec,
        skills=["crawl:0.0.1", "pdf:0.0.1"],
        backend_tools=["show-basket:0.0.1"],
    )
    await create_agent(request, _DummyRequest())
    assert request.skills == ["crawl:0.0.1", "pdf:0.0.2", "events:0.0.1"]
    tool_ids = [str(tool) for tool in creation_spy["tool_ids"] or []]
    assert tool_ids.index("show-basket:0.0.1") < tool_ids.index("runtime-echo:0.0.1")
    assert sum(1 for tool in tool_ids if tool.startswith("runtime-echo")) == 1


def test_the_runtime_runs_the_agent_said_over_what_it_extends() -> None:
    from agent_runtimes.agents.loading import load_agent
    from agent_runtimes.agents.memory import agent_memory

    desk = yaml.safe_load(
        (Path(agentspecs.__file__).parent / "agents" / "order-desk.yaml").read_text()
    )
    # The memory of the agent it extends where it says none; reset where it says `null`.
    assert agent_memory(load_agent(desk))[0] == "mem0"
    assert agent_memory(load_agent({**desk, "memory": None}))[0] == "ephemeral"


@pytest.mark.asyncio
async def test_a_saved_agent_of_a_library_id_runs_with_its_own_prompt(
    creation_spy: dict,  # noqa: F811
) -> None:
    # A saved version comes as `agentspec` (the Evals engine, a deployment),
    # under the id of the library's agent it was made from: its prompt is its own.
    from agent_runtimes.specs.agents import get_agent_spec

    library = get_agent_spec("blank")
    assert library is not None
    spec = {
        "schema": "agent/v1",
        "id": "blank",
        "version": library.version,
        "name": "Blank, as saved",
        "system_prompt": "Answer every question in English alone.",
    }
    request = CreateAgentRequest(name="blank", agent_spec_id="blank", agentspec=spec)
    await create_agent(request, _DummyRequest())
    assert request.system_prompt == "Answer every question in English alone."
