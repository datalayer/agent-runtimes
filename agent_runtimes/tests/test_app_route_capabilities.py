# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A cloud runtime's agent of an agent has exactly the terminal's
capabilities.

The create route builds an agent's capabilities through the one
builder, `app_capabilities`: an agent on a cloud runtime granted a Space to
write has the saving tool.
Everything runs in process through the real route, the heavy parts stubbed
by `creation_spy`.
"""

import asyncio
from typing import Any, Dict, List, Mapping

import pytest

from agent_runtimes.agents import principal
from agent_runtimes.agents.agent import app_capabilities
from agent_runtimes.agents.documents import AgentDocumentsCapability
from agent_runtimes.agents.enforcement import AgentRulesCapability
from agent_runtimes.agents.guards import AgentChecksCapability
from agent_runtimes.agents.learning import AgentLearningCapability
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.record import AgentRecordCapability, AgentRecorder
from agent_runtimes.agents.saving import SAVE_TOOL, AgentSavingCapability
from agent_runtimes.tests.test_agents_create_integration import (  # noqa: F401 - a fixture
    _DummyRequest,
    creation_spy,
)

DEPLOYMENT = {"agentspec_uid": "app-25", "deployment_uid": "dep-25", "version": 2}

NOTES = {
    "schema": "agent/v1",
    "id": "r25-notes",
    "name": "R-25 notes",
    "kind": "chat",
    "extends": "data-analyst:0.0.1",
    "goal": "Save short notes as pages of a Space when asked.",
    "permissions": {"spaces": [{"space": "sp-granted", "access": "write"}]},
    "contents": ["01KRETURNS", "01KPLANS"],
}


def _created(
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
    name: str,
    spec: Dict[str, Any],
    instance: Dict[str, Any],
) -> List[Any]:
    from agent_runtimes.routes.agents import CreateAgentRequest, create_agent

    request = CreateAgentRequest(
        name=name, transport="ag-ui", agentspec=spec, agentspec_instance=instance
    )
    asyncio.run(create_agent(request, _DummyRequest()))
    return list(creation_spy["pydantic_kwargs"]["capabilities"])


@pytest.fixture()
def deployed_principal():
    principal.give_principal_token("dep-25", "narrowed", expires_in=3600)
    yield
    principal.forget_principal_token("dep-25")


def test_a_deployments_agent_on_a_runtime_can_save_to_its_granted_space(
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
    deployed_principal: None,
) -> None:
    capabilities = _created(creation_spy, "r25-deployed", NOTES, DEPLOYMENT)
    [saving] = [c for c in capabilities if isinstance(c, AgentSavingCapability)]
    assert saving.agentspec_uid == "app-25" and saving.deployment_uid == "dep-25"
    assert SAVE_TOOL == "save_to_space"
    assert SAVE_TOOL in saving.get_toolset().tools


def test_the_route_builds_exactly_what_the_terminal_builds(
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
    deployed_principal: None,
) -> None:
    """Rules, checks and record first; then what the agent's spec gave it;
    then its documents, saving and learning — in the terminal's order."""
    on_runtime = _created(creation_spy, "r25-same", NOTES, DEPLOYMENT)
    app = load_agent(NOTES)
    in_terminal = app_capabilities(
        app,
        recorder=AgentRecorder(
            app=app, agentspec_uid="app-25", deployment_uid="dep-25", version=2
        ),
        agent_id="r25-same",
    )
    ours = (
        AgentRulesCapability,
        AgentChecksCapability,
        AgentRecordCapability,
        AgentDocumentsCapability,
        AgentSavingCapability,
        AgentLearningCapability,
    )
    assert [type(c) for c in on_runtime if isinstance(c, ours)] == [
        type(c) for c in in_terminal if isinstance(c, ours)
    ]
    assert [type(c) for c in on_runtime[:3]] == [type(c) for c in in_terminal[:3]]
    # What the builder wires: the channels it is asked through, what was approved in advance, under
    # which agent.
    rules = on_runtime[0]
    assert rules.notify is not None and rules.granted is not None
    assert rules.agentspec_uid == "app-25" and on_runtime[1].agentspec_uid == "app-25"
    assert rules.unattended is not None


def test_a_preview_without_a_granted_space_has_no_saving_tool(
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    plain = {k: v for k, v in NOTES.items() if k != "permissions"}
    capabilities = _created(
        creation_spy, "r25-plain", plain, {"agentspec_uid": "app-25", "version": 2}
    )
    assert not any(isinstance(c, AgentSavingCapability) for c in capabilities)
    # An agent the platform knows still learns and keeps its record.
    assert any(isinstance(c, AgentLearningCapability) for c in capabilities)
    assert any(isinstance(c, AgentRecordCapability) for c in capabilities)


def test_a_rule_changed_since_the_route_made_it_holds_at_its_next_session(
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    """The runtime's agents read the rules again, and refuse a skill admitted when they were made."""
    from agent_runtimes.guardrails.agent_permissions import (
        AgentPermissionsCapability,
        forget_withheld,
        use_permissions_source,
        withheld_of,
        withhold_skills,
    )

    served: List[Mapping[str, Any]] = []
    use_permissions_source(lambda: served)
    try:
        capabilities = _created(
            creation_spy, "r25-live", NOTES, {"agentspec_uid": "app-25", "version": 2}
        )
        [checks] = [c for c in capabilities if isinstance(c, AgentChecksCapability)]
        [refusing] = [
            c for c in capabilities if isinstance(c, AgentPermissionsCapability)
        ]
        agent_id = checks.agent_id
        withhold_skills(agent_id, ["github"])
        asyncio.run(checks.preflight("s1"))
        named = {"skill_name": "github"}
        assert refusing.refusal("load_skill", named) is None
        served.append(
            {
                "scope": "organization",
                "subject": "org-1",
                "skills": {"deny": ["github"]},
            }
        )
        asyncio.run(checks.preflight("s2"))
        assert refusing.refusal("load_skill", named) == withheld_of(agent_id)["github"]
        forget_withheld(agent_id)
    finally:
        use_permissions_source(None)
