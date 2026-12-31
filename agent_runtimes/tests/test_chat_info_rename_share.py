# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`/info`, `/rename` and `/share` in a chat: one read of ai-agents draws a session's
information; a rename goes to the runtime that holds it; whom a session is shared with is listed
from that read, and changed, by who may share it, with one write naming only the agent's
collaborators.
"""

from __future__ import annotations

import asyncio
import io
from typing import Any, Dict, List

import pytest
from rich.console import Console

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.chat import session_commands as said
from agent_runtimes.chat.commands import collaborators, sessions_shared

ADDRESS = "01M8P53TTBQCWPW690WYN6S5HM:01M8NTK3FQCP9VVBF92A2ZXVAH"


def _face(uid: str, **more: Any) -> Dict[str, Any]:
    return {"uid": uid, "handle": uid, "name": uid.title(), "avatar_url": "", **more}


def _info(**more: Any) -> Dict[str, Any]:
    return {
        "success": True,
        "address": ADDRESS,
        "name": "Orders",
        "state": "open",
        "mode": "team",
        "agent": {"spec_id": "desk", "name": "Desk", "slug": "desk", "always_on": True},
        "runs_as": _face("acme"),
        "person": _face("bob"),
        "you": {
            "standing": "person",
            "level": "execute",
            "may_share": True,
            "may_rename": True,
        },
        "opened_at": "2026-12-01T10:00:00Z",
        "last_activity_at": "2026-12-01T12:05:00Z",
        "ended_at": "",
        "duration_seconds": 7500,
        "turns": 4,
        "usage": {
            "input_tokens": 12000,
            "output_tokens": 340,
            "reasoning_tokens": 70,
            "total_tokens": 12340,
            "requests": 4,
            "tool_calls": 2,
        },
        "credits": 1.25,
        "runtime": {
            "uid": "01JRUN",
            "engine": "datalayer",
            "environment": "ai-agents-env",
            "image": "registry/ai:1",
        },
        "sharing": {
            "audience": "shared",
            "shared_by": _face("bob"),
            "with": [
                _face("carol", kind="user", level="execute"),
                _face("viv", kind="user", level="view"),
            ],
        },
        "collaborators": [
            _face("carol", kind="user", level="execute"),
            _face("erin", kind="user", level="execute"),
            {
                "uid": "team-1",
                "kind": "team",
                "level": "execute",
                "handle": "",
                "name": "",
            },
        ],
        **more,
    }


class Tux:
    def __init__(self) -> None:
        self.out = io.StringIO()
        self.console = Console(file=self.out, width=140, force_terminal=False)
        self.failed: List[str] = []

    def _failed(self, sentence: str) -> None:
        self.failed.append(sentence)


#: An attached agent of the session that is away, as its presence lists it.
AWAY = {
    "uid": "codex",
    "kind": "agent",
    "name": "Codex",
    "client": "codex",
    "sponsor": {"uid": "bob", "name": "Bob"},
    "away": True,
}


@pytest.fixture
def ai_agents(monkeypatch):
    """Stand in for ai-agents as the chat reads it: every read and write counted."""
    state = {"info": _info(), "reads": 0, "writes": []}

    async def session_info(token, address):
        state["reads"] += 1
        return dict(state["info"])

    async def session_sharing(token, address, document=None):
        state["writes"].append(document)
        return {"success": True}

    async def present_now(tux):
        return [
            {"uid": "carol", "role": "collaborator"},
            {"uid": "helper", "kind": "agent", "name": "Helper"},
        ], ""

    monkeypatch.setattr(cloud_sessions, "session_info", session_info)
    monkeypatch.setattr(cloud_sessions, "session_sharing", session_sharing)

    async def roster_now(tux):
        people, why = await present_now(tux)
        return people, [dict(AWAY)], why

    monkeypatch.setattr(collaborators, "present_now", present_now)
    monkeypatch.setattr(collaborators, "roster_now", roster_now)
    monkeypatch.setattr(said, "_token", lambda: "token")
    monkeypatch.setattr(said, "_address", lambda tux: ADDRESS)
    return state


def test_the_words_of_durations_tokens_and_people():
    assert [said.duration_said(s) for s in (None, 45, 720, 7500, 90000)] == [
        "—",
        "45s",
        "12m",
        "2h 05m",
        "1d 1h",
    ]
    assert [said.tokens_said(n) for n in (980, 12340, 4_210_000)] == [
        "980",
        "12.3k",
        "4.21M",
    ]
    assert said.face_said(_face("ada")) == "Ada (@ada)"
    assert (
        said.face_said({"uid": "team-1", "handle": "", "name": ""}, "team")
        == "team team-1"
    )
    assert said.when_said("2026-12-01T10:00:00Z") == "2026-12-01 10:00 UTC"


def test_info_draws_one_panel_from_one_read_the_connected_ones_lit(ai_agents):
    tux = Tux()
    asyncio.run(said.info(tux))
    drawn = tux.out.getvalue()
    assert ai_agents["reads"] == 1 and not tux.failed
    for words in (
        ADDRESS,
        "Orders",
        "Team mode",
        "Desk",
        "@desk",
        "always on",
        "Acme (@acme)",
        "2h 05m",
        "12.3k",
        "in 12.0k",
        "reasoning 70",
        "1.25",
        "01JRUN",
        "ai-agents-env",
        "registry/ai:1",
        "Carol (@carol)",
        "Shared with",
        "Collaborator, not shared",
        "Helper",
        "Codex",
        "Away",
    ):
        assert words in drawn, words
    people = said.people_of(
        ai_agents["info"],
        [{"uid": "carol"}, {"uid": "helper", "kind": "agent", "name": "Helper"}],
    )
    assert [
        (one["uid"], one["role"], one["permission"], one["present"]) for one in people
    ] == [
        ("bob", "person", "write", False),
        ("carol", "shared", "write", True),
        ("viv", "shared", "read", False),
        ("erin", "collaborator", "—", False),
        ("team-1", "collaborator", "—", False),
        ("helper", "connected", "—", True),
    ]
    # An attached agent that is away is listed, unlit, as away; one present is not.
    with_away = said.people_of(
        ai_agents["info"],
        [{"uid": "helper", "kind": "agent", "name": "Helper"}],
        [AWAY, {"uid": "helper", "kind": "agent", "name": "Helper", "away": True}],
    )
    assert [(one["uid"], one["role"], one["present"]) for one in with_away][-2:] == [
        ("helper", "connected", True),
        ("codex", "away", False),
    ]
    assert said.ROLE_WORDS["away"] == "Away"


def test_rename_goes_to_the_runtime_and_the_terminal_says_the_new_title(monkeypatch):
    asked = []

    class Answer:
        def json(self):
            return {"address": ADDRESS, "name": "Orders, answered"}

    def ask(tux, method, path, **kwargs):
        asked.append((method, path, kwargs.get("json")))
        return Answer()

    monkeypatch.setattr(sessions_shared, "ask", ask)
    monkeypatch.setattr(
        sessions_shared, "current_uid", lambda tux: "01M8NTK3FQCP9VVBF92A2ZXVAH"
    )
    tux = Tux()
    asyncio.run(said.rename(tux, "  Orders,   answered "))
    assert asked == [
        ("PUT", "/01M8NTK3FQCP9VVBF92A2ZXVAH", {"name": "Orders, answered"})
    ]
    assert (
        tux.session_name == "Orders, answered"
        and f"Renamed {ADDRESS}: Orders, answered" in tux.out.getvalue()
    )
    asyncio.run(said.rename(tux, "x" * 201))
    assert (
        tux.failed == ["A session's name is at most 200 characters, not 201."]
        and len(asked) == 1
    )


def test_rename_alone_asks_for_the_name_and_two_quotes_take_it_back(monkeypatch):
    import sys

    from agent_runtimes.chat.commands import sessions as sessions_command

    asked = []

    class Answer:
        def __init__(self, name):
            self.name = name

        def json(self):
            return {"address": ADDRESS, "name": self.name}

    def ask(tux, method, path, **kwargs):
        asked.append(kwargs.get("json"))
        return Answer(kwargs["json"]["name"])

    answers = ["  Hensies, December ", ""]

    async def ask_name(tux):
        return answers.pop(0)

    monkeypatch.setattr(sessions_shared, "ask", ask)
    monkeypatch.setattr(sessions_shared, "current_uid", lambda tux: "S1")
    monkeypatch.setattr(said, "ask_name", ask_name)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    tux = Tux()
    # Alone: the name is asked on a line, and that one write renames.
    asyncio.run(said.rename(tux, ""))
    assert asked == [{"name": "Hensies, December"}]
    assert tux.session_name == "Hensies, December"
    # An empty answer renames nothing.
    asyncio.run(said.rename(tux, ""))
    assert len(asked) == 1 and said.NOTHING_RENAMED in tux.out.getvalue()
    # Two quotes take the name back.
    asyncio.run(said.rename(tux, '""'))
    assert asked[-1] == {"name": ""} and tux.session_name == ""
    assert f"{ADDRESS} has no name now." in tux.out.getvalue()
    # `/sessions rename <name>` is the same function.
    monkeypatch.setattr(sessions_command, "current_uid", lambda tux: "S1")
    asyncio.run(sessions_command.execute(tux, "rename Orders"))
    assert asked[-1] == {"name": "Orders"} and tux.session_name == "Orders"
    # Nobody to ask: the usage, nothing written.
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    asyncio.run(said.rename(tux, ""))
    assert len(asked) == 3 and said.RENAME_USAGE.strip() in tux.out.getvalue()


def test_sharing_lists_who_with_role_and_permission_from_one_read(ai_agents):
    tux = Tux()
    asyncio.run(said.share(tux, ""))
    drawn = tux.out.getvalue()
    assert ai_agents["reads"] == 1 and ai_agents["writes"] == []
    assert (
        "Bob (@bob)" in drawn
        and "Opened it" in drawn
        and "Viv (@viv)" in drawn
        and "read" in drawn
    )
    assert "May be shared with: Erin (@erin), team team-1." in drawn


def test_sharing_adds_and_removes_a_collaborator_in_one_write_of_the_whole_sharing(
    ai_agents,
):
    tux = Tux()
    asyncio.run(said.share(tux, "add @erin read"))
    (document,) = ai_agents["writes"]
    assert document["access"]["view"]["userUids"] == ["viv", "erin"]
    assert document["access"]["execute"]["userUids"] == ["carol"]
    asyncio.run(said.share(tux, "add viv write"))
    assert ai_agents["writes"][-1]["access"]["execute"]["userUids"] == ["carol", "viv"]
    assert ai_agents["writes"][-1]["access"]["view"]["userUids"] == []
    asyncio.run(said.share(tux, "remove carol"))
    assert ai_agents["writes"][-1]["access"]["execute"]["userUids"] == []
    assert not tux.failed


def test_sharing_refuses_in_a_sentence_and_writes_nothing(ai_agents):
    tux = Tux()
    asyncio.run(said.share(tux, "add zed"))
    asyncio.run(said.share(tux, "remove erin"))
    asyncio.run(said.share(tux, "add carol admin"))
    asyncio.run(said.share(tux, "share carol"))
    ai_agents["info"] = _info(
        you={
            "standing": "shared",
            "level": "view",
            "may_share": False,
            "may_rename": False,
        },
        collaborators=[],
    )
    asyncio.run(said.share(tux, "add erin"))
    assert ai_agents["writes"] == []
    assert tux.failed == [
        "zed is no collaborator of this agent: a session is shared within whom its owner made its collaborators (`agent share`).",
        "This session is not shared with Erin (@erin).",
        "A permission is read or write, not 'admin'.",
        said.SHARING_USAGE.strip(),
        said.NOT_YOURS_TO_SHARE,
    ]


def test_share_names_a_ulid_by_uid_anything_else_by_handle():
    google = {"uid": "01JV1VE1T5VG22Z05F6EFBMW8E", "handle": "", "kind": "user"}
    team = {"uid": "01MAA38Z127M2M39DFQC9D0AA1", "handle": "", "kind": "team"}
    erin = {"uid": "01JV1VE1T5VG22Z05F6EFBMW8F", "handle": "erin", "kind": "user"}
    info = {"sharing": {"with": [google]}, "collaborators": [team, erin]}
    assert said.principal_named(info, "01jv1ve1t5vg22z05f6efbmw8e") == google
    assert said.principal_named(info, "01MAA38Z127M2M39DFQC9D0AA1") == team
    assert said.principal_named(info, "@erin") == erin
    # A ULID is never read as a handle, nor a handle as a uid.
    with pytest.raises(said.SessionCommandRefused):
        said.principal_named(info, "01JV1VE1T5VG22Z05F6EFBMW8G")
    with pytest.raises(said.SessionCommandRefused):
        said.principal_named(
            {"collaborators": [{"uid": "erin", "handle": "x"}]}, "erin"
        )


def test_a_person_is_said_by_name_and_handle_a_team_or_organization_by_its_name() -> (
    None
):
    from agent_runtimes.chat.session_commands import face_said

    assert (
        face_said({"uid": "U1", "handle": "ada", "name": "Ada Lovelace"})
        == "Ada Lovelace (@ada)"
    )
    assert face_said({"uid": "U1", "handle": "ada"}) == "@ada"
    assert (
        face_said(
            {
                "uid": "O1",
                "kind": "organization",
                "handle": "bayart",
                "name": "Pharmacie Bayart",
            }
        )
        == "Pharmacie Bayart"
    )
    assert (
        face_said({"uid": "T1", "handle": "", "name": "Elouges"}, "team") == "Elouges"
    )
    # Nobody knows its name: its kind and uid.
    assert face_said({"uid": "T1"}, "team") == "team T1"
    assert face_said({"uid": "U9"}) == "U9"
