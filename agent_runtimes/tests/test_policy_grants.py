# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent permissions grants`: what a person approved in advance for an agent, from the terminal."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import permissions as command
from agent_runtimes.commands import policy_grants
from agent_runtimes.commands.policy_grants import (
    APPROVALS_PATH,
    Approvals,
    GrantsRefused,
    actions_to_approve,
    checked_words,
    in_order,
    recipients_of,
    until_of,
)

runner = CliRunner()

AGENT = "01HZX3K4M5N6P7Q8R9S0T1V2W3"
NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)

SPEC = {
    "rules": [
        {"action": "Send anything", "applies_to": "send", "behaviour": "if_asked"},
        {"action": "Delete anything", "applies_to": "delete", "behaviour": "ask_first"},
    ]
}

#: IAM's sentence to a token that is not a person's own.
NOT_A_PERSON = (
    "What is approved in advance is given, read back and revoked by the person, "
    "with their own token."
)


class Iam:
    """IAM's approvals in advance of one person."""

    def __init__(self, refuses: Optional[httpx.Response] = None) -> None:
        self.kept: List[Dict[str, Any]] = []
        self.asked: List[Any] = []
        self.refuses = refuses

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith(APPROVALS_PATH)
        assert request.headers["authorization"] == "Bearer t"
        if self.refuses is not None:
            return self.refuses
        rest = request.url.path.removeprefix(APPROVALS_PATH)
        if request.method == "GET":
            wanted = request.url.params.get("agentspec_uid")
            self.asked.append(("GET", wanted))
            found = [item for item in self.kept if item["agentspec_uid"] == wanted]
            return httpx.Response(200, json={"success": True, "approvals": found})
        if rest.endswith("/revoke"):
            uid = rest.strip("/").partition("/")[0]
            self.asked.append(("REVOKE", uid))
            for item in self.kept:
                if item["uid"] == uid:
                    item["state"] = "revoked"
                    return httpx.Response(200, json={"success": True, "approval": item})
            return httpx.Response(404, json={"detail": "no such approval"})
        body = json.loads(request.content)
        self.asked.append(("POST", body))
        given = {
            **body,
            "uid": f"G{len(self.kept) + 1}",
            "given_at": f"2026-10-0{len(self.kept) + 1}T10:00:00Z",
            "state": "standing",
        }
        self.kept.append(given)
        return httpx.Response(200, json={"success": True, "approval": given})


def approvals_of(iam: Iam) -> Approvals:
    return Approvals(
        httpx.Client(
            headers={"Authorization": "Bearer t"},
            transport=httpx.MockTransport(iam.handle),
        ),
        "http://iam/",
    )


@pytest.fixture
def iam(monkeypatch: pytest.MonkeyPatch) -> Iam:
    kept = Iam()
    monkeypatch.setattr(policy_grants, "_approvals", lambda: approvals_of(kept))
    monkeypatch.setattr(policy_grants, "_spec_of", lambda uid: SPEC)
    return kept


def day(ahead: int) -> str:
    return (datetime.now() + timedelta(days=ahead)).strftime("%Y-%m-%d")


# --- what can be approved ----------------------------------------------------------------


def test_only_what_a_rule_leaves_to_do_it_if_i_asked_can_be_approved():
    assert actions_to_approve(SPEC) == ["send"]
    assert actions_to_approve(None) == []
    assert (
        actions_to_approve(
            {"rules": [{"applies_to": ["read"], "behaviour": "if_asked"}]}
        )
        == []
    )


def test_whom_it_reaches_is_an_address_a_domain_or_a_channel():
    assert recipients_of(
        ["Ana@Example.com, @example.com", "#support", "@example.com"]
    ) == [
        "ana@example.com",
        "@example.com",
        "#support",
    ]
    assert recipients_of([]) == []
    with pytest.raises(GrantsRefused, match="“everyone” is not an address"):
        recipients_of(["everyone"])


def test_until_is_a_day_ahead_within_what_iam_holds():
    assert until_of("2026-10-09", NOW).startswith("2026-10-")
    assert until_of("2026-10-09", NOW).endswith(".000Z")
    for wrong, said in (
        ("", "Say until when"),
        ("Friday", "Say until when"),
        ("2026-13-40", "is not a day"),
        ("2026-09-01", "It ends in the future."),
        ("2027-06-01", "It ends within 90 days."),
    ):
        with pytest.raises(GrantsRefused, match=said):
            until_of(wrong, NOW)


def test_its_words_are_needed_and_short():
    assert checked_words("  replies to my team ") == "replies to my team"
    with pytest.raises(GrantsRefused, match="in your words"):
        checked_words(" ")
    with pytest.raises(GrantsRefused, match="200 characters"):
        checked_words("x" * 201)


def test_standing_first_then_the_newest():
    ordered = in_order(
        [
            {"uid": "a", "state": "revoked", "given_at": "3"},
            {"uid": "b", "state": "standing", "given_at": "1"},
            {"uid": "c", "state": "ended", "given_at": "2"},
            {"uid": "d", "state": "standing", "given_at": "2"},
        ]
    )
    assert [item["uid"] for item in ordered] == ["d", "b", "c", "a"]


# --- the verbs ---------------------------------------------------------------------------


def test_add_list_and_withdraw(iam: Iam):
    added = runner.invoke(
        command.app,
        [
            "grants", "add", "send", AGENT.lower(),
            "--to", "@example.com", "--to", "#support",
            "--until", day(7), "--words", "replies to my team",
        ],
    )  # fmt: skip
    assert added.exit_code == 0, added.output
    assert (
        f"✓ Approved in advance: send to @example.com, #support, until {day(7)}"
        in added.output
    )
    method, body = iam.asked[-1]
    assert method == "POST"
    assert {key: body[key] for key in ("agentspec_uid", "action", "to", "words")} == {
        "agentspec_uid": AGENT,
        "action": "send",
        "to": ["@example.com", "#support"],
        "words": "replies to my team",
    }
    assert body["until"].endswith(".000Z")

    listed = runner.invoke(command.app, ["grants", AGENT])
    assert listed.exit_code == 0, listed.output
    assert f"Approved in advance for {AGENT} (1)" in listed.output
    assert "Standing" in listed.output and "replies to my team" in listed.output
    assert "they are yours alone" in listed.output
    said = json.loads(
        runner.invoke(command.app, ["grants", "ls", AGENT, "--json"]).output
    )
    assert said["approvals"][0]["uid"] == "G1"

    gone = runner.invoke(command.app, ["grants", "rm", "G1"])
    assert gone.exit_code == 0, gone.output
    assert "✓ Withdrawn: send to @example.com, #support" in gone.output
    assert "From now, it asks you again." in gone.output
    assert iam.kept[0]["state"] == "revoked"
    assert "Withdrawn" in runner.invoke(command.app, ["grants", AGENT]).output


def test_nothing_approved_is_said(iam: Iam):
    listed = runner.invoke(command.app, ["grants", AGENT])
    assert listed.exit_code == 0
    assert f"Approved in advance for {AGENT}: nothing" in listed.output


def test_what_no_rule_would_use_is_not_approved(iam: Iam):
    for arguments, said in (
        (
            ["delete", AGENT, "--until", day(7), "--words", "w"],
            "No rule of this agent leaves delete",
        ),
        (["read", AGENT, "--until", day(7), "--words", "w"], "not 'read'"),
        (
            ["send", AGENT, "--until", day(200), "--words", "w"],
            "It ends within 90 days.",
        ),
        (["send", AGENT, "--until", day(7), "--words", " "], "in your words"),
        (
            ["send", AGENT, "--until", day(7), "--words", "w", "--to", "all"],
            "“all” is not an address",
        ),
    ):
        refused = runner.invoke(command.app, ["grants", "add", *arguments])
        assert refused.exit_code == 1, refused.output
        assert said in refused.output
    assert (
        f"agent permissions rules set delete if-asked {AGENT}"
        in runner.invoke(
            command.app,
            ["grants", "add", "delete", AGENT, "--until", day(7), "--words", "w"],
        ).output
    )
    assert iam.asked == []


def test_iams_refusal_is_its_sentence(monkeypatch: pytest.MonkeyPatch):
    refusing = Iam(refuses=httpx.Response(403, json={"detail": NOT_A_PERSON}))
    monkeypatch.setattr(policy_grants, "_approvals", lambda: approvals_of(refusing))
    monkeypatch.setattr(policy_grants, "_spec_of", lambda uid: SPEC)
    for arguments in (
        ["grants", AGENT],
        ["grants", "add", "send", AGENT, "--until", day(7), "--words", "w"],
        ["grants", "rm", "G1"],
    ):
        refused = runner.invoke(command.app, arguments)
        assert refused.exit_code == 1
        assert NOT_A_PERSON in refused.output


def test_an_approval_of_somebody_else_is_not_withdrawn(iam: Iam):
    gone = runner.invoke(command.app, ["grants", "rm", "THEIRS"])
    assert gone.exit_code == 1
    assert "It was not withdrawn: no such approval" in gone.output
