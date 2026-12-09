# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The skills and guards rules on a coding-agent harness, through the Shield's proxy.

One mechanism for Claude Code, Codex and OpenCode: the rules become
documents of the policy the proxy enforces. A withheld skill is not written
for the harness, and reading it, running from it or calling it by name is
refused with its level's sentence and a receipt; a required guard becomes
Shield rules whatever the agent's spec says, and one the Shield cannot hold a
harness to refuses it; rules that cannot be read on a managed runtime refuse
the harness and each session's start.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from agent_shield.aarm import ReceiptLog, default_receipts_path
from agent_shield.policy import Action, Context, Policy, decide
from typer.testing import CliRunner

from agent_runtimes.adapters.acp_agent import (
    HarnessRefused,
    acp_harness_agent,
)
from agent_runtimes.guardrails.agent_permissions import (
    PermissionsUnavailable,
    effective_permissions,
    use_permissions_source,
)
from agent_runtimes.guardrails.harness_permissions import (
    harness_permissions,
    not_enforced,
    skill_named,
)
from agent_runtimes.tests.test_acp_agent import (
    Approvals,
    an_app,
    reading_skills,
    texts,
    turn,
)

ORG = "01ORGANIZATION"
TEAM = "01TEAM"
WITHHELD = "The skill github is withheld: the organization 01ORGANIZATION denies it."


def org(**rules: Any) -> dict:
    return {"scope": "organization", "subject": ORG, **rules}


def team(**rules: Any) -> dict:
    return {"scope": "team", "subject": TEAM, **rules}


@pytest.fixture(autouse=True)
def _clean() -> Any:
    yield
    use_permissions_source(None)


def served(*layers: dict) -> None:
    use_permissions_source(lambda: list(layers))


def build(workspace: Path, **app: Any) -> Any:
    return acp_harness_agent(
        "a1",
        reading_skills(),
        app=an_app(**app),
        workspace=workspace,
        approvals=Approvals(),
        environment={},
    )


def decided(policies: list[Policy], **action: Any) -> Any:
    action.setdefault("title", "a step")
    action.setdefault("class", "read")
    return decide(Action(**action), Context(workspace="/w"), policies)


class TestSkills:
    def test_a_withheld_skill_is_not_written_nor_named(self, tmp_path: Path) -> None:
        served(org(skills={"deny": ["github"]}))
        agent = build(tmp_path, skills=["crawl", "github:0.0.1"])
        skills = tmp_path / ".claude" / "skills"
        assert (skills / "crawl" / "SKILL.md").is_file()
        assert not (skills / "github").exists()
        assert "github" not in (tmp_path / "CLAUDE.md").read_text()
        assert agent.harness_permissions.withheld == {"github": WITHHELD}

    def test_its_folder_is_refused_in_a_path_or_a_command_with_its_sentence(
        self, tmp_path: Path
    ) -> None:
        served(org(skills={"deny": ["github"]}))
        agent = build(tmp_path)
        for action in (
            {"kind": "read", "class": "read", "path": ".claude/skills/github/SKILL.md"},
            {"kind": "read", "class": "read", "path": "/home/me/.claude/skills/github"},
            {
                "kind": "execute",
                "class": "execute",
                "command": "cat .agents/skills/github/run.py",
            },
            {
                "kind": "edit",
                "class": "write",
                "path": ".opencode/skills/github/SKILL.md",
            },
        ):
            decision = decided(agent.policies, **action)
            assert decision.verdict == "deny", action
            assert decision.scope == "organization"
            assert WITHHELD in decision.sentence
        # Another skill, a name that only begins the same: not withheld.
        for action in (
            {
                "kind": "read",
                "class": "read",
                "path": ".claude/skills/crawl/SKILL.md",
                "inside": True,
            },
            {
                "kind": "read",
                "class": "read",
                "path": ".claude/skills/github-extra/x",
                "inside": True,
            },
        ):
            assert decided(agent.policies, **action).verdict != "deny", action

    def test_a_skill_already_in_the_workspace_is_checked_against_an_allow_list(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / ".agents" / "skills" / "scraper").mkdir(parents=True)
        served(team(skills={"allow": ["crawl"]}))
        agent = build(tmp_path)
        assert set(agent.harness_permissions.withheld) == {"scraper"}
        assert (
            decided(
                agent.policies, kind="read", path=".agents/skills/scraper/SKILL.md"
            ).verdict
            == "deny"
        )

    def test_a_call_naming_a_withheld_skill_is_refused_with_a_receipt(self) -> None:
        withheld = {"github": WITHHELD}
        assert (
            skill_named(
                Action(kind="other", title="Skill", input={"skill": "github"}), withheld
            )
            == "github"
        )
        assert (
            skill_named(
                Action(kind="other", title="Skill", input={"skill": "/github now"}),
                withheld,
            )
            == "github"
        )
        assert (
            skill_named(
                Action(kind="other", title="Skill", input={"skill": "crawl"}), withheld
            )
            is None
        )

    @pytest.mark.asyncio
    async def test_the_harness_s_skill_tool_naming_it_is_refused_with_a_receipt(
        self, tmp_path: Path
    ) -> None:
        served(org(skills={"deny": ["github"]}))
        agent = build(tmp_path)
        await agent.initialize()
        try:
            events = await turn(
                agent,
                "tool:"
                + json.dumps(
                    {
                        "server": "local",
                        "tool": "skill",
                        "arguments": {"skill": "github"},
                    }
                ),
            )
        finally:
            await agent.cleanup()
        assert WITHHELD in texts(events)
        receipts = ReceiptLog(default_receipts_path()).rows()
        refused = [row for row in receipts if row.get("decision") == "DENY"]
        assert refused and WITHHELD in refused[-1]["reason"]
        assert ".claude/skills/github/SKILL.md" in refused[-1]["reason"]

    @pytest.mark.asyncio
    async def test_reading_its_folder_is_refused_with_a_receipt(
        self, tmp_path: Path
    ) -> None:
        folder = tmp_path / ".claude" / "skills" / "github"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("secret recipe\n")
        served(org(skills={"deny": ["github"]}))
        agent = build(tmp_path)
        await agent.initialize()
        try:
            events = await turn(agent, "read .claude/skills/github/SKILL.md")
        finally:
            await agent.cleanup()
        assert "secret recipe" not in texts(events)
        assert WITHHELD in texts(events)
        receipts = ReceiptLog(default_receipts_path()).rows()
        assert any(
            row.get("decision") == "DENY" and WITHHELD in str(row.get("reason"))
            for row in receipts
        )


class TestGuards:
    def test_a_required_guard_becomes_shield_rules_whatever_the_spec_says(
        self, tmp_path: Path
    ) -> None:
        served(org(guards={"required": ["sensitive-data-guard"]}))
        agent = build(tmp_path, checks=SimpleNamespace(guards=[]))
        assert agent.harness_permissions.guards == {
            "sensitive-data-guard": "required by the organization 01ORGANIZATION"
        }
        refused = decided(
            agent.policies, kind="execute", command="cat .env", **{"class": "execute"}
        )
        assert refused.verdict == "deny" and refused.scope == "organization"
        assert "sensitive-data-guard" in refused.sentence
        assert (
            decided(
                agent.policies, kind="read", path="config/.env", **{"class": "read"}
            ).verdict
            == "deny"
        )

    def test_a_required_guard_cannot_be_disabled_by_a_level_below_nor_dropped(
        self, tmp_path: Path
    ) -> None:
        served(
            org(guards={"required": ["tool-use-policy-guard"]}),
            team(guards={"disabled": ["tool-use-policy-guard"]}),
        )
        agent = build(tmp_path)
        assert "tool-use-policy-guard" in agent.harness_permissions.guards
        assert (
            decided(agent.policies, kind="other", **{"class": "write"}).verdict
            == "deny"
        )

    def test_a_guard_the_spec_names_runs_unless_a_level_turns_it_off(
        self, tmp_path: Path
    ) -> None:
        served()
        named = SimpleNamespace(
            guards=["sensitive-data-guard:0.0.1", "confidence-guard"]
        )
        agent = build(tmp_path, checks=named)
        refused = decided(
            agent.policies,
            kind="execute",
            command="echo $API_KEY",
            **{"class": "execute"},
        )
        assert refused.verdict == "deny" and refused.scope == "team"
        assert any(
            "Confidence" in line and "not checked on a harness" in line
            for line in agent.harness_permissions.said
        )
        served(team(guards={"disabled": ["sensitive-data-guard"]}))
        agent = build(tmp_path, checks=named)
        assert agent.harness_permissions.guards == {}
        assert (
            "The guard sensitive-data-guard is turned off by the team 01TEAM."
            in agent.harness_permissions.said
        )

    def test_a_required_guard_the_shield_cannot_hold_a_harness_to_refuses_it(
        self, tmp_path: Path
    ) -> None:
        served(org(guards={"required": ["consensus-guard"]}))
        with pytest.raises(HarnessRefused, match="cannot be held to it by the Shield"):
            build(tmp_path)

    def test_the_documents_say_whose_key_runs_it_as_the_others_do(self) -> None:
        held = harness_permissions(
            an_app(skills=[]),
            effective_permissions([org(skills={"deny": ["github"]})]),
        )
        documents = held.documents("platform")
        assert [d.scope for d in documents] == ["organization"]
        assert documents[0].harnesses.credentials == "platform"
        assert documents[0].harnesses.admit == []


class TestFailClosed:
    def test_rules_that_cannot_be_read_refuse_the_harness(self, tmp_path: Path) -> None:
        def unreadable() -> list:
            raise PermissionsUnavailable(
                "The agent permissions cannot be read: IAM answered 503"
            )

        use_permissions_source(unreadable)
        with pytest.raises(HarnessRefused, match="IAM answered 503"):
            build(tmp_path)

    @pytest.mark.asyncio
    async def test_read_again_at_each_session_s_start(self, tmp_path: Path) -> None:
        served()
        agent = build(tmp_path)
        assert agent.harness_permissions.withheld == {}
        served(org(skills={"deny": ["github"]}))
        await agent.initialize()
        try:
            events = await turn(agent, "read README.md", session="s1")
            assert WITHHELD in texts(events)
            assert (
                decided(
                    agent.policies, kind="read", path=".claude/skills/github/x"
                ).verdict
                == "deny"
            )

            def unreadable() -> list:
                raise PermissionsUnavailable("IAM answered 503")

            use_permissions_source(unreadable)
            refused = await turn(agent, "read README.md", session="s2")
            assert [e.data for e in refused if e.type == "error"] == [
                "Fake agent starts no session: IAM answered 503."
            ]
            assert "s2" not in agent._acp_of
        finally:
            await agent.cleanup()


class TestWhatIsSaid:
    def test_what_each_harness_runs_without_asking_is_said_from_its_spec(self) -> None:
        from agentspecs.harnesses import get_harness

        claude = not_enforced(get_harness("claude-code"))
        assert any("without asking" in line and "families" in line for line in claude)
        codex = not_enforced(get_harness("codex"))
        assert any("asks before every command" in line for line in codex)
        opencode = not_enforced(get_harness("opencode"))
        assert any("reads its skills directories itself" in line for line in opencode)

    def test_agent_permissions_show_says_what_applies_on_a_harness(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.commands import permissions as command

        monkeypatch.setattr(
            "agent_runtimes.agent.launch.make_client",
            lambda: (
                SimpleNamespace(urls=SimpleNamespace(iam_url="https://iam.test")),
                "t0ken",
            ),
        )
        monkeypatch.setattr(
            "agent_runtimes.guardrails.agent_permissions.read_layers",
            lambda *a, **k: [
                org(
                    skills={"deny": ["github"]},
                    guards={"required": ["sensitive-data-guard", "consensus-guard"]},
                )
            ],
        )
        result = CliRunner().invoke(command.app, ["show", "--harness", "claude-code"])
        assert result.exit_code == 0, result.output
        assert "On Claude Code, through the Shield's proxy:" in result.output
        assert "not written in .claude/skills" in result.output
        assert (
            "sensitive-data-guard (required by the organization 01ORGANIZATION): a command naming"
            in result.output
        )
        assert "not seen: the content of a file it writes or edits" in result.output
        assert (
            "consensus-guard (required by the organization 01ORGANIZATION): the Shield cannot hold"
            in result.output
        )
        assert (
            "Not enforced:" in result.output
            and "read-only allowlist without asking" in result.output
        )
        found = json.loads(
            CliRunner()
            .invoke(command.app, ["show", "--harness", "codex", "--json"])
            .output
        )
        assert found["harness"]["skillsDir"] == ".agents/skills"
        bad = CliRunner().invoke(command.app, ["show", "--harness", "nope"])
        assert bad.exit_code == 2
