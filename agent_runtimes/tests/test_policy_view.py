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
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Tuple

import pytest
from agent_shield.saas.layers import Layer, LayersUnavailable, Subject
from rich.console import Console
from typer.testing import CliRunner

from agent_runtimes.agents.hosted import People
from agent_runtimes.commands import permissions as command
from agent_runtimes.commands import policy_model, policy_view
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

INVENTORY: Dict[str, Any] = {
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

#: What waits on the person: one call of this agent, one of another.
WAITING = [
    {"status": "pending", "agent_id": "x", "tool_args": {"_agentspec_uid": AGENT}},
    {"status": "pending", "agent_id": "01OTHER", "tool_args": {}},
]

SPEC = {
    "rules": [
        {"action": "Send a message", "applies_to": ["send"], "behaviour": "ask_first"}
    ]
}


def stubs(
    agent: Mapping[str, Any] = ORG_AGENT,
    layers: Optional[Mapping[Tuple[str, str], Any]] = None,
    spec: Any = SPEC,
    asked: Optional[List[str]] = None,
) -> Readers:
    kept = dict(LAYERS if layers is None else layers)

    def noted(what: str, answer: Any) -> Any:
        if asked is not None:
            asked.append(what)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return Readers(
        agent=lambda uid: noted("agent", dict(agent)),
        definition=lambda uid: noted(
            "definition",
            spec if isinstance(spec, Exception) else {"spec": dict(spec), "state": {}},
        ),
        people=lambda: noted("people", PEOPLE),
        layer=lambda scope, uid: noted(
            f"{scope}/{uid}", kept.get((scope, uid), ({}, 0, ""))
        ),
        inventory=lambda: noted("inventory", INVENTORY),
        spaces=lambda: noted("spaces", {}),
        approvals=lambda uid: noted("approvals", []),
        waiting=lambda: noted("waiting", WAITING),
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


def test_each_tool_is_decided_by_the_levels_the_allowed_first() -> None:
    view = policy_of(AGENT, session=SESSION, part="tools", read=stubs())
    tools = {row["tool"]: row for row in view["tools"]}
    assert tools["search_gmail"]["decision"] == "allow"
    assert tools["search_gmail"]["level"] == "platform"
    assert (tools["send_gmail"]["decision"], tools["send_gmail"]["level"]) == (
        "ask",
        "its own policy",
    )
    assert (tools["delete_gmail"]["decision"], tools["delete_gmail"]["rule"]) == (
        "ask",
        "approvalPolicy.destructiveHint",
    )
    assert tools["delete_gmail"]["level"] == "acme (organization)"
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
    assert view["runsAs"]["says"] == "acme (organization)"


def test_a_part_reads_only_what_it_needs_and_each_level_once() -> None:
    def read(part: str) -> List[str]:
        asked: List[str] = []
        policy_of(AGENT, part=part, read=stubs(asked=asked))
        return sorted(asked)

    levels = [f"agent/{AGENT}", f"organization/{ORG}"]
    # At a glance: neither the gateway's tools nor what was approved in advance.
    assert read("") == sorted(["agent", "definition", *levels])
    assert read("permissions") == ["agent", "definition"]
    assert read("rules") == ["agent", "approvals", "definition", "waiting"]
    assert read("levels") == read("skills") == read("guards") == ["agent", *levels]
    # Whoever asks narrows the tools: their levels too, each once.
    assert read("tools") == sorted(
        ["agent", "people", "inventory", *levels, f"personal/{ME}", f"team/{TEAM}"]
    )


def test_what_is_read_at_once_waits_for_nothing() -> None:
    import threading

    # Three readings that each wait for the two others: one after the other, they never end.
    together = threading.Barrier(3, timeout=5)
    read = stubs()

    def at_once(reader: Any) -> Any:
        def reading(*args: Any) -> Any:
            together.wait()
            return reader(*args)

        return reading

    def layer(scope: str, uid: str) -> Any:
        return at_once(read.layer)(scope, uid) if scope == "agent" else ({}, 0, "")

    view = policy_of(
        AGENT,
        read=replace(
            read,
            agent=at_once(read.agent),
            definition=at_once(read.definition),
            layer=layer,
        ),
    )
    assert view["agent"]["name"] == "Accountant"


@pytest.mark.parametrize(
    "source, parts, says",
    [
        ("inventory", ["tools"], "Tools could not be read. It is down."),
        ("people", ["tools"], "Your teams could not be read, and their levels"),
        ("layer", ["levels", "tools", "skills", "guards"], "Guards could not be read."),
    ],
)
def test_a_part_not_read_is_said_and_the_others_are_shown(
    source: str, parts: List[str], says: str
) -> None:
    def down(*_: Any) -> Any:
        raise PolicyRefused("It is down.")

    read = replace(stubs(), **{source: down})
    view = policy_of(AGENT, part="all", read=read)
    assert {name for name in policy_view.PARTS if name in view["unread"]} == set(parts)
    assert ("memberships" in view["unread"]) == (source == "people")
    assert not set(parts) & set(view)
    said = plain(draw_policy, view, whole=True)
    assert says in said and "It is down." in said
    assert "Tools: none" not in said and "allowed, " not in said
    assert "Send a message" in said
    if source != "layer":
        assert "github: denied by" in said
    # One part alone that was not read is refused, with why.
    for part in parts:
        with pytest.raises(PolicyRefused, match="It is down"):
            policy_of(AGENT, part=part, read=read)


def test_a_space_whose_name_is_not_read_leaves_the_rest() -> None:
    def down() -> Any:
        raise PolicyRefused("Spaces refused: later")

    spec = {**SPEC, "permissions": {"spaces": [{"space": "s-1", "access": "read"}]}}
    view = policy_of(AGENT, part="all", read=replace(stubs(spec=spec), spaces=down))
    said = plain(draw_policy, view, whole=True)
    assert "The names of its Spaces could not be read. Spaces refused: later" in said
    assert "s-1" in said


def test_skills_and_guards_are_said_with_their_level() -> None:
    view = policy_of(AGENT, part="all", read=stubs())
    assert view["skills"]["denied"] == {"github": [f"the organization {ORG}"]}
    assert view["guards"]["required"] == {
        "sensitive-data-guard": [f"the organization {ORG}"]
    }
    said = plain(draw_policy, view, part="skills")
    assert f"  github: denied by the organization {ORG}" in said
    said = plain(draw_policy, view, part="guards")
    assert f"  sensitive-data-guard: required by the organization {ORG}" in said


def test_whoever_asks_narrows_tools_but_not_skills_or_guards() -> None:
    layers = dict(LAYERS)
    layers[("personal", ME)] = (
        {"toolDenylist": ["search_gmail"], "skills": {"deny": ["pdf"]}},
        4,
        "",
    )
    view = policy_of(AGENT, part="all", read=stubs(layers=layers))
    tools = {row["tool"]: row for row in view["tools"]}
    assert (tools["search_gmail"]["decision"], tools["search_gmail"]["level"]) == (
        "deny",
        "You",
    )
    assert "pdf" not in view["skills"]["denied"]
    # The levels shown are the agent's, as the Studio shows them: not those of whoever asks.
    assert [level["scope"] for level in view["levels"]] == ["organization", "agent"]


def test_a_level_and_rules_not_yours_to_read_are_said_as_the_studio_says_them() -> None:
    layers = dict(LAYERS)
    layers[("organization", ORG)] = (None, 0, "only its members read it")
    view = policy_of(
        AGENT, read=stubs(layers=layers, spec=PolicyRefused("Only its owner reads it."))
    )
    assert view["levels"][0]["state"] == "hidden" and "rules" not in view
    said = plain(draw_policy, view)
    assert (
        "Not shown" in said and "It applies too, and only its owner reads it." in said
    )
    assert "A level you cannot read applies too: it may only tighten this." in said
    assert "Rules could not be read. Only its owner reads it." in said
    assert "Its rules could not be read, so this is not the whole picture." in said
    assert "Decided by a level you cannot read and its own policy." in said
    # A part that cannot be read is refused in the same sentence.
    with pytest.raises(PolicyRefused, match="Only its owner reads it."):
        policy_of(
            AGENT,
            part="rules",
            read=stubs(spec=PolicyRefused("Only its owner reads it.")),
        )


def test_a_policy_is_drawn_at_a_glance_in_the_order_of_the_studio() -> None:
    said = plain(draw_policy, policy_of(AGENT, session=SESSION, read=stubs()))
    lines = [line.rstrip() for line in said.splitlines()]
    assert lines[:3] == [
        f"Policy of Accountant  {AGENT}",
        "Runs as acme (organization)",
        f"Session {SESSION}",
    ]
    assert lines[4].startswith("Accountant asks you first to send a message")
    order = [
        lines.index(heading)
        for heading in (
            "What it does",
            "  Asks you first  It waits for your yes to:",
            "  Never does it  It leaves these to you, and will never:",
            "Permissions  What it reaches",
            "Policy in force  Who decided",
            "  Each level only tightens the one before.",
            "Rules  Action by action",
        )
    ]
    assert order == sorted(order)
    assert "    · Send a message" in lines
    assert "    · Use 1 tool that is switched off (set by acme (organization))" in lines
    assert "  Every rule, as it is written (1): /policy rules" in lines
    assert "Change it: /policy help, or in the Studio:" in lines
    assert f"https://datalayer.ai/studio/agents/{AGENT}?tab=govern&part=policy" in lines
    assert lines[-1] == "/policy all to show more details"
    assert "\x1b[" not in said


def test_somebody_who_does_not_own_it_sees_what_applies_and_changes_nothing() -> None:
    agent = {**ORG_AGENT, "access": "execute"}
    said = plain(draw_policy, policy_of(AGENT, read=stubs(agent)))
    assert (
        "Only the owner of Accountant changes its policy. You see what applies." in said
    )
    assert "Change it:" not in said and "Shield:" not in said
    permissions = plain(
        draw_policy,
        policy_of(AGENT, part="permissions", read=stubs(agent)),
        part="permissions",
    )
    assert "Take one away" not in permissions


def test_who_may_update_it_is_offered_what_the_servers_take_from_them() -> None:
    spec = {
        **SPEC,
        "mcp_servers": [
            {"server": "odoo:0.0.1", "access": "read", "as": "user", "lent": True},
            "google-workspace:0.0.1",
        ],
    }
    view = policy_of(
        AGENT, part="all", read=stubs({**ORG_AGENT, "access": "update"}, spec=spec)
    )
    said = plain(draw_policy, view, whole=True)
    assert "You may update Accountant: its rules and its permissions are yours" in said
    assert "Take one away" in said and "Change one" in said and "Change it:" in said
    # Numbered is what may be removed: not the connection its owner lends.
    assert "  ·  Reads each person’s own Odoo" in said
    assert "  2  Reads your Google Workspace" in said
    assert "Only the owner of" not in said


def test_a_persons_agent_is_run_as_its_owner_to_whoever_it_is_shared_with() -> None:
    agent = {
        "uid": AGENT,
        "name": "Mail",
        "access": "execute",
        "launch": {"billing_entity": {"type": "user", "uid": "01ANN"}},
    }
    level = policy_of(AGENT, part="levels", read=stubs(agent))["levels"][0]
    assert (level["label"], level["name"]) == ("Person", "Its owner")
    own = policy_of(AGENT, part="levels", read=stubs({**agent, "access": "owner"}))
    assert (own["levels"][0]["label"], own["levels"][0]["name"]) == ("You", "You")


def test_no_policy_at_any_level_is_said_once() -> None:
    said = plain(draw_policy, policy_of(AGENT, read=stubs(layers={}, spec={})))
    assert "No policy is defined: nothing is narrowed at any level." in said
    assert "No rule of its own. With no rule on an action: reading is done" in said
    assert "What always stays with you: /policy rules" in said


def test_a_policy_is_drawn_whole_and_as_tables_in_a_terminal() -> None:
    out = Console(file=io.StringIO(), force_terminal=True, width=160)
    draw_policy(out, policy_of(AGENT, part="all", read=stubs()), whole=True)
    said = out.file.getvalue()
    assert "| ---" not in said and "\x1b[" in said
    assert "odoo_delete_records" in said and "Policy of Accountant" in said
    assert "to show more details" not in said


@pytest.mark.parametrize("width", [80, 120])
def test_nothing_drawn_is_wider_than_the_terminal_but_a_link(width: int) -> None:
    out = Console(
        file=io.StringIO(), force_terminal=True, width=width, color_system=None
    )
    draw_policy(out, policy_of(AGENT, part="all", read=stubs()), whole=True)
    draw_policy(out, policy_of(AGENT, read=stubs()))
    wide = [
        line
        for line in out.file.getvalue().splitlines()
        if len(line.rstrip()) > width and not line.startswith("https://")
    ]
    assert wide == []


def test_the_tools_not_offered_are_counted_and_listed_only_when_asked_for() -> None:
    view = policy_of(AGENT, part="tools", read=stubs())
    said = plain(draw_policy, view, part="tools")
    lines = said.splitlines()
    # Counted, whole, in every heading.
    assert "Tools: 5 (1 allowed, 3 asked first, 1 not offered)" in lines
    assert "odoo: 2 tools (0 allowed, 1 asked first, 1 not offered)" in lines
    # Not listed: the allowed and the asked about are.
    assert "odoo_delete_records" not in said
    row = next(line for line in lines if line.startswith("| odoo_search_records"))
    assert "platform (definitionChanged)" in row and "changed since approved" in row
    assert "agent permissions approve <tool>" in said
    assert "  1 tool not offered: /policy all tools lists it." in lines
    assert "Decided here from the levels; the gateway decides at call time." in said
    # Asked for: every tool, and no line about what is not shown.
    everything = plain(draw_policy, view, part="tools", whole=True)
    row = next(
        line
        for line in everything.splitlines()
        if line.startswith("| odoo_delete_records")
    )
    assert "| Not offered" in row and "acme (organization) (toolDenylist)" in row
    assert "lists it" not in everything


def test_a_server_with_no_tool_offered_keeps_its_heading() -> None:
    view = policy_of(AGENT, part="tools", read=stubs())
    tools = [dict(row) for row in view["tools"]]
    allowed = [row for row in tools if row["decision"] != "deny"]
    assert "lists" not in plain(policy_view.draw_tools, allowed)
    for row in tools:
        if row["server"] == "odoo":
            row["decision"] = "deny"
    lines = plain(policy_view.draw_tools, tools).splitlines()
    heading = lines.index("odoo: 2 tools (0 allowed, 0 asked first, 2 not offered)")
    # Its heading alone: no table under it, the line about the others next.
    assert lines[heading + 1] == "  2 tools not offered: /policy all tools lists them."
    assert not any(line.startswith("| odoo_") for line in lines)


def test_one_server_or_a_part_of_a_name() -> None:
    view = policy_of(AGENT, part="tools", read=stubs())
    tools = plain(draw_policy, view, part="tools", only="odoo")
    assert "Tools matching “odoo”: 2 (0 allowed, 1 asked first, 1 not offered)" in tools
    assert "google-workspace" not in tools
    assert [row["tool"] for row in narrowed(view["tools"], "gmail")] == [
        "search_gmail",
        "delete_gmail",
        "send_gmail",
    ]
    assert "Tools matching “nothing”: none" in plain(
        draw_policy, view, part="tools", only="nothing"
    )


# --- the verbs -----------------------------------------------------------------------


@pytest.fixture
def datalayer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(policy_view, "readers", lambda: stubs())


def test_permissions_policy_draws_it_and_says_it_as_json(datalayer: None) -> None:
    def ran(*words: str) -> str:
        result = CliRunner().invoke(command.app, ["policy", AGENT.lower(), *words])
        assert result.exit_code == 0, result.output
        return result.output

    drawn = ran()
    assert f"Policy of Accountant  {AGENT}" in drawn
    # What is typed for the rest is the command's own.
    assert f"agent permissions policy {AGENT} all to show more details" in drawn
    assert "Tools:" not in drawn
    assert "odoo_delete_records" not in ran("tools")
    assert "odoo_delete_records" in ran("all", "tools")
    found = json.loads(ran("all", "--json"))
    assert found["agent"] == {"uid": AGENT, "name": "Accountant", "access": "owner"}
    assert found["counts"] == {"allow": 1, "ask": 3, "deny": 1}
    # As JSON every tool is said, those not offered too.
    assert "odoo_delete_records" in [row["tool"] for row in found["tools"]]
    assert all("rules" not in level for level in found["levels"])
    one = json.loads(ran("tools", "odoo", "--json"))
    assert [row["tool"] for row in one["tools"]] == [
        "odoo_search_records",
        "odoo_delete_records",
    ]
    wrong = CliRunner().invoke(command.app, ["policy", AGENT, "everything"])
    assert wrong.exit_code == 2 and "A policy's parts are" in wrong.output


def test_permissions_tools_for_an_agent_are_its_tools_alone(datalayer: None) -> None:
    drawn = CliRunner().invoke(
        command.app, ["tools", "--agent", AGENT, "--server", "odoo"]
    )
    assert drawn.exit_code == 0, drawn.output
    assert "The agent Accountant runs as acme (organization)." in drawn.output
    assert "odoo: 2 tools (0 allowed, 1 asked first, 1 not offered)" in drawn.output
    assert "search_gmail" not in drawn.output
    assert "odoo_search_records" in drawn.output
    assert "odoo_delete_records" not in drawn.output
    assert "1 tool not offered: --all lists it." in drawn.output
    everything = CliRunner().invoke(command.app, ["tools", "--agent", AGENT, "--all"])
    assert "odoo_delete_records" in everything.output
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
    assert f"Session {SESSION}" in said
    assert "Tools matching “odoo”: 2" in said
    assert "A policy's parts are permissions, levels, rules" in said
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
    assert session_command(out, "/policy rules", SESSION, "token") is True
    assert "This session's rules: not read (This session is not running.)" in (
        out.file.getvalue()
    )
    # At a glance the session's rules are named, not read.
    glance = Console(file=io.StringIO(), force_terminal=False, width=200)
    assert session_command(glance, "/policy", SESSION, "token") is True
    said_at_a_glance = glance.file.getvalue()
    assert "This session's rules" not in said_at_a_glance
    assert "The rules of this session too: /policy rules" in said_at_a_glance
    assert said_at_a_glance.rstrip().endswith("/policy all to show more details")
    everything = Console(file=io.StringIO(), force_terminal=False, width=200)
    assert session_command(everything, "/policy all", SESSION, "token") is True
    assert "odoo_delete_records" in everything.file.getvalue()
    assert "to show more details" not in everything.file.getvalue()


def test_a_rule_on_one_class_reads() -> None:
    spec = {
        "rules": [{"action": "Send", "applies_to": "send", "behaviour": "if_asked"}]
    }
    view = policy_of(AGENT, part="rules", read=stubs(spec=spec))
    assert view["rules"][0]["appliesTo"] == ["send"]
    assert view["rules"][0]["says"] == "Do it if I asked"


def test_under_the_rules_what_is_approved_in_advance_and_what_waits_now() -> None:
    view = policy_of(AGENT, part="rules", read=stubs())
    assert view["waiting"] == 1
    said = plain(draw_policy, view, part="rules")
    assert "The strictest word wins" in said and "Always with you" in said
    assert "None of its rules says Do it if I asked" in said
    assert "1 action waits for a yes now." in said
    unread = replace(
        stubs(), waiting=lambda: (_ for _ in ()).throw(PolicyRefused("Not now."))
    )
    said = plain(draw_policy, policy_of(AGENT, part="rules", read=unread), part="rules")
    assert "What waits now could not be read. Not now." in said
    assert "Every rule, as it is written (1)" in said


def test_the_recorded_changes_of_its_permissions_stand_under_them() -> None:
    changes = [
        {
            "at": f"2026-01-0{day}T10:00:00Z",
            "by": "ann",
            "removed": [f"Line {day}"],
            "added": [],
        }
        for day in range(1, 8)
    ]
    read = replace(
        stubs(),
        definition=lambda uid: {"spec": SPEC, "state": {"permissionChanges": changes}},
    )
    said = plain(
        draw_policy, policy_of(AGENT, part="permissions", read=read), part="permissions"
    )
    assert "2026-01-07 10:00, ann: removed “Line 7”." in said
    # The five newest, as the Studio shows them.
    assert "Line 3" in said and "Line 2" not in said
    assert "Nobody has changed what it may reach yet" in plain(
        draw_policy,
        policy_of(AGENT, part="permissions", read=stubs()),
        part="permissions",
    )


def test_every_part_of_a_level_that_narrows_is_said_of_it() -> None:
    from agent_shield.policy.tools import DESTRUCTIVE_SENTINEL
    from agent_shield.saas.layers import NUMBER_CAPS, RULE_SAYS, WHOLE_CAPS

    assert policy_model.DESTROYING == DESTRUCTIVE_SENTINEL
    assert {*policy_model.CAP_WORDS, "maxCreditsPerDay"} == {*WHOLE_CAPS, *NUMBER_CAPS}
    said = {
        *policy_model.CAP_WORDS,
        *policy_model.ALSO_IN_RULES,
        "maxCreditsPerDay",
        "toolDenylist",
        "toolAllowlist",
        "approvalPolicy",
        "shield",
        "connectionSettings",
    }
    # Signing in without the consent page narrows nothing.
    assert set(RULE_SAYS) - said == {"ssoAdmitsWithoutConsent"}
    for rules, facts in (
        ({"approvalPolicy": {"a": "ask", "b": "allow"}}, ["1 tool asked first"]),
        (
            {"toolDenylist": ["a"], "approvalPolicy": {"a": "ask"}},
            ["1 tool denied"],
        ),
        ({"maxCallsPerMinute": 60}, ["60 tool calls a minute"]),
        ({"shield": {"mcp": {"allow": ["odoo"]}}}, ["only 1 MCP server"]),
        ({"shield": {"harnesses": {"admit": ["codex"]}}}, ["1 native agent admitted"]),
        ({"skills": {"deny": [], "allow": []}}, ["also sets skills"]),
        ({"guards": {"required": []}, "shield": {"rules": []}}, []),
    ):
        assert policy_model.level_facts(rules) == facts
