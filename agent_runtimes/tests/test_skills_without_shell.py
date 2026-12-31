# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A skill's script, run by an agent whose shell is off.

`run_skill_script` runs a script a skill declares, with the arguments the
agent gives as its command line, through agent-skills' executor: no code of
the agent's own. An agent whose spec names skills is lent it, its shell on or
off; the tools of its shell (`execute_code`) stay withheld. An agent that is
not lent it (no skill named, no shell) reads its skills: a skill it loads
lists no script, and says in a sentence why.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml
from pydantic_ai.tools import ToolDefinition

from agent_runtimes.agents.computer import computer_gives
from agent_runtimes.agents.enforcement import (
    NO_SHELL,
    NO_SKILL,
    AgentRulesCapability,
)
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.routes import agents as agents_route
from agent_runtimes.routes.agents import CreateAgentRequest, create_agent
from agent_runtimes.services.agent_factory import (
    NO_RUNNER_FOR_SKILLS,
    create_skills_toolset,
)
from agent_runtimes.tests.test_agents_create_integration import (  # noqa: F401
    _DummyRequest,
    creation_spy,
)

agentspecs = pytest.importorskip("agentspecs")
pytest.importorskip("agent_skills")
code_sandboxes = pytest.importorskip("code_sandboxes")

SKILLS = str(Path(__file__).resolve().parents[2] / "skills")
ASSISTANT = Path(agentspecs.__file__).parent / "agents" / "assistant.yaml"


def _assistant(**changed: Any) -> Dict[str, Any]:
    return {**yaml.safe_load(ASSISTANT.read_text()), **changed}


def _toolset(runs_scripts: bool, sandbox: Any = None) -> Any:
    toolset = create_skills_toolset(
        skills=["jokes:0.0.1"],
        skills_path=SKILLS,
        shared_sandbox=sandbox or object(),
        runs_scripts=runs_scripts,
    )
    assert toolset is not None
    return toolset


async def _given(spec: Dict[str, Any], *names: str) -> List[str]:
    capability = AgentRulesCapability(app=load_agent(spec), agent_id="assistant")
    offered = [ToolDefinition(name=name) for name in names]
    return [tool.name for tool in await capability.prepare_tools(None, offered)]


# --- who is lent the runner ----------------------------------------------------


@pytest.mark.asyncio
async def test_the_assistant_is_lent_the_runner_and_no_tool_of_its_shell() -> None:
    # As the catalogue says it: it names skills, and its shell is off.
    spec = _assistant()
    assert load_agent(spec).permissions.computer.shell is False
    assert await _given(spec, "execute_code", "run_skill_script", "load_skill") == [
        "run_skill_script",
        "load_skill",
    ]
    capability = AgentRulesCapability(app=load_agent(spec), agent_id="assistant")
    script = capability.decide(
        "run_skill_script", {"skill_name": "jokes", "script_name": "random_joke"}
    )
    assert script.decision.behaviour == "do_it"
    assert capability.decide("execute_code", {"code": "1"}).decision.because == NO_SHELL


@pytest.mark.asyncio
async def test_an_agent_that_names_no_skill_is_not_lent_it() -> None:
    spec = _assistant(skills=[])
    assert await _given(spec, "execute_code", "run_skill_script") == []
    capability = AgentRulesCapability(app=load_agent(spec), agent_id="assistant")
    refused = capability.decide("run_skill_script", {}).decision
    assert (refused.behaviour, refused.because) == ("leave_to_me", NO_SKILL)
    # Its shell on runs any code, a skill's script too.
    shell = _assistant(skills=[], permissions={"computer": {"shell": True}})
    assert computer_gives(load_agent(shell), "run_skill_script")


async def _created_with(
    monkeypatch: pytest.MonkeyPatch, **changed: Any
) -> Dict[str, Any]:
    seen: Dict[str, Any] = {}
    monkeypatch.setattr(
        agents_route, "create_skills_toolset", lambda **kwargs: seen.update(kwargs)
    )
    request = CreateAgentRequest(
        name="assistant", agent_spec_id="assistant", agentspec=_assistant(**changed)
    )
    await create_agent(request, _DummyRequest())
    return seen


@pytest.mark.asyncio
async def test_the_runtime_makes_the_assistants_skills_with_their_runner(
    monkeypatch: pytest.MonkeyPatch,
    creation_spy: dict,  # noqa: F811
) -> None:
    made = await _created_with(monkeypatch)
    assert "jokes:0.0.1" in made["skills"]
    assert made["runs_scripts"] is True


# --- the script runs, and only a script the skill declares -----------------------


@pytest.mark.asyncio
async def test_random_joke_runs_through_agent_skills_own_executor() -> None:
    from skills.jokes.scripts.random_joke import JOKES

    # The sandbox of a local runtime with no other said: this process.
    with code_sandboxes.CodeSandboxClient.create(variant="eval") as client:
        toolset = _toolset(runs_scripts=True, sandbox=client.sandbox)
        assert "run_skill_script" in await toolset.get_tools(None)
        loaded = await toolset.call_tool(
            "load_skill", {"skill_name": "jokes"}, None, None
        )
        assert "**Available Scripts:**\n- **random_joke**" in loaded
        ran = await toolset.call_tool(
            "run_skill_script",
            {
                "skill_name": "jokes",
                "script_name": "random_joke",
                "kwargs": {"category": "data"},
            },
            None,
            None,
        )
        assert ran["success"] is True
        assert ran["stdout"].strip() in JOKES["data"]
        # An argument the script does not take is the script's own refusal.
        refused = await toolset.call_tool(
            "run_skill_script",
            {
                "skill_name": "jokes",
                "script_name": "random_joke",
                "kwargs": {"category": "__import__('os')"},
            },
            None,
            None,
        )
        assert refused["success"] is False
        # A script the skill does not declare is never run, whatever its name says.
        for name in ("print_env", "../../../etc/passwd", 'x"]; import os #'):
            unknown = await toolset.call_tool(
                "run_skill_script",
                {"skill_name": "jokes", "script_name": name},
                None,
                None,
            )
            assert unknown["success"] is False
            assert unknown["error"].startswith(f"Script not found: {name}")


# --- not lent the runner: read, and told why ---------------------------------------


@pytest.mark.asyncio
async def test_without_the_runner_a_skill_lists_no_script_and_says_why() -> None:
    toolset = _toolset(runs_scripts=False)
    assert sorted(await toolset.get_tools(None)) == [
        "list_skills",
        "load_skill",
        "read_skill_resource",
    ]
    # No sandbox is held for scripts that never run.
    assert toolset.executor is None
    loaded = await toolset.call_tool("load_skill", {"skill_name": "jokes"}, None, None)
    assert "**Available Scripts:** None" in loaded
    assert "cannot run this skill's scripts (`random_joke`)" in loaded
    assert "it has no `run_skill_script` tool" in loaded
    assert "scripts=none" in toolset._list_skills()
    assert (await toolset.get_instructions()).endswith(NO_RUNNER_FOR_SKILLS)


@pytest.mark.asyncio
async def test_the_runtime_withholds_the_runner_from_a_spec_naming_no_skill(
    monkeypatch: pytest.MonkeyPatch,
    creation_spy: dict,  # noqa: F811
) -> None:
    # Skills asked of the runtime beside a spec that names none.
    seen: Dict[str, Any] = {}
    monkeypatch.setattr(
        agents_route, "create_skills_toolset", lambda **kwargs: seen.update(kwargs)
    )
    request = CreateAgentRequest(
        name="assistant",
        agent_spec_id="assistant",
        agentspec=_assistant(skills=[]),
        skills=["jokes:0.0.1"],
    )
    await create_agent(request, _DummyRequest())
    assert seen["skills"] == ["jokes:0.0.1"]
    assert seen["runs_scripts"] is False
