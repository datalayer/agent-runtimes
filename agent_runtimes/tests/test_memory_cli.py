# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent memory ls|inspect|stats --session`: a session's memories, from the CLI.

Memory belongs to the session it was made in. ``--session`` takes the
session's address, as ``agent sessions`` lists it, or its ULID, and asks the
runtimes service for that session's memories only. The service is stubbed:
what it was asked is asserted. A service that does not filter by session
(one before ``?session_id=``) never has another session's memories printed
as this one's: they are left out here, and said left out.
"""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import memory as memory_cli
from agent_runtimes.commands.sessions import show_lines

AGENT = "01KA0000000000000000000001"
SESSION = "01KS0000000000000000000001"
ADDRESS = f"{AGENT}:{SESSION}"


@pytest.fixture()
def asked(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """What the CLI asks the runtimes service; it answers one memory of the session."""
    calls: list[dict[str, Any]] = []
    memory = {
        "id": "m1",
        "memory": "Prefers answers in French",
        "user_id": "ada",
        "agent_id": "app:marketer",
        "session_id": SESSION,
        "scope": "agent",
    }

    def fetch(path: str, **kwargs: Any) -> Any:
        calls.append({"path": path, "params": kwargs.get("params")})
        if path == "/memories":
            return {"memories": [memory]}
        if path == "/memories/stats":
            # The service says the session it counted, as it does since ?session_id=.
            named = (kwargs.get("params") or {}).get("session_id")
            return {"stats": {"total": 1, "distinct_sessions": 1, "session_id": named}}
        return {"memory": memory}

    monkeypatch.setattr(memory_cli, "_fetch_api", fetch)
    return calls


def _run(*args: str) -> Any:
    return CliRunner().invoke(memory_cli.app, list(args))


@pytest.mark.parametrize("named", [ADDRESS, SESSION, SESSION.lower()])
def test_ls_lists_one_sessions_memories_by_its_address_or_ulid(
    asked: list[dict[str, Any]], named: str
) -> None:
    result = _run("ls", "--session", named)
    assert result.exit_code == 0, result.output
    assert asked == [
        {
            "path": "/memories",
            "params": {"limit": 100, "offset": 0, "session_id": SESSION},
        }
    ]
    assert "Session" in result.output


def test_ls_without_a_session_lists_every_sessions(
    asked: list[dict[str, Any]],
) -> None:
    assert _run("ls", "--agent", "app:marketer").exit_code == 0
    assert asked[0]["params"] == {
        "limit": 100,
        "offset": 0,
        "agent_id": "app:marketer",
    }


def test_a_session_that_is_not_one_is_refused_before_anything_is_asked(
    asked: list[dict[str, Any]],
) -> None:
    result = _run("ls", "--session", "not-a-session")
    assert result.exit_code == 2
    assert "ULID" in result.output
    assert asked == []


def test_inspect_and_stats_honour_the_session(asked: list[dict[str, Any]]) -> None:
    assert _run("inspect", "m1", "--session", ADDRESS).exit_code == 0
    stats = _run("stats", "--session", ADDRESS)
    assert stats.exit_code == 0, stats.output
    assert asked == [
        {"path": "/memories/m1", "params": {"session_id": SESSION}},
        {"path": "/memories/stats", "params": {"session_id": SESSION}},
    ]
    assert f"Session: {SESSION}" in stats.output


def test_sessions_show_says_how_to_list_the_sessions_memory() -> None:
    lines = show_lines({"address": ADDRESS, "usage": {}})
    assert f"memory     agent memory ls --session {ADDRESS}" in lines


OTHER = "01KS0000000000000000000002"


@pytest.fixture()
def unfiltering(monkeypatch: pytest.MonkeyPatch) -> None:
    """A runtimes service that ignores ``session_id``: every session's rows, every session's counts."""
    rows = [
        {"id": "m1", "memory": "French", "session_id": SESSION},
        {"id": "m2", "memory": "Other", "session_id": OTHER},
        {"id": "m3", "memory": "Sessionless", "session_id": None},
    ]

    def fetch(path: str, **kwargs: Any) -> Any:
        if path == "/memories":
            return {"memories": rows}
        if path == "/memories/stats":
            return {"stats": {"total": 40, "distinct_users": 3}}
        return {"memory": rows[1]}

    monkeypatch.setattr(memory_cli, "_fetch_api", fetch)


def test_ls_leaves_out_the_rows_of_other_sessions_a_service_answered(
    unfiltering: None,
) -> None:
    result = _run("ls", "--session", ADDRESS)
    assert result.exit_code == 0, result.output
    assert "French" in result.output
    assert "Other" not in result.output
    assert "Sessionless" not in result.output
    assert "did not filter by session: 2 memories" in result.output


def test_ls_of_a_session_with_none_of_its_own_says_none(
    unfiltering: None,
) -> None:
    result = _run("ls", "--session", f"{AGENT}:01KS0000000000000000000009")
    assert result.exit_code == 0, result.output
    assert "No memories found in session" in result.output
    assert "French" not in result.output


def test_inspect_of_another_sessions_memory_is_not_found(unfiltering: None) -> None:
    result = _run("inspect", "m2", "--session", ADDRESS)
    assert result.exit_code == 1
    assert "Memory m2 not found." in result.output


def test_stats_not_counted_by_session_are_refused(unfiltering: None) -> None:
    result = _run("stats", "--session", ADDRESS)
    assert result.exit_code == 1
    assert "did not count by session" in result.output
    assert "40" not in result.output


def test_ls_lists_your_own_and_everyones_only_when_asked(
    asked: list[dict[str, Any]],
) -> None:
    """Unasked, the service answers the caller's own: a platform
    administrator asks for everyone's (--everyone) or one person's (--user)."""
    assert _run("ls").exit_code == 0
    assert _run("ls", "--everyone").exit_code == 0
    assert _run("ls", "--user", "bob").exit_code == 0
    assert [call["params"] for call in asked] == [
        {"limit": 100, "offset": 0},
        {"limit": 100, "offset": 0, "everyone": "true"},
        {"limit": 100, "offset": 0, "user_id": "bob"},
    ]
    both = _run("ls", "--everyone", "--user", "bob")
    assert both.exit_code == 2
    assert "not both" in both.output
    assert len(asked) == 3
