# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What governs an agent, from the terminal: ``agent permissions policy``,
``tools --agent``, ``skill`` and ``guard``, and the reading and drawing the
chat's ``/policy``, ``/collaborators`` and ``/channels`` share. Nothing is
called: Datalayer is a set of stubs.
"""

from __future__ import annotations

import io
import json
from typing import Any, Dict, List, Mapping, Optional, Tuple

import pytest
from agent_shield.saas.layers import Layer, LayersUnavailable, Subject
from rich.console import Console
from typer.testing import CliRunner

from agent_runtimes.agents.hosted import People
from agent_runtimes.commands import permissions as command
from agent_runtimes.commands import policy_view
from agent_runtimes.commands.policy_view import (
    ASKS,
    OWN,
    RUNS_AS,
    PolicyRefused,
    Readers,
    chain_of,
    collaborators_of,
    draw_channels,
    draw_collaborators,
    draw_policy,
    narrowed,
    policy_of,
    policy_words,
    session_command,
)

AGENT = "01AGENT"
ORG = "01ORG"
TEAM = "01TEAM"
OTHER_ORG = "01OTHERORG"
ME = "01ME"
SESSION = f"{AGENT}:01SESSION"

PEOPLE = People(
    uid=ME,
    handle="eric",
    memberships=(
        {"type": "organization", "uid": ORG, "handle": "acme"},
        {"type": "team", "uid": TEAM, "handle": "finance", "organization_uid": ORG},
        {"type": "organization", "uid": OTHER_ORG, "handle": "other"},
        {
            "type": "team",
            "uid": "01ELSE",
            "handle": "else",
            "organization_uid": OTHER_ORG,
        },
    ),
)

ORG_AGENT: Dict[str, Any] = {
    "uid": AGENT,
    "name": "Accountant",
    "access": "owner",
    "launch": {
        "billing_entity": {"type": "organization", "uid": ORG, "handle": "acme"}
    },
    # Shared with another organization and a person: neither adds a layer.
    "sharing": {
        "access": {"execute": {"organizationUids": [OTHER_ORG], "userUids": ["01ANN"]}}
    },
}

INVENTORY = {
    "items": [
        {"name": "search_gmail", "server": "google-workspace", "actionClass": "read"},
        {"name": "send_gmail", "server": "google-workspace", "actionClass": "send"},
        {
            "name": "delete_gmail",
            "server": "google-workspace",
            "actionClass": "delete",
            "annotations": {"destructiveHint": True},
        },
        {
            "name": "odoo_search_records",
            "server": "odoo",
            "actionClass": "read",
            "changedSinceApproved": True,
        },
        {"name": "odoo_delete_records", "server": "odoo", "actionClass": "delete"},
    ],
    "sourcesError": None,
}

LAYERS: Dict[Tuple[str, str], Tuple[Optional[Dict[str, Any]], int, str]] = {
    ("organization", ORG): (
        {
            "toolDenylist": ["odoo_delete_records"],
            "approvalPolicy": {"destructiveHint": "ask"},
            "skills": {"deny": ["github"]},
            "guards": {"required": ["sensitive-data-guard"]},
            "maxCallsPerMinute": 30,
        },
        7,
        "",
    ),
    ("team", TEAM): ({}, 0, ""),
    ("personal", ME): ({"maxCallsPerMinute": 60}, 2, ""),
    ("agent", AGENT): ({"approvalPolicy": {"send_gmail": "ask"}}, 3, ""),
}

SPEC = {
    "rules": [
        {"action": "Send a message", "applies_to": ["send"], "behaviour": "ask_first"}
    ]
}


def stubs(
    agent: Mapping[str, Any] = ORG_AGENT,
    layers: Optional[Mapping[Tuple[str, str], Any]] = None,
    spec: Any = SPEC,
) -> Readers:
    kept = dict(LAYERS if layers is None else layers)

    def read_spec(uid: str) -> Mapping[str, Any]:
        if isinstance(spec, Exception):
            raise spec
        return dict(spec)

    return Readers(
        agent=lambda uid: dict(agent),
        spec=read_spec,
        people=lambda: PEOPLE,
        layer=lambda scope, uid: kept.get((scope, uid), ({}, 0, "")),
        inventory=lambda: INVENTORY,
    )


def plain(draw: Any, *args: Any, **kwargs: Any) -> str:
    out = Console(file=io.StringIO(), force_terminal=False, width=200)
    draw(out, *args, **kwargs)
    return str(out.file.getvalue())


# --- the layers ----------------------------------------------------------------------


def test_the_chain_follows_the_account_it_runs_as_never_who_it_is_shared_with() -> None:
    chain = chain_of(ORG_AGENT, PEOPLE)
    assert [(one["scope"], one["subject"], one["why"]) for one in chain] == [
        ("organization", ORG, RUNS_AS),
        # Whoever asks: their teams of that organization, then their own layer.
        ("team", TEAM, ASKS),
        ("personal", ME, ASKS),
        ("agent", AGENT, OWN),
    ]
    assert OTHER_ORG not in {one["subject"] for one in chain}
    assert "01ANN" not in {one["subject"] for one in chain}


def test_a_teams_agent_follows_its_organization_then_the_team() -> None:
    agent = {
        "uid": AGENT,
        "launch": {
            "billing_entity": {
                "type": "team",
                "uid": TEAM,
                "handle": "finance",
                "source_organization_uid": ORG,
                "source_organization_handle": "acme",
            }
        },
    }
    assert [(one["scope"], one["why"]) for one in chain_of(agent, PEOPLE)] == [
        ("organization", RUNS_AS),
        ("team", RUNS_AS),
        ("personal", ASKS),
        ("agent", OWN),
    ]
    unsaid = {
        "uid": AGENT,
        "launch": {"billing_entity": {"type": "team", "uid": TEAM}},
    }
    with pytest.raises(PolicyRefused, match="without its organization"):
        chain_of(unsaid, PEOPLE)


def test_a_persons_agent_follows_their_own_layer_once() -> None:
    agent = {"uid": AGENT, "launch": {"billing_entity": {"type": "user", "uid": ME}}}
    assert [(one["scope"], one["why"]) for one in chain_of(agent, PEOPLE)] == [
        ("personal", RUNS_AS),
        ("agent", OWN),
    ]
    with pytest.raises(PolicyRefused, match="names nobody it runs as"):
        chain_of({"uid": AGENT}, PEOPLE)


# --- the policy ----------------------------------------------------------------------


def test_each_tool_is_decided_by_the_layers_the_allowed_first() -> None:
    view = policy_of(AGENT, session=SESSION, read=stubs())
    tools = {row["tool"]: row for row in view["tools"]}
    assert tools["search_gmail"]["decision"] == "allow"
    assert tools["search_gmail"]["level"] == "platform"
    assert (tools["send_gmail"]["decision"], tools["send_gmail"]["level"]) == (
        "ask",
        "the agent",
    )
    assert (tools["delete_gmail"]["decision"], tools["delete_gmail"]["rule"]) == (
        "ask",
        "approvalPolicy.destructiveHint",
    )
    assert tools["delete_gmail"]["level"] == "organization @acme"
    assert (
        tools["odoo_delete_records"]["decision"],
        tools["odoo_delete_records"]["rule"],
    ) == ("deny", "toolDenylist")
    # A tool whose definition changed since it was approved is asked about.
    assert tools["odoo_search_records"]["decision"] == "ask"
    assert tools["odoo_search_records"]["rule"] == "definitionChanged"
    assert tools["odoo_search_records"]["changed"] is True
    assert [row["tool"] for row in view["tools"]] == [
        "search_gmail",
        "delete_gmail",
        "send_gmail",
        "odoo_search_records",
        "odoo_delete_records",
    ]
    assert view["counts"] == {"allow": 1, "ask": 3, "deny": 1}
    assert view["session"] == SESSION
    assert view["runsAs"]["says"] == "@acme (organization)"


def test_skills_guards_rules_and_limits_are_said_with_their_level() -> None:
    view = policy_of(AGENT, read=stubs())
    assert view["skills"]["denied"] == {"github": [f"the organization {ORG}"]}
    assert view["guards"]["required"] == {
        "sensitive-data-guard": [f"the organization {ORG}"]
    }
    assert view["rules"] == [
        {"action": "Send a message", "appliesTo": ["send"], "behaviour": "ask_first"}
    ]
    assert view["limits"][0]["rule"] == "maxCallsPerMinute"
    # The lowest cap holds, with the layer that says it.
    assert (view["limits"][0]["value"], view["limits"][0]["level"]) == (
        30,
        "organization @acme",
    )
    says = {one["scope"]: one["says"] for one in view["layers"]}
    assert says["organization"] == "1 tool, 1 skill, 1 guard, 1 limit"
    assert says["team"] == "nothing of tools, skills, guards or limits"


def test_whoever_asks_narrows_tools_but_not_skills_or_guards() -> None:
    layers = dict(LAYERS)
    layers[("personal", ME)] = (
        {"toolDenylist": ["search_gmail"], "skills": {"deny": ["pdf"]}},
        4,
        "",
    )
    view = policy_of(AGENT, read=stubs(layers=layers))
    tools = {row["tool"]: row for row in view["tools"]}
    assert (tools["search_gmail"]["decision"], tools["search_gmail"]["level"]) == (
        "deny",
        "you",
    )
    assert "pdf" not in view["skills"]["denied"]


def test_a_layer_not_yours_to_read_and_rules_not_yours_to_read_are_said() -> None:
    layers = dict(LAYERS)
    layers[("organization", ORG)] = (None, 0, "only its members read it")
    view = policy_of(
        AGENT, read=stubs(layers=layers, spec=PolicyRefused("Only its owner reads it."))
    )
    assert view["layers"][0]["readable"] is False
    assert view["rules"] is None
    assert any("only its members read it" in note for note in view["notes"])
    assert any("Only its owner reads it." in note for note in view["notes"])
    said = plain(draw_policy, view)
    assert "not yours to read" in said
    assert "Its own rules: not yours to read" in said


def test_a_policy_is_drawn_plain_when_piped() -> None:
    said = plain(draw_policy, policy_of(AGENT, session=SESSION, read=stubs()))
    lines = said.splitlines()
    assert lines[0] == f"Policy of Accountant ({AGENT})"
    assert "Run as: @acme (organization)" in lines
    assert "You: its owner" in lines
    assert f"Session: {SESSION}" in lines
    assert "Layers (4), outermost first; each only narrows" in lines
    assert "  github: denied by the organization 01ORG" in lines
    assert "  sensitive-data-guard: required by the organization 01ORG" in lines
    assert "Gateway tools: 5 (1 allow, 3 ask, 1 deny)" in lines
    assert "google-workspace: 3 tools (1 allow, 2 ask, 0 deny)" in lines
    assert "odoo: 2 tools (0 allow, 1 ask, 1 deny)" in lines
    row = next(line for line in lines if line.startswith("| odoo_search_records"))
    assert "platform (definitionChanged)" in row and "changed since approved" in row
    assert "agent permissions approve <tool>" in said
    assert "whoever it is shared with adds no layer" in said
    # Piped: markdown tables, no escape code.
    assert "\x1b[" not in said and "| ---" in said


def test_a_policy_is_drawn_as_tables_in_a_terminal() -> None:
    out = Console(file=io.StringIO(), force_terminal=True, width=160)
    draw_policy(out, policy_of(AGENT, read=stubs()), denied=True)
    said = out.file.getvalue()
    assert "| ---" not in said and "\x1b[" in said
    assert "odoo_delete_records" in said and "Policy of Accountant" in said


def test_the_denied_tools_are_counted_and_listed_only_when_asked_for() -> None:
    view = policy_of(AGENT, read=stubs())
    said = plain(draw_policy, view)
    lines = said.splitlines()
    # Counted, whole, in every heading.
    assert "Gateway tools: 5 (1 allow, 3 ask, 1 deny)" in lines
    assert "odoo: 2 tools (0 allow, 1 ask, 1 deny)" in lines
    # Not listed: the allowed and the asked about are.
    assert "odoo_delete_records" not in said
    assert "odoo_search_records" in said and "search_gmail" in said
    assert "  1 denied tool not shown: /policy all lists it." in lines
    # On the command line, its option is named.
    assert "  1 denied tool not shown: --all lists it." in plain(
        draw_policy, view, more=policy_view.MORE_ON_THE_COMMAND_LINE
    )
    # Asked for: every tool, and no line about what is not shown.
    everything = plain(draw_policy, view, denied=True)
    row = next(
        line
        for line in everything.splitlines()
        if line.startswith("| odoo_delete_records")
    )
    assert "| deny" in row and "organization @acme (toolDenylist)" in row
    assert "not shown" not in everything


def test_a_server_all_denied_keeps_its_heading_and_nothing_denied_adds_no_line() -> (
    None
):
    view = policy_of(AGENT, read=stubs())
    tools = [dict(row) for row in view["tools"]]
    allowed = [row for row in tools if row["decision"] != "deny"]
    assert "not shown" not in plain(policy_view.draw_tools, allowed)
    for row in tools:
        if row["server"] == "odoo":
            row["decision"] = "deny"
    lines = plain(policy_view.draw_tools, tools).splitlines()
    heading = lines.index("odoo: 2 tools (0 allow, 0 ask, 2 deny)")
    # Its heading alone: no table under it, the line about the denied next.
    assert lines[heading + 1] == "  2 denied tools not shown: /policy all lists them."
    assert not any(line.startswith("| odoo_") for line in lines)
    listed = plain(policy_view.draw_tools, tools, denied=True)
    assert "| odoo_search_records" in listed and "| odoo_delete_records" in listed


def test_one_part_and_one_server() -> None:
    view = policy_of(AGENT, read=stubs())
    tools = plain(draw_policy, view, section="tools", only="odoo")
    assert "Gateway tools matching “odoo”: 2 (0 allow, 1 ask, 1 deny)" in tools
    assert "google-workspace" not in tools and "Layers (" not in tools
    assert [row["tool"] for row in narrowed(view["tools"], "gmail")] == [
        "search_gmail",
        "delete_gmail",
        "send_gmail",
    ]
    assert "Gateway tools matching “nothing”: none" in plain(
        draw_policy, view, section="tools", only="nothing"
    )
    assert policy_words("") == ("", "")
    assert policy_words("tools odoo") == ("tools", "odoo")
    assert policy_words("guards") == ("guards", "")
    with pytest.raises(PolicyRefused, match="one of layers, skills"):
        policy_words("everything")
    with pytest.raises(PolicyRefused, match="takes nothing else"):
        policy_words("skills github")
    # `all` first lists the denied tools too, with the same parts and narrowing.
    assert policy_view.policy_asked("") == (False, "", "")
    assert policy_view.policy_asked("all") == (True, "", "")
    assert policy_view.policy_asked("all tools odoo") == (True, "tools", "odoo")
    assert policy_view.policy_asked("tools odoo") == (False, "tools", "odoo")
    with pytest.raises(PolicyRefused, match="`/policy all tools <server>` narrows"):
        policy_view.policy_asked("all everything")


# --- the verbs -----------------------------------------------------------------------


@pytest.fixture
def datalayer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(policy_view, "readers", lambda: stubs())


def test_permissions_policy_draws_it_and_says_it_as_json(datalayer: None) -> None:
    drawn = CliRunner().invoke(command.app, ["policy", AGENT.lower()])
    assert drawn.exit_code == 0, drawn.output
    assert f"Policy of Accountant ({AGENT})" in drawn.output
    assert "Gateway tools: 5 (1 allow, 3 ask, 1 deny)" in drawn.output
    # The denied are counted, and listed with --all.
    assert "odoo_delete_records" not in drawn.output
    assert "1 denied tool not shown: --all lists it." in drawn.output
    everything = CliRunner().invoke(command.app, ["policy", AGENT, "--all"])
    assert everything.exit_code == 0, everything.output
    assert "odoo_delete_records" in everything.output
    assert "not shown" not in everything.output
    found = json.loads(
        CliRunner().invoke(command.app, ["policy", AGENT, "--json"]).output
    )
    assert found["agent"] == {"uid": AGENT, "name": "Accountant", "access": "owner"}
    assert found["counts"] == {"allow": 1, "ask": 3, "deny": 1}
    # As JSON every tool is said, the denied too.
    assert "odoo_delete_records" in [row["tool"] for row in found["tools"]]
    assert all("rules" not in layer for layer in found["layers"])
    one = CliRunner().invoke(
        command.app, ["policy", AGENT, "--only", "tools", "--server", "odoo", "--json"]
    )
    assert [row["tool"] for row in json.loads(one.output)] == [
        "odoo_search_records",
        "odoo_delete_records",
    ]
    wrong = CliRunner().invoke(command.app, ["policy", AGENT, "--only", "all"])
    assert wrong.exit_code == 2 and "A policy's parts are" in wrong.output


def test_permissions_tools_for_an_agent_are_its_tools_alone(datalayer: None) -> None:
    drawn = CliRunner().invoke(
        command.app, ["tools", "--agent", AGENT, "--server", "odoo"]
    )
    assert drawn.exit_code == 0, drawn.output
    assert "The agent Accountant runs as @acme (organization)." in drawn.output
    assert "odoo: 2 tools (0 allow, 1 ask, 1 deny)" in drawn.output
    assert "Layers (" not in drawn.output and "search_gmail" not in drawn.output
    assert "odoo_search_records" in drawn.output
    assert "odoo_delete_records" not in drawn.output
    assert "1 denied tool not shown: --all lists it." in drawn.output
    everything = CliRunner().invoke(command.app, ["tools", "--agent", AGENT, "--all"])
    assert "odoo_delete_records" in everything.output
    assert "not shown" not in everything.output
    without = CliRunner().invoke(command.app, ["tools", "--all"])
    assert without.exit_code == 2 and "--agent <uid>" in without.output
    found = json.loads(
        CliRunner().invoke(command.app, ["tools", "--agent", AGENT, "--json"]).output
    )
    assert found["counts"] == {"allow": 1, "ask": 3, "deny": 1}
    alone = CliRunner().invoke(command.app, ["tools", "--server", "odoo"])
    assert alone.exit_code == 2 and "--agent <uid>" in alone.output


def test_a_refusal_is_said_in_its_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused() -> Readers:
        raise PolicyRefused("No agent 01NONE of yours.")

    monkeypatch.setattr(policy_view, "readers", refused)
    result = CliRunner().invoke(command.app, ["policy", "01NONE"])
    assert result.exit_code == 1 and "No agent 01NONE of yours." in result.output


class FakeLayers:
    """IAM's layers: what each subject's layer holds, and every write."""

    def __init__(
        self, rules: Optional[Dict[str, Any]] = None, refuse: str = ""
    ) -> None:
        self.rules = dict(rules or {})
        self.refuse = refuse
        self.written: List[Tuple[Subject, Dict[str, Any], int]] = []

    def read(self, subject: Subject) -> Layer:
        return Layer(subject, dict(self.rules), 5 if self.rules else 0)

    def write(
        self, subject: Subject, rules: Mapping[str, Any], *, replaces: int
    ) -> int:
        if self.refuse:
            raise LayersUnavailable(self.refuse, 403)
        self.written.append((subject, dict(rules), replaces))
        return 6


def test_skill_withholds_and_allows_at_a_level(monkeypatch: pytest.MonkeyPatch) -> None:
    layers = FakeLayers({"toolDenylist": ["x"], "skills": {"deny": ["pdf"]}})
    monkeypatch.setattr(command, "_agent_layers", lambda: layers)
    held = CliRunner().invoke(
        command.app,
        ["skill", "github", "withhold", "--level", "agent", "--agent", AGENT],
    )
    assert held.exit_code == 0, held.output
    subject, rules, replaces = layers.written[-1]
    assert (subject.scope, subject.uid, replaces) == ("agent", AGENT, 5)
    # The layer's other rules are kept as they were.
    assert rules == {"toolDenylist": ["x"], "skills": {"deny": ["github", "pdf"]}}
    assert f"github: withheld at the agent level {AGENT} (version 6)" in held.output
    layers.rules = {"skills": {"deny": ["github"]}}
    monkeypatch.setattr(command, "_your_uid", lambda: ME)
    allowed = CliRunner().invoke(command.app, ["skill", "github", "allow"])
    assert allowed.exit_code == 0, allowed.output
    subject, rules, _ = layers.written[-1]
    assert (subject.scope, subject.uid) == ("personal", ME)
    assert rules == {}
    assert command.skills_with({"deny": [], "allow": ["pdf"]}, "github", "allow") == {
        "allow": ["github", "pdf"]
    }
    assert command.skills_with({"allow": ["pdf"]}, "pdf", "withhold") == {
        "deny": ["pdf"],
        "allow": [],
    }
    wrong = CliRunner().invoke(command.app, ["skill", "github", "deny"])
    assert wrong.exit_code == 2 and "withhold or allow" in wrong.output
    unnamed = CliRunner().invoke(
        command.app, ["skill", "github", "withhold", "--level", "agent"]
    )
    assert unnamed.exit_code == 2 and "--agent <uid>" in unnamed.output


def test_guard_requires_disables_and_leaves(monkeypatch: pytest.MonkeyPatch) -> None:
    layers = FakeLayers({"guards": {"disabled": ["sensitive-data-guard"]}})
    monkeypatch.setattr(command, "_agent_layers", lambda: layers)
    required = CliRunner().invoke(
        command.app,
        [
            "guard",
            "sensitive-data-guard",
            "require",
            "--level",
            "organization",
            "--org",
            ORG,
        ],
    )
    assert required.exit_code == 0, required.output
    assert layers.written[-1][1] == {"guards": {"required": ["sensitive-data-guard"]}}
    assert f"required at the organization level {ORG}" in required.output
    left = CliRunner().invoke(
        command.app,
        [
            "guard",
            "sensitive-data-guard",
            "inherit",
            "--level",
            "agent",
            "--agent",
            AGENT,
        ],
    )
    assert left.exit_code == 0 and layers.written[-1][1] == {}
    assert "left to each agent's choice" in left.output
    assert command.guards_with({"required": ["a"]}, "a", "disable") == {
        "disabled": ["a"]
    }
    unknown = CliRunner().invoke(command.app, ["guard", "no-such-guard", "require"])
    assert unknown.exit_code == 2 and "no guard named 'no-such-guard'" in unknown.output
    wrong = CliRunner().invoke(command.app, ["guard", "sensitive-data-guard", "off"])
    assert wrong.exit_code == 2 and "require, disable, inherit" in wrong.output
    assert len(layers.written) == 2


def test_somebody_who_is_not_its_owner_is_told_in_iams_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    layers = FakeLayers(refuse="Only the agent's owner changes its policy")
    monkeypatch.setattr(command, "_agent_layers", lambda: layers)
    for words in (
        ["skill", "github", "withhold"],
        ["guard", "sensitive-data-guard", "disable"],
    ):
        refused = CliRunner().invoke(
            command.app, [*words, "--level", "agent", "--agent", AGENT]
        )
        assert refused.exit_code == 1
        assert (
            "IAM refused: Only the agent's owner changes its policy." in refused.output
        )
    assert layers.written == []


# --- collaborators and channels --------------------------------------------------------

KEPT: Dict[str, Any] = {
    "sharing": {
        "access": {"view": {"userUids": ["01ANN"]}, "execute": {"teamUids": [TEAM]}}
    },
    "collaborators": [
        {"kind": "team", "uid": TEAM, "level": "execute"},
        {"kind": "user", "uid": "01ANN", "level": "view"},
        {"kind": "user", "uid": "01BOB", "level": "execute"},
    ],
    "owners": [{"uid": ME, "type": "user"}],
    "everyone": False,
    "audience": "shared",
    "shared_by_uid": ME,
}


def test_collaborators_say_the_agents_level_and_what_the_session_gives() -> None:
    view = collaborators_of(KEPT, PEOPLE, SESSION)
    # The agent's owner first, said Owner; then its collaborators.
    assert view["owners"] == [
        {"kind": "user", "uid": ME, "name": "@eric", "emoji": "", "role": "owner"}
    ]
    assert view["collaborators"] == [
        {
            "kind": "team",
            "uid": TEAM,
            "name": "@finance",
            "emoji": "",
            "role": "collaborator",
            "level": "execute",
            "session": "execute",
        },
        {
            "kind": "user",
            "uid": "01ANN",
            "name": "01ANN",
            "emoji": "",
            "role": "collaborator",
            "level": "view",
            "session": "view",
        },
        {
            "kind": "user",
            "uid": "01BOB",
            "name": "01BOB",
            "emoji": "",
            "role": "collaborator",
            "level": "execute",
            "session": None,
        },
    ]
    said = plain(draw_collaborators, view)
    assert "Members of the agent (4)" in said
    rows = [line for line in said.splitlines() if line.startswith("| ")]
    # Each led by an emoji: their profile's, else their kind's own.
    assert rows[2].startswith("| 👤 @eric") and "Owner" in rows[2]
    assert rows[3].startswith("| 👥 @finance")
    bob = next(line for line in said.splitlines() if line.startswith("| 👤 01BOB"))
    assert "Collaborator" in bob and "not shared" in bob and "execute" in bob
    # Who is connected now, and from where, under them.
    assert "Connected now: not read (no session)." in said
    present = [
        {
            "uid": ME,
            "handle": "eric",
            "name": "Eric",
            "emoji": "",
            "role": "owner",
            "channels": ["cli", "web"],
            "places": [],
            "since": "2026-01-01T00:00:00+00:00",
        }
    ]
    connected = plain(lambda out, v: draw_collaborators(out, v, present), view)
    assert "Connected now (1)" in connected
    assert "👤 @eric · Owner · cli, web · " in connected
    assert "Connected now: nobody." in plain(
        lambda out, v: draw_collaborators(out, v, []), view
    )
    assert (
        f"Session {SESSION} is shared with team @finance (execute), user 01ANN (view)"
        in said
    )
    assert "adds no layer" in said
    nobody = plain(draw_collaborators, collaborators_of({"everyone": True}))
    assert "open to everyone" in nobody and "has no collaborator" in nobody
    assert "This session is shared with nobody" in nobody


def test_each_member_is_led_by_their_profiles_emoji_else_their_kinds() -> None:
    from agent_runtimes.agents.hosted import People
    from agent_runtimes.sessions.presence import DEFAULT_EMOJI, emoji_of

    assert DEFAULT_EMOJI == {"user": "👤", "team": "👥", "organization": "🏢"}
    assert emoji_of("teamUids", "") == "👥"
    assert emoji_of("organization", None) == "🏢"
    assert emoji_of("user", " 🦊 ") == "🦊"
    people = People(
        uid=ME,
        handle="eric",
        emoji="🦉",
        memberships=(
            {"type": "team", "uid": TEAM, "handle": "finance", "emoji_s": "💶"},
            {"type": "organization", "uid": ORG, "handle": "acme"},
        ),
    )
    kept = {
        **KEPT,
        "collaborators": [
            *KEPT["collaborators"],
            {"kind": "organization", "uid": ORG, "level": "view"},
        ],
    }
    view = collaborators_of(kept, people, SESSION)
    assert view["owners"][0]["emoji"] == "🦉"
    by_uid = {row["uid"]: row["emoji"] for row in view["collaborators"]}
    assert by_uid == {TEAM: "💶", "01ANN": "", "01BOB": "", ORG: ""}
    # Ann is connected: her sign-in says her emoji.
    present = [
        {"uid": "01ANN", "emoji": "🐙", "role": "collaborator", "channels": ["web"]}
    ]
    said = plain(lambda out, v: draw_collaborators(out, v, present), view)
    rows = {
        line.split("|")[1].strip()
        for line in said.splitlines()
        if line.startswith("| ")
    }
    assert {"🦉 @eric", "💶 @finance", "🐙 01ANN", "👤 01BOB", "🏢 @acme"} <= rows


def test_channels_say_each_place_and_how_its_messages_are_known() -> None:
    kept = {
        "channels": [
            {
                "kind": "slack",
                "label": "Slack",
                "place": "channel",
                "sigil": "#",
                "place_id": "C0123ABCD",
                "place_name": "general",
                "declared_by_uid": ME,
            }
        ],
        "may_change": True,
    }
    said = plain(draw_channels, kept, SESSION)
    assert f"Channels of session {SESSION} (1)" in said
    assert "Slack channel #general (C0123ABCD)" in said
    assert "<name> in Slack channel #general" in said
    assert f"agent sessions channels add|rm {SESSION}" in said
    none = plain(draw_channels, {"channels": [], "may_change": False}, SESSION)
    assert f"Session {SESSION} is part of no channel." in none
    assert "declared by the agent's owner and whoever writes in it" in none


def test_read_collaborators_asks_ai_agents_and_says_its_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agent import cloud_sessions

    asked: List[Tuple[str, str]] = []

    async def sharing(token: str, address: str, said: Any = None) -> Dict[str, Any]:
        asked.append((token, address))
        if address.endswith("NOTYOURS"):
            raise cloud_sessions.CloudSessionsRefused("No session is at that address.")
        return dict(KEPT)

    monkeypatch.setattr(cloud_sessions, "session_sharing", sharing)
    monkeypatch.setattr(policy_view, "_people", lambda token: PEOPLE)
    view = policy_view.read_collaborators("token", SESSION)
    assert asked == [("token", SESSION)] and len(view["collaborators"]) == 3
    with pytest.raises(PolicyRefused, match="No session is at that address."):
        policy_view.read_collaborators("token", f"{AGENT}:NOTYOURS")


def test_read_channels_asks_ai_agents_and_says_its_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agent import cloud_sessions
    from agent_runtimes.commands import session_channels

    async def channels(token: str, address: str, **changes: Any) -> Dict[str, Any]:
        assert not changes
        if token != "token":
            raise cloud_sessions.CloudSessionsRefused("Sign in.")
        return {"channels": [], "may_change": False}

    monkeypatch.setattr(session_channels, "session_channels", channels)
    assert policy_view.read_channels("token", SESSION)["channels"] == []
    with pytest.raises(PolicyRefused, match="Sign in."):
        policy_view.read_channels("", SESSION)


def test_a_line_of_a_session_is_answered_and_never_posted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: List[Any] = []

    def read_collaborators(token: str, address: str) -> Dict[str, Any]:
        asked.append(("collaborators", address))
        return collaborators_of(KEPT, PEOPLE, address)

    def read_channels(token: str, address: str) -> Dict[str, Any]:
        asked.append(("channels", address))
        return {"channels": [], "may_change": False}

    monkeypatch.setattr(policy_view, "read_collaborators", read_collaborators)
    monkeypatch.setattr(policy_view, "read_channels", read_channels)
    monkeypatch.setattr(policy_view, "readers", lambda: stubs())
    out = Console(file=io.StringIO(), force_terminal=False, width=200)
    assert session_command(out, "hello there", SESSION, "token") is False
    assert session_command(out, "/collaborators", SESSION, "token") is True
    assert session_command(out, "/channels", SESSION, "token") is True
    assert session_command(out, "/policy tools odoo", SESSION.lower(), "token") is True
    assert session_command(out, "/policy everything", SESSION, "token") is True
    assert session_command(out, "/nothing", SESSION, "token") is True
    said = out.file.getvalue()
    assert session_command(out, "/who", SESSION, "token", present=lambda: []) is True
    said = out.file.getvalue()
    assert asked == [("collaborators", SESSION), ("channels", SESSION)]
    assert "Members of the agent (4)" in said
    assert "Connected now: not read (its live messages are not followed here)." in said
    assert "Connected now: nobody." in said
    assert "is part of no channel" in said
    assert f"Session: {SESSION}" in said
    assert "Gateway tools matching “odoo”: 2" in said
    assert "one part is one of layers" in said
    assert "Unknown command: /nothing" in said and "/policy:" in said


def test_policy_rules_at_a_joined_session_adds_the_sessions_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.commands.policy_rules import RulesRefused

    monkeypatch.setattr(policy_view, "readers", lambda: stubs())
    said = {
        "policies": [],
        "session_rules": [
            {"name": "deny delete", "decision": "deny", "classes": ["delete"]}
        ],
        "unavailable": None,
    }
    monkeypatch.setattr(policy_view, "_session_rules", lambda token, address: said)
    out = Console(file=io.StringIO(), force_terminal=False, width=200)
    assert session_command(out, "/policy rules", SESSION, "token") is True
    assert "This session's rules (1)" in out.file.getvalue()
    assert "deny delete" in out.file.getvalue()

    def refused(token: str, address: str) -> Any:
        raise RulesRefused("This session is not running.")

    monkeypatch.setattr(policy_view, "_session_rules", refused)
    out = Console(file=io.StringIO(), force_terminal=False, width=200)
    assert session_command(out, "/policy", SESSION, "token") is True
    assert "This session's rules: not read (This session is not running.)" in (
        out.file.getvalue()
    )
    # The denied tools: counted by /policy, listed by /policy all; /policy ends by saying so.
    assert out.file.getvalue().rstrip().endswith("/policy all to show more details")
    assert "odoo_delete_records" not in out.file.getvalue()
    assert "1 denied tool not shown: /policy all lists it." in out.file.getvalue()
    everything = Console(file=io.StringIO(), force_terminal=False, width=200)
    assert session_command(everything, "/policy all", SESSION, "token") is True
    assert "odoo_delete_records" in everything.file.getvalue()
    assert "not shown" not in everything.file.getvalue()
    assert "to show more details" not in everything.file.getvalue()
    assert "/policy-all" not in policy_view.SESSION_LINES


def test_the_tools_say_where_they_were_decided_and_a_rule_on_one_class_reads() -> None:
    spec = {
        "rules": [{"action": "Send", "applies_to": "send", "behaviour": "if_asked"}]
    }
    view = policy_of(AGENT, read=stubs(spec=spec))
    assert view["rules"] == [
        {"action": "Send", "appliesTo": ["send"], "behaviour": "if_asked"}
    ]
    drawn = plain(policy_view.draw_tools, view["tools"])
    assert "Decided here from the layers; the gateway decides at call time." in drawn
