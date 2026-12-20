# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The skills an agent may load and the guards that run, as its organization, teams and person say."""

from __future__ import annotations

import base64
import io
import json
import urllib.error
from types import SimpleNamespace
from typing import Any

import pytest

from agent_runtimes.agents.guards import AgentChecks
from agent_runtimes.guardrails import agent_permissions as permissions_module
from agent_runtimes.guardrails.agent_permissions import (
    NO_PERMISSIONS,
    AgentPermissionsCapability,
    PermissionsUnavailable,
    SkillWithheld,
    agent_permissions,
    effective_permissions,
    forget_withheld,
    read_layers,
    use_permissions_source,
    withheld_of,
    withhold_skills,
)
from agent_runtimes.types import AgentSpec

ORG = "01ORGANIZATION"
TEAM = "01TEAM"
USER = "01PERSON"


def org(**rules: Any) -> dict:
    return {"scope": "organization", "subject": ORG, **rules}


def team(**rules: Any) -> dict:
    return {"scope": "team", "subject": TEAM, **rules}


def personal(**rules: Any) -> dict:
    return {"scope": "personal", "subject": USER, **rules}


@pytest.fixture(autouse=True)
def _clean():
    yield
    use_permissions_source(None)
    forget_withheld("a1")


class TestTheEffectiveResult:
    def test_denied_is_every_levels_deny_and_what_an_allow_list_leaves_out(self):
        effective = effective_permissions(
            [
                personal(skills={"deny": ["docx"], "allow": None}),
                org(
                    skills={
                        "deny": ["github"],
                        "allow": ["pdf", "docx", "github", "xlsx"],
                    }
                ),
                team(skills={"deny": [], "allow": ["pdf", "docx", "github"]}),
            ]
        )
        # Strictest first, whatever order IAM served them in.
        assert [layer.scope for layer in effective.layers] == [
            "organization",
            "team",
            "personal",
        ]
        assert effective.skill_refusal("pdf") is None
        assert effective.skill_refusal("github:0.0.1") == (
            f"The skill github is withheld: the organization {ORG} denies it."
        )
        assert effective.skill_refusal("xlsx") == (
            f"The skill xlsx is withheld: it is outside the team {TEAM}'s allow list."
        )
        assert effective.skill_refusal("slack") == (
            f"The skill slack is withheld: it is outside the organization {ORG}'s allow list."
        )
        assert (
            effective.skill_refusal("docx")
            == "The skill docx is withheld: the personal policy denies it."
        )
        kept, withheld = effective.withhold(["pdf", "github:0.0.1", {"id": "docx"}])
        assert kept == ["pdf"] and sorted(withheld) == ["docx", "github"]

    def test_required_is_a_union_and_disabled_drops_what_any_level_requires(self):
        effective = effective_permissions(
            [
                org(
                    guards={
                        "required": ["permission-guard"],
                        "disabled": ["tool-use-policy-guard"],
                    }
                ),
                team(guards={"required": ["sensitive-data-guard"], "disabled": []}),
                personal(
                    guards={
                        "required": [],
                        "disabled": ["sensitive-data-guard", "required-frame-guard"],
                    }
                ),
            ]
        )
        assert effective.required == {
            "permission-guard": [f"the organization {ORG}"],
            "sensitive-data-guard": [f"the team {TEAM}"],
        }
        assert effective.disabled == {
            "tool-use-policy-guard": [f"the organization {ORG}"],
            "required-frame-guard": ["the personal policy"],
        }

    @pytest.mark.parametrize(
        "served",
        [
            {"scope": "enterprise", "subject": ORG},
            org(skills={"deny": "github"}),
            org(skills={"denied": []}),
            org(guards={"required": [""]}),
            org(guards=["permission-guard"]),
        ],
    )
    def test_a_layer_it_cannot_read_fails_closed(self, served):
        with pytest.raises(PermissionsUnavailable):
            effective_permissions([served])


def _jwt(uid: str) -> str:
    claims = (
        base64.urlsafe_b64encode(json.dumps({"user": {"uid": uid}}).encode())
        .decode()
        .rstrip("=")
    )
    return f"e30.{claims}.sig"


class TestReadingThem:
    def test_with_no_iam_no_rule_applies(self, monkeypatch):
        monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
        monkeypatch.setenv("DATALAYER_USER_TOKEN", _jwt(USER))
        assert agent_permissions() is NO_PERMISSIONS

    def test_a_managed_runtime_that_cannot_read_them_refuses(self, monkeypatch):
        monkeypatch.setenv("DATALAYER_IAM_URL", "http://iam.test")
        monkeypatch.setenv("DATALAYER_USER_TOKEN", _jwt(USER))

        def refused(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 503, "down", {}, None)

        monkeypatch.setattr(permissions_module.urllib.request, "urlopen", refused)
        with pytest.raises(PermissionsUnavailable, match="answered 503"):
            agent_permissions()

    def test_iam_is_asked_for_the_tokens_account_with_the_token(self, monkeypatch):
        asked = []

        def answer(request, timeout):
            asked.append((request.full_url, request.headers["Authorization"]))
            body = {
                "success": True,
                "layers": [org(skills={"deny": ["github"], "allow": None})],
            }
            return io.BytesIO(json.dumps(body).encode())

        monkeypatch.setattr(permissions_module.urllib.request, "urlopen", answer)
        token = _jwt(USER)
        layers = read_layers("http://iam.test/", token)
        assert asked == [
            (
                f"http://iam.test/api/iam/v1/mcp-policies/agent-permissions/accounts/{USER}",
                f"Bearer {token}",
            )
        ]
        assert effective_permissions(layers).denied == {
            "github": [f"the organization {ORG}"]
        }

    def test_an_answer_with_no_layers_refuses(self, monkeypatch):
        monkeypatch.setattr(
            permissions_module.urllib.request,
            "urlopen",
            lambda request, timeout: io.BytesIO(b'{"success": true}'),
        )
        with pytest.raises(PermissionsUnavailable, match="no list of layers"):
            read_layers("http://iam.test", _jwt(USER))


class TestSkills:
    def test_withheld_skills_are_left_out_and_kept_for_the_agent(self):
        use_permissions_source(
            lambda: [org(skills={"deny": ["github"], "allow": None})]
        )
        assert withhold_skills("a1", ["pdf", "github:0.0.1"]) == ["pdf"]
        assert withheld_of("a1") == {
            "github": f"The skill github is withheld: the organization {ORG} denies it."
        }

    @pytest.mark.parametrize(
        "tool,args",
        [
            ("load_skill", {"skill_name": "github"}),
            ("run_skill_script", {"skill": "GitHub"}),
            ("read_skill_resource", {"name": "github:0.0.1"}),
            ("execute_code", {"code": "from generated.skills.github import run"}),
        ],
    )
    async def test_a_call_naming_a_withheld_skill_is_refused_with_the_sentence(
        self, tool, args
    ):
        capability = AgentPermissionsCapability(
            withheld={"github": "The skill github is withheld: X denies it."}
        )
        with pytest.raises(SkillWithheld, match="X denies it"):
            await capability.before_tool_execute(
                SimpleNamespace(),
                call=SimpleNamespace(tool_name=tool),
                tool_def=None,
                args=args,
            )

    async def test_any_other_call_goes_through(self):
        use_permissions_source(
            lambda: [org(skills={"deny": ["github"], "allow": None})]
        )
        withhold_skills("a1", ["github"])
        capability = AgentPermissionsCapability(agent_id="a1")
        args = {"skill_name": "pdf"}
        assert (
            await capability.before_tool_execute(
                SimpleNamespace(),
                call=SimpleNamespace(tool_name="load_skill"),
                tool_def=None,
                args=args,
            )
            is args
        )

    def test_a_turn_cannot_enable_a_withheld_skill(self):
        from agent_runtimes.streams.pubsub import (
            get_agent_enabled_skill_ids,
            set_agent_turn_enabled_skills,
        )

        use_permissions_source(
            lambda: [org(skills={"deny": ["github"], "allow": None})]
        )
        withhold_skills("a1", ["github", "pdf"])
        set_agent_turn_enabled_skills("a1", ["github", "pdf"])
        assert "github" not in get_agent_enabled_skill_ids("a1")


def app(*guards: str) -> AgentSpec:
    return AgentSpec.model_validate(
        {
            "id": "desk",
            "name": "Desk",
            "kind": "chat",
            "extends": "crawler:0.0.1",
            "checks": {"guards": list(guards)},
        }
    )


class TestGuards:
    def test_a_required_guard_runs_whatever_the_spec_says(self):
        permissions = effective_permissions(
            [org(guards={"required": ["sensitive-data-guard"], "disabled": []})]
        )
        checks = AgentChecks.of(app(), permissions)
        assert [guard.id for guard in checks.guards] == ["sensitive-data-guard"]
        assert checks.refused == []

    def test_a_disabled_guard_is_skipped_and_said(self):
        permissions = effective_permissions(
            [team(guards={"required": [], "disabled": ["sensitive-data-guard"]})]
        )
        checks = AgentChecks.of(app("sensitive-data-guard:0.0.1"), permissions)
        assert checks.guards == []
        verdicts = checks.preflight({})
        assert any(
            v.action == "proceed"
            and v.sentence
            == f"The guard sensitive-data-guard is turned off by the team {TEAM}."
            for v in verdicts
        )

    def test_a_guard_disabled_below_and_required_above_runs(self):
        permissions = effective_permissions(
            [
                org(guards={"required": ["sensitive-data-guard"], "disabled": []}),
                personal(guards={"required": [], "disabled": ["sensitive-data-guard"]}),
            ]
        )
        checks = AgentChecks.of(app("sensitive-data-guard:0.0.1"), permissions)
        assert [guard.id for guard in checks.guards] == ["sensitive-data-guard"]

    @pytest.mark.parametrize(
        "guard,sentence",
        [
            (
                "confidence-guard",
                f"The Confidence Guard is required by the organization {ORG}, and this runtime cannot run it: "
                "no session starts without it.",
            ),
            (
                "no-such-guard",
                f"The guard no-such-guard is required by the organization {ORG}, and this runtime does not know it: "
                "no session starts without it.",
            ),
        ],
    )
    def test_a_required_guard_the_runtime_cannot_run_stops_every_session_start(
        self, guard, sentence
    ):
        permissions = effective_permissions(
            [org(guards={"required": [guard], "disabled": []})]
        )
        checks = AgentChecks.of(app(), permissions)
        stopped = [v for v in checks.preflight({}) if v.action == "stop"]
        assert [v.sentence for v in stopped] == [sentence]

    async def test_the_session_start_refuses_and_records_it(self):
        from agent_runtimes.agents.guards import (
            AgentCheckBlockedError,
            AgentChecksCapability,
        )

        permissions = effective_permissions(
            [org(guards={"required": ["confidence-guard"], "disabled": []})]
        )
        recorded: list = []
        capability = AgentChecksCapability(
            checks=AgentChecks.of(
                app(),
                permissions,
                {"github": "The skill github is withheld: X denies it."},
            ),
            record=lambda stage, verdict: recorded.append(verdict.sentence),
        )
        with pytest.raises(
            AgentCheckBlockedError, match="Confidence Guard is required"
        ):
            await capability.preflight("s1")
        assert "The skill github is withheld: X denies it." in recorded
        assert any("Confidence Guard is required" in sentence for sentence in recorded)

    def test_with_no_permissions_the_spec_alone_decides(self):
        checks = AgentChecks.of(app("sensitive-data-guard:0.0.1"))
        assert [guard.id for guard in checks.guards] == ["sensitive-data-guard"]
        assert checks.refused == [] and checks.permitted == []


class TestARunningAgent:
    """Rules read again at each session's start: an always-on agent takes a changed rule."""

    def capability(self, recorded: list) -> Any:
        from agent_runtimes.agents.guards import AgentChecksCapability

        return AgentChecksCapability(
            checks=AgentChecks.of(app(), agent_permissions(), withheld_of("a1")),
            agent_id="a1",
            permissions=agent_permissions,
            record=lambda stage, verdict: recorded.append(verdict.sentence),
        )

    async def test_a_guard_required_since_it_was_made_stops_its_next_session(self):
        from agent_runtimes.agents.guards import AgentCheckBlockedError

        served: list = []
        use_permissions_source(lambda: served)
        recorded: list = []
        capability = self.capability(recorded)
        await capability.preflight("s1")
        served.append(org(guards={"required": ["confidence-guard"], "disabled": []}))
        # The session already started keeps going; the next one reads the rule.
        await capability.preflight("s1")
        with pytest.raises(
            AgentCheckBlockedError, match="Confidence Guard is required"
        ):
            await capability.preflight("s2")
        served.clear()
        served.append(
            org(guards={"required": ["sensitive-data-guard"], "disabled": []})
        )
        await capability.preflight("s3")
        assert [guard.id for guard in capability.checks.guards] == [
            "sensitive-data-guard"
        ]

    async def test_a_skill_withheld_since_it_was_made_is_refused_by_name(self):
        served: list = []
        use_permissions_source(lambda: served)
        assert withhold_skills("a1", ["github", "pdf"]) == ["github", "pdf"]
        recorded: list = []
        capability = self.capability(recorded)
        served.append(org(skills={"deny": ["github"], "allow": None}))
        await capability.preflight("s1")
        sentence = f"The skill github is withheld: the organization {ORG} denies it."
        assert withheld_of("a1") == {"github": sentence}
        assert sentence in recorded
        refused = AgentPermissionsCapability(agent_id="a1")
        assert refused.refusal("load_skill", {"skill_name": "github"}) == sentence
        assert refused.refusal("load_skill", {"skill_name": "pdf"}) is None

    async def test_a_read_that_fails_refuses_the_session_start_with_the_sentence(self):
        from agent_runtimes.agents.guards import AgentCheckBlockedError

        use_permissions_source(lambda: [])
        recorded: list = []
        capability = self.capability(recorded)

        def unreadable() -> list:
            raise PermissionsUnavailable(
                "The agent permissions cannot be read: IAM at x answered 503"
            )

        use_permissions_source(unreadable)
        with pytest.raises(AgentCheckBlockedError, match="answered 503"):
            await capability.preflight("s1")
        assert recorded == [
            "The agent permissions cannot be read: IAM at x answered 503"
        ]
        # Not preflighted: its next turn reads them again.
        use_permissions_source(lambda: [])
        await capability.preflight("s1")


class TestTheCommand:
    def test_show_says_each_rule_with_the_level_that_said_it(self, monkeypatch):
        from typer.testing import CliRunner

        from agent_runtimes.agent import launch
        from agent_runtimes.commands import permissions as command

        client = SimpleNamespace(urls=SimpleNamespace(iam_url="http://iam.test"))
        monkeypatch.setattr(launch, "make_client", lambda: (client, _jwt(USER)))
        served = [
            org(
                skills={"deny": ["github"], "allow": None},
                guards={"required": ["confidence-guard"], "disabled": []},
            ),
            personal(guards={"required": [], "disabled": ["sensitive-data-guard"]}),
        ]
        monkeypatch.setattr(
            permissions_module, "read_layers", lambda iam_url, token, agent="": served
        )
        result = CliRunner().invoke(command.app, ["show"])
        assert result.exit_code == 0, result.output
        assert f"github: denied by the organization {ORG}" in result.output
        assert (
            f"confidence-guard: required by the organization {ORG} (agent-runtimes cannot run it"
            in result.output
        )
        assert "sensitive-data-guard: disabled by the personal policy" in result.output
        as_json = json.loads(CliRunner().invoke(command.app, ["show", "--json"]).output)
        assert as_json["guards"]["disabled"] == {
            "sensitive-data-guard": ["the personal policy"]
        }

    def test_show_refuses_when_iam_cannot_be_read(self, monkeypatch):
        from typer.testing import CliRunner

        from agent_runtimes.agent import launch
        from agent_runtimes.commands import permissions as command

        client = SimpleNamespace(urls=SimpleNamespace(iam_url="http://iam.test"))
        monkeypatch.setattr(launch, "make_client", lambda: (client, _jwt(USER)))

        def unreadable(iam_url, token, agent=""):
            raise PermissionsUnavailable(
                "The agent permissions cannot be read: IAM at x answered 500"
            )

        monkeypatch.setattr(permissions_module, "read_layers", unreadable)
        result = CliRunner().invoke(command.app, ["show"])
        assert result.exit_code == 1
