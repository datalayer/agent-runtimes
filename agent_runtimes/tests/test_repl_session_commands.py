# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The REPL's session commands: `/sessions`, `/resume <n|address>`,
`/swap <agent>`, `/sessions fork`, `/sessions export [file]` through
`AgentSession`, each against a fake session; `/swap` shows the sentence;
`/browser` unchanged.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator, List

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agent.session import AgentSession
from agent_runtimes.agents import sessions
from agent_runtimes.chat.commands import resume, swap
from agent_runtimes.chat.commands import sessions as sessions_command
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

HARNESS_AGENT = "coding-agent-codex"


class Console:
    def __init__(self) -> None:
        self.lines: List[str] = []

    def print(self, text: Any = "", **kwargs: Any) -> None:
        self.lines.append(str(text))


@pytest.fixture()
def tux(
    runtime: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Any]:  # noqa: F811 - the fixtures
    """A REPL bound to the test runtime: httpx reaches the TestClient, signed as Ada."""
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})

    def request(
        method: str, url: str, headers: Any = None, timeout: Any = None, **kwargs: Any
    ) -> Any:
        return remote.request(
            method, url.replace("http://runtime", ""), headers=headers, **kwargs
        )

    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, json, headers, timeout: remote.post(
            url.replace("http://runtime", ""), json=json, headers=headers
        ),
    )

    async def rebound(live: Any, agent: str, request: Any) -> None:
        return None

    sessions.use_rebinder(rebound)
    session = AgentSession(
        server_url="http://runtime",
        agent_id="notes-assistant",
        token="ada",
        agent_uid=agent_uid_of("notes-assistant"),
    )
    made = SimpleNamespace(
        console=Console(),
        server_url="http://runtime",
        session=session,
        agent_id="notes-assistant",
    )
    try:
        yield made
    finally:
        sessions.use_rebinder(None)


def _open(client: TestClient, session_uid: str, opener: str = "One") -> None:
    events_of(
        client.post(
            S(),
            headers=as_("ada"),
            json={
                "agentspec_uid": "app-1",
                "version": 3,
                "opener": opener,
                "session_uid": session_uid,
            },
        )
    )


def _run(command: Any, tux: Any, argv: str = "") -> List[str]:
    tux.console.lines.clear()
    asyncio.run(command.execute(tux, argv))
    return list(tux.console.lines)


def test_the_commands_act_on_the_session_this_conversation_is(
    tux: Any,
    remote: TestClient,  # noqa: F811 - the fixture
    tmp_path: Path,
) -> None:
    from agent_shield.policy import Harnesses, Policy

    from agent_runtimes.guardrails import managed_policies
    from agent_runtimes.tests.test_shield_policies import FakeIam, served

    managed_policies.use_source(
        FakeIam(
            served(Policy(scope="organization", harnesses=Harnesses(admit=["codex"])))
        )
    )
    address = f"{agent_uid_of('notes-assistant')}:{uid('session-r101')}"
    try:
        _open(remote, uid("session-r101"), opener="Hello there")
        remote.post(f"{S()}/{uid('session-r101')}/stop", headers=as_("ada"))
        # Not a session yet: /swap, /sessions fork and /sessions export say so.
        for command, argv in (
            (swap, HARNESS_AGENT),
            (sessions_command, "fork"),
            (sessions_command, "export"),
        ):
            [said] = _run(command, tux, argv)
            assert "This conversation is not a session yet" in said
        listed = _run(sessions_command, tux)
        assert any(
            line.startswith(f"  1  {address}  local  paused") and "1 turn" in line
            for line in listed
        ), listed
        [resumed] = _run(resume, tux, "1")
        assert resumed == (
            f"Resumed {address} (notes-assistant, local): 1 turn replayed. "
            "Your next message goes on with it; /pause, /swap and the /sessions family act on it."
        )
        assert (
            tux.session.session_uid == uid("session-r101")
            and tux.session.conversation_id == uid("session-r101")
        )
        assert any(
            line.startswith(f"❯ 1  {address}") for line in _run(sessions_command, tux)
        )
        told, swapped = _run(swap, tux, HARNESS_AGENT)
        assert told.startswith(
            f'{HARNESS_AGENT} is told: "This conversation was with notes-assistant until turn 1; from here it is with Codex.'
        )
        assert swapped == f"Swapped. {HARNESS_AGENT} answers from here."
        assert tux.agent_id == HARNESS_AGENT and tux.session.said.startswith(
            "This conversation was with"
        )
        [forked] = _run(sessions_command, tux, "fork")
        assert forked.startswith(f"Forked as {agent_uid_of('notes-assistant')}:")
        assert "(1 turn): `/sessions " in forked
        out = tmp_path / "r101.session.json"
        [exported] = _run(sessions_command, tux, f"export {out}")
        assert exported.startswith(f"Exported {address}: ") and f"→ {out}." in exported
        assert json.loads(out.read_text())["session_uid"] == uid("session-r101")
        [again] = _run(swap, tux, HARNESS_AGENT)
        assert f"is with {HARNESS_AGENT} already" in again
    finally:
        managed_policies.use_source(None)


def test_browser_is_unchanged() -> None:
    from agent_runtimes.chat.commands import browser

    assert browser.NAME == "browser" and browser.ALIASES == ["chat"]
