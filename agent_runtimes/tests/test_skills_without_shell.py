# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's skills, its shell off: read, never run, and it is told why.

A skill's script is code run on the agent's computer, which its agent spec
turns on (`permissions.computer.shell`). With its shell off an agent has no
`run_skill_script`: a skill it loads then lists no script it could not run,
and says in a sentence why. With its shell on, the runner is lent and the
scripts are listed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

from agent_runtimes.routes import agents as agents_route
from agent_runtimes.routes.agents import CreateAgentRequest, create_agent
from agent_runtimes.services.agent_factory import (
    NO_SHELL_FOR_SKILLS,
    create_skills_toolset,
)
from agent_runtimes.tests.test_agents_create_integration import (  # noqa: F401
    _DummyRequest,
    creation_spy,
)

agentspecs = pytest.importorskip("agentspecs")
pytest.importorskip("agent_skills")

SKILLS = str(Path(__file__).resolve().parents[2] / "skills")
ASSISTANT = Path(agentspecs.__file__).parent / "agents" / "assistant.yaml"


def _toolset(runs_scripts: bool) -> Any:
    toolset = create_skills_toolset(
        skills=["jokes:0.0.1"],
        skills_path=SKILLS,
        # Any sandbox: no script is run here.
        shared_sandbox=object(),
        runs_scripts=runs_scripts,
    )
    assert toolset is not None
    return toolset


@pytest.mark.asyncio
async def test_its_shell_off_a_skill_lists_no_script_and_says_why() -> None:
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
    assert "its shell is off (`permissions.computer.shell`" in loaded
    assert "scripts=none" in toolset._list_skills()
    instructions = await toolset.get_instructions()
    assert instructions.endswith(NO_SHELL_FOR_SKILLS)


@pytest.mark.asyncio
async def test_its_shell_on_the_runner_is_lent_and_the_scripts_listed() -> None:
    toolset = _toolset(runs_scripts=True)
    assert "run_skill_script" in await toolset.get_tools(None)
    assert toolset.executor is not None
    loaded = await toolset.call_tool("load_skill", {"skill_name": "jokes"}, None, None)
    assert "**Available Scripts:**\n- **random_joke**" in loaded
    assert "cannot run" not in loaded
    assert NO_SHELL_FOR_SKILLS not in await toolset.get_instructions()


async def _created_with(
    monkeypatch: pytest.MonkeyPatch, **computer: bool
) -> Dict[str, Any]:
    seen: Dict[str, Any] = {}
    monkeypatch.setattr(
        agents_route, "create_skills_toolset", lambda **kwargs: seen.update(kwargs)
    )
    spec = yaml.safe_load(ASSISTANT.read_text())
    if computer:
        spec["permissions"] = {"computer": computer}
    request = CreateAgentRequest(
        name="assistant", agent_spec_id="assistant", agentspec=spec
    )
    await create_agent(request, _DummyRequest())
    return seen


@pytest.mark.asyncio
async def test_the_runtime_lends_the_runner_by_the_shell_of_the_agent_spec(
    monkeypatch: pytest.MonkeyPatch,
    creation_spy: dict,  # noqa: F811
) -> None:
    # The Assistant, as the catalogue says it: skills, and no shell.
    off = await _created_with(monkeypatch)
    assert "jokes:0.0.1" in off["skills"]
    assert off["runs_scripts"] is False
    on = await _created_with(monkeypatch, shell=True)
    assert on["runs_scripts"] is True
