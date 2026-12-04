# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who may: the opener for every operation; an embed's visitor
refused fork, export and resume with `NOTHING_KEPT`; a stranger's — an
organization's admin included — fork, export, swap, rename or end a 404; a
pending question answered first wins, the second answer 409.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterator

import pytest
from fastapi.testclient import TestClient
from reactor.ui import UiAction

from agent_runtimes.agents import sessions
from agent_runtimes.agents.callers import Caller, CallerRefused
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.session import TextQuestion
from agent_runtimes.agents.visitors import NOTHING_KEPT
from agent_runtimes.routes import agentspecs as routes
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


async def _no_address(caller: Any, *, fresh: bool = False) -> str:
    """A visitor's address, not asked of ai-agents in these tests."""
    return ""


class KindsVerifier:
    """Each token is a caller of the kind its name says."""

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        if token == "expired":
            raise CallerRefused(401, "The token has expired.")
        if token.startswith("visitor-"):
            return Caller(
                kind="visitor",
                uid=token,
                visit=f"visit-{token}",
                agentspec_uid=agentspec_uid,
            )
        if token.startswith("embed-"):
            return Caller(
                kind="embed",
                uid=token,
                visit=f"visit-{token}",
                agentspec_uid=agentspec_uid,
            )
        return Caller(kind="person", uid=token)


@pytest.fixture()
def kinds(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> Iterator[Runtime]:  # noqa: F811 - the fixture
    monkeypatch.setattr(routes, "VERIFIER", KindsVerifier())
    # A visitor's token reaches the one agent it names, checked
    # elsewhere: here every caller reaches the test's agent.
    monkeypatch.setattr(routes, "_reaches", lambda caller, agent: None)
    # Nor is their address asked of ai-agents (`_address_held`), checked elsewhere too.
    monkeypatch.setattr(routes, "_address_held", _no_address)
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "version": 3})
    yield runtime


def _open_as(name: str, caller: Caller) -> sessions.LiveSession:
    """A session opened by a caller of any kind, held here."""
    return asyncio.run(
        sessions.new_session(
            agent_id="notes-assistant",
            app=load_agent(ASSISTANT),
            instance={"agentspec_uid": "app-1", "version": 3},
            opened_by=caller,
            acts_as={"kind": "person", "uid": caller.uid},
            uid=uid(name),
        )
    )


OPERATIONS: Dict[str, Any] = {
    "fork": ("POST", "/fork", {}),
    "export": ("GET", "/conversation", None),
    "swap": ("POST", "/agent", {"agent": "coding-agent-codex"}),
    "rename": ("PUT", "", {"title": "Mine"}),
    "end": ("DELETE", "", None),
    "resume": ("POST", "/resume", {}),
}


def _call(client: TestClient, name: str, operation: str, token: str) -> Any:
    method, path, body = OPERATIONS[operation]
    return client.request(
        method, f"{S()}/{uid(name)}{path}", headers=as_(token), json=body
    )


def test_a_strangers_operations_are_a_404_the_admin_included(
    kinds: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    _open_as("session-m001", Caller(kind="person", uid="ada"))
    for operation in OPERATIONS:
        for stranger in ("bob", "org-admin"):
            answer = _call(remote, "session-m001", operation, stranger)
            assert answer.status_code == 404, (operation, stranger, answer.text)
            assert answer.json()["detail"] == (
                f"No session {S().split('/')[4]}:{uid('session-m001')} is kept here."
            )
    # The opener may: a fork, an export, a rename.
    assert _call(remote, "session-m001", "rename", "ada").status_code == 200
    assert _call(remote, "session-m001", "export", "ada").status_code == 200
    assert _call(remote, "session-m001", "fork", "ada").status_code == 201


def test_an_embeds_visitor_is_refused_fork_export_and_resume(
    kinds: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    live = _open_as(
        "session-m002",
        Caller(
            kind="visitor",
            uid="visitor-1",
            visit="visit-visitor-1",
            agentspec_uid="app-1",
        ),
    )
    for operation in ("fork", "export"):
        answer = _call(remote, "session-m002", operation, "visitor-1")
        assert (answer.status_code, answer.json()["detail"]) == (404, NOTHING_KEPT), (
            operation
        )
    # Nothing is kept: once this runtime no longer holds it, a resume finds nothing.
    sessions._SESSIONS.pop(uid("session-m002"), None)
    answer = remote.post(
        f"{S()}/{uid('session-m002')}/resume", headers=as_("visitor-1"), json={}
    )
    assert (answer.status_code, answer.json()["detail"]) == (404, NOTHING_KEPT)
    assert live.uid == uid("session-m002")
    # An embedded session's record names nobody who opened it: resumed only while held.
    sessions._SESSIONS.pop(uid("session-m003"), None)
    embed = remote.post(
        f"{S()}/{uid('session-m003')}/resume", headers=as_("embed-1"), json={}
    )
    assert (embed.status_code, embed.json()["detail"]) == (
        404,
        "An embedded session is resumed only while this runtime holds it.",
    )


def test_the_first_answer_to_a_pending_question_wins(
    kinds: Runtime,
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    live = _open_as("session-m004", Caller(kind="person", uid="ada"))
    live.turn = "waiting"
    loop = asyncio.new_event_loop()
    try:
        live._question = TextQuestion(prompt="Which?")
        live._answer = loop.create_future()
        live._asked = sessions.QuestionShown.of("q-1", "m-1", live._question)
        first = UiAction(
            action="reactor.answer",
            display_id="q-1",
            payload={"value": "this one"},
            token="t",
        )
        stream = live._answered(first)
        assert stream is not None and live.turn == "running"
        second = remote.post(
            f"{S()}/{uid('session-m004')}/messages",
            headers=as_("ada"),
            json={"text": "that one"},
        )
        assert (second.status_code, second.json()["detail"]) == (
            409,
            f"Session {uid('session-m004')} is answering: wait, or stop it.",
        )
    finally:
        loop.run_until_complete(live._close())
        loop.close()
