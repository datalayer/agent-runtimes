# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""In your name, from the terminal and in the agent's hint.

`agent permissions in-my-name` lists what a person lets act in their name
and `end` ends one, at the route *Settings → In your name* uses; the hint a
turn is told names the way that fits where the turn came from, and its event
says whose turn it was.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agents import acting
from agent_runtimes.commands import permissions as command
from agent_runtimes.commands import policy_grants
from agent_runtimes.commands.policy_grants import ACTING_PATH, Acting, GrantsRefused

runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})

BOOKS = {
    "uid": "A1",
    "agentspec_uid": "01HZX3K4M5N6P7Q8R9S0T1V2W3",
    "agentspec_name": "Books",
    "principal_uid": "P1",
    "deployment_uid": "D1",
    "connections": [{"server": "odoo", "actions": ["read", "write"]}],
    "given_at": "2026-10-01T10:00:00Z",
    "until": "2026-12-30T10:00:00Z",
    "state": "standing",
}
DESK = {
    **BOOKS,
    "uid": "A2",
    "agentspec_uid": "01HZX3K4M5N6P7Q8R9S0T1V2W4",
    "agentspec_name": "Desk",
    "deployment_uid": "D2",
    "connections": [{"server": "mail", "actions": ["read"]}],
    "given_at": "2026-09-01T10:00:00Z",
    "until": "2026-11-30T10:00:00Z",
    "state": "ended",
}


class Iam:
    """IAM's *in your name* of one person."""

    def __init__(self, kept: Optional[List[Dict[str, Any]]] = None) -> None:
        self.kept = [dict(item) for item in (kept if kept is not None else [])]
        self.asked: List[Any] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith(ACTING_PATH)
        assert request.headers["authorization"] == "Bearer t"
        rest = request.url.path.removeprefix(ACTING_PATH)
        if request.method == "GET":
            self.asked.append("GET")
            return httpx.Response(200, json={"success": True, "acting": self.kept})
        assert rest.endswith("/end")
        uid = rest.strip("/").partition("/")[0]
        self.asked.append(("END", uid))
        for item in self.kept:
            if item["uid"] == uid:
                item["state"] = "ended"
                return httpx.Response(200, json={"success": True, "acting": item})
        return httpx.Response(404, json={"detail": "Nothing of yours by that uid."})


def acting_of(iam: Iam) -> Acting:
    return Acting(
        httpx.Client(
            headers={"Authorization": "Bearer t"},
            transport=httpx.MockTransport(iam.handle),
        ),
        "http://iam/",
    )


@pytest.fixture
def iam(monkeypatch: pytest.MonkeyPatch) -> Iam:
    kept = Iam([DESK, BOOKS])
    monkeypatch.setattr(policy_grants, "_acting", lambda: acting_of(kept))
    return kept


def _cli(*args: str) -> Any:
    return runner.invoke(command.app, ["in-my-name", *args])


# --- the list ----------------------------------------------------------------------------


def test_it_lists_what_acts_in_my_name_the_standing_first_with_until_when(
    iam: Iam,
) -> None:
    listed = _cli()
    assert listed.exit_code == 0, listed.output
    assert "In your name (2)" in listed.output
    books, desk = listed.output.index("Books"), listed.output.index("Desk")
    assert books < desk
    assert "Acts in your name" in listed.output and "2026-12-30" in listed.output
    assert "odoo" in listed.output and "Ended" in listed.output
    # One read of IAM, whatever it lists.
    assert iam.asked == ["GET"]


def test_nothing_is_said_when_nothing_acts_in_my_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(policy_grants, "_acting", lambda: acting_of(Iam()))
    listed = _cli()
    assert listed.exit_code == 0, listed.output
    assert "No agent may act in your name." in listed.output


def test_the_list_is_printed_as_json(iam: Iam) -> None:
    listed = _cli("ls", "--json")
    assert listed.exit_code == 0, listed.output
    assert [item["uid"] for item in json.loads(listed.output)["acting"]] == ["A1", "A2"]


# --- end ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "named", ["Books", "books", BOOKS["agentspec_uid"], "D1", "A1"]
)
def test_end_ends_the_standing_one_of_the_agent_named(iam: Iam, named: str) -> None:
    ended = _cli("end", named)
    assert ended.exit_code == 0, ended.output
    assert iam.asked == ["GET", ("END", "A1")]
    assert ended.output.strip() == (
        "✓ Ended: Books does nothing in your name from now. --in-my-name lets it again."
    )


def test_end_refuses_an_agent_that_does_not_act_in_my_name(iam: Iam) -> None:
    for named, said in (
        ("Desk", "Desk does not act in your name: nothing to end."),
        ("Nobody", "Nobody does not act in your name: nothing to end."),
    ):
        refused = _cli("end", named)
        assert refused.exit_code == 1
        assert said in refused.output
    # Nothing was ended.
    assert all(asked == "GET" for asked in iam.asked)


def test_end_refuses_a_name_two_agents_bear(monkeypatch: pytest.MonkeyPatch) -> None:
    twin = {**BOOKS, "uid": "A3", "deployment_uid": "D3"}
    kept = Iam([BOOKS, twin])
    monkeypatch.setattr(policy_grants, "_acting", lambda: acting_of(kept))
    refused = _cli("end", "Books")
    assert refused.exit_code == 1
    assert "2 of your agents" in refused.output and "A1" in refused.output
    assert kept.asked == ["GET"]


def test_iam_s_refusal_is_said_in_its_sentence() -> None:
    def refuses(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "With your own token."})

    reach = Acting(httpx.Client(transport=httpx.MockTransport(refuses)), "http://iam")
    with pytest.raises(GrantsRefused, match="With your own token."):
        reach.all()


def test_the_help_of_in_my_name_names_the_command_that_ends_it() -> None:
    from agent_runtimes.commands import ask, sessions

    for said in (ask._IN_MY_NAME.help, _help_of(sessions.join, "in_my_name")):
        assert "agent permissions in-my-name end" in said
        assert "Settings" in said


def _help_of(function: Any, name: str) -> str:
    import inspect

    return str(inspect.signature(function).parameters[name].default.help)


# --- the hint, by where the turn came from --------------------------------------------------


def test_a_turn_from_a_chat_is_told_the_button() -> None:
    for channel in ("web", "desktop", "vscode", "mobile"):
        told = acting.goes_without_instruction(["odoo"], channel)
        assert "press Let it act in my name, shown with your answer" in told
        assert "agent ask" not in told and "agent sessions join" not in told


def test_a_turn_from_a_terminal_in_a_session_is_told_sessions_join() -> None:
    told = acting.goes_without_instruction(["odoo", "odoo-accounting"], "cli")
    assert "odoo, odoo-accounting" in told
    assert "`agent sessions join <address> --in-my-name`" in told
    assert "agent ask" not in told


def test_a_turn_from_anywhere_else_is_told_the_page_and_agent_ask() -> None:
    for channel in ("", "api"):
        told = acting.goes_without_instruction(["odoo"], channel)
        assert "on your page (Let it act in my name)" in told
        assert "`agent ask <address> --in-my-name`" in told


def test_the_event_says_whose_turn_it_was_and_the_agent_s_principal() -> None:
    event = acting.goes_without_event("dep-1", ["odoo"], "prin-1", "carol")
    assert (event.name, event.value) == (
        "acting.grant_required",
        {
            "deployment_uid": "dep-1",
            "principal_uid": "prin-1",
            "person_uid": "carol",
            "servers": ["odoo"],
        },
    )


def test_a_turn_says_where_it_came_from_and_who_posted_it() -> None:
    from agent_runtimes.agents.callers import Caller
    from agent_runtimes.agents.sessions import (
        request_came_from,
        set_request_channel,
        set_request_poster,
    )

    set_request_poster(Caller(kind="person", uid="carol"))
    set_request_channel("web")
    try:
        assert request_came_from() == ("carol", "web")
        # A principal's turn is nobody's to consent to.
        set_request_poster(Caller(kind="principal", uid="prin-1"))
        set_request_channel("")
        assert request_came_from() == ("", "")
    finally:
        set_request_poster(None)
        set_request_channel("")
