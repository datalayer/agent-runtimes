# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent permissions rules`: an agent's own rules and one running session's, from the terminal."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from agent_runtimes.agents.store import AgentStore
from agent_runtimes.commands import permissions as command
from agent_runtimes.commands import policy_rules
from agent_runtimes.commands import sessions as sessions_command
from agent_runtimes.commands.policy_rules import (
    RulesRefused,
    always_a_person,
    change_agent_rules,
    changes_a_credential,
    rules_with,
    rules_without,
    session_rule_of,
    source_with_rules,
)
from agent_runtimes.sessions.capability import SessionsRefused
from agent_runtimes.tests.test_apps_deployments import FakePlatform

runner = CliRunner()

AGENT = "01HZX3K4M5N6P7Q8R9S0T1V2W3"
SESSION = f"{AGENT}:01HZX3K4M5N6P7Q8R9S0T1V2W4"

SOURCE = """# The desk.
schema: agent/v1
id: desk
name: Desk
kind: chat

# What it does alone.
rules:
  - action: Send anything
    applies_to: send
    behaviour: ask_first
  - action: Tidy the inbox
    applies_to:
      - gmail.label_message
      - gmail.archive_message
    behaviour: do_it

# Where it runs.
sandbox: none
"""

CHANGED = "The agent's definition changed since it was read: read it again, then make the change."


class Platform(FakePlatform):
    """One agent with its third version cut; its draft answers a hash and a save is held to it."""

    def __init__(self, source: str = SOURCE, code: Optional[Dict[str, str]] = None):
        super().__init__()
        self.keep(
            AGENT,
            "Desk",
            {
                "spec": yaml.safe_load(source),
                "source": source,
                "state": {"revision": 3},
                **({"code": code} if code else {}),
            },
            versions=2,
        )
        self.cut(AGENT, "shipped")
        self.saves: List[Dict[str, str]] = []
        #: Somebody else's save, made between this caller's read and its save.
        self.meanwhile: Optional[Dict[str, Any]] = None

    def hash(self) -> str:
        return f"h{abs(hash(json.dumps(self.drafts[AGENT], sort_keys=True)))}"

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/definition"):
            if request.method == "GET":
                return httpx.Response(
                    200,
                    json={
                        "success": True,
                        "definition": self.drafts[AGENT],
                        "hash": self.hash(),
                    },
                )
            self.saves.append(dict(request.url.params))
            if self.meanwhile is not None:
                self.drafts[AGENT] = self.meanwhile
            if request.url.params.get("expected_hash") != self.hash():
                return httpx.Response(409, json={"detail": CHANGED})
        return super().handle(request)

    def draft(self) -> Dict[str, Any]:
        return self.drafts[AGENT]


class NotYours:
    """The platform as it answers somebody who does not own the agent."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": f"No agent {AGENT}."})


def store_of(platform: Any) -> AgentStore:
    return AgentStore(
        "http://platform",
        "t",
        client=httpx.Client(transport=httpx.MockTransport(platform.handle)),
    )


def ready(text: str) -> List[str]:
    return []


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> Platform:
    kept = Platform()
    monkeypatch.setattr(policy_rules, "_agent_store", lambda: store_of(kept))
    monkeypatch.setattr(policy_rules, "problems_of", ready)
    return kept


# --- the rules of a spec ---------------------------------------------------------------


def test_a_rule_on_an_action_alone_is_changed_and_the_others_stay():
    rules = yaml.safe_load(SOURCE)["rules"]
    after = rules_with(rules, "send", "leave_to_me")
    assert after[0] == {
        "action": "Send anything",
        "applies_to": "send",
        "behaviour": "leave_to_me",
    }
    assert after[1:] == rules[1:]
    assert rules[0]["behaviour"] == "ask_first"


def test_an_action_with_no_rule_gets_one_in_the_cards_words():
    after = rules_with([], "delete", "leave_to_me")
    assert after == [
        {
            "action": "Delete anything",
            "applies_to": "delete",
            "behaviour": "leave_to_me",
        }
    ]
    tool = rules_with([], "gmail.send_message", "ask_first", "Mail by hand")
    assert tool == [
        {
            "action": "Mail by hand",
            "applies_to": ["gmail.send_message"],
            "behaviour": "ask_first",
        }
    ]


def test_a_rule_that_covers_several_is_not_changed_for_one_of_them():
    rules = yaml.safe_load(SOURCE)["rules"]
    with pytest.raises(
        RulesRefused, match="covers gmail.label_message, gmail.archive_message"
    ):
        rules_with(rules, "gmail.label_message", "ask_first")
    with pytest.raises(RulesRefused, match="together"):
        rules_without(rules, "gmail.archive_message")


def test_a_rule_taken_back_and_one_that_is_not_there():
    rules = yaml.safe_load(SOURCE)["rules"]
    assert rules_without(rules, "send") == rules[1:]
    with pytest.raises(RulesRefused, match="no rule of its own on buy"):
        rules_without(rules, "buy")


def test_what_always_stays_with_a_person_is_never_done_alone():
    with pytest.raises(
        RulesRefused, match="“Pay more than its limit” always stays with a person"
    ):
        rules_with([], "buy", "do_it")
    with pytest.raises(
        RulesRefused, match="Make it “Ask me first” or “Leave it to me”"
    ):
        rules_with([], "buy", "if_asked")
    assert rules_with([], "buy", "ask_first")[0]["behaviour"] == "ask_first"
    assert changes_a_credential("github.rotate_api_key")
    assert changes_a_credential("iam.resetPassword")
    assert not changes_a_credential("github.list_keys")
    refused = always_a_person(
        {
            "action": "Keys",
            "applies_to": ["github.rotate_api_key"],
            "behaviour": "ask_first",
        }
    )
    assert "Make it “Leave it to me”." in refused
    assert not always_a_person(
        {
            "action": "Keys",
            "applies_to": ["github.rotate_api_key"],
            "behaviour": "leave_to_me",
        }
    )


def test_what_a_rule_is_on_is_an_action_or_a_tool():
    assert policy_rules.checked_target("Send") == "send"
    assert policy_rules.checked_target("gmail.send_message") == "gmail.send_message"
    assert policy_rules.checked_target("runtime-send-mail") == "runtime-send-mail"
    with pytest.raises(RulesRefused, match="not 'everything'"):
        policy_rules.checked_target("everything")


# --- its file ---------------------------------------------------------------------------


def test_the_file_keeps_everything_but_its_rules():
    rules = rules_with(yaml.safe_load(SOURCE)["rules"], "send", "leave_to_me")
    after = source_with_rules(SOURCE, rules)
    assert after.startswith("# The desk.\nschema: agent/v1\n")
    assert "# What it does alone.\nrules:\n  - action: Send anything\n" in after
    assert "    applies_to: send\n    behaviour: leave_to_me\n" in after
    assert after.endswith("\n# Where it runs.\nsandbox: none\n")
    assert yaml.safe_load(after)["rules"] == rules


def test_a_file_with_no_rules_gets_them_and_one_with_none_left_loses_the_block():
    bare = "schema: agent/v1\nid: desk\nname: Desk\nkind: chat"
    added = source_with_rules(bare, rules_with([], "delete", "leave_to_me"))
    assert added == (
        bare
        + "\nrules:\n  - action: Delete anything\n    applies_to: delete\n"
        + "    behaviour: leave_to_me\n"
    )
    emptied = source_with_rules(added, [])
    assert emptied == bare + "\n"


def test_a_file_that_would_not_read_back_the_same_is_refused():
    odd = "schema: agent/v1\nrules: [{action: A, applies_to: send, behaviour: do_it}]\n  # more\nname: Desk\n"
    after = source_with_rules(odd, rules_with([], "delete", "leave_to_me"))
    assert yaml.safe_load(after)["name"] == "Desk"
    with pytest.raises(RulesRefused, match="not an agent"):
        source_with_rules("- a\n- b\n", [])


# --- saved as the Studio saves it -------------------------------------------------------


def test_a_changed_rule_is_the_next_version_spec_and_text_together():
    platform = Platform()
    made = change_agent_rules(
        store_of(platform),
        AGENT,
        lambda rules: rules_with(rules, "send", "leave_to_me"),
        check=ready,
    )
    assert (made["version"], made["done"], made["name"]) == (4, "saved", "Desk")
    draft = platform.draft()
    assert draft["spec"] == yaml.safe_load(draft["source"])
    assert draft["spec"]["rules"][0]["behaviour"] == "leave_to_me"
    assert draft["source"].startswith("# The desk.\n")
    assert draft["state"] == {"revision": 4}
    # The version deployed is as it was cut.
    assert platform.cuts[AGENT, 3]["spec"]["rules"][0]["behaviour"] == "ask_first"


def test_the_save_names_the_draft_it_read_and_never_writes_over_another():
    platform = Platform()
    read = platform.hash()
    change_agent_rules(
        store_of(platform),
        AGENT,
        lambda rules: rules_with(rules, "send", "leave_to_me"),
        check=ready,
    )
    assert platform.saves == [{"expected_hash": read}]

    raced = Platform()
    theirs = {**raced.draft(), "state": {"revision": 4, "by": "somebody else"}}
    raced.meanwhile = theirs
    with pytest.raises(RulesRefused, match="changed since it was read"):
        change_agent_rules(
            store_of(raced),
            AGENT,
            lambda rules: rules_with(rules, "send", "leave_to_me"),
            check=ready,
        )
    assert raced.draft() is theirs


def test_a_spec_that_is_not_ready_is_not_saved():
    platform = Platform()
    with pytest.raises(RulesRefused, match="A rule needs words; and more"):
        change_agent_rules(
            store_of(platform),
            AGENT,
            lambda rules: rules_with(rules, "send", "leave_to_me"),
            check=lambda text: ["A rule needs words", "and more"],
        )
    assert platform.saves == []


def test_an_agent_written_in_python_keeps_its_rules_in_its_code():
    platform = Platform(code={"file": "app.py", "text": "app = Agent()\n"})
    with pytest.raises(RulesRefused, match=f"agent specs push app.py --agent {AGENT}"):
        change_agent_rules(store_of(platform), AGENT, lambda rules: rules, check=ready)
    assert platform.saves == []


def test_the_instant_checks_are_those_of_a_push():
    wrong = SOURCE.replace("behaviour: ask_first", "behaviour: whenever")
    assert policy_rules.problems_of(wrong)


# --- the verbs, on an agent --------------------------------------------------------------


def test_rules_of_an_agent_are_listed_by_default(platform: Platform):
    listed = runner.invoke(command.app, ["rules", AGENT.lower()])
    assert listed.exit_code == 0, listed.output
    assert "Desk, version 3 (its draft)." in listed.output
    assert "Send anything  Ask me first" in listed.output
    assert "Covers: label_message (gmail), archive_message (gmail)." in listed.output
    said = json.loads(
        runner.invoke(command.app, ["rules", "ls", AGENT, "--json"]).output
    )
    assert said["rules"][0] == {
        "action": "Send anything",
        "appliesTo": ["send"],
        "behaviour": "ask_first",
        "covers": ["Send"],
        "says": "Ask me first",
        "means": "It waits for your yes.",
    }
    assert said["defaults"]["read"] == "do_it"


def test_set_says_the_version_saved_and_the_command_that_deploys_it(platform: Platform):
    done = runner.invoke(command.app, ["rules", "set", "send", "deny", AGENT])
    assert done.exit_code == 0, done.output
    assert "✓ send: Leave it to me. Saved as version 4 of Desk" in done.output
    assert f"`agent specs deploy {AGENT}`" in done.output
    assert platform.draft()["spec"]["rules"][0]["behaviour"] == "leave_to_me"
    again = runner.invoke(command.app, ["rules", "set", "send", "deny", AGENT])
    assert "Nothing to save: version 4 of Desk says so already." in again.output


def test_if_asked_points_at_what_is_approved_in_advance(platform: Platform):
    done = runner.invoke(command.app, ["rules", "set", "send", "if-asked", AGENT])
    assert done.exit_code == 0, done.output
    assert "✓ send: Do it if I asked." in done.output
    assert f"agent permissions grants add send {AGENT}" in done.output


def test_unset_gives_the_action_back_to_its_default(platform: Platform):
    done = runner.invoke(command.app, ["rules", "unset", "send", AGENT])
    assert done.exit_code == 0, done.output
    assert (
        "✓ send: no rule of its own, its default decides again (Ask me first)."
        in done.output
    )
    assert [rule["action"] for rule in platform.draft()["spec"]["rules"]] == [
        "Tidy the inbox"
    ]
    gone = runner.invoke(command.app, ["rules", "unset", "send", AGENT])
    assert gone.exit_code == 1
    assert "It has no rule of its own on send." in gone.output


def test_what_is_typed_wrong_is_said_and_nothing_is_saved(platform: Platform):
    for arguments, said in (
        (
            ["set", "send", "maybe", AGENT],
            "An agent's rule says allow, if-asked, ask, deny",
        ),
        (["set", "everything", "ask", AGENT], "A rule is on an action"),
        (["set", "buy", "allow", AGENT], "always stays with a person"),
        (["set", "send", "ask", AGENT, "--where", "inside"], "are a session's rule's"),
    ):
        refused = runner.invoke(command.app, ["rules", *arguments])
        assert refused.exit_code == 1, refused.output
        assert said in refused.output
    neither = runner.invoke(command.app, ["rules", "set", "send", "ask"])
    assert neither.exit_code == 2
    assert "one of the two" in neither.output
    assert platform.saves == []


def test_somebody_who_does_not_own_the_agent_hears_the_platform(monkeypatch):
    monkeypatch.setattr(policy_rules, "_agent_store", lambda: store_of(NotYours()))
    monkeypatch.setattr(policy_rules, "problems_of", ready)
    for arguments in (["rules", AGENT], ["rules", "set", "send", "deny", AGENT]):
        refused = runner.invoke(command.app, arguments)
        assert refused.exit_code == 1
        assert f"No agent {AGENT}." in refused.output


# --- the verbs, on one running session ---------------------------------------------------


class Runtime:
    """The runtime that holds a session, as its rules routes answer."""

    def __init__(self, refuses: Optional[Tuple[int, str]] = None) -> None:
        self.rules: List[Dict[str, Any]] = []
        self.asked: List[Tuple[str, str, Any]] = []
        self.refuses = refuses

    def said(self) -> Dict[str, Any]:
        return {
            "uid": SESSION.partition(":")[2],
            "harness": None,
            "managed": True,
            "policies": [
                {
                    "scope": "organization",
                    "version": 3,
                    "rules": [
                        {"name": "No purchases", "decision": "deny", "classes": ["buy"]}
                    ],
                }
            ],
            "session_rules": self.rules,
            "unavailable": None,
        }

    async def _ask(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        self.asked.append((method, path, kwargs.get("json")))
        if self.refuses and method != "GET":
            raise SessionsRefused(*self.refuses)
        if method == "POST":
            self.rules.append(kwargs["json"])
        if method == "DELETE":
            name = path.rpartition("/")[2].replace("%20", " ")
            self.rules = [rule for rule in self.rules if rule["name"] != name]
        return self.said()


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> Runtime:
    held = Runtime()
    monkeypatch.setattr(policy_rules, "_session_token", lambda: "t")
    monkeypatch.setattr(
        sessions_command, "reached_session", lambda *a, **k: (held, None)
    )
    return held


def test_a_sessions_rule_is_built_as_the_runtime_takes_it():
    assert session_rule_of("Delete", "deny") == {
        "name": "deny delete",
        "decision": "deny",
        "classes": ["delete"],
    }
    assert session_rule_of(
        "execute",
        "ask",
        name="Ask before git push",
        commands=["git push"],
        reason="shared",
    ) == {
        "name": "Ask before git push",
        "decision": "ask",
        "classes": ["execute"],
        "commands": ["git push"],
        "reason": "shared",
    }
    with pytest.raises(RulesRefused, match="not 'publish'"):
        session_rule_of("publish", "deny")
    with pytest.raises(RulesRefused, match="not 'if-asked'"):
        session_rule_of("send", "if-asked")


def test_the_rules_of_a_session_are_listed_with_what_is_above_them(runtime: Runtime):
    runtime.rules.append(
        {"name": "deny delete", "decision": "deny", "classes": ["delete"]}
    )
    listed = runner.invoke(command.app, ["rules", "--session", SESSION])
    assert listed.exit_code == 0, listed.output
    assert "This session's rules (1)" in listed.output
    assert "deny delete" in listed.output
    assert "No purchases" in listed.output and "organization" in listed.output
    assert "may only tighten" in listed.output
    assert runtime.asked == [("GET", f"/{SESSION.partition(':')[2]}/rules", None)]


def test_a_rule_set_on_a_session_is_posted_and_one_unset_is_deleted(runtime: Runtime):
    uid = SESSION.partition(":")[2]
    done = runner.invoke(
        command.app,
        ["rules", "set", "delete", "deny", "--session", SESSION, "--reason", "audit"],
    )
    assert done.exit_code == 0, done.output
    assert "✓ In force on this session now: delete deny." in done.output
    assert runtime.asked == [
        (
            "POST",
            f"/{uid}/rules",
            {
                "name": "deny delete",
                "decision": "deny",
                "classes": ["delete"],
                "reason": "audit",
            },
        )
    ]
    gone = runner.invoke(
        command.app, ["rules", "unset", "delete", "--session", SESSION]
    )
    assert gone.exit_code == 0, gone.output
    assert runtime.asked[-1] == ("DELETE", f"/{uid}/rules/deny%20delete", None)
    assert runtime.rules == []
    none = runner.invoke(
        command.app, ["rules", "unset", "delete", "--session", SESSION]
    )
    assert none.exit_code == 1
    assert "This session has no rule named or on 'delete'." in none.output


def test_the_runtimes_refusal_is_its_sentence(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(policy_rules, "_session_token", lambda: "t")
    for status, sentence in (
        (403, "Only the session's owner changes its rules."),
        (422, "The rule “allow buy” would permit more than the organization's policy."),
    ):
        held = Runtime(refuses=(status, sentence))
        monkeypatch.setattr(
            sessions_command, "reached_session", lambda *a, held=held, **k: (held, None)
        )
        refused = runner.invoke(
            command.app, ["rules", "set", "buy", "allow", "--session", SESSION]
        )
        assert refused.exit_code == 1
        assert sentence in refused.output
        assert held.rules == []


def test_a_session_that_is_not_running_or_not_on_a_runtime(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(policy_rules, "_session_token", lambda: "t")
    monkeypatch.setattr(
        sessions_command, "reached_session", lambda *a, **k: (None, {"messages": []})
    )
    paused = runner.invoke(command.app, ["rules", "--session", SESSION])
    assert paused.exit_code == 1
    assert "This session is not running" in paused.output
    monkeypatch.setattr(
        sessions_command, "reached_session", lambda *a, **k: (object(), None)
    )
    local = runner.invoke(command.app, ["rules", "--session", SESSION])
    assert local.exit_code == 1
    assert "kept by the runtime that runs it" in local.output

    def nowhere(*a: Any, **k: Any) -> Any:
        raise sessions_command.SessionsRefused(
            "No session of yours is at this address."
        )

    monkeypatch.setattr(sessions_command, "reached_session", nowhere)
    missing = runner.invoke(command.app, ["rules", "--session", SESSION])
    assert missing.exit_code == 1
    assert "No session of yours is at this address." in missing.output
