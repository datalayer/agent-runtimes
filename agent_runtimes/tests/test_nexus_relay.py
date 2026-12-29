# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A person's ``@agent`` in a session runs that agent in a session of its own,
and its answer is posted back, stamped ``agent``, to everybody in the session.

Two agents on one test runtime: Bob opens a session of *Notes Assistant* (S)
and names ``@researcher``; Ada, the agent's owner, follows S on its ui socket.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterator, List, Optional

import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.context.identities import set_request_user_jwt
from agent_runtimes.nexus import relay
from agent_runtimes.nexus.contract import AgentWorking, Mentionable
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    ASSISTANT,
    Runtime,
    S,
    as_,
    events_of,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    DEPLOYED,
    _open,
    owned,
)

RESEARCHER = {**ASSISTANT, "id": "researcher", "name": "Researcher"}


class Relayed:
    """What the relay was given in place of the platform's: who may be named, who works."""

    def __init__(self) -> None:
        self.usable: Dict[str, bool] = {}
        self.working: List[Optional[AgentWorking]] = []
        self.ended: List[str] = []

    async def mentionable_for(self, live: Any, caller: Any) -> List[Mentionable]:
        if not self.usable.get(caller.uid):
            return []
        return [
            {
                "agent_uid": agent_uid_of("researcher"),
                "name": "Researcher",
                "mention": "@researcher",
                "emoji": "🔬",
                "runs_as": {"kind": "user", "handle": "ada"},
                "same_account": True,
            }
        ]

    def tell_working(
        self, live: Any, working: Optional[AgentWorking], *, uid: str = ""
    ) -> None:
        self.working.append(working)
        if working is None:
            self.ended.append(uid)


@pytest.fixture()
def relayed(owned: Runtime) -> Iterator[Relayed]:  # noqa: F811 - the fixture
    """Both agents made; the relay reads who may be named from the test.

    Yields
    ------
    Relayed
        What the relay told.
    """
    owned.make("researcher", RESEARCHER, DEPLOYED)
    told = Relayed()
    relay.use(mentionable_for=told.mentionable_for, tell_working=told.tell_working)
    yield told
    relay.forget()


def _hello(ws: Any, token: str, scope: str) -> Dict[str, Any]:
    ws.send_text(
        json.dumps({"t": "hello", "token": token, "scope": scope, "since": None})
    )
    return dict(ws.receive_json())


def _said_on(ws: Any, wanted: Any) -> Dict[str, Any]:
    """The next ``said`` the socket tells that ``wanted`` accepts."""
    while True:
        frame = ws.receive_json()
        op = frame.get("op") or {}
        said = (op.get("body") or {}).get("said") if frame.get("t") == "op" else None
        if isinstance(said, dict) and wanted(said):
            return dict(op["body"])


def _messages(client: TestClient, at: str) -> List[Dict[str, Any]]:
    read = client.get(f"{at}/messages", headers=as_("bob"))
    assert read.status_code == 200, read.text
    return list(read.json()["messages"])


def _agents_said(client: TestClient, at: str, count: int = 1) -> List[Dict[str, Any]]:
    """The messages of S an agent posted, once ``count`` are there (20 s at most)."""
    deadline = time.monotonic() + 20
    while True:
        said = [
            m
            for m in _messages(client, at)
            if (m.get("author") or {}).get("kind") == "agent"
        ]
        if len(said) >= count or time.monotonic() > deadline:
            return said
        time.sleep(0.05)


def test_a_mention_runs_the_agent_in_its_own_session_and_its_answer_reaches_everybody(
    relayed: Relayed,
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    relayed.usable["bob"] = True
    _open(remote, "s-bob", "bob")
    live = held_sessions.session_of(uid("s-bob"))
    assert live is not None
    at = f"{S()}/{live.uid}"
    with remote.websocket_connect("/api/v1/agents/ui?channel=web") as ada:
        assert _hello(ada, "ada", live.uid)["t"] == "welcome"
        events_of(
            remote.post(
                f"{at}/messages",
                headers=as_("bob"),
                json={"text": "@researcher what is a monad?"},
            )
        )
        [answer] = _agents_said(remote, at)
        researcher = agent_uid_of("researcher")
        author = answer["author"]
        assert (author["kind"], author["uid"], author["name"], author["emoji"]) == (
            "agent",
            researcher,
            "Researcher",
            "🔬",
        )
        assert author["handle"] is None
        assert author["runs_as"] == {"kind": "user", "handle": "ada"}
        assert answer["content"].startswith("Heard ")
        # It ran in a session of its own, opened for Bob, on S.
        own_uid = author["session"].split(":")[1]
        own = held_sessions.session_of(own_uid)
        assert own is not None and own.agent_id == "researcher"
        assert own.runs_on == {"kind": "session", "address": live.address}
        assert own.opened_by.uid == "bob"
        assert author["session"] == own.address
        # What it was told: the mention under its provenance header.
        [prompt] = owned.models["researcher"].prompts
        assert prompt.startswith("From ")
        # Ada, who did not post, reads it on the ui socket.
        told = _said_on(
            ada, lambda said: (said.get("author") or {}).get("kind") == "agent"
        )
        assert told["by"] == researcher
        assert told["said"]["content"] == answer["content"]
        # Everybody saw it working, then done.
        assert relayed.working[0] is not None
        assert relayed.working[0]["uid"] == researcher
        assert relayed.working[0]["session"] == own.address
        assert relayed.ended == [researcher]
    # No ping-pong: S's agent ran for Bob's two messages only, and the
    # researcher once; its answer in S named nobody it ran.
    assert len(owned.models["notes-assistant"].prompts) == 2
    assert len(owned.models["researcher"].prompts) == 1
    # A second mention reuses its session.
    events_of(
        remote.post(
            f"{at}/messages", headers=as_("bob"), json={"text": "@researcher and why?"}
        )
    )
    second = _agents_said(remote, at, 2)
    assert len(second) == 2
    assert second[1]["author"]["session"] == own.address
    assert len(owned.models["researcher"].prompts) == 2
    # Run as the same account: S's messages go with it.
    assert "<context>" in owned.models["researcher"].prompts[1]


def test_the_same_message_runs_an_agent_once(
    relayed: Relayed,
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    relayed.usable["bob"] = True
    _open(remote, "s-once", "bob")
    live = held_sessions.session_of(uid("s-once"))
    assert live is not None
    at = f"{S()}/{live.uid}"

    async def twice() -> None:
        # As Bob's request would: his token, read as the relay starts.
        set_request_user_jwt("bob")
        relay.relay_mentions(live, "@researcher hi", live.opened_by, "x1")
        relay.relay_mentions(live, "@researcher hi", live.opened_by, "x1")

    assert remote.portal is not None
    remote.portal.call(twice)
    assert len(_agents_said(remote, at)) == 1
    time.sleep(0.5)
    assert len(owned.models["researcher"].prompts) == 1
    assert len(_agents_said(remote, at)) == 1


def test_an_agent_not_shared_with_the_poster_is_refused_in_a_sentence(
    relayed: Relayed,
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open(remote, "s-carol", "bob")
    live = held_sessions.session_of(uid("s-carol"))
    assert live is not None
    at = f"{S()}/{live.uid}"
    with remote.websocket_connect("/api/v1/agents/ui?channel=web") as ada:
        assert _hello(ada, "ada", live.uid)["t"] == "welcome"
        events_of(
            remote.post(
                f"{at}/messages", headers=as_("bob"), json={"text": "@researcher go"}
            )
        )
        told = _said_on(ada, lambda said: "not yours to run" in str(said["content"]))
        assert told["said"]["content"] == (
            "@researcher is not yours to run: ask its owner to share it with you to run."
        )
    assert owned.models["researcher"].prompts == []
    # Told, never kept.
    assert all("not yours" not in str(m["content"]) for m in _messages(remote, at))


def test_an_agents_message_relays_nothing(
    relayed: Relayed,
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    relayed.usable["bob"] = True
    _open(remote, "s-agent", "bob")
    live = held_sessions.session_of(uid("s-agent"))
    assert live is not None
    agent = {"kind": "agent", "uid": agent_uid_of("researcher")}

    async def posted_by_an_agent() -> None:
        relay.relay_mentions(live, "@researcher loop", _As(agent), "m1")

    assert remote.portal is not None
    remote.portal.call(posted_by_an_agent)
    time.sleep(0.3)
    assert owned.models["researcher"].prompts == []


class _As:
    """A caller of a kind that is no person."""

    def __init__(self, said: Dict[str, Any]) -> None:
        self.kind = said["kind"]
        self.uid = said["uid"]
