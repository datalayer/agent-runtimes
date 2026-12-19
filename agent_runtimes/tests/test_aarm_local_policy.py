# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A local agent decides with the Shield's local policy file, as ``agent-shield run`` reads it.

On a machine IAM does not manage, the file a coding agent behind the Shield
is governed by (the workspace's ``agent-shield.yaml``, else the one under
``~/.agent-shield``) governs this machine's own agents too: each call is
decided by its documents beside the agent's own decision. A file that is
present and cannot be read stops the agent in the Shield's sentence; with
no file, nothing is added.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
from agent_shield.config import find_policy_file
from agent_shield.policy.files import PolicyRefused
from pydantic_ai.messages import ToolCallPart

from agent_runtimes.agents.enforcement import (
    AgentRuleBlockedError,
    AgentRulesCapability,
)
from agent_runtimes.guardrails import aarm
from agent_runtimes.guardrails.managed_policies import RuntimePolicies
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

TRIAGE = AGENT_CATALOGUE["inbox-triage"]
SEARCH = "google-workspace__search_gmail_messages"

NO_READING = """\
scope: session
rules:
  - name: no reading here
    decision: deny
    classes: [read]
"""


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.setenv("AGENT_RUNTIMES_WORKSPACE_ROOT", str(folder))
    for variable in ("DATALAYER_API_KEY", "DATALAYER_USER_TOKEN", "DATALAYER_IAM_URL"):
        monkeypatch.delenv(variable, raising=False)
    return folder


def home_file() -> Path:
    return aarm.shield_home() / "agent-shield.yaml"


def capability(receipts: List[Dict[str, Any]]) -> AgentRulesCapability:
    """The agent's rules with nothing given in place of the documents: the runtime's own read."""
    return AgentRulesCapability(
        app=TRIAGE,
        known_mcp_tools=lambda: {SEARCH},
        receipted=receipts.append,
    )


async def call(rules: AgentRulesCapability, tool: str, args: Dict[str, Any]) -> Any:
    return await rules.before_tool_execute(
        None, call=ToolCallPart(tool, args), tool_def=None, args=dict(args)
    )


def test_the_file_is_the_one_agent_shield_run_finds(workspace: Path) -> None:
    assert aarm.local_policy_file() is None
    home_file().parent.mkdir(parents=True, exist_ok=True)
    home_file().write_text(NO_READING)
    assert aarm.local_policy_file() == find_policy_file(workspace) == home_file()
    (workspace / "agent-shield.yaml").write_text(NO_READING)
    assert aarm.local_policy_file() == workspace / "agent-shield.yaml"


@pytest.mark.asyncio
async def test_a_local_agent_decides_with_the_local_policy(workspace: Path) -> None:
    receipts: List[Dict[str, Any]] = []
    rules = capability(receipts)
    # No file: the agent's rules decide; nothing is added.
    assert aarm.local_documents() == []
    await call(rules, SEARCH, {"query": "x"})
    assert [receipt["decision"] for receipt in receipts] == ["ALLOW"]
    # The file a coding agent behind the Shield is governed by, from now on.
    (workspace / "agent-shield.yaml").write_text(NO_READING)
    with pytest.raises(AgentRuleBlockedError):
        await call(rules, SEARCH, {"query": "y"})
    assert [receipt["decision"] for receipt in receipts] == ["ALLOW", "DENY"]
    assert "no reading here" in str(receipts[-1])


@pytest.mark.asyncio
async def test_a_file_that_cannot_be_read_stops_the_agent_in_the_shields_sentence(
    workspace: Path,
) -> None:
    from agent_runtimes.agents.agent import app_capabilities
    from agent_runtimes.agents.record import AgentRecorder

    (workspace / "agent-shield.yaml").write_text("scope: session\nrules: [{name: x}]\n")
    with pytest.raises(PolicyRefused) as refused:
        aarm.check_local_policy()
    assert str(refused.value).startswith(str(workspace / "agent-shield.yaml"))
    with pytest.raises(PolicyRefused):
        app_capabilities(TRIAGE, recorder=AgentRecorder(app=TRIAGE), permissions=None)
    # Changed under a running agent: its next call is refused, never decided without it.
    receipts: List[Dict[str, Any]] = []
    with pytest.raises(AgentRuleBlockedError, match="could not decide"):
        await call(capability(receipts), SEARCH, {"query": "x"})


def test_a_managed_runtime_reads_no_local_file(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workspace / "agent-shield.yaml").write_text("not: a policy\n")
    monkeypatch.setattr(RuntimePolicies, "managed", lambda self, token=None: object())
    aarm.check_local_policy()
