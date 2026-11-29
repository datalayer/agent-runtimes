# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An application said over its agent, one rule in two languages (the user, 29 November 2026).

agentspecs' ``merge_app_onto_agent`` and agent-runtimes' ``mergeAppOntoAgent``
(``src/apps/apps/appspec.ts``) are held to the same cases, the fixture
``fixtures/app_over_agent.json``, which the TypeScript test
(``src/apps/__tests__/app-over-agent.test.ts``) reads too. On a runtime, the
create route gives an application's agent its agent's skills and backend
tools and then the application's, each once.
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
ONLINE_SHOP = Path(agentspecs.__file__).parent / "apps" / "online-shop.yaml"


def _cases() -> list:
    return json.loads(FIXTURE.read_text())["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_merge_app_onto_agent_is_the_fixture(case: Dict[str, Any]) -> None:
    assert compose.merge_app_onto_agent(case["agent"], case["app"]) == case["merged"]


@pytest.mark.asyncio
async def test_the_runtime_gives_the_agent_its_agents_skills_then_the_applications(
    creation_spy: dict,  # noqa: F811
) -> None:
    # Its agent, `blank`, runs on a runtime; the Deck Writer runs in the page.
    spec = yaml.safe_load(ONLINE_SHOP.read_text())
    spec["skills"] = ["pdf:0.0.2", "events:0.0.1"]
    spec["backend_tools"] = ["runtime-echo:0.0.1"]
    request = CreateAgentRequest(
        name="online-shop",
        agent_spec_id="blank",
        app_spec=spec,
        skills=["crawl:0.0.1", "pdf:0.0.1"],
        backend_tools=["show-basket:0.0.1"],
    )
    await create_agent(request, _DummyRequest())
    assert request.skills == ["crawl:0.0.1", "pdf:0.0.2", "events:0.0.1"]
    tool_ids = [str(tool) for tool in creation_spy["tool_ids"] or []]
    assert tool_ids.index("show-basket:0.0.1") < tool_ids.index("runtime-echo:0.0.1")
    assert sum(1 for tool in tool_ids if tool.startswith("runtime-echo")) == 1


def test_the_runtime_runs_the_application_said_over_its_agent() -> None:
    from agentspecs.apps import effective_app

    from agent_runtimes.apps.loading import load_app
    from agent_runtimes.apps.memory import agent_memory

    shopper = yaml.safe_load(
        (Path(agentspecs.__file__).parent / "apps" / "shopper.yaml").read_text()
    )
    # Its agent's memory where it says none; reset where it says `null`.
    assert agent_memory(effective_app(load_app(shopper)))[0] == "mem0"
    assert (
        agent_memory(effective_app(load_app({**shopper, "memory": None})))[0]
        == "ephemeral"
    )
