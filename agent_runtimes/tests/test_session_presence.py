# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who is in a session now, and from where (`sessions.presence`).

Each live connection to a session — its ui socket, from the web page or the
``agent`` prompt — and each turn posted with none says who is there: the
person their token names, their role (the agent's owner, or a collaborator)
and the channel their client says it is. A socket closed, or silent for too
long, and a post grown old leave. Whoever reads the session reads its
presence (``GET …/sessions/{uid}/presence``), and it is told on the
session's ui socket as it changes.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

import pytest  # noqa: F401 - the fixtures' own
from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.sessions.presence import (
    COLLABORATOR,
    CONNECTED_SECONDS,
    OWNER,
    POSTED_SECONDS,
    SessionPresence,
    channel_asked,
    channel_of_author,
    connected_line,
    presence_changes,
    since_said,
    who_of,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    S,
    as_,
    events_of,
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
    _shared_with_carol,
    platform,
)

ADA = {"kind": "person", "uid": "ada", "name": "Ada", "handle": "ada", "emoji": "🦊"}
BOB = {"kind": "person", "uid": "bob", "name": "Bob", "handle": "bob", "emoji": ""}
ANN_IN_SLACK = {
    "kind": "channel",
    "uid": "channel:1f",
    "name": "Ann",
    "handle": None,
    "emoji": "",
    "channel": {
        "kind": "slack",
        "label": "Slack",
        "place": "channel",
        "name": "general",
        "sigil": "#",
    },
}


class Clock:
    """A wall clock a test moves."""

    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def _presence() -> Tuple[SessionPresence, Clock, List[Tuple[str, List[Any]]]]:
    clock = Clock()
    told: List[Tuple[str, List[Any]]] = []
    return (
        SessionPresence(
            tell=lambda uid, people: told.append((uid, people)), clock=clock
        ),
        clock,
        told,
    )


# --- the registry ---------------------------------------------------------------


def test_a_client_says_its_channel_among_the_known_ones_else_api() -> None:
    assert channel_asked("web") == "web"
    assert channel_asked(" CLI ") == "cli"
    assert channel_asked("slack") == "api"
    assert channel_asked("") == channel_asked(None) == "api"
    # A host's channel is its token's place, never what a client says.
    assert channel_of_author(ANN_IN_SLACK, "web") == "slack"
    assert channel_of_author(ADA, "slack") == "api"
    assert channel_of_author(ADA, "vscode") == "vscode"


def test_each_person_once_the_owner_first_with_their_channels() -> None:
    presence, clock, told = _presence()
    web = presence.connect("S1", BOB, COLLABORATOR, "web")
    clock.now += 60
    cli = presence.connect("S1", ADA, OWNER, "cli")
    presence.connect("S1", ADA, OWNER, "web")
    people = presence.people("S1")
    assert [(p["uid"], p["role"], p["channels"]) for p in people] == [
        ("ada", OWNER, ["cli", "web"]),
        ("bob", COLLABORATOR, ["web"]),
    ]
    assert people[0]["connections"] == 2
    assert people[0]["handle"] == "ada" and people[0]["emoji"] == "🦊"
    # Identity, role, channel and times: nothing of the connection itself.
    assert set(people[0]) == {
        "uid",
        "name",
        "handle",
        "emoji",
        "role",
        "channels",
        "places",
        "since",
        "last_seen",
        "connections",
    }
    # Each change told, the whole list each time.
    assert [len(people) for _, people in told] == [1, 2, 2]
    presence.disconnect("S1", cli)
    assert told[-1][1][0]["channels"] == ["web"]
    presence.disconnect("S1", web)
    assert [p["uid"] for p in presence.people("S1")] == ["ada"]
    assert presence.count("S2") == 0


def test_a_refresh_is_not_told_and_a_silent_socket_leaves() -> None:
    presence, clock, told = _presence()
    socket = presence.connect("S1", BOB, COLLABORATOR, "cli")
    clock.now += CONNECTED_SECONDS - 1
    presence.heard("S1", socket)
    assert len(told) == 1
    clock.now += CONNECTED_SECONDS - 1
    assert presence.count("S1") == 1
    # Nothing heard for longer than the socket's own timeout: gone, and told.
    clock.now += 2
    presence.sweep()
    assert presence.people("S1") == []
    assert told[-1] == ("S1", [])
    assert presence.sessions() == []


def test_a_post_with_no_socket_is_present_a_while_from_where_it_came() -> None:
    presence, clock, _ = _presence()
    presence.posted("S1", ANN_IN_SLACK, COLLABORATOR, "slack")
    presence.posted("S1", BOB, COLLABORATOR, "api")
    people = {p["uid"]: p for p in presence.people("S1")}
    assert people["channel:1f"]["channels"] == ["slack"]
    assert people["channel:1f"]["places"] == ["Slack channel #general"]
    assert who_of(people["channel:1f"]) == "👤 Ann (Slack channel #general)"
    clock.now += POSTED_SECONDS - 1
    presence.posted("S1", BOB, COLLABORATOR, "api")
    clock.now += 2
    assert [p["uid"] for p in presence.people("S1")] == ["bob"]


def test_an_agent_at_work_whose_end_is_never_told_is_told_done() -> None:
    from agent_runtimes.sessions.presence import WORKING_SECONDS

    clock = Clock()
    ended: List[Tuple[str, str]] = []
    presence = SessionPresence(
        clock=clock, ended=lambda session, agent: ended.append((session, agent))
    )
    presence.agent_working("s1", {"uid": "01JAGENT", "name": "Researcher"})
    clock.now += WORKING_SECONDS - 1
    presence.sweep()
    assert ended == []
    presence.posted("s1", ADA, OWNER, "web")
    clock.now += 2
    presence.sweep()
    assert ended == [("s1", "01JAGENT")]
    # Only the agent at work is told done: whoever else left is not.
    clock.now += POSTED_SECONDS
    presence.sweep()
    assert ended == [("s1", "01JAGENT")]


def test_the_end_of_an_agent_at_work_is_told_on_its_session() -> None:
    from agent_teams.mentions.contract import WORKING_OP

    from agent_runtimes.sessions.presence import working_ended

    class Live:
        uid = "s1"
        ops: List[Any] = []

        def show_op(self, op: Any) -> None:
            self.ops.append(op)

    live = Live()
    held_sessions._SESSIONS["s1"] = live  # type: ignore[assignment]
    try:
        working_ended("s1", "01JAGENT")
        working_ended("gone", "01JAGENT")
    finally:
        held_sessions._SESSIONS.pop("s1", None)
    [op] = live.ops
    assert op.body == {WORKING_OP: None, "uid": "01JAGENT"}


def test_a_post_by_somebody_connected_only_refreshes_them() -> None:
    presence, clock, told = _presence()
    presence.connect("S1", ADA, OWNER, "cli")
    clock.now += 30
    presence.posted("S1", ADA, COLLABORATOR, "api")
    presence.posted("S1", ADA, COLLABORATOR, "cli")
    (ada,) = presence.people("S1")
    assert ada["channels"] == ["cli"] and ada["role"] == OWNER
    assert ada["last_seen"] > ada["since"]
    assert len(told) == 1
    # The role a socket said is the one a post is said with.
    assert presence.role_of("S1", "ada") == OWNER
    assert presence.role_of("S1", "bob") == ""


def test_the_terminal_says_who_came_and_left_in_a_quiet_line() -> None:
    bob_web = {**BOB, "role": COLLABORATOR, "channels": ["web"], "places": []}
    bob_both = {**bob_web, "channels": ["cli", "web"]}
    ada = {**ADA, "role": OWNER, "channels": ["cli"], "places": []}
    assert presence_changes([], [ada, bob_web], me="ada") == [
        "● 👤 @bob joined from web"
    ]
    assert presence_changes([bob_web], [bob_both]) == ["● 👤 @bob joined from cli"]
    assert presence_changes([bob_both], [bob_web]) == ["● 👤 @bob left cli"]
    assert presence_changes([ada, bob_web], [ada], me="ada") == ["● 👤 @bob left"]
    line = connected_line(
        {**ada, "channels": ["cli", "web"], "since": "2027-01-01T00:00:00+00:00"},
        now=1798761600.0 + 12 * 60,
    )
    assert line == "🦊 @ada · Owner · cli, web · 12m"
    assert since_said("not a time") == ""


# --- the routes -----------------------------------------------------------------


def _hello(ws: Any, token: str, scope: str) -> Dict[str, Any]:
    ws.send_text(
        json.dumps({"t": "hello", "token": token, "scope": scope, "since": None})
    )
    return dict(ws.receive_json())


def _presence_told(ws: Any) -> List[Dict[str, Any]]:
    """The next presence the socket tells, the ops before it passed over."""
    while True:
        frame = ws.receive_json()
        op = frame.get("op") or {}
        if frame.get("t") == "op" and op.get("id") == "presence":
            return list(op["body"]["presence"])


def test_whoever_reads_the_session_reads_who_is_in_it(
    platform: Platform,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _shared_with_carol(remote, platform, "own-bob")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    # Bob opened it with a post, from no channel said: present from the API.
    said = remote.get(f"{at}/presence", headers=as_("bob"))
    assert said.status_code == 200, said.text
    body = said.json()
    assert (body["held"], body["connected"]) == (True, 1)
    assert [(p["uid"], p["role"], p["channels"]) for p in body["people"]] == [
        ("bob", COLLABORATOR, ["api"])
    ]
    # Carol, it is shared with, follows it from the web.
    with remote.websocket_connect("/api/v1/agents/ui?channel=web") as carol:
        assert _hello(carol, "carol", live.uid)["t"] == "welcome"
        # Ada, the agent's owner, joins it from her terminal: told to Carol.
        with remote.websocket_connect("/api/v1/agents/ui?channel=cli") as ada:
            assert _hello(ada, "ada", live.uid)["t"] == "welcome"
            told = _presence_told(carol)
            while [p["uid"] for p in told] != ["ada", "bob", "carol"]:
                told = _presence_told(carol)
            assert [(p["role"], p["channels"]) for p in told] == [
                (OWNER, ["cli"]),
                (COLLABORATOR, ["api"]),
                (COLLABORATOR, ["web"]),
            ]
            # Read by each of them.
            for reader in ("ada", "bob", "carol"):
                read = remote.get(f"{at}/presence", headers=as_(reader))
                assert read.status_code == 200, read.text
                assert read.json()["connected"] == 3
            # Anybody else: not said to exist.
            assert remote.get(f"{at}/presence", headers=as_("dave")).status_code == 404
            # The agent's owner reads every session anybody is in, at once;
            # its opener their own; somebody it is shared with, none here.
            whole = f"/api/v1/agents/{live.address.split(':')[0]}/presence"
            assert (
                remote.get(whole, headers=as_("ada")).json()["sessions"][live.uid][
                    "connected"
                ]
                == 3
            )
            assert live.uid in remote.get(whole, headers=as_("bob")).json()["sessions"]
            assert remote.get(whole, headers=as_("carol")).json()["sessions"] == {}
        # Ada's terminal closed: she left, and Carol is told.
        told = _presence_told(carol)
        while "ada" in [p["uid"] for p in told]:
            told = _presence_told(carol)
    people = remote.get(f"{at}/presence", headers=as_("bob")).json()["people"]
    assert [p["uid"] for p in people] == ["bob"]


def test_a_client_cannot_say_it_is_somebody_else_nor_a_host(
    platform: Platform,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    at = _shared_with_carol(remote, platform, "own-bob")
    live = held_sessions.session_of(uid("own-bob"))
    assert live is not None
    with remote.websocket_connect("/api/v1/agents/ui?channel=slack") as carol:
        assert _hello(carol, "carol", live.uid)["t"] == "welcome"
        people = {
            p["uid"]: p
            for p in remote.get(f"{at}/presence", headers=as_("bob")).json()["people"]
        }
        # Her token names her; a host's channel is not hers to say.
        assert people["carol"]["channels"] == ["api"]
        assert people["carol"]["role"] == COLLABORATOR
    # A post says where its client is, among the known channels.
    events_of(
        remote.post(
            f"{at}/messages",
            headers={**as_("carol"), "X-Datalayer-Channel": "vscode"},
            json={"text": "From my editor"},
        )
    )
    people = {
        p["uid"]: p
        for p in remote.get(f"{at}/presence", headers=as_("bob")).json()["people"]
    }
    assert people["carol"]["channels"] == ["vscode"]


def test_a_session_kept_and_not_held_has_nobody_in_it(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    from agent_runtimes.tests.test_session_owner_reads import _keep

    _keep("kept-bob", "bob")
    said = remote.get(f"{S()}/{uid('kept-bob')}/presence", headers=as_("bob"))
    assert said.status_code == 200, said.text
    assert (said.json()["held"], said.json()["people"]) == (False, [])


def test_somebody_who_does_not_read_it_is_told_nothing(
    platform: Platform,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "own-bob", "bob")
    said = remote.get(f"{S()}/{uid('own-bob')}/presence", headers=as_("dave"))
    assert said.status_code == 404


# --- the terminal -----------------------------------------------------------------


def _people(*named: Dict[str, Any], channels: Tuple[str, ...] = ("web",)) -> List[Any]:
    return [
        {
            **person,
            "role": OWNER if person["uid"] == "ada" else COLLABORATOR,
            "channels": list(channels),
            "places": [],
            "since": "2027-01-01T00:00:00+00:00",
        }
        for person in named
    ]


def test_the_socket_says_who_was_there_and_who_comes_after() -> None:
    import asyncio

    from agent_runtimes.sessions.said import listen
    from agent_runtimes.tests.test_sessions_said_live import Socket, _op, _said

    before = _people(ADA)
    after = _people(ADA, BOB)
    now = _said("u2", "user", "Bob joins in", "bob", author=BOB)
    socket = Socket(
        2,
        [
            _op(1, {"presence": before}),
            _op(2, _said("u1", "user", "Earlier", "ada", author=ADA)),
            _op(3, {"presence": after}),
            _op(4, now),
        ],
    )
    opened: List[str] = []

    def connect(url: str, subprotocols: Any = None) -> Any:
        opened.append(url)
        return socket

    async def gather() -> List[Dict[str, Any]]:
        return [
            body
            async for body in listen(
                "http://rt", "tok", "S1", channel="web", connect=connect
            )
        ]

    assert asyncio.run(gather()) == [
        {"presence": before, "replayed": True},
        {"presence": after, "replayed": False},
        now,
    ]
    # The reader says the channel it is connected from.
    assert opened == ["ws://rt/api/v1/agents/ui?channel=web"]


def test_join_says_who_comes_in_a_quiet_line_and_keeps_who_is_there(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from agent_runtimes.commands import sessions as command
    from agent_runtimes.sessions import said as said_module

    told = [
        {"presence": _people(ADA), "replayed": True},
        {"presence": _people(ADA, BOB), "replayed": False},
        {"presence": _people(ADA), "replayed": False},
    ]

    async def listening(base: str, bearer: str, session_uid: str, **said: Any) -> Any:
        assert said["channel"] == "cli"
        for body in told:
            yield body

    monkeypatch.setattr(said_module, "listen", listening)
    seen: Dict[str, Any] = {}
    command.follow_said("http://rt", "tok", "S1", seen).join(timeout=5)
    assert capsys.readouterr().out.splitlines() == [
        "● 👤 @bob joined from web",
        "● 👤 @bob left",
    ]
    assert [p["uid"] for p in seen["people"]] == ["ada"]


def test_agent_sessions_who_says_who_is_connected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx
    from typer.testing import CliRunner

    from agent_runtimes.commands import sessions as command
    from agent_runtimes.sessions.places import RuntimePlace

    asked: List[str] = []

    class Runtime_:
        def request(self, method: str, url: str, **_: Any) -> httpx.Response:
            asked.append(f"{method} {url}")
            return httpx.Response(
                200,
                json={
                    "address": "01AGENT:01SESSION",
                    "held": True,
                    "connected": 2,
                    "people": _people(ADA, BOB, channels=("cli", "web")),
                },
                request=httpx.Request(method, url),
            )

    place = RuntimePlace(base="http://rt", agent_uid="01AGENT", client=Runtime_())
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    monkeypatch.setattr(command, "reached_session", lambda *a, **k: (place, None))
    said = CliRunner().invoke(command.app, ["who", "01AGENT:01SESSION"])
    assert said.exit_code == 0, said.output
    assert asked == ["GET http://rt/api/v1/agents/01AGENT/sessions/01SESSION/presence"]
    lines = said.output.splitlines()
    assert lines[0] == "Connected to session 01AGENT:01SESSION (2)"
    assert lines[1].startswith("  🦊 @ada · Owner · cli, web · ")
    assert lines[2].startswith("  👤 @bob · Collaborator · cli, web · ")
    as_json = CliRunner().invoke(command.app, ["who", "01AGENT:01SESSION", "--json"])
    assert json.loads(as_json.output)["connected"] == 2
