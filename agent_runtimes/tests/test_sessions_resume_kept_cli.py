# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent sessions resume`: a session its relaunched runtime does not keep is
imported there from what ai-agents keeps, then resumed.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

import pytest

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions
from agent_runtimes.sessions.capability import SessionsRefused as Refused
from agent_runtimes.sessions.places import RuntimePlace

ADDRESS = "01JLEAD000000000000000000A:01JSESSION0000000000000000"
SESSION = "01JSESSION0000000000000000"


class Place(RuntimePlace):
    """A runtime that keeps the session only once it is imported."""

    def __init__(self) -> None:
        super().__init__(base="http://rt", agent_uid="01JLEAD000000000000000000A")
        self.done: List[str] = []
        self.held = False

    async def resume(self, session_uid: str) -> Dict[str, Any]:
        self.done.append("resume")
        if not self.held:
            raise Refused(404, f"No session {ADDRESS} is kept here.")
        return {"address": ADDRESS, "state": "open", "replayed": 1}

    async def import_(
        self, session_uid: str, exported: Any, *, replace: bool = False
    ) -> Dict[str, Any]:
        self.done.append("import")
        self.held = True
        return {}


def _kept(monkeypatch: pytest.MonkeyPatch, kept: Optional[Dict[str, Any]]) -> None:
    async def kept_conversation(token: str, address: str) -> Optional[Dict[str, Any]]:
        return kept

    monkeypatch.setattr(cloud_sessions, "kept_conversation", kept_conversation)
    monkeypatch.delenv("AGENT_RUNTIMES_URL", raising=False)


def test_a_session_not_kept_is_imported_then_resumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kept(monkeypatch, {"kind": "paused", "messages": []})
    place = Place()
    resumed = asyncio.run(
        sessions._resumed_where_kept(place, SESSION, ADDRESS, "tok", None)
    )
    assert resumed["state"] == "open"
    assert place.done == ["resume", "import", "resume"]


def test_an_ended_session_is_never_resumed(monkeypatch: pytest.MonkeyPatch) -> None:
    _kept(monkeypatch, {"kind": "ended", "messages": []})
    place = Place()
    with pytest.raises(Refused, match="has ended"):
        asyncio.run(sessions._resumed_where_kept(place, SESSION, ADDRESS, "tok", None))
    assert place.done == ["resume"]


def test_a_named_runtime_is_not_second_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    _kept(monkeypatch, {"kind": "paused", "messages": []})
    place = Place()
    with pytest.raises(Refused, match="kept here"):
        asyncio.run(
            sessions._resumed_where_kept(place, SESSION, ADDRESS, "tok", "http://rt")
        )
    assert place.done == ["resume"]
