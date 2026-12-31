# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who may be named in a session (`sessions.team_sends.mentionable`, `routes.mentions`).

Anybody who may post in a session gets the session's members they may
message, as the team tools say them to the caller's own sign-in
(``team_members``), read once and remembered a while. Somebody the session
is shared with to read gets a 403, anybody else a 404.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from agent_teams.mentions.contract import MENTIONABLE_PATH
from fastapi.testclient import TestClient

from agent_runtimes.agents.callers import Caller
from agent_runtimes.mcp.team_client import TeamRefusal, TeamUnreachable
from agent_runtimes.sessions import agent_uid_of, team_sends
from agent_runtimes.sessions.team_sends import PersonTeam, TeamNotRead
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    as_,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    _open,
    owned,
)
from agent_runtimes.tests.test_session_shared_joins import (  # noqa: F401 - fixtures
    Platform,
    platform,
)

#: S's own agent, as an address names it.
OWN = "01JS0AGENT0000000000000000"


def _member(
    agent_uid: str, name: str, run_as: str, *, may: bool = True, **said: Any
) -> Dict[str, Any]:
    """A member, as ``team_members`` answers it."""
    return {
        "agent_uid": agent_uid,
        "name": name,
        "mention": f"@{name.lower()}",
        "reach": "runtime",
        "present": True,
        "status": None,
        "may_message": may,
        "session": f"{agent_uid}:01JOWNSESSION0000000000000",
        "client": None,
        "run_as": run_as,
        "emoji": "",
        "same_account": run_as == "ada",
        **said,
    }


class Tools:
    """The team tools, as asked who is in a session."""

    def __init__(self) -> None:
        self.asked: List[Tuple[str, Dict[str, Any], str]] = []
        self.fails: Any = None
        self.members = [
            _member(OWN, "Notes", "ada"),
            _member("01JCR1T1C00000000000000000", "Critic", "bob"),
            _member(
                "01JRESEARCHER0000000000000",
                "Researcher",
                "ada",
                status="reads",
                emoji="🔬",
            ),
            _member("01JKEEPER00000000000000000", "Keeper", "zoe", may=False),
            _member(
                "01JC0DEX000000000000000000",
                "Codex",
                "ada",
                reach="attached",
                present=False,
                client="codex",
            ),
        ]

    def team_for(self, token: str) -> PersonTeam:
        held = PersonTeam(token)

        async def call(tool: str, arguments: Dict[str, Any], told: Any = None) -> Any:
            self.asked.append((tool, dict(arguments), token))
            if self.fails is not None:
                raise self.fails
            return {"session": arguments["session"], "members": self.members}

        held.call = call  # type: ignore[method-assign, assignment]
        return held


@pytest.fixture()
def tools(monkeypatch: pytest.MonkeyPatch) -> Iterator[Tools]:
    """The team tools stand in: each person's MCP session is the test's.

    Yields
    ------
    Tools
        What the team tools were asked.
    """
    said = Tools()
    monkeypatch.setattr(
        team_sends, "_team_of", lambda caller: said.team_for(str(caller.uid))
    )
    team_sends.forget()
    yield said
    team_sends.forget()


class Live:
    """Hold the session S, of Ada's notes assistant."""

    agent_id = "notes-assistant"
    agent_uid = OWN
    uid = "01JS0000000000000000000000"
    address = f"{OWN}:01JS0000000000000000000000"


def _for(person: str) -> List[Dict[str, Any]]:
    caller = Caller(kind="person", uid=person, handle=person)
    return [dict(row) for row in asyncio.run(team_sends.mentionable(Live(), caller))]


def test_the_members_are_read_once_with_the_posters_own_sign_in(tools: Tools) -> None:
    rows = _for("bob")
    # The members the caller may message, but S's own agent.
    assert [row["mention"] for row in rows] == ["@critic", "@researcher", "@codex"]
    assert tools.asked == [("team_members", {"session": Live.address}, "bob")]
    by = {row["mention"]: row for row in rows}
    # Run as the account S's own agent is run as: the same account.
    assert by["@researcher"]["same_account"] is True
    assert by["@critic"]["same_account"] is False
    # Its emoji, as the team tools say it; none for a member that has none.
    assert (by["@researcher"]["emoji"], by["@critic"]["emoji"]) == ("🔬", "")
    assert by["@critic"]["runs_as"] == {"kind": "user", "handle": "bob"}
    # Whether it is present, what it said it is doing, and what it is.
    assert (by["@researcher"]["present"], by["@researcher"]["status"]) == (
        True,
        "reads",
    )
    assert (by["@codex"]["present"], by["@codex"]["reach"], by["@codex"]["client"]) == (
        False,
        "attached",
        "codex",
    )
    assert "status" not in by["@critic"] and "client" not in by["@critic"]
    # Remembered a while: asked again, no call is made.
    _for("bob")
    assert len(tools.asked) == 1
    # Another person is answered with their own sign-in.
    _for("ada")
    assert tools.asked[-1][2] == "ada"
    # A member that came or left is read again.
    team_sends.forget_members(Live.address)
    _for("bob")
    assert len(tools.asked) == 3


@pytest.mark.parametrize(
    ("fails", "status"),
    [
        (TeamRefusal("team_members", "This session is not yours to read."), 403),
        (TeamUnreachable("The Datalayer MCP server was not reached."), 503),
    ],
)
def test_members_not_read_answer_no_list_rather_than_a_wrong_one(
    tools: Tools, fails: Exception, status: int
) -> None:
    tools.fails = fails
    with pytest.raises(TeamNotRead) as refused:
        _for("carol")
    assert refused.value.status == status
    assert refused.value.reason == (getattr(fails, "sentence", "") or str(fails))
    # Nothing is remembered of a read that failed.
    tools.fails = None
    assert len(_for("carol")) == 3


@pytest.mark.parametrize("unsaid", ["emoji", "same_account"])
def test_a_member_with_no_emoji_or_same_account_is_refused(
    tools: Tools, unsaid: str
) -> None:
    # A server older than agent-teams 1.1.24: nothing is made up in its place.
    del tools.members[1][unsaid]
    with pytest.raises(TeamNotRead) as refused:
        _for("bob")
    assert refused.value.status == 502
    assert "agent-teams 1.1.24" in refused.value.reason
    # Nothing is remembered of it.
    assert team_sends._MEMBERS == {}


def test_nobody_signed_in_is_told_to_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    team_sends.forget()
    with pytest.raises(TeamNotRead) as refused:
        asyncio.run(team_sends.mentionable(Live(), Caller(kind="visitor", uid="")))
    assert refused.value.status == 401


# --- the route ------------------------------------------------------------------


def _mentionable(client: TestClient, session: str, person: str) -> Any:
    """Ask the route as a person."""
    path = MENTIONABLE_PATH.format(
        agent_uid=agent_uid_of("notes-assistant"), session_uid=uid(session)
    )
    return client.get(f"/api/v1{path}", headers=as_(person))


def test_the_route_answers_who_may_post_and_refuses_a_reader(
    tools: Tools,
    owned: Runtime,  # noqa: F811 - the fixture
    platform: Platform,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Answer who may post, refuse a reader, hide the session from others."""
    _open(remote, "team-bob", "bob")
    # Its person.
    answer = _mentionable(remote, "team-bob", "bob")
    assert answer.status_code == 200, answer.text
    mentions = [row["mention"] for row in answer.json()["agents"]]
    assert mentions == ["@notes", "@critic", "@researcher", "@codex"]
    # Somebody it is not shared with is not told it exists.
    assert _mentionable(remote, "team-bob", "carol").status_code == 404
    # Shared to write in: they may post, so they name its members.
    platform.share("team-bob", "bob", "carol")
    shared = _mentionable(remote, "team-bob", "carol")
    assert shared.status_code == 200, shared.text
    assert len(shared.json()["agents"]) == 4
    # Shared to read: told why, names nobody.
    platform.share("team-bob", "bob", "carol", level="view")
    read = _mentionable(remote, "team-bob", "carol")
    assert read.status_code == 403
    assert "read" in read.json()["detail"]
    # The team tools' refusal is the answer, in their sentence.
    team_sends.forget_members()
    tools.fails = TeamRefusal("team_members", "This session has no team.")
    refused = _mentionable(remote, "team-bob", "bob")
    assert refused.status_code == 403
    assert refused.json()["detail"] == "This session has no team."
    # The answer is capped.
    tools.fails = None
    monkeypatch.setattr(
        "agent_teams.mentions.contract.MENTIONABLE_ROWS", 2, raising=True
    )
    assert len(_mentionable(remote, "team-bob", "bob").json()["agents"]) == 2


def test_the_own_agent_and_the_invited_are_said_apart_from_one_read(
    tools: Tools,
) -> None:
    """The session's own agent, and a native agent invited that has not joined:
    neither is offered to be named, and both are said, from the same read."""
    why = "Its sponsor has not approved its key yet."
    tools.members.append(
        _member(
            "01JCLAUDE00000000000000000",
            "Claude",
            "ada",
            reach="attached",
            present=False,
            invited=True,
            why=why,
        )
    )
    caller = Caller(kind="person", uid="bob", handle="bob")
    members = asyncio.run(team_sends.members_of(Live(), caller))
    assert "@claude" not in [
        row["mention"] for row in team_sends._rows(Live(), members)
    ]
    assert team_sends.named_apart(Live(), members) == {
        "own": ["@notes"],
        "invited": [{"mention": "@claude", "name": "Claude", "why": why}],
    }
    assert len(tools.asked) == 1


def test_the_route_says_them_beside_who_may_be_named(
    tools: Tools,
    owned: Runtime,  # noqa: F811 - the fixture
    platform: Platform,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    tools.members.append(
        _member(
            "01JCLAUDE00000000000000000", "Claude", "ada", invited=True, why="Away."
        )
    )
    _open(remote, "team-bob", "bob")
    answer = _mentionable(remote, "team-bob", "bob").json()
    assert "@claude" not in [row["mention"] for row in answer["agents"]]
    assert answer["invited"] == [
        {"mention": "@claude", "name": "Claude", "why": "Away."}
    ]
    assert isinstance(answer["own"], list)
