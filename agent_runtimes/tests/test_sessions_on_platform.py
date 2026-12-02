# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A cloud runtime tells the platform of its sessions through Runtimes
(`sessions.platform`): a person's opening is posted to the Operator's
sessions API before the first run, with the body its opening wants; a
refusal is one warning and the session runs anyway; a person's pause and
resume are reported fire-and-forget; a person's end goes through Runtimes
and is answered what the Operator answered, while the platform's own token
deletes here and is answered the export; a local runtime does nothing.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import sessions
from agent_runtimes.agents.callers import runtime_token
from agent_runtimes.sessions import agent_uid_of, platform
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

RUNTIME = "01M8TQ6Z1V2W3X4Y5Z6A7B8C9D"


class Runtimes:
    """Runtimes, as a transport: the Operator's sessions API, every call kept."""

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.status = 0
        self.detail = ""

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        self.calls.append(
            {
                "method": request.method,
                "path": request.url.path,
                "authorization": request.headers.get("authorization"),
                "body": body,
            }
        )
        if self.status:
            return httpx.Response(self.status, json={"detail": self.detail})
        session_uid = (
            request.url.path.rsplit("/", 1)[-1]
            if request.method == "PATCH"
            else body.get("session_uid")
        )
        answer = {"session_uid": session_uid, "state": body.get("state") or "open"}
        if body.get("state") == "ended":
            answer["conversation_kept"] = True
        return httpx.Response(
            201 if request.method == "POST" else 200,
            json={"success": True, "session": answer},
        )

    def of(self, method: str) -> List[Dict[str, Any]]:
        return [c for c in self.calls if c["method"] == method]


@pytest.fixture()
def cloud(monkeypatch: pytest.MonkeyPatch, remote: TestClient) -> Iterator[Runtimes]:  # noqa: F811
    """The runtime is a cloud one that knows where Runtimes is (set once the app is up)."""
    monkeypatch.setenv(platform.RUNTIME_ID_VARIABLE, RUNTIME)
    monkeypatch.setenv(platform.RUNTIMES_URL_VARIABLE, "https://runtimes.test/")
    fake = Runtimes()
    platform.use_platform_transport(httpx.MockTransport(fake.handler))
    try:
        yield fake
    finally:
        platform.use_platform_transport(None)


def _opened(
    client: TestClient, session: str, person: str = "ada"
) -> List[Dict[str, Any]]:
    return events_of(
        client.post(
            S(), headers=as_(person), json={"session_uid": session, "opener": "Hello"}
        )
    )


def _soon(condition: Any, seconds: float = 2.0) -> None:
    """A fire-and-forget report lands on the app's loop: waited for, briefly."""
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert condition()


def test_a_persons_opening_is_posted_to_runtimes_with_what_the_operator_wants(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make(
        "notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "purpose": "test"}
    )
    said = _opened(remote, uid("cloud-0001"))
    assert "RUN_FINISHED" in {e.get("type") for e in said}
    [opened] = cloud.of("POST")
    assert opened["path"] == platform.SESSIONS_PATH
    assert opened["authorization"] == "Bearer ada"
    assert opened["body"] == {
        "session_uid": uid("cloud-0001"),
        "agent_uid": agent_uid_of("notes-assistant"),
        "runs": {
            "kind": "agent",
            "agentSpecId": "notes-assistant",
            "agentspecUid": "app-1",
        },
        "placement": {"engine": "datalayer", "runtimeUid": RUNTIME},
        "opened_by": "ada",
        "purpose": "test",
    }
    assert platform.on_platform()


def test_the_operator_refusing_the_opening_is_one_warning_and_the_session_runs(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,
    caplog: pytest.LogCaptureFixture,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    cloud.status, cloud.detail = (
        422,
        "A session is opened for a person (owner.userUid).",
    )
    with caplog.at_level(logging.WARNING, logger="agent_runtimes.sessions.platform"):
        said = _opened(remote, uid("cloud-0002"))
    assert "RUN_FINISHED" in {e.get("type") for e in said}
    warnings = [r for r in caplog.records if "refused its opening" in r.getMessage()]
    assert len(warnings) == 1 and "422" in warnings[0].getMessage()
    assert sessions.session_of(uid("cloud-0002")) is not None


def test_a_persons_end_goes_through_runtimes_and_the_platforms_token_deletes_here(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0003"))
    cloud.calls.clear()
    # The person: Runtimes' PATCH ended, answered as the Operator answered; the session stays
    # here for the Operator's export.
    ended = remote.delete(f"{S()}/{uid('cloud-0003')}", headers=as_("ada"))
    assert ended.status_code == 200, ended.text
    assert ended.json() == {
        "success": True,
        "session": {
            "session_uid": uid("cloud-0003"),
            "state": "ended",
            "conversation_kept": True,
        },
    }
    [patched] = cloud.calls
    assert patched["method"] == "PATCH"
    assert patched["path"] == f"{platform.SESSIONS_PATH}/{uid('cloud-0003')}"
    assert patched["authorization"] == "Bearer ada"
    assert patched["body"] == {"state": "ended", "why": "ended by its person"}
    assert sessions.session_of(uid("cloud-0003")) is not None
    # The Operator, with the runtime's own token: deleted here, the export answered.
    exported = remote.delete(
        f"{S()}/{uid('cloud-0003')}",
        headers={"Authorization": f"Bearer {runtime_token()}"},
    )
    assert exported.status_code == 200, exported.text
    assert exported.json()["session_uid"] == uid("cloud-0003")
    assert [m["kind"] for m in exported.json()["messages"]] == ["request", "response"]
    assert sessions.session_of(uid("cloud-0003")) is None
    assert len(cloud.calls) == 1, "the platform's own end goes through nobody"
    # A paused session the runtime no longer holds: the person's end goes through Runtimes too,
    # once it is theirs here; a stranger's is not said to exist.
    _opened(remote, uid("cloud-0004"))
    remote.post(f"{S()}/{uid('cloud-0004')}/stop", headers=as_("ada"))
    sessions._SESSIONS.pop(uid("cloud-0004"))
    cloud.calls.clear()
    assert (
        remote.delete(f"{S()}/{uid('cloud-0004')}", headers=as_("bob")).status_code
        == 404
    )
    assert cloud.calls == []
    assert (
        remote.delete(f"{S()}/{uid('cloud-0004')}", headers=as_("ada")).status_code
        == 200
    )
    assert [c["body"]["state"] for c in cloud.calls] == ["ended"]


def test_the_operators_refusal_of_an_end_is_answered_as_it_is(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0005"))
    cloud.status, cloud.detail = 404, f"No session {uid('cloud-0005')} of this owner."
    refused = remote.delete(f"{S()}/{uid('cloud-0005')}", headers=as_("ada"))
    assert refused.status_code == 404
    assert refused.json() == {"detail": cloud.detail}
    assert sessions.session_of(uid("cloud-0005")) is not None
    # Runtimes not answering at all: 502 in a sentence.
    platform.use_platform_transport(
        httpx.MockTransport(
            lambda request: (_ for _ in ()).throw(httpx.ConnectError("down"))
        )
    )
    unreachable = remote.delete(f"{S()}/{uid('cloud-0005')}", headers=as_("ada"))
    assert unreachable.status_code == 502
    assert "did not answer the end of session" in unreachable.json()["detail"]


def test_a_persons_pause_and_resume_are_reported_fire_and_forget(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0006"))
    cloud.calls.clear()
    assert (
        remote.post(f"{S()}/{uid('cloud-0006')}/stop", headers=as_("ada")).status_code
        == 200
    )
    _soon(lambda: cloud.of("PATCH"))
    [paused] = cloud.of("PATCH")
    assert paused["path"] == f"{platform.SESSIONS_PATH}/{uid('cloud-0006')}"
    assert paused["authorization"] == "Bearer ada"
    assert paused["body"] == {"state": "paused", "why": "paused by its person"}
    events_of(
        remote.post(f"{S()}/{uid('cloud-0006')}/resume", headers=as_("ada"), json={})
    )
    _soon(lambda: len(cloud.of("PATCH")) == 2)
    assert cloud.of("PATCH")[1]["body"] == {"state": "open"}
    # Held again from the store: reported too.
    remote.post(f"{S()}/{uid('cloud-0006')}/stop", headers=as_("ada"))
    _soon(lambda: len(cloud.of("PATCH")) == 3)
    sessions._SESSIONS.pop(uid("cloud-0006"))
    events_of(
        remote.post(f"{S()}/{uid('cloud-0006')}/resume", headers=as_("ada"), json={})
    )
    _soon(lambda: len(cloud.of("PATCH")) == 4)
    assert cloud.of("PATCH")[3]["body"] == {"state": "open"}


def test_a_local_runtime_tells_the_platform_nothing(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,
    monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    monkeypatch.delenv(platform.RUNTIME_ID_VARIABLE)
    assert not platform.on_platform()
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0007"))
    remote.post(f"{S()}/{uid('cloud-0007')}/stop", headers=as_("ada"))
    deleted = remote.delete(f"{S()}/{uid('cloud-0007')}", headers=as_("ada"))
    assert deleted.status_code == 200 and deleted.json()["session_uid"] == uid(
        "cloud-0007"
    )
    assert cloud.calls == []
