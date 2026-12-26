# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A paused session on Datalayer is read at the runtime that holds it.

A runtime holds a paused session as it holds an open one: `agent sessions
messages` and `show` read it there — a collaborator's own session of an
agent shared with them at the agent's address, the agent's owner reading
another person's at their own runtime — and say "no runtime" only when
none runs, naming a runtime to resume only when it is the reader's own.
`join` reads a paused one and posts nothing in it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions as command
from agent_runtimes.sessions.places import RuntimePlace
from agent_runtimes.utils.ulid import new_ulid

runner = CliRunner()

AGENT = new_ulid()
SESSION = new_ulid()
ADDRESS = f"{AGENT}:{SESSION}"
OWNERS_RUNTIME = new_ulid()
SHARED = "https://teas.agent.datalayer.ai"
OWN = "https://my-runtime.datalayer.run"


@dataclass
class Held(RuntimePlace):
    """A runtime holding the session: what its routes answer."""

    state: str = "paused"
    said: List[str] = field(default_factory=list)

    async def messages(self, session_uid: str) -> Dict[str, Any]:
        return {
            "address": ADDRESS,
            "state": self.state,
            "owner_uid": "",
            "messages": [
                {
                    "role": "user",
                    "content": "remember that my favourite colour is green",
                    "author": {"kind": "person", "uid": "test1", "name": "Test One"},
                }
            ],
        }

    async def get(self, session_uid: str) -> Dict[str, Any]:
        return {"address": ADDRESS, "uid": SESSION, "state": self.state, "turns": 1}

    async def say(
        self, text: str, session_uid: str = "", **kwargs: Any
    ) -> Dict[str, Any]:
        self.said.append(text)
        return {"status": "completed", "answer": "ok", "failure_cause": None}


@dataclass
class World:
    """What Datalayer answers the reader."""

    mine: Optional[Dict[str, Any]] = None
    """The reader's own session, as the Operator lists it; None: not theirs."""
    runtimes: Dict[str, str] = field(default_factory=dict)
    """The reader's runtimes: uid -> address ('' when not running)."""
    shared: str = ""
    """The address of the agent shared with the reader, '' for none."""
    others: Optional[Dict[str, Any]] = None
    """Another person's session in the owner's everyone listing."""
    running: Dict[Tuple[str, str], str] = field(default_factory=dict)
    """The reader's running runtimes by (agent, deployment): their address."""
    places: List[Tuple[str, str]] = field(default_factory=list)
    held: Dict[str, Held] = field(default_factory=dict)


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[World]:
    said = World()
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(command, "_token", lambda: "the-token")
    command.use_client(None)

    def of_cloud_session(token: str, session_uid: str) -> Tuple[str, Dict[str, Any]]:
        if said.mine is None:
            raise command.SessionsRefused(
                f"No session {session_uid} of yours is on Datalayer: `agent sessions ls --cloud` lists them."
            )
        return str((said.mine.get("runs_on") or {}).get("uid") or ""), said.mine

    def base_of(token: str, runtime_uid: str) -> str:
        if runtime_uid not in said.runtimes:
            raise command.SessionsRefused(
                f"Runtime {runtime_uid} could not be read: 404."
            )
        if not said.runtimes[runtime_uid]:
            raise command.RuntimeNotRunning(
                f"Runtime {runtime_uid} has no address while it is paused."
            )
        return said.runtimes[runtime_uid]

    def place(server: str, agent_uid: str, token: str) -> Held:
        said.places.append((server, agent_uid))
        return said.held.setdefault(server, Held(base=server, agent_uid=agent_uid))

    async def kept_nothing(token: str, address: str) -> None:
        return None

    monkeypatch.setattr(command, "_runtime_of_cloud_session", of_cloud_session)
    monkeypatch.setattr(command, "_runtime_base_of", base_of)
    monkeypatch.setattr(command, "_shared_address_of", lambda token, uid: said.shared)
    monkeypatch.setattr(
        command,
        "_running_runtime_of_agent",
        lambda token, agent, deployment: said.running.get((agent, deployment), ""),
    )
    monkeypatch.setattr(command, "runtime_place", place)
    monkeypatch.setattr(
        command, "others_session", lambda token, address, agent="": said.others
    )
    monkeypatch.setattr(cloud_sessions, "kept_conversation", kept_nothing)
    yield said


def _paused_of_mine(runtime: str = OWNERS_RUNTIME) -> Dict[str, Any]:
    return {
        "address": ADDRESS,
        "state": "paused",
        "deployment_uid": "dep-1",
        "runs_on": {"kind": "runtime", "uid": runtime},
        "title": "Colours",
        "turns": 1,
    }


def test_a_collaborator_reads_their_paused_session_at_the_agents_address(
    world: World,
) -> None:
    world.mine = _paused_of_mine()
    world.shared = SHARED
    result = runner.invoke(command.app, ["messages", ADDRESS])
    assert result.exit_code == 0, result.output
    assert world.places == [(SHARED, AGENT)]
    assert "paused" in result.output and "read only" in result.output
    assert "my favourite colour is green" in result.output
    # Nobody tells them to resume the owner's runtime.
    assert OWNERS_RUNTIME not in result.output


def test_a_collaborator_is_shown_their_paused_session_from_the_runtime(
    world: World,
) -> None:
    world.mine = _paused_of_mine()
    world.shared = SHARED
    result = runner.invoke(command.app, ["show", ADDRESS])
    assert result.exit_code == 0, result.output
    assert world.places == [(SHARED, AGENT)]
    assert OWNERS_RUNTIME not in result.output


def test_a_paused_session_whose_runtime_is_not_theirs_names_nothing_to_resume(
    world: World,
) -> None:
    world.mine = _paused_of_mine()
    session = command.kept_cloud_session(ADDRESS, token="the-token")
    assert session is not None
    assert "resume" not in session
    with pytest.raises(command.SessionsRefused) as refused:
        command.place_of_address(ADDRESS, token="the-token")
    assert OWNERS_RUNTIME not in str(refused.value)


def test_a_paused_session_on_my_runtime_not_running_says_to_resume_it(
    world: World,
) -> None:
    mine = new_ulid()
    world.mine = _paused_of_mine(mine)
    world.runtimes[mine] = ""
    with pytest.raises(command.SessionsRefused) as refused:
        command.place_of_address(ADDRESS, token="the-token")
    assert "no runtime running it" in str(refused.value)
    assert f"agent runtimes resume {mine} --wait" in str(refused.value)
    session = command.kept_cloud_session(ADDRESS, token="the-token")
    assert session is not None
    assert session["resume"] == f"agent runtimes resume {mine} --wait"


def test_a_paused_session_on_my_running_runtime_is_read_there(world: World) -> None:
    mine = new_ulid()
    world.mine = _paused_of_mine(mine)
    world.runtimes[mine] = OWN
    assert command.kept_cloud_session(ADDRESS, token="the-token") is None
    place = command.place_of_address(ADDRESS, token="the-token")
    assert isinstance(place, Held) and place.base == OWN


def test_the_owner_reads_another_persons_paused_session_at_their_runtime(
    world: World,
) -> None:
    world.runtimes[OWNERS_RUNTIME] = OWN
    world.others = {
        "address": ADDRESS,
        "state": "paused",
        "owner_uid": "test1",
        "runs_on": {"kind": "runtime", "uid": OWNERS_RUNTIME},
    }
    for verb in ("messages", "show"):
        result = runner.invoke(command.app, [verb, ADDRESS])
        assert result.exit_code == 0, (verb, result.output)
        assert "of yours" not in result.output
    assert world.places == [(OWN, AGENT), (OWN, AGENT)]


def test_the_owner_joins_a_paused_session_to_read_it_and_posts_nothing(
    world: World,
) -> None:
    world.runtimes[OWNERS_RUNTIME] = OWN
    world.others = {
        "address": ADDRESS,
        "state": "paused",
        "owner_uid": "test1",
        "runs_on": {"kind": "runtime", "uid": OWNERS_RUNTIME},
    }
    result = runner.invoke(command.app, ["join", ADDRESS, "--say", "hello"])
    assert result.exit_code != 0
    assert "my favourite colour is green" in result.output
    assert "is paused: it is read, not joined" in result.output
    assert world.held[OWN].said == []
    # Open, it is joined.
    world.held[OWN].state = "open"
    world.others["state"] = "open"
    result = runner.invoke(command.app, ["join", ADDRESS, "--say", "hello"])
    assert result.exit_code == 0, result.output
    assert world.held[OWN].said == ["hello"]


def test_the_owners_runtime_not_running_leaves_the_paused_session_unread(
    world: World,
) -> None:
    world.runtimes[OWNERS_RUNTIME] = ""
    world.others = {
        "address": ADDRESS,
        "state": "paused",
        "owner_uid": "test1",
        "runs_on": {"kind": "runtime", "uid": OWNERS_RUNTIME},
    }
    with pytest.raises(command.SessionsRefused):
        command.reached_session(ADDRESS, token="the-token")
    assert world.places == []


def test_a_paused_session_whose_runtime_is_gone_is_resumed_on_the_runtime_that_runs_its_agent_now(
    world: World,
) -> None:
    # The agent redeployed or relaunched onto another runtime of the owner's:
    # the session still names the one that is gone.
    world.mine = _paused_of_mine(new_ulid())
    world.running[(AGENT, "dep-1")] = OWN
    world.shared = SHARED
    place = command.place_of_address(ADDRESS, token="the-token")
    assert world.places == [(OWN, AGENT)]
    assert place.base == OWN


def test_a_runtime_of_the_same_agent_for_another_deployment_does_not_hold_it(
    world: World,
) -> None:
    world.mine = _paused_of_mine(new_ulid())
    world.running[(AGENT, "")] = OWN
    world.shared = SHARED
    command.place_of_address(ADDRESS, token="the-token")
    assert world.places == [(SHARED, AGENT)]
