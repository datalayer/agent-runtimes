# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What `/policy` changes: each change worked out, said before and after, and
saved over what it read. Nothing is called: Datalayer is a set of stubs.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Tuple

import pytest
import yaml
from agent_shield.saas.layers import Layer, LayersUnavailable
from typer.testing import CliRunner

from agent_runtimes.commands import permissions as command
from agent_runtimes.commands import policy_changes, policy_grants, policy_rules
from agent_runtimes.commands.policy_changes import (
    CONFLICT,
    SAVED,
    Change,
    asked_of,
    planned,
    with_company,
    with_shield,
    with_tool_choice,
)
from agent_runtimes.commands.policy_view import PolicyRefused, Readers
from agent_runtimes.tests.test_policy_rules import AGENT as DESK
from agent_runtimes.tests.test_policy_rules import SOURCE, Platform, ready, store_of
from agent_runtimes.tests.test_policy_view import (
    AGENT,
    INVENTORY,
    LAYERS,
    ORG,
    ORG_AGENT,
    stubs,
)

Level = Optional[Dict[str, Any]]


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> List[Tuple[str, Dict[str, Any], int]]:
    kept: List[Tuple[str, Dict[str, Any], int]] = []

    def write(uid: str, rules: Mapping[str, Any], version: int) -> int:
        kept.append((uid, dict(rules), version))
        return version + 1

    monkeypatch.setattr(policy_changes, "write_level", write)
    return kept


def reading(
    own: Level = None,
    above: Level = None,
    asked: Optional[List[str]] = None,
    **agent: Any,
) -> Readers:
    return stubs(
        {**ORG_AGENT, **agent},
        layers={
            ("organization", ORG): (above or {}, 7 if above else 0, ""),
            ("agent", AGENT): (own or {}, 3 if own else 0, ""),
        },
        asked=asked,
    )


def change(words: str, read: Readers) -> Change:
    return planned(AGENT, asked_of(words).change, read)


def refused(words: str, read: Readers) -> str:
    with pytest.raises(PolicyRefused) as said:
        change(words, read)
    return str(said.value)


# --- what is typed ---------------------------------------------------------------------


def test_what_follows_policy_is_a_part_a_change_or_the_help() -> None:
    assert asked_of("").part == "" and not asked_of("").whole
    assert asked_of("all").whole
    assert (asked_of("all tools odoo").part, asked_of("all tools odoo").only) == (
        "tools",
        "odoo",
    )
    assert asked_of("help").help
    limit = asked_of("limit spend 10 20 --yes")
    assert limit.change == ("limit", "spend", "10", "20") and limit.yes
    with pytest.raises(PolicyRefused, match="A policy's parts are"):
        asked_of("everything")
    with pytest.raises(PolicyRefused, match="takes nothing else"):
        asked_of("rules send")
    with pytest.raises(PolicyRefused, match="A quote is not closed"):
        asked_of("rule send ask --words don't")


@pytest.mark.parametrize(
    "words, says",
    [
        ("remove", "/policy remove <number>"),
        ("tool send_gmail maybe", "/policy tool <tool> allow|ask|deny"),
        ("only perhaps", "/policy only on|off"),
        ("company", "/policy company"),
        ("company 0", "A company id is a positive number."),
        (f"company {'a' * 129}", "A company name is 128 characters at most."),
        ("shield ask send", "The rule has no name"),
        ("shield ask publish --name A", "not 'publish'"),
        ("shield ask send --name A --where there", "applies nowhere"),
        ("shield ask send --name A --until x", "--until is not an option here"),
        (
            "limit spend 10",
            "Credits spent in a session needs a soft and a hard threshold, whole numbers",
        ),
        (
            "limit tool_calls 9 3",
            "Calls in a session: the hard threshold (3) is below the soft one (9)",
        ),
        ("limit sleep 1 2", "A limit is one of"),
        ("credentials mine", "/policy credentials"),
        ("rule cook ask", "A rule is one of its own by its number, or on send"),
        ("rule gmail.send_message ask", "agent permissions rules set"),
        ("approve send --until tomorrow --words x", "--until YYYY-MM-DD"),
    ],
)
def test_what_cannot_be_is_refused_before_anything_is_read(
    words: str, says: str
) -> None:
    asked: List[str] = []
    assert says in refused(words, reading(asked=asked))
    assert asked == []


# --- its own policy --------------------------------------------------------------------


def test_a_tool_is_changed_over_the_version_read(
    written: List[Any],
) -> None:
    asked: List[str] = []
    made = change("tool send_gmail ask", reading({"maxCallsPerMinute": 5}, asked=asked))
    assert made.says == "send_gmail: Allow → Ask first"
    assert made.kept == (
        "The policy of Accountant alone, saved on its own: in force on its next request."
    )
    # Each level once, and nothing is written until it is saved.
    assert sorted(asked) == sorted(
        ["agent", "inventory", f"agent/{AGENT}", f"organization/{ORG}"]
    )
    assert written == []
    assert made.save() == SAVED
    assert written == [
        (AGENT, {"maxCallsPerMinute": 5, "approvalPolicy": {"send_gmail": "ask"}}, 3)
    ]


def test_a_level_above_is_tightened_never_loosened() -> None:
    above = {
        "toolDenylist": ["odoo_delete_records"],
        "approvalPolicy": {"send_gmail": "ask"},
    }
    assert refused("tool send_gmail allow", reading(above=above)) == (
        "send_gmail: Asked first by acme (organization). "
        "A level above can be tightened here, never loosened."
    )
    assert "Not offered by acme (organization)" in refused(
        "tool odoo_delete_records ask", reading(above=above)
    )
    assert change("tool send_gmail deny", reading(above=above)).says.endswith(
        "→ Not offered"
    )


def test_a_tool_nobody_reaches_and_one_that_says_so_already() -> None:
    assert "You reach no tool 'cook' at the gateway" in refused(
        "tool cook ask", reading()
    )
    assert refused("tool send_gmail allow", reading()) == (
        "Nothing to change: send_gmail: Allow already."
    )


def test_a_tools_word_is_written_as_the_studio_writes_it() -> None:
    listed = {"toolAllowlist": ["a", "b"]}
    assert with_tool_choice(listed, "b", "deny") == {"toolAllowlist": ["a"]}
    assert with_tool_choice(listed, "c", "ask") == {
        "toolAllowlist": ["a", "b", "c"],
        "approvalPolicy": {"c": "ask"},
    }
    # *Allow* is no word at all, unless the level asks before every tool that destroys.
    asked = {"approvalPolicy": {"a": "ask"}}
    assert with_tool_choice(asked, "a", "allow") == {}
    destroying = {"approvalPolicy": {"destructiveHint": "ask"}}
    allowed = with_tool_choice(destroying, "a", "allow", destructive=True)
    assert allowed["approvalPolicy"]["a"] != "ask"


def test_only_these_tools_lists_what_is_offered_now(written: List[Any]) -> None:
    above = {"toolDenylist": ["odoo_delete_records"]}
    made = change("only on", reading({"toolDenylist": ["delete_gmail"]}, above))
    assert "Off → On, with the 3 tools offered now" in made.says
    made.save()
    assert written[0][1]["toolAllowlist"] == [
        "odoo_search_records",
        "search_gmail",
        "send_gmail",
    ]
    assert refused("only off", reading()) == (
        "Nothing to change: Only these tools: Off already."
    )
    assert refused(
        "tool search_gmail deny", reading({"toolAllowlist": ["search_gmail"]})
    ) == ("Only these tools is on and no tool is offered: allow one, or turn it off.")


def test_an_empty_list_restricts_nothing_in_any_edit(written: List[Any]) -> None:
    empty: Dict[str, Any] = {"toolAllowlist": [], "maxCallsPerMinute": 5}
    assert policy_changes.tool_choice(empty, "send_gmail") == "allow"
    assert with_tool_choice(empty, "send_gmail", "deny")["toolDenylist"] == [
        "send_gmail"
    ]
    assert with_tool_choice(empty, "send_gmail", "ask") == {
        **empty,
        "approvalPolicy": {"send_gmail": "ask"},
    }
    assert change("tool send_gmail ask", reading(empty)).says == (
        "send_gmail: Allow → Ask first"
    )
    assert refused("tool send_gmail allow", reading(empty)) == (
        "Nothing to change: send_gmail: Allow already."
    )
    assert refused("only off", reading(empty)) == (
        "Nothing to change: Only these tools: Off already."
    )
    made = change("only on", reading(empty))
    assert "Off → On, with the 5 tools offered now" in made.says
    made.save()
    assert len(written[0][1]["toolAllowlist"]) == 5
    # No tool offered: on would leave the list empty, and every tool offered.
    nothing = {"toolDenylist": [item["name"] for item in INVENTORY["items"]]}
    for own in ({}, empty):
        assert refused("only on", reading(own, nothing)) == policy_changes.TOOLS_EMPTY


def test_only_on_waits_for_every_tool_to_be_listed() -> None:
    read = replace(
        reading(), inventory=lambda: {**INVENTORY, "sourcesError": "odoo is down"}
    )
    assert "Not every tool could be listed (odoo is down)" in refused("only on", read)


@pytest.mark.parametrize("words", ["tool send_gmail ask", "only on"])
def test_an_edit_that_needs_the_tools_is_refused_when_they_are_not_read(
    words: str, written: List[Any]
) -> None:
    def unread() -> Any:
        raise PolicyRefused("Agent Server refused (503): later")

    assert refused(words, replace(reading(), inventory=unread)) == (
        "Agent Server refused (503): later"
    )
    assert written == []


def test_its_company_is_the_one_above_or_none(written: List[Any]) -> None:
    above = {"connectionSettings": {"odoo": {"company": "Acme NV"}}}
    assert refused("company Other", reading(above=above)) == (
        "This level names another company than Acme NV, set by acme (organization): "
        "name the same one, or none."
    )
    made = change("company 3", reading({"maxCallsPerMinute": 5}))
    assert made.says == "Odoo company: Not set → id 3"
    made.save()
    assert written[0][1]["connectionSettings"] == {"odoo": {"company": 3}}
    other = {
        "connectionSettings": {"odoo": {"company": 3, "lang": "fr"}, "x": {"y": 1}}
    }
    assert with_company(other, None) == {
        "connectionSettings": {"x": {"y": 1}, "odoo": {"lang": "fr"}}
    }


def test_the_shields_document_keeps_what_is_not_changed(written: List[Any]) -> None:
    own: Dict[str, Any] = {
        "shield": {
            "scope": "session",
            "authorize": ["buy"],
            "expires": "2030-01-01",
            "dogwood": {"rules": ["…"]},
            "rules": [{"name": "A", "decision": "ask", "classes": ["send"]}],
        }
    }
    made = change(
        "shield deny delete,write --name 'No loss' --where outside --path /data --reason 'It is lost.'",
        reading(own),
    )
    assert made.says == (
        "Shield rule “No loss”: none → Never does it "
        "(Delete, Create or change · outside the workspace · /data)"
    )
    made.save()
    shield = written[0][1]["shield"]
    assert shield["rules"][0] == own["shield"]["rules"][0]
    assert shield["rules"][1] == {
        "name": "No loss",
        "decision": "deny",
        "classes": ["delete", "write"],
        "where": "outside",
        "paths": ["/data"],
        "reason": "It is lost.",
    }
    for key in ("authorize", "expires", "dogwood", "scope"):
        assert shield[key] == own["shield"][key]
    # The same name is the same rule, in its place.
    change("shield deny any --name A", reading(own)).save()
    assert written[1][1]["shield"]["rules"] == [{"name": "A", "decision": "deny"}]
    change("shield remove A", reading(own)).save()
    assert "rules" not in written[2][1]["shield"]
    assert "has no rule “B”: it has “A”." in refused("shield remove B", reading(own))


def test_limits_places_and_native_agents(written: List[Any]) -> None:
    made = change("limit tool_calls 50 100", reading())
    assert made.says == (
        "Calls in a session: no limit → warns at 50, stops at 100 calls"
    )
    made.save()
    # No level was written: the first version, held to there being none.
    assert written[0] == (
        AGENT,
        {
            "shield": {
                "scope": "session",
                "limits": {"tool_calls": {"soft": 50, "hard": 100}},
            }
        },
        0,
    )
    limited = written[0][1]
    change("limit tool_calls none", reading(limited)).save()
    # A document that says nothing any more goes.
    assert written[1][1] == {}
    assert change("host add a.org b.org", reading()).says == (
        "Fetches only from: not set → a.org, b.org"
    )
    assert "b.org is not among them" in refused("host remove b.org", reading())
    assert change("server add odoo", reading()).says.startswith(
        "Only these MCP servers"
    )
    assert change("admit add codex", reading()).says.endswith("→ codex")
    assert "There is no native agent 'nobody'" in refused("admit add nobody", reading())
    assert change("credentials account", reading()).says.startswith(
        "Credentials of a native agent: not set → "
    )
    assert with_shield(limited, "limits", None, "tool_calls") == {}


@pytest.mark.parametrize(
    "words",
    [
        "tool send_gmail ask",
        "only on",
        "company 3",
        "limit spend 1 2",
        "host add a.org",
    ],
)
def test_only_its_owner_changes_it(words: str, written: List[Any]) -> None:
    assert refused(words, reading(access="execute")) == (
        "Only the owner of Accountant changes its policy. You see what applies."
    )
    assert written == []


class Iam:
    """IAM's levels: the version a write must name, and its refusal."""

    def __init__(self, status: int = 0, said: str = "") -> None:
        self.status, self.said = status, said
        self.replaced: List[int] = []

    def read(self, subject: Any) -> Layer:
        return Layer(subject, {}, 0)

    def write(self, subject: Any, rules: Mapping[str, Any], *, replaces: int) -> int:
        self.replaced.append(replaces)
        if self.status:
            raise LayersUnavailable(self.said, self.status)
        return 4


def test_a_level_saved_meanwhile_is_said_and_never_written_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    iam = Iam()
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client",
        lambda: (SimpleNamespace(urls=SimpleNamespace(iam_url="http://iam")), "t"),
    )
    monkeypatch.setattr("agent_shield.saas.layers.Layers", lambda url, token: iam)
    assert policy_changes.write_level(AGENT, {}, 3) == 4
    # A first version names one that cannot be: IAM refuses it once one is written.
    policy_changes.write_level(AGENT, {}, 0)
    assert iam.replaced == [3, -1]
    iam.status = 409
    with pytest.raises(PolicyRefused) as said:
        policy_changes.write_level(AGENT, {}, 3)
    assert str(said.value) == CONFLICT
    iam.status, iam.said = 403, "Only the agent's owner changes its policy"
    with pytest.raises(PolicyRefused, match="IAM refused: Only the agent's owner"):
        policy_changes.write_level(AGENT, {}, 3)


# --- its permissions and its rules -----------------------------------------------------


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> Platform:
    kept = Platform(
        SOURCE
        + "mcp_servers:\n  - gmail:0.0.1\npermissions:\n  computer:\n    browse: true\n"
    )
    monkeypatch.setattr(policy_rules, "_agent_store", lambda: store_of(kept))
    monkeypatch.setattr(policy_rules, "problems_of", ready)
    monkeypatch.setattr(policy_rules, "_your_handle", lambda: "ann")
    return kept


def desk(words: str) -> Change:
    return planned(DESK, asked_of(words).change, stubs())


def test_a_rule_is_changed_by_its_action_or_its_number(platform: Platform) -> None:
    made = desk("rule send deny")
    assert made.says == (
        "“Send anything”: Ask me first → “Send anything”: Leave it to me"
    )
    assert made.kept == (
        "Part of its definition: saved as a new version, in force once that one is deployed."
    )
    assert platform.saves == []
    said = made.save()
    assert "Saved as version 4 of Desk" in said
    assert f"`agent specs deploy {DESK}`" in said
    # One that covers several is changed whole, by its number.
    desk("rule 2 ask --words 'Sort the inbox'").save()
    rule = platform.draft()["spec"]["rules"][1]
    assert (rule["action"], rule["behaviour"]) == ("Sort the inbox", "ask_first")
    desk("rule 2 --words 'Tidy up'").save()
    assert platform.draft()["spec"]["rules"][1]["action"] == "Tidy up"
    made = desk("rule 2 unset")
    assert made.says.endswith("→ no rule of its own, its default decides")
    made.save()
    assert len(platform.draft()["spec"]["rules"]) == 1
    with pytest.raises(PolicyRefused, match="There is no rule 9."):
        desk("rule 9 ask")
    with pytest.raises(PolicyRefused, match="“Pay more than its limit” always stays"):
        desk("rule buy allow")
    with pytest.raises(PolicyRefused, match="Nothing to change"):
        desk("rule send deny")


def test_a_rule_saved_meanwhile_is_not_written_over(platform: Platform) -> None:
    made = desk("rule send deny")
    platform.meanwhile = {**platform.draft(), "state": {"revision": 9}}
    with pytest.raises(PolicyRefused, match="changed since it was read"):
        made.save()


def test_a_permission_is_taken_away_and_recorded(platform: Platform) -> None:
    from agent_runtimes.commands.policy_model import permission_lines

    lines = permission_lines(platform.draft()["spec"], {}, {})
    at = next(at for at, line in enumerate(lines, 1) if line.says == "Browses the web")
    made = desk(f"remove {at}")
    assert made.says == "“Browses the web” → It stops browsing the web."
    made.save()
    draft = platform.draft()
    assert draft["spec"] == yaml.safe_load(draft["source"])
    assert (
        not (draft["spec"].get("permissions") or {}).get("computer", {}).get("browse")
    )
    record = draft["state"]["permissionChanges"][-1]
    assert record["by"] == "ann" and "Browses the web" in record["removed"]
    with pytest.raises(PolicyRefused, match="It has no permission 99"):
        desk("remove 99")


def test_a_rule_or_a_permission_of_somebody_elses_agent_is_refused(
    platform: Platform, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = store_of(platform)
    read = store.item
    monkeypatch.setattr(
        policy_rules,
        "_agent_store",
        lambda: SimpleNamespace(
            item=lambda uid: replace(read(uid), access="execute"), save=store.save
        ),
    )
    for words in ("rule send deny", "remove 1"):
        with pytest.raises(
            PolicyRefused, match="Only the owner of Desk changes its policy."
        ):
            desk(words)
    assert platform.saves == []


def test_who_may_update_it_changes_its_rules_and_permissions_but_not_what_is_lent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lent = (
        "mcp_servers:\n"
        "  - {server: 'odoo:0.0.1', access: write, as: user, lent: true}\n"
        "  - google-workspace:0.0.1\n"
    )
    kept = Platform(SOURCE + lent)
    kept.objects[DESK]["access"] = "update"
    monkeypatch.setattr(policy_rules, "_agent_store", lambda: store_of(kept))
    monkeypatch.setattr(policy_rules, "problems_of", ready)
    monkeypatch.setattr(policy_rules, "_your_handle", lambda: "ann")
    desk("rule send deny").save()
    desk("rule send unset").save()
    # Read only is as lent as it was: the Operator takes it. Taken back, it is not.
    desk("remove 1").save()
    servers = kept.draft()["spec"]["mcp_servers"]
    assert (servers[0]["access"], servers[0]["lent"]) == ("read", True)
    with pytest.raises(PolicyRefused, match="its owner lends it this connection"):
        desk("remove 1")
    desk("remove 2").save()
    assert len(kept.draft()["spec"]["mcp_servers"]) == 1
    # Its owner takes it back.
    kept.objects[DESK]["access"] = "owner"
    desk("remove 1").save()
    assert not kept.draft()["spec"].get("mcp_servers")


@pytest.mark.parametrize("words", ["tool send_gmail ask", "only on", "company 3"])
def test_who_may_update_it_leaves_its_own_policy_to_its_owner(
    words: str, written: List[Any]
) -> None:
    assert refused(words, reading(access="update")) == (
        "You may update Accountant: its rules and its permissions are yours to change "
        "too. Its own policy, and what its owner lends it, are its owner's."
    )
    assert written == []


# --- approved in advance ---------------------------------------------------------------

STANDING = {
    "uid": "01GRANT",
    "state": "standing",
    "action": "send",
    "to": ["@acme.com"],
    "until": "2999-01-31",
    "words": "Mail the team",
}


class Approvals:
    def __init__(self) -> None:
        self.asked: List[Any] = []

    def give(self, uid: str, action: str, to: Any, until: Any, words: str) -> Any:
        self.asked.append(("give", uid, action, list(to), words))
        return STANDING

    def withdraw(self, uid: str) -> Any:
        self.asked.append(("withdraw", uid))
        return {**STANDING, "state": "revoked"}


def test_what_is_approved_in_advance_is_given_and_withdrawn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    given = Approvals()
    monkeypatch.setattr(policy_grants, "_approvals", lambda: given)
    spec = {"rules": [{"action": "S", "applies_to": "send", "behaviour": "if_asked"}]}
    words = "approve send --until 2026-12-31 --words Mail the team --to @acme.com"
    import datetime

    until = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
    words = words.replace("2026-12-31", until)
    made = change(words, stubs(spec=spec))
    assert made.says.startswith("asks you each time → ")
    assert made.kept == (
        "Yours alone, and in force at once: Accountant is not deployed again."
    )
    assert given.asked == []
    made.save()
    assert given.asked == [("give", AGENT, "send", ["@acme.com"], "Mail the team")]
    assert "No rule of this agent leaves send to Do it if I asked" in refused(
        words, stubs()
    )
    read = replace(stubs(), approvals=lambda uid: [STANDING])
    gone = change("withdraw 01GRANT", read)
    assert gone.says.endswith("→ asks you each time")
    gone.save()
    assert given.asked[-1] == ("withdraw", "01GRANT")
    assert "stands as '01NONE'" in refused("withdraw 01NONE", read)


# --- the command -----------------------------------------------------------------------


def test_the_command_makes_the_same_change_once_it_is_confirmed(
    monkeypatch: pytest.MonkeyPatch, written: List[Any]
) -> None:
    monkeypatch.setattr(policy_changes, "readers", lambda: stubs(layers=LAYERS))
    asks = ["policy", AGENT, "limit", "tool_calls", "5", "9"]
    nobody = CliRunner().invoke(command.app, asks)
    assert nobody.exit_code == 1 and "--yes says it" in nobody.output
    monkeypatch.setattr("agent_runtimes.agent.launch.interactive", lambda: True)
    enter = CliRunner().invoke(command.app, asks, input="\n")
    assert enter.exit_code == 0 and "Nothing was changed." in enter.output
    assert written == []
    done = CliRunner().invoke(command.app, [*asks, "--yes"])
    assert done.exit_code == 0 and SAVED in done.output
    assert written[0][1]["approvalPolicy"] == {"send_gmail": "ask"}
    named = CliRunner().invoke(
        command.app,
        ["policy", AGENT, "shield", "ask", "send", "--name", "Mail", "--yes"],
    )
    assert named.exit_code == 0 and "Shield rule “Mail”" in named.output


def test_a_change_typed_in_a_joined_session_waits_for_yes(
    monkeypatch: pytest.MonkeyPatch, written: List[Any]
) -> None:
    import io

    from rich.console import Console

    from agent_runtimes.commands.policy_view import session_command

    monkeypatch.setattr(policy_changes, "readers", lambda: stubs(layers=LAYERS))
    out = Console(file=io.StringIO(), force_terminal=False, width=200)
    line = "/policy limit tool_calls 5 9"
    assert session_command(out, line, f"{AGENT}:01S", "t") is True
    assert written == []
    assert f"Nothing is changed yet: `{line} --yes` changes it." in out.file.getvalue()
    session_command(out, f"{line} --yes", f"{AGENT}:01S", "t")
    assert len(written) == 1 and SAVED in out.file.getvalue()
