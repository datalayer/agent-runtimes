# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A new session on a deployed agent is chatted in with the whole prompt."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from agent_runtimes.chat import always_on
from agent_runtimes.sessions.refused import SessionsRefused

AGENT = "01MB7S0MDJZKR0T692C2HT84KD"
SESSION = "01MB7T36RXCJMW689V25EBQM87"


class Place:
    base = "https://books.agent.test"
    agent_uid = AGENT

    def __init__(self, session: Any = None) -> None:
        self.session = session
        self.names: List[str] = []
        self.deleted: List[str] = []

    async def _read(self, path: str) -> Any:
        assert path == "/api/v1/runtime-agents"
        agents = [
            {"id": "default", "agent_uid": "01OTHER"},
            {"id": "bills-reviewer", "agent_uid": AGENT},
        ]
        return SimpleNamespace(status_code=200, json=lambda: {"agents": agents})

    async def open(self, *, name: str) -> Dict[str, Any]:
        self.names.append(name)
        return {"session_uid": SESSION, "address": f"{AGENT}:{SESSION}"}

    async def get(self, uid: str) -> Dict[str, Any]:
        if isinstance(self.session, Exception):
            raise self.session
        return dict(self.session)

    async def delete(self, uid: str) -> None:
        self.deleted.append(uid)


@pytest.fixture()
def told(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    from agent_runtimes.agent import launch
    from agent_runtimes.chat import tux

    said: Dict[str, Any] = {}

    class Relay:
        url = "http://127.0.0.1:1"

        def __init__(self, target: str, token: str) -> None:
            said["relay"] = (target, token)

        def start(self) -> "Relay":
            return self

        def stop(self) -> None:
            said["stopped"] = True

    async def run_tux(url: str, server: str, **kwargs: Any) -> None:
        said.update(url=url, server=server, **kwargs)

    monkeypatch.setattr(launch, "Relay", Relay)
    monkeypatch.setattr(tux, "run_tux", run_tux)
    return said


def test_the_prompt_talks_to_the_deployed_agent_in_the_session_named(
    told: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(always_on, "ask_session_name", lambda: "January bills")
    place = Place({"state": "open", "turns": 1})
    done = always_on.chat(
        place, agent_name="Books", token="key", runtime_uid="runtime-1"
    )
    assert done == 0 and place.names == ["January bills"]
    # The deployed agent, never the one its runtime started with.
    assert told["agent_id"] == "bills-reviewer" and "/bills-reviewer/" in told["url"]
    assert told["resume"] == SESSION and told["cloud_runtime"] == "runtime-1"
    assert told["relay"] == (place.base, "key") and told["stopped"] is True
    assert place.deleted == []


@pytest.fixture()
def platform(monkeypatch: pytest.MonkeyPatch) -> List[Any]:
    """What the platform is asked to delete."""
    from agent_runtimes.agent import cloud_sessions

    asked: List[Any] = []

    async def delete_session(token: str, address: str) -> Dict[str, Any]:
        asked.append((token, address))
        return {"address": address}

    monkeypatch.setattr(cloud_sessions, "delete_session", delete_session)
    return asked


def test_a_session_nobody_wrote_in_is_deleted_on_datalayer(platform: List[Any]) -> None:
    opened = always_on.Opened("bills-reviewer", SESSION, f"{AGENT}:{SESSION}")
    place = Place({"state": "open", "turns": 0})
    assert "not kept" in asyncio.run(always_on.leave(place, opened, token="key"))
    # The runtime's own delete would leave it among the ended ones.
    assert platform == [("key", f"{AGENT}:{SESSION}")] and place.deleted == []


def test_one_opened_with_no_token_is_deleted_on_its_runtime(
    platform: List[Any],
) -> None:
    opened = always_on.Opened("bills-reviewer", SESSION, f"{AGENT}:{SESSION}")
    place = Place({"state": "open", "turns": 0})
    assert "not kept" in asyncio.run(always_on.leave(place, opened))
    assert place.deleted == [SESSION] and platform == []


def test_one_the_platform_does_not_delete_is_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agent import cloud_sessions

    async def refused(token: str, address: str) -> Dict[str, Any]:
        raise cloud_sessions.CloudSessionsRefused("Its runtime is being paused.")

    monkeypatch.setattr(cloud_sessions, "delete_session", refused)
    opened = always_on.Opened("bills-reviewer", SESSION, f"{AGENT}:{SESSION}")
    place = Place({"state": "open", "turns": 0})
    said = asyncio.run(always_on.leave(place, opened, token="key"))
    assert "was not deleted: Its runtime is being paused." in said


@pytest.mark.parametrize(
    "session",
    [{"state": "paused", "turns": 0}, SessionsRefused(404, "No session is kept here.")],
)
def test_one_paused_or_ended_from_the_prompt_is_left_alone(session: Any) -> None:
    opened = always_on.Opened("bills-reviewer", SESSION, f"{AGENT}:{SESSION}")
    place = Place(session)
    assert asyncio.run(always_on.leave(place, opened)) == ""
    assert place.deleted == []


def test_one_with_turns_says_how_to_come_back() -> None:
    opened = always_on.Opened("bills-reviewer", SESSION, f"{AGENT}:{SESSION}")
    place = Place({"state": "open", "turns": 2})
    said = asyncio.run(always_on.leave(place, opened))
    assert f"agent --connect {AGENT}:{SESSION}" in said and place.deleted == []


def test_a_prompt_gone_to_another_session_says_that_one() -> None:
    opened = always_on.Opened("bills-reviewer", SESSION, f"{AGENT}:{SESSION}")
    place = Place({"state": "open", "turns": 0})
    said = asyncio.run(always_on.leave(place, opened, "01OTHERSESSION"))
    assert f"agent --connect {AGENT}:01OTHERSESSION" in said
    assert place.deleted == [SESSION]


def test_no_name_is_asked_where_nobody_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_runtimes.agent import launch

    monkeypatch.setattr(launch, "interactive", lambda: False)
    monkeypatch.setattr(
        launch, "_text", lambda *a: pytest.fail("Nobody is there to answer.")
    )
    assert always_on.ask_session_name() == ""
