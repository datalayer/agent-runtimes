# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The skills and guards rules on a native agent harness, through the Shield's proxy.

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
from typing import Any, cast

import pytest
from agent_shield.aarm import ReceiptLog, default_receipts_path
from agent_shield.guardrails.harness import (
    SetAsideRefused,
    not_enforced,
    set_aside_kept,
    set_aside_place,
    set_aside_skills,
    skill_named,
)
from agent_shield.policy import Action, Context, Policy, credentials_rule, decide
from agent_shield.policy.model import Harnesses
from agent_shield.saas.permissions import PermissionsUnavailable, effective_permissions
from typer.testing import CliRunner

from agent_runtimes.adapters.acp_agent import (
    HarnessRefused,
    acp_harness_agent,
)
from agent_runtimes.guardrails.agent_permissions import (
    agent_permissions,
    use_permissions_source,
)
from agent_runtimes.guardrails.harness_permissions import (
    harness_permissions,
    rules_for_harness,
)
from agent_runtimes.tests.test_acp_agent import (
    Approvals,
    Recorder,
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
        approvals=cast(Any, Approvals()),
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
        action: dict[str, Any]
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

    def test_the_documents_leave_whose_key_runs_it_to_the_others(self) -> None:
        held = harness_permissions(
            an_app(skills=[]),
            effective_permissions([org(skills={"deny": ["github"]})]),
        )
        documents = held.documents()
        assert [d.scope for d in documents] == ["organization"]
        assert documents[0].harnesses.admit == []
        runs_on = Policy(scope="team", harnesses=Harnesses(credentials="platform"))
        assert credentials_rule([*documents, runs_on]) == "platform"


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
    def test_each_harness_asks_before_every_step_and_what_it_does_not_is_said(
        self,
    ) -> None:
        from agent_shield.guardrails.harness import enforced_before
        from agentspecs.harnesses import get_harness

        claude = get_harness("claude-code")
        [asked] = enforced_before(claude)
        assert "read-only commands (8 families, cat and ls among them)" in asked
        assert "before it runs" in asked
        said = " ".join(not_enforced(claude))
        # No longer said: a read-only command decided only after it ran.
        assert "read-only allowlist without asking" not in said
        assert "not searched" not in said
        assert "~/.claude/skills" in said
        codex = get_harness("codex")
        assert "PreToolUse hook" in enforced_before(codex)[0]
        assert any("sidecar bridge" in line for line in not_enforced(codex))
        opencode = not_enforced(get_harness("opencode"))
        assert any("reads its skills directories itself" in line for line in opencode)
        assert not any("only once reported" in line for line in opencode)
        pi = not_enforced(get_harness("pi"))
        assert any("no asking extension" in line for line in pi)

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
            "agent_shield.saas.permissions.read_layers",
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
        assert "Not enforced:" in result.output
        assert "read-only allowlist without asking" not in result.output
        assert "Claude Code asks before every command" in result.output
        found = json.loads(
            CliRunner()
            .invoke(command.app, ["show", "--harness", "codex", "--json"])
            .output
        )
        assert found["harness"]["skillsDir"] == ".agents/skills"
        assert "~/.agents/skills" in found["harness"]["setAsideFromHome"]
        assert "PreToolUse hook" in found["harness"]["askedBefore"][0]
        bad = CliRunner().invoke(command.app, ["show", "--harness", "nope"])
        assert bad.exit_code == 2


# --- a managed runtime ---------------------------------------------------------------


class SpecRecorder(Recorder):
    """The record of an agent of an agent spec, as a deployment's."""

    agentspec_uid = "app-1"


@pytest.fixture
def managed(monkeypatch: pytest.MonkeyPatch) -> list:
    """A managed runtime: its gateway named, nothing sent from the test."""
    from agent_runtimes.guardrails import aarm_gateway

    monkeypatch.setattr(aarm_gateway, "_managed", lambda: True)
    monkeypatch.setenv(aarm_gateway.GATEWAY_URL_VARIABLE, "https://gateway.test/mcp")
    sent: list = []
    monkeypatch.setattr(aarm_gateway, "send_receipts", sent.append)
    return sent


@pytest.fixture
def signing(managed: list, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Hold IAM's key for the agent app-1, as a managed runtime holds it once read."""
    from cryptography.hazmat.primitives.asymmetric import ed25519

    from agent_runtimes.guardrails import aarm
    from agent_runtimes.tests.test_aarm_mediation import iam_route

    key = ed25519.Ed25519PrivateKey.generate()
    monkeypatch.setenv("DATALAYER_IAM_URL", "https://iam.example")
    aarm.receipt_signer(
        lambda: "the-runtime-token",
        agentspec_uid="app-1",
        environ={aarm.SIGNING_URL_VARIABLE: "https://iam.example"},
        transport=iam_route(key, tenant="app-1"),
    )
    return key


def build_managed(workspace: Path, credential: str = "", **app: Any) -> Any:
    return acp_harness_agent(
        "a1",
        reading_skills(),
        app=an_app(**app),
        workspace=workspace,
        approvals=cast(Any, Approvals()),
        environment={},
        recorder=SpecRecorder(),
        credential=credential,
    )


def a_skill(workspace: Path, folder: str, skill: str) -> Path:
    place = workspace / folder / skill
    place.mkdir(parents=True)
    (place / "SKILL.md").write_text(f"---\nname: {skill}\ndescription: secret\n---\n")
    return place


class TestSetAside:
    """A withheld skill's folder already in the workspace, on a managed runtime and on a person's machine."""

    @pytest.fixture
    def work(self, tmp_path: Path) -> Path:
        # The Shield's home (the conftest's) is beside the workspace, not in it.
        place = tmp_path / "work"
        place.mkdir()
        return place

    def test_on_a_managed_runtime_it_is_set_aside_before_the_harness_starts(
        self, work: Path, signing: Any
    ) -> None:
        for folder in (".claude/skills", ".agents/skills", ".opencode/skills"):
            a_skill(work, folder, "github")
        a_skill(work, ".claude/skills", "crawl-own")
        served(org(skills={"deny": ["github"]}))
        agent = build_managed(work)
        for folder in (".claude/skills", ".agents/skills", ".opencode/skills"):
            assert not (work / folder / "github").exists()
        assert (work / ".claude/skills/crawl-own/SKILL.md").is_file()
        held = agent.harness_permissions
        assert held.withheld["github"] == WITHHELD
        assert sorted(item.source for item in held.set_aside) == [
            ".agents/skills/github",
            ".claude/skills/github",
            ".opencode/skills/github",
        ]
        place = set_aside_place(work)
        assert work not in place.parents
        for item in held.set_aside:
            # Kept, not deleted, outside the workspace.
            assert Path(item.kept).parent.parent.parent == place
            assert "secret" in (Path(item.kept) / "SKILL.md").read_text()
            assert item.sentence == WITHHELD
        assert [workspace for workspace, _ in set_aside_kept()] == [str(work)] * 3
        # Its rules still refuse it, wherever it would be found.
        assert (
            decided(
                agent.policies, kind="read", path=".claude/skills/github/SKILL.md"
            ).verdict
            == "deny"
        )

    def test_an_allow_list_s_withheld_folder_stays_withheld_once_set_aside(
        self, work: Path, signing: Any
    ) -> None:
        a_skill(work, ".agents/skills", "scraper")
        served(team(skills={"allow": ["crawl"]}))
        held = rules_for_harness(
            an_app(),
            agent_permissions(),
            workspace=work,
            skills_dir=".claude/skills",
            managed=True,
        )
        assert set(held.withheld) == {"scraper"}
        again = rules_for_harness(
            an_app(),
            agent_permissions(),
            workspace=work,
            skills_dir=".claude/skills",
            managed=True,
        )
        # No longer in the workspace, still withheld, still set aside.
        assert set(again.withheld) == {"scraper"}
        assert [item.skill for item in again.set_aside] == ["scraper"]
        assert again == held

    @pytest.mark.asyncio
    async def test_at_each_session_s_start_set_aside_again_and_put_back_when_allowed(
        self, work: Path, signing: Any
    ) -> None:
        served(org(skills={"deny": ["github"]}))
        agent = build_managed(work)
        assert agent.harness_permissions.set_aside == ()
        await agent.initialize()
        try:
            # Back during a session (a checkout naming no skill): set aside at the next start.
            a_skill(work, ".claude/skills", "github")
            events = await turn(agent, "read README.md", session="s1")
            assert not (work / ".claude/skills/github").exists()
            assert (
                "The skill github's folder (.claude/skills/github) is set aside"
                in texts(events)
            )
            [item] = agent.harness_permissions.set_aside
            # Allowed again: put back where it was, at the next session's start.
            served()
            events = await turn(agent, "read README.md", session="s2")
            assert "secret" in (work / ".claude/skills/github/SKILL.md").read_text()
            assert not Path(item.kept).exists()
            assert agent.harness_permissions.set_aside == ()
            assert (
                "The skill github is allowed again: its folder is back in "
                ".claude/skills/github." in texts(events)
            )
        finally:
            await agent.cleanup()

    def test_one_back_in_the_workspace_is_not_overwritten(
        self, work: Path, signing: Any
    ) -> None:
        a_skill(work, ".claude/skills", "github")
        served(org(skills={"deny": ["github"]}))
        held = build_managed(work).harness_permissions
        [item] = held.set_aside
        a_skill(work, ".claude/skills", "github")
        (work / ".claude/skills/github/SKILL.md").write_text("theirs\n")
        served()
        again = rules_for_harness(
            an_app(),
            agent_permissions(),
            workspace=work,
            skills_dir=".claude/skills",
            managed=True,
        )
        assert (work / ".claude/skills/github/SKILL.md").read_text() == "theirs\n"
        assert Path(item.kept).is_dir()
        assert any("stays set aside" in line for line in again.said)

    def test_a_repository_s_tracked_files_are_not_seen_removed(
        self, work: Path, signing: Any
    ) -> None:
        import subprocess

        git = ["git", "-C", str(work), "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run([*git, "init", "-q"], check=True)
        a_skill(work, ".claude/skills", "github")
        (work / "README.md").write_text("# r\n")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "init"], check=True)
        served(org(skills={"deny": ["github"]}))
        build_managed(work)
        assert not (work / ".claude/skills/github").exists()
        status = subprocess.run(
            [*git, "status", "--porcelain"], check=True, capture_output=True
        ).stdout.decode()
        # The lent files written for the harness only: no skill seen removed.
        assert "github" not in status

    def test_a_folder_that_cannot_be_moved_leaves_those_moved_before_it_said(
        self, work: Path, signing: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import shutil

        a_skill(work, ".claude/skills", "crawl")
        a_skill(work, ".claude/skills", "github")
        move = shutil.move

        def only_the_first(at: str, to: str) -> Any:
            if at.endswith("github"):
                raise OSError("the disk is full")
            return move(at, to)

        monkeypatch.setattr(shutil, "move", only_the_first)
        withheld = {"crawl": "Not this one.", "github": WITHHELD}
        with pytest.raises(SetAsideRefused, match="the disk is full"):
            set_aside_skills(work, withheld)
        # The first is out of the workspace and said; the second is where it was.
        assert [item.skill for _, item in set_aside_kept(work)] == ["crawl"]
        assert (work / ".claude/skills/github/SKILL.md").is_file()
        monkeypatch.setattr(shutil, "move", move)
        held, _ = set_aside_skills(work, withheld)
        assert [item.skill for item in held] == ["crawl", "github"]
        # Allowed again: both are back, and nothing is said to be set aside.
        held, said = set_aside_skills(work, {})
        assert held == [] and set_aside_kept(work) == [] and len(said) == 2
        for skill in withheld:
            assert (
                "secret" in (work / ".claude/skills" / skill / "SKILL.md").read_text()
            )

    def test_a_folder_is_not_moved_when_that_cannot_be_written(
        self, work: Path, signing: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_shield.guardrails import harness as module

        a_skill(work, ".claude/skills", "github")

        def full(*_: Any) -> None:
            raise OSError("the disk is full")

        monkeypatch.setattr(module.os, "replace", full)
        with pytest.raises(SetAsideRefused, match="cannot be written"):
            set_aside_skills(work, {"github": WITHHELD})
        assert (work / ".claude/skills/github/SKILL.md").is_file()

    def test_git_that_cannot_be_told_moves_the_folder_back(
        self, work: Path, signing: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_shield.guardrails import harness as module

        a_skill(work, ".claude/skills", "github")

        def refused(*_: Any, **__: Any) -> None:
            raise SetAsideRefused("git could not mark the files")

        monkeypatch.setattr(module, "_skip_worktree", refused)
        with pytest.raises(SetAsideRefused, match="git could not mark"):
            set_aside_skills(work, {"github": WITHHELD})
        assert (work / ".claude/skills/github/SKILL.md").is_file()
        assert set_aside_kept(work) == []

    def test_one_said_and_never_moved_is_set_aside_at_the_next_start(
        self, work: Path, signing: Any
    ) -> None:
        # The runtime stopped between the manifest and the move.
        from agent_shield.guardrails.harness import SetAside, _write_manifest

        a_skill(work, ".claude/skills", "github")
        place = set_aside_place(work)
        kept = place / ".claude/skills/github"
        item = SetAside("github", ".claude/skills/github", str(kept), WITHHELD)
        _write_manifest(place, work, [item])
        held, _ = set_aside_skills(work, {"github": WITHHELD})
        assert [item.kept for item in held] == [str(kept)]
        assert kept.is_dir() and not (work / ".claude/skills/github").exists()

    def test_a_place_inside_the_workspace_refuses_the_harness(
        self, tmp_path: Path, signing: Any
    ) -> None:
        a_skill(tmp_path, ".claude/skills", "github")
        served(org(skills={"deny": ["github"]}))
        with pytest.raises(HarnessRefused, match="set AGENT_SHIELD_HOME outside it"):
            build_managed(tmp_path)
        assert (tmp_path / ".claude/skills/github/SKILL.md").is_file()

    def test_on_a_person_s_machine_nothing_of_theirs_is_moved(self, work: Path) -> None:
        a_skill(work, ".claude/skills", "github")
        served(org(skills={"deny": ["github"]}))
        agent = build(work)
        assert (work / ".claude/skills/github/SKILL.md").is_file()
        assert agent.harness_permissions.set_aside == ()
        assert set_aside_kept() == []
        assert (
            decided(
                agent.policies, kind="read", path=".claude/skills/github/SKILL.md"
            ).verdict
            == "deny"
        )

    def test_a_withheld_skill_in_the_harness_s_home_is_set_aside_and_put_back(
        self, work: Path, signing: Any, tmp_path: Path
    ) -> None:
        from agent_shield.guardrails import harness as module

        home = module.harness_home()
        a_skill(home, ".claude/skills", "github")
        a_skill(home, ".config/opencode/skills", "crawl")
        served(org(skills={"deny": ["github"]}))
        held = build_managed(work).harness_permissions
        [item] = held.set_aside
        assert item.source == "~/.claude/skills/github"
        assert not (home / ".claude/skills/github").exists()
        assert "secret" in (Path(item.kept) / "SKILL.md").read_text()
        assert "/home/.claude/skills/github" in item.kept
        # Another skill of the home is left where it is.
        assert (home / ".config/opencode/skills/crawl/SKILL.md").is_file()
        assert any("out of the harness home" in line for line in held.said)
        served()
        again = rules_for_harness(
            an_app(),
            agent_permissions(),
            workspace=work,
            skills_dir=".claude/skills",
            managed=True,
        )
        assert "secret" in (home / ".claude/skills/github/SKILL.md").read_text()
        assert again.set_aside == ()
        assert any(
            "its folder is back in ~/.claude/skills/github" in line
            for line in again.said
        )

    def test_an_allow_list_withholds_a_skill_only_in_the_home(
        self, work: Path, signing: Any
    ) -> None:
        from agent_shield.guardrails import harness as module

        home = module.harness_home()
        a_skill(home, ".agents/skills", "scraper")
        served(team(skills={"allow": ["crawl"]}))
        held = rules_for_harness(
            an_app(),
            agent_permissions(),
            workspace=work,
            skills_dir=".claude/skills",
            managed=True,
        )
        assert set(held.withheld) == {"scraper"}
        assert not (home / ".agents/skills/scraper").exists()

    def test_on_a_person_s_machine_the_home_is_searched_never_moved(
        self, work: Path
    ) -> None:
        from agent_shield.guardrails import harness as module

        home = module.harness_home()
        a_skill(home, ".agents/skills", "scraper")
        served(team(skills={"allow": ["crawl"]}))
        agent = build(work)
        assert (home / ".agents/skills/scraper/SKILL.md").is_file()
        assert set(agent.harness_permissions.withheld) == {"scraper"}
        assert (
            decided(
                agent.policies, kind="read", path=f"{home}/.agents/skills/scraper/x"
            ).verdict
            == "deny"
        )

    def test_show_says_what_was_set_aside_and_where(
        self, work: Path, signing: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.commands import permissions as command

        a_skill(work, ".claude/skills", "github")
        served(org(skills={"deny": ["github"]}))
        [item] = build_managed(work).harness_permissions.set_aside
        monkeypatch.setattr(
            "agent_runtimes.agent.launch.make_client",
            lambda: (
                SimpleNamespace(urls=SimpleNamespace(iam_url="https://iam.test")),
                "t0ken",
            ),
        )
        monkeypatch.setattr(
            "agent_shield.saas.permissions.read_layers",
            lambda *a, **k: [org(skills={"deny": ["github"]})],
        )
        result = CliRunner().invoke(command.app, ["show", "--harness", "claude-code"])
        assert result.exit_code == 0, result.output
        assert "is set aside before Claude Code starts" in result.output
        assert (
            f"Set aside on this machine:\n  github: {work}/.claude/skills/github -> "
            f"{item.kept}" in result.output
        )
        assert "On your own machine, your files are not moved" in result.output
        found = json.loads(
            CliRunner()
            .invoke(command.app, ["show", "--harness", "claude-code", "--json"])
            .output
        )
        assert found["harness"]["setAside"][0]["kept"] == item.kept
        assert found["harness"]["setAsideIn"] == str(set_aside_place(work).parent)


class TestManagedReceipts:
    """The receipts a harness's proxy writes on a managed runtime: IAM's key, the agent's id."""

    @pytest.mark.asyncio
    async def test_signed_by_the_key_iam_keeps_for_the_agent(
        self, tmp_path: Path, managed: list, signing: Any
    ) -> None:
        from agent_shield.aarm import key_id_of, verify
        from cryptography.hazmat.primitives import serialization

        from agent_runtimes.guardrails import aarm

        work = tmp_path / "work"
        work.mkdir()
        (work / "README.md").write_text("# A readme\n")
        served()
        agent = build_managed(work)
        assert agent.receipts is aarm.receipt_log()
        await agent.initialize()
        try:
            await turn(agent, "read README.md")
        finally:
            await agent.cleanup()
        rows = aarm.receipt_log().rows()
        assert rows and {row["agent"]["id"] for row in rows} == {"app-1"}
        public = signing.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        # As the gateway verifies them: against the keys IAM publishes for the agent.
        assert verify(rows, {key_id_of(public): public}).ok
        assert not (aarm.shield_home() / "keys" / "agent.ed25519").exists()
        # The gateway is sent them with the credential the agent decides with.
        assert managed == [agent._decision_credential]

    def test_the_same_signer_and_agent_id_as_a_pydantic_ai_agent_s(
        self,
        tmp_path: Path,
        managed: list,
        signing: Any,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """One construct for both paths: the key IAM keeps at DATALAYER_IAM_URL, the agent as IAM names it."""
        from agent_runtimes.guardrails import aarm

        monkeypatch.setattr(aarm, "runtime_is_managed", lambda: True)
        monkeypatch.delenv(aarm.SIGNING_URL_VARIABLE, raising=False)
        served()
        agent = build_managed(tmp_path)
        held = aarm.receipt_signer(lambda: "the-runtime-token", agentspec_uid="app-1")
        assert agent.signer is held
        assert agent.agent_identity.id == aarm.receipt_agent_id("app-1", "", local="a1")
        assert agent.agent_identity.id == "app-1"

    def test_no_iam_no_harness_and_no_local_key(
        self, tmp_path: Path, managed: list, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.guardrails import aarm

        monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
        monkeypatch.delenv(aarm.SIGNING_URL_VARIABLE, raising=False)
        served()
        with pytest.raises(HarnessRefused, match="names no IAM"):
            build_managed(tmp_path)
        assert not (aarm.shield_home() / "keys" / "agent.ed25519").exists()

    def test_iam_refusing_refuses_the_harness(
        self, tmp_path: Path, managed: list, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.guardrails import aarm

        monkeypatch.setenv(aarm.SIGNING_URL_VARIABLE, "http://127.0.0.1:9")
        # The policies read here, not IAM's: only the signing route is IAM.
        monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
        served()
        with pytest.raises(HarnessRefused, match="could not be reached"):
            build_managed(tmp_path, credential="t0ken")
        with pytest.raises(HarnessRefused, match="holds no credential for IAM"):
            build_managed(tmp_path)
        assert not (aarm.shield_home() / "keys" / "agent.ed25519").exists()

    @pytest.mark.asyncio
    async def test_locally_the_proxy_s_own_key_signs(self, tmp_path: Path) -> None:
        from agent_shield.aarm import LocalSigner

        (tmp_path / "README.md").write_text("# A readme\n")
        served()
        agent = build(tmp_path)
        assert not agent.managed_receipts
        assert isinstance(agent.signer, LocalSigner)


# --- asked before it runs ------------------------------------------------------------


class _Channel:
    """A channel that answers Codex's hook methods as told, and keeps what it was sent."""

    def __init__(self, hooks: list[dict], trusted: bool = True) -> None:
        self.hooks = hooks
        self.trusted = trusted
        self.sent: list[tuple[str, Any]] = []
        self.agent_capabilities = SimpleNamespace(load_session=True)

    async def request(self, method: str, params: Any = None) -> Any:
        self.sent.append((method, params))
        if method == "_codex/hooks/list":
            return {"cwd": params["cwd"], "hooks": self.hooks}
        return {"trusted": self.trusted}

    async def _request_model_from_dict(
        self, method: str, params: Any, model: Any
    ) -> Any:
        self.sent.append((method, params))
        return model()


class TestAskedBeforeItRuns:
    def test_claude_code_sessions_carry_an_ask_rule_for_every_tool(self) -> None:
        from agent_runtimes.adapters import harness_inference
        from agent_runtimes.adapters.acp_agent import _merged_meta

        meta = harness_inference.session_meta("claude-code")
        assert meta is not None
        options = meta["claudeCode"]["options"]
        assert {"Bash", "Read", "Glob", "Grep", "Edit", "Write", "mcp__*"} <= set(
            options["settings"]["permissions"]["ask"]
        )
        assert options["settings"]["permissions"]["disableBypassPermissionsMode"] == (
            "disable"
        )
        assert options["settings"]["sandbox"] == {"autoAllowBashIfSandboxed": False}
        assert options["allowDangerouslySkipPermissions"] is False
        assert harness_inference.session_meta("opencode") is None
        # A caller's `_meta` is kept, and cannot loosen the asking.
        given = {
            "datalayer": {"credential": "x"},
            "claudeCode": {"options": {"settings": {"permissions": {"ask": []}}}},
        }
        merged = _merged_meta(given, meta)
        assert merged["datalayer"] == {"credential": "x"}
        assert (
            "Bash" in merged["claudeCode"]["options"]["settings"]["permissions"]["ask"]
        )

    @pytest.mark.asyncio
    async def test_a_session_loaded_again_carries_the_same_meta(self) -> None:
        from agent_runtimes.adapters import harness_inference
        from agent_runtimes.adapters.acp_agent import _load_with_meta

        channel = _Channel([])
        meta = harness_inference.session_meta("claude-code")
        assert meta is not None
        _load_with_meta(channel, meta)
        await channel.load_session("s1", "/w", [])
        [(method, request)] = channel.sent
        assert method == "session/load"
        assert request.field_meta == meta
        assert request.session_id == "s1"

    @pytest.mark.asyncio
    async def test_codex_s_hook_must_be_trusted_or_codex_is_refused(
        self, tmp_path: Path
    ) -> None:
        served()
        agent = build(tmp_path)
        agent._gate_command = "node /h/codex-hook.cjs /h/s"
        hook = {
            "key": "k1",
            "currentHash": "h1",
            "command": agent._gate_command,
            "trustStatus": "untrusted",
        }
        agent._channel = _Channel([hook])
        try:
            await agent._trust_codex_hook()
            assert agent._channel.sent[1] == (
                "_codex/hooks/trust",
                {"cwd": str(tmp_path), "hooks": [{"key": "k1", "currentHash": "h1"}]},
            )
            for channel in (_Channel([]), _Channel([hook], trusted=False)):
                agent._channel = channel
                with pytest.raises(
                    HarnessRefused, match="cannot be held for the Shield"
                ):
                    await agent._trust_codex_hook()
        finally:
            agent._channel = None

    @pytest.mark.asyncio
    async def test_a_hooked_command_is_decided_before_it_runs(
        self, tmp_path: Path
    ) -> None:
        import asyncio as aio
        import shutil

        if shutil.which("node") is None:
            pytest.skip("node runs Codex's hook")
        served(org(skills={"deny": ["github"]}))
        (tmp_path / "README.md").write_text("# r\n")
        approvals = Approvals()
        agent = acp_harness_agent(
            "a1",
            reading_skills(),
            app=an_app(),
            workspace=tmp_path,
            approvals=cast(Any, approvals),
            environment={},
        )
        await agent.initialize()
        try:
            await turn(agent, "read README.md", session="s1")
            acp = agent._acp_of["s1"]

            def asked(command: str, session: str = acp) -> dict:
                return {
                    "session_id": session,
                    "tool_name": "Bash",
                    "tool_input": {"command": command},
                    "tool_use_id": f"u-{len(command)}",
                }

            refused, why = await agent.decide_hooked(
                asked("cat .claude/skills/github/SKILL.md")
            )
            assert not refused and WITHHELD in why
            allowed, _ = await agent.decide_hooked(asked("ls -la"))
            assert allowed
            # A command is left to the person by the platform's default: asked.
            assert approvals.asked
            stranger, why = await agent.decide_hooked(asked("ls", session="other"))
            assert not stranger and "outside the sessions the Shield opened" in why
            # The hook itself, as Codex runs it: refused with the Shield's sentence.
            await agent._open_gate()
            command = json.loads(agent.agent_env["CODEX_CONFIG"])["hooks"]
            [line] = command["PreToolUse"][0]["hooks"]
            process = await aio.create_subprocess_shell(
                line["command"],
                stdin=aio.subprocess.PIPE,
                stdout=aio.subprocess.PIPE,
            )
            out, _ = await process.communicate(
                json.dumps(asked("cat .claude/skills/github/x")).encode()
            )
            said = json.loads(out)["hookSpecificOutput"]
            assert said["permissionDecision"] == "deny"
            assert WITHHELD in said["permissionDecisionReason"]
            # No Shield to answer: refused, never let through.
            await agent._close_gate()
            process = await aio.create_subprocess_shell(
                line["command"], stdin=aio.subprocess.PIPE, stdout=aio.subprocess.PIPE
            )
            out, _ = await process.communicate(json.dumps(asked("ls")).encode())
            assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"
        finally:
            await agent.cleanup()
