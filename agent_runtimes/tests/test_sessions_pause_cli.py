# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions pause|resume <address>`: one session paused on the runtime
that runs it while the agent runs on, its other sessions untouched; resumed
with its conversation back. CRIU is a runtime's, refused on a session.

The real session routes run in process (`test_app_sessions`); the command's
client is the test's.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from agent_runtimes.commands import sessions as command
from agent_runtimes.memory import register_memory_backend, unregister_memory_backend
from agent_runtimes.sessions.places import NOTHING_RUNS_HERE, LocalPlace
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
from agent_runtimes.tests.test_sessions_command import Signed, _open

runner = CliRunner()

AGENT = "notes-assistant"


class Memory:
    """The agent's memory: what each session gave it, by session."""

    def __init__(self) -> None:
        self.given: Dict[str, List[Dict[str, Any]]] = {}

    async def add(
        self, messages: List[Dict[str, Any]], metadata: Any = None, *, session: str
    ) -> None:
        self.given.setdefault(session, []).extend(dict(m) for m in messages)


@pytest.fixture()
def memory() -> Iterator[Memory]:
    """A memory registered for the agent, for the length of a test.

    Yields
    ------
    Memory
        What the sessions gave it.
    """
    kept = Memory()
    register_memory_backend(AGENT, kept)  # type: ignore[arg-type]
    try:
        yield kept
    finally:
        unregister_memory_backend(AGENT)


@pytest.fixture()
def fake(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Runtime]:
    """The runtime, its agent made, the command's client signing as Ada.

    Yields
    ------
    Runtime
        The runtime the command reaches.
    """
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(command, "_token", lambda: "")
    runtime.make(AGENT, ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    command.use_client(lambda server: Signed(remote))
    try:
        yield runtime
    finally:
        command.use_client(None)


def _state(client: TestClient, session_uid: str) -> str:
    return str(client.get(f"{S()}/{session_uid}", headers=as_("ada")).json()["state"])


def _says(client: TestClient, session_uid: str, text: str) -> int:
    return client.post(
        f"{S()}/{session_uid}/messages", headers=as_("ada"), json={"text": text}
    ).status_code


def test_a_session_paused_leaves_its_agent_and_its_other_sessions_running(
    fake: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
    memory: Memory,
) -> None:
    first, other = uid("session-p001"), uid("session-p002")
    address = _open(remote, first, opener="Remember: my cat is called Miso.")
    _open(remote, other, opener="Hello from the other session.")

    paused = runner.invoke(command.app, ["pause", address])
    assert paused.exit_code == 0, paused.output
    assert paused.output.splitlines() == [
        f"Paused {address} (1 turn): its agent runs on, with its other sessions. "
        f"Go on with it: agent sessions resume {address}",
        "Its memory was given 2 messages of the conversation.",
    ]
    # The conversation was given to the agent's memory, under its session.
    assert memory.given[first][0]["content"].startswith(
        "Remember: my cat is called Miso."
    )
    assert other not in memory.given
    assert _state(remote, first) == "paused"
    # The other session is open and answers: the agent runs on.
    assert _state(remote, other) == "open"
    assert _says(remote, other, "Still there?") < 300
    # The paused one takes nothing until it is resumed.
    assert _says(remote, first, "More") == 409

    again = runner.invoke(command.app, ["pause", address])
    assert again.exit_code == 1 and "is paused already" in again.output

    resumed = runner.invoke(command.app, ["resume", address])
    assert resumed.exit_code == 0, resumed.output
    assert resumed.output.strip() == (
        f"Resumed {address} (open): 1 turn given back. "
        f"Go on with it: agent --resume {address}"
    )
    assert _state(remote, first) == "open"
    # Its conversation is back, and goes on.
    thread = remote.get(f"{S()}/{first}/messages", headers=as_("ada")).json()
    said = [m["content"] for m in thread["messages"] if m["role"] == "user"]
    assert said[0].startswith("Remember: my cat is called Miso.")
    assert _says(remote, first, "What is my cat called?") < 300

    open_already = runner.invoke(command.app, ["resume", address])
    assert open_already.exit_code == 1 and "is open, not paused" in open_already.output


def test_an_open_session_its_runtime_holds_no_more_is_held_again_and_paused(
    fake: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    from agent_runtimes.agents import sessions

    session = uid("session-p005")
    address = _open(remote, session)
    # A runtime the Operator resumed holds none of its sessions until asked:
    # its store keeps each, open.
    sessions._SESSIONS.clear()
    paused = runner.invoke(command.app, ["pause", address])
    assert paused.exit_code == 0, paused.output
    assert paused.output.startswith(f"Paused {address} (1 turn): its agent runs on")
    assert _state(remote, session) == "paused"


def test_a_session_is_not_paused_with_criu(
    fake: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    address = _open(remote, uid("session-p003"))
    refused = runner.invoke(command.app, ["pause", address, "--criu"])
    assert refused.exit_code == 1
    assert (
        "A CRIU checkpoint is of a whole runtime, never of one session in it"
        in refused.output
    )
    assert "`agent runtimes pause <uid> --criu`" in refused.output
    # Nothing was asked of the runtime: the session runs on.
    assert _state(remote, uid("session-p003")) == "open"


def test_a_session_in_this_machines_files_is_not_paused_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from agent_runtimes.sessions.capability import SessionsRefused
    from agent_runtimes.utils.ulid import new_ulid

    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    place = LocalPlace(new_ulid(), agent_spec_id=AGENT)
    session = uid("session-p004")
    for verb in (place.pause, place.resume):
        with pytest.raises(SessionsRefused) as refused:
            asyncio.run(verb(session))
        assert refused.value.status == 409
        assert refused.value.reason == NOTHING_RUNS_HERE.format(
            place.address_of(session)
        )
