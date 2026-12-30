# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent named in a session is present while it works (`sessions.presence`).

It joins the people of the session as an agent, from the channel ``agent``,
and leaves as it is done, or after `WORKING_SECONDS` when its end is never
told. `tell_working` says both on the session's ui socket: the
``agent_working`` op, and the presence told again. Each change is told once.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Tuple

import pytest
from agent_teams.mentions.contract import WORKING_OP, AgentWorking

from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.sessions.presence import (
    AGENT_CHANNEL,
    AWAY_KEY,
    COLLABORATOR,
    OWNER,
    PRESENCE_KEY,
    WORKING_SECONDS,
    SessionPresence,
    presence_changes,
    tell_working,
)

S = "01JS0000000000000000000000"
RESEARCHER = "01JR0000000000000000000000"
WRITER = "01JW0000000000000000000000"


def _working(uid: str = RESEARCHER, name: str = "Researcher") -> AgentWorking:
    """Say an agent at work on a mention in S."""
    return {
        "uid": uid,
        "name": name,
        "emoji": "🔬",
        "session": f"{uid}:01JX0000000000000000000000",
        "since": "2026-01-01T00:00:00+00:00",
    }


class Clock:
    """A wall clock a test moves."""

    def __init__(self) -> None:
        """Start at some time."""
        self.now = 1000.0

    def __call__(self) -> float:
        """Say the time."""
        return self.now


def _told() -> Tuple[SessionPresence, List[Tuple[str, List[Dict[str, Any]]]], Clock]:
    """Give a presence, what it tells, and its clock."""
    told: List[Tuple[str, List[Dict[str, Any]]]] = []
    clock = Clock()
    presence = SessionPresence(
        tell=lambda uid, people: told.append((uid, people)), clock=clock
    )
    return presence, told, clock


def test_an_agent_at_work_is_present_as_an_agent_and_leaves_when_done() -> None:
    """Check that an agent at work is present as an agent and leaves when done."""
    presence, told, _ = _told()
    presence.connect(S, {"uid": "ada", "name": "Ada", "handle": "ada"}, OWNER, "web")
    presence.agent_working(S, _working())
    people = presence.people(S)
    assert [person["uid"] for person in people] == ["ada", RESEARCHER]
    agent = people[1]
    assert (agent["kind"], agent["role"], agent["channels"]) == (
        "agent",
        COLLABORATOR,
        [AGENT_CHANNEL],
    )
    assert (agent["name"], agent["emoji"], agent["handle"]) == (
        "Researcher",
        "🔬",
        None,
    )
    assert agent["session"].startswith(RESEARCHER)
    # A person is said as before: no kind of theirs.
    assert "kind" not in people[0]
    assert presence_changes(people[:1], people, me="ada") == [
        "● 🔬 Researcher joined from agent"
    ]
    presence.agent_done(S, RESEARCHER)
    assert [person["uid"] for person in presence.people(S)] == ["ada"]
    # Told once per change: Ada came, the agent came, the agent left.
    assert len(told) == 3


def test_working_again_is_no_change_and_two_agents_are_told_apart() -> None:
    """Check that working again is no change and two agents are told apart."""
    presence, told, _ = _told()
    presence.agent_working(S, _working())
    presence.agent_working(S, _working())
    presence.agent_working(S, _working(WRITER, "Writer"))
    assert len(told) == 2
    assert {person["uid"] for person in presence.people(S)} == {RESEARCHER, WRITER}
    presence.agent_done(S, "01JNOBODY00000000000000000")
    assert len(told) == 2


def test_an_agent_whose_end_is_never_told_leaves_after_its_backstop() -> None:
    """Check that an agent whose end is never told leaves after its backstop."""
    presence, told, clock = _told()
    presence.agent_working(S, _working())
    clock.now += WORKING_SECONDS - 1
    assert presence.count(S) == 1
    clock.now += 2
    assert presence.count(S) == 0
    assert told[-1] == (S, [])


def test_an_agent_at_work_is_named_by_its_uid() -> None:
    """Check that an agent at work is named by its uid."""
    presence, _, _ = _told()
    with pytest.raises(ValueError):
        presence.agent_working(S, {**_working(), "uid": ""})


class Live:
    """A session, as far as telling its ui socket goes."""

    uid = S

    def show_op(self, op: Any) -> None:
        """Say an op on the session's ui socket."""
        held_sessions.UI_HUB.emit(op)


@pytest.fixture()
def hub() -> Iterator[None]:
    """Start from a runtime that holds nothing.

    Yields
    ------
    None
        While the test runs.
    """
    held_sessions.forget_sessions()
    yield
    held_sessions.forget_sessions()


def _ops() -> List[Dict[str, Any]]:
    """Read the ops said on S's ui socket."""
    return [frame.op.model_dump() for frame in held_sessions.UI_HUB.ops(S)]


def test_tell_working_says_the_op_and_the_presence_on_the_sessions_socket(
    hub: None,
) -> None:
    """Check that tell working says the op and the presence on the sessions socket."""
    tell_working(Live(), _working())
    tell_working(Live(), None, uid=RESEARCHER)
    ops = _ops()
    assert [op["id"] for op in ops] == [
        PRESENCE_KEY,
        f"{WORKING_OP}:{RESEARCHER}",
        PRESENCE_KEY,
        f"{WORKING_OP}:{RESEARCHER}",
    ]
    came, started, left, ended = ops
    assert [person["uid"] for person in came["body"][PRESENCE_KEY]] == [RESEARCHER]
    assert started["body"] == {WORKING_OP: dict(_working())}
    assert left["body"] == {PRESENCE_KEY: [], AWAY_KEY: []}
    assert ended["body"] == {WORKING_OP: None, "uid": RESEARCHER}
    assert all(op["op"] == "meta" and op["scope"] == S for op in ops)


def test_tell_working_names_the_agent_it_ends(hub: None) -> None:
    """Check that tell working names the agent it ends."""
    with pytest.raises(ValueError):
        tell_working(Live(), None)
    assert _ops() == []


def test_an_attached_agent_is_present_with_its_client_and_sponsor() -> None:
    """Check that an attached agent's presence says it is one, its client and its sponsor; a person's says none."""
    presence, _, _ = _told()
    presence.connect(
        S,
        {"uid": "ada", "name": "Ada", "handle": "ada", "kind": "person"},
        OWNER,
        "web",
    )
    presence.connect(
        S,
        {
            "kind": "agent",
            "uid": WRITER,
            "name": "Claude Code",
            "handle": None,
            "emoji": "",
            "client": "claude-code",
            "sponsor": {"uid": "ada", "name": "Ada"},
            "session": f"{WRITER}:01JX0000000000000000000000",
        },
        COLLABORATOR,
        "api",
    )
    people = {person["uid"]: person for person in presence.people(S)}
    assert "kind" not in people["ada"] and "client" not in people["ada"]
    attached = people[WRITER]
    assert attached["kind"] == "agent"
    assert attached["client"] == "claude-code"
    assert attached["sponsor"] == {"uid": "ada", "name": "Ada"}
    assert "session" not in attached
