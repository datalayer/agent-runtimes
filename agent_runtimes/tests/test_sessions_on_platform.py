# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A cloud runtime tells the platform of its sessions through Runtimes
(`sessions.platform`): a person's opening is posted to the Operator's
sessions API before the first run, with the body its opening wants; a
refusal is one warning and the session runs anyway; a person's pause and
resume are reported fire-and-forget; a person's end goes through Runtimes
and is answered what the Operator answered, while the platform's own token
deletes here and is answered the export; a local runtime does nothing. A
session that came through a deployment — its principal's, a host's (a
channel) — goes the same way with the runtime's proof of that deployment in
place of a bearer (its opening, its pause and resume, its end); without that
proof it is one warning and nothing is sent. A session resumed from the
store is held only once the Operator was told: two resumes of it at once
make one opening, and one the Operator refuses leaves it in the store, held
for neither.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Iterator, List, Optional, Set

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import principal, sessions
from agent_runtimes.agents.callers import Caller, runtime_token
from agent_runtimes.routes import agentspecs as routes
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
        #: The sessions the Operator has, when a test says them: a PATCH of
        #: any other is a 404, a POST adds one (refused with `refuses`).
        self.known: Optional[Set[str]] = None
        self.refuses = False
        #: How long the Operator takes to answer an opening.
        self.opening_takes = 0.0

    async def answer(self, request: httpx.Request) -> httpx.Response:
        answered = self.handler(request)
        if request.method == "POST" and self.opening_takes:
            await asyncio.sleep(self.opening_takes)
        return answered

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        self.calls.append(
            {
                "method": request.method,
                "path": request.url.path,
                "authorization": request.headers.get("authorization"),
                "proof": request.headers.get(principal.RUNTIME_PROOF_HEADER),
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
        if self.known is not None:
            if request.method == "PATCH" and session_uid not in self.known:
                return httpx.Response(404, json={"detail": "No such session."})
            if request.method == "POST":
                if self.refuses:
                    return httpx.Response(422, json={"detail": "Not taken."})
                self.known.add(str(session_uid))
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
    platform.use_platform_transport(httpx.MockTransport(fake.answer))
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
        "mode": "team",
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
    # The pause is reported in a task of its own: waited for, not to be taken for what follows.
    _soon(lambda: any((c["body"] or {}).get("state") == "paused" for c in cloud.calls))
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


def _imported(remote: TestClient, source: str, target: str) -> None:  # noqa: F811
    """A session's export imported under another uid, as ``agent sessions import`` does."""
    exported = remote.get(f"{S()}/{source}/conversation", headers=as_("ada")).json()
    exported = {**exported, "session_uid": ""}
    put = remote.put(f"{S()}/{target}/conversation", headers=as_("ada"), json=exported)
    assert put.status_code == 201, put.text


def test_an_imported_session_resumed_is_opened_on_the_platform_once(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0020"))
    target = uid("cloud-0021")
    _imported(remote, uid("cloud-0020"), target)
    cloud.known = {uid("cloud-0020")}
    cloud.calls.clear()
    resumed = events_of(
        remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={})
    )
    assert any(e["type"] == "MESSAGES_SNAPSHOT" for e in resumed)
    # One PATCH finds nothing, then its opening, as its person, with its name.
    assert [call["method"] for call in cloud.calls] == ["PATCH", "POST"]
    [opened] = cloud.of("POST")
    assert opened["path"] == platform.SESSIONS_PATH
    assert opened["authorization"] == "Bearer ada"
    assert opened["body"]["session_uid"] == target
    live = sessions.session_of(target)
    assert live is not None and live.name
    assert opened["body"]["name"] == live.name
    assert opened["body"]["placement"] == {"engine": "datalayer", "runtimeUid": RUNTIME}
    # The Operator has it now: paused, let go and resumed again, nothing is opened twice.
    remote.post(f"{S()}/{target}/stop", headers=as_("ada"))
    _soon(lambda: len(cloud.of("PATCH")) == 2)
    sessions._SESSIONS.pop(target)
    events_of(remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={}))
    assert len(cloud.of("POST")) == 1
    assert cloud.of("PATCH")[-1]["body"] == {"state": "open"}


def test_an_opening_the_platform_refuses_stops_the_resume_in_a_sentence(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0022"))
    target = uid("cloud-0023")
    _imported(remote, uid("cloud-0022"), target)
    cloud.known, cloud.refuses = set(), True
    refused = remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={})
    assert refused.status_code == 502
    assert (
        "unknown to Datalayer, which did not take its opening"
        in refused.json()["detail"]
    )
    # Not held: the next resume goes through its store, and opens it there.
    assert sessions.session_of(target) is None
    cloud.refuses = False
    events_of(remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={}))
    assert [call["body"]["session_uid"] for call in cloud.of("POST")][-1] == target
    assert target in cloud.known


def test_a_resume_the_platform_cannot_be_told_of_is_refused_and_retried(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0030"))
    target = uid("cloud-0031")
    _imported(remote, uid("cloud-0030"), target)
    cloud.known = set()

    # Runtimes does not answer: the session imported here is not registered.
    def unreachable(request: httpx.Request) -> httpx.Response:
        cloud.calls.append({"method": request.method, "path": request.url.path})
        raise httpx.ConnectTimeout("no answer")

    platform.use_platform_transport(httpx.MockTransport(unreachable))
    refused = remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={})
    assert refused.status_code == 502, refused.text
    assert "could not be told" in refused.json()["detail"]
    assert sessions.session_of(target) is None
    # Runtimes answers an error that is no "unknown session": the same.
    platform.use_platform_transport(httpx.MockTransport(cloud.answer))
    cloud.status, cloud.detail = 503, "Try later."
    refused = remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={})
    assert refused.status_code == 502, refused.text
    assert "503" in refused.json()["detail"]
    assert sessions.session_of(target) is None
    listed = remote.get(S(), headers=as_("ada")).json()["sessions"]
    assert [s["held"] for s in listed if s["session_uid"] == target] == [False]
    # Reached again: the retry goes through the store, and opens it there.
    cloud.status = 0
    cloud.calls.clear()
    events_of(remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={}))
    assert [call["method"] for call in cloud.calls] == ["PATCH", "POST"]
    assert target in cloud.known
    live = sessions.session_of(target)
    assert live is not None and live.state == "open"


def _resumed_at_once(
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
    target: str,
) -> List[Any]:
    """Two resumes of a session, the second sent while the first's opening is awaited."""
    cloud.opening_takes = 0.4

    def resume() -> Any:
        return remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={})

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(resume)
        _soon(lambda: len(cloud.of("POST")) == 1)
        # Awaited still: nobody finds the session held.
        assert sessions.session_of(target) is None
        second = pool.submit(resume)
        return [first.result(timeout=20), second.result(timeout=20)]


def test_two_resumes_at_once_of_an_imported_session_open_it_once(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0024"))
    target = uid("cloud-0025")
    _imported(remote, uid("cloud-0024"), target)
    cloud.known = {uid("cloud-0024")}
    cloud.calls.clear()
    first, second = _resumed_at_once(remote, cloud, target)
    assert any(e["type"] == "MESSAGES_SNAPSHOT" for e in events_of(first))
    # One opening: the second waited, then found the session the first holds
    # open, and is answered as any resume of an open session is.
    assert second.status_code == 409
    assert second.json()["detail"] == f"Session {target} is open, not paused."
    assert [call["body"]["session_uid"] for call in cloud.of("POST")] == [target]
    live = sessions.session_of(target)
    assert live is not None and live.state == "open"
    assert sessions._RESUMING == {}


def test_a_refused_opening_with_a_resume_waiting_runs_neither(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-0026"))
    target = uid("cloud-0027")
    _imported(remote, uid("cloud-0026"), target)
    cloud.known, cloud.refuses = set(), True
    for answered in _resumed_at_once(remote, cloud, target):
        assert answered.status_code == 502
        assert "did not take its opening" in answered.json()["detail"]
    # Held by neither, paused in the store still: the next resume retries.
    assert sessions.session_of(target) is None
    assert sessions._RESUMING == {}
    listed = remote.get(S(), headers=as_("ada")).json()["sessions"]
    assert [s["held"] for s in listed if s["session_uid"] == target] == [False]
    # Each asked for itself: the one that waited went through the store too.
    openings = [c["body"]["session_uid"] for c in cloud.of("POST")]
    assert openings.count(target) == 2
    cloud.refuses, cloud.opening_takes = False, 0.0
    events_of(remote.post(f"{S()}/{target}/resume", headers=as_("ada"), json={}))
    assert target in cloud.known
    live = sessions.session_of(target)
    assert live is not None and live.state == "open"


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


PRINCIPAL_TOKEN = "the-principals-token"
HOST_TOKEN = "the-hosts-token"
PROOF = "the-runtimes-proof"


class PrincipalVerifier:
    """The principal's token is the deployment's principal, the host's a host for ada; any other names a person."""

    async def verify(self, token: str, agentspec_uid: str = "") -> Caller:
        if token == PRINCIPAL_TOKEN:
            return Caller(kind="principal", uid="principal-7", agentspec_uid="app-1")
        if token == HOST_TOKEN:
            return Caller(
                kind="host",
                uid="ada",
                agentspec_uid="app-1",
                visit="slack-installation-1",
                deployment_uid="dep-1",
            )
        return Caller(kind="person", uid=token)


@pytest.fixture()
def deployed(
    monkeypatch: pytest.MonkeyPatch,
    runtime: Runtime,  # noqa: F811
    cloud: Runtimes,
) -> Iterator[None]:
    """A runtime launched for the deployment dep-1, whose principal's token is known."""

    async def ask(deployment: str, bearer: str) -> Dict[str, Any]:
        return {
            "access_token": "p-token",
            "expires_in": 3600,
            "principal_uid": "principal-7",
        }

    monkeypatch.setattr(routes, "VERIFIER", PrincipalVerifier())
    principal.use_asker(ask)
    principal.forget_principal_token("dep-1")
    runtime.make(
        "notes-assistant",
        ASSISTANT,
        {"agentspec_uid": "app-1", "deployment_uid": "dep-1", "version": 2},
    )
    try:
        yield
    finally:
        principal.forget_runtime_proof()
        principal.forget_principal_token("dep-1")


def _proved(deployment: str = "dep-1", url: str = "https://runtimes.test") -> None:
    """The runtime holds the proof of that deployment, given with that Runtimes known."""
    principal._PROOF.update(token=PROOF, deployment_uid=deployment, runtimes_url=url)


def _opened_by_the_principal(client: TestClient, session: str) -> List[Dict[str, Any]]:
    return events_of(
        client.post(
            S(),
            headers=as_(PRINCIPAL_TOKEN),
            json={"session_uid": session, "deployment_uid": "dep-1", "opener": "Hello"},
        )
    )


def test_a_principals_opening_is_posted_with_the_runtimes_proof_and_no_bearer(
    deployed: None,
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
) -> None:
    _proved()
    said = _opened_by_the_principal(remote, uid("principal-0001"))
    assert "RUN_FINISHED" in {e.get("type") for e in said}
    [opened] = cloud.of("POST")
    assert opened["path"] == platform.SESSIONS_PATH
    assert opened["authorization"] is None
    assert opened["proof"] == PROOF
    assert opened["body"] == {
        "session_uid": uid("principal-0001"),
        "agent_uid": agent_uid_of("notes-assistant"),
        "runs": {
            "kind": "agent",
            "agentSpecId": "notes-assistant",
            "agentspecUid": "app-1",
            "deploymentUid": "dep-1",
        },
        "placement": {"engine": "datalayer", "runtimeUid": RUNTIME},
        "opened_by": "principal:principal-7",
        "purpose": "",
        "mode": "team",
        "owner": {"principalUid": "principal-7"},
    }


def test_a_principals_pause_resume_and_end_go_with_the_proof(
    deployed: None,
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
) -> None:
    _proved()
    _opened_by_the_principal(remote, uid("principal-0002"))
    cloud.calls.clear()
    address = f"{S()}/{uid('principal-0002')}"
    assert (
        remote.post(f"{address}/stop", headers=as_(PRINCIPAL_TOKEN)).status_code == 200
    )
    _soon(lambda: cloud.of("PATCH"))
    [paused] = cloud.of("PATCH")
    assert (paused["authorization"], paused["proof"]) == (None, PROOF)
    assert paused["body"] == {
        "state": "paused",
        "why": "paused by its deployment's principal",
    }
    events_of(remote.post(f"{address}/resume", headers=as_(PRINCIPAL_TOKEN), json={}))
    _soon(lambda: len(cloud.of("PATCH")) == 2)
    assert cloud.of("PATCH")[1]["body"] == {"state": "open"}
    assert cloud.of("PATCH")[1]["proof"] == PROOF
    cloud.calls.clear()
    ended = remote.delete(address, headers=as_(PRINCIPAL_TOKEN))
    assert ended.status_code == 200, ended.text
    assert ended.json()["session"]["state"] == "ended"
    [patched] = cloud.calls
    assert (patched["authorization"], patched["proof"]) == (None, PROOF)
    assert patched["body"] == {
        "state": "ended",
        "why": "ended by its deployment's principal",
    }
    # Held here until the Operator's own call exports and deletes it.
    assert sessions.session_of(uid("principal-0002")) is not None


def test_a_principal_without_the_proof_of_its_deployment_is_one_warning_and_nothing_sent(
    deployed: None,
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # No proof at all, a proof of another deployment, a proof given with another Runtimes known.
    for at, given in enumerate(
        (None, ("dep-2", "https://runtimes.test"), ("dep-1", "https://elsewhere.test"))
    ):
        principal.forget_runtime_proof()
        if given:
            _proved(*given)
        session = uid(f"principal-001{at}")
        with caplog.at_level(
            logging.WARNING, logger="agent_runtimes.sessions.platform"
        ):
            caplog.clear()
            said = _opened_by_the_principal(remote, session)
        assert "RUN_FINISHED" in {e.get("type") for e in said}
        warnings = [r for r in caplog.records if "holds no proof" in r.getMessage()]
        assert len(warnings) == 1 and "dep-1" in warnings[0].getMessage()
        assert PROOF not in caplog.text
        # Nothing of it goes through Runtimes: its pause, and its end, which deletes here.
        remote.post(f"{S()}/{session}/stop", headers=as_(PRINCIPAL_TOKEN))
        deleted = remote.delete(f"{S()}/{session}", headers=as_(PRINCIPAL_TOKEN))
        assert deleted.status_code == 200 and deleted.json()["session_uid"] == session
    assert cloud.calls == []


def test_a_hosts_session_goes_with_the_proof_never_the_hosts_token(
    deployed: None,
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
) -> None:
    _proved()
    said = events_of(
        remote.post(
            S(),
            headers=as_(HOST_TOKEN),
            json={
                "session_uid": uid("host-0001"),
                "deployment_uid": "dep-1",
                "opener": "Hello",
            },
        )
    )
    assert "RUN_FINISHED" in {e.get("type") for e in said}
    [opened] = cloud.of("POST")
    assert (opened["authorization"], opened["proof"]) == (None, PROOF)
    assert opened["body"]["opened_by"] == "host:ada"
    assert opened["body"]["owner"] == {"principalUid": "principal-7"}
    assert opened["body"]["runs"]["deploymentUid"] == "dep-1"
    cloud.calls.clear()
    address = f"{S()}/{uid('host-0001')}"
    assert remote.post(f"{address}/stop", headers=as_(HOST_TOKEN)).status_code == 200
    _soon(lambda: cloud.of("PATCH"))
    assert cloud.of("PATCH")[0]["body"] == {
        "state": "paused",
        "why": "paused by its person, through a host",
    }
    # Its linked person, signed in on the web as themselves, ends it: with the proof still,
    # the session being the deployment's owner's for the Operator.
    cloud.calls.clear()
    ended = remote.delete(address, headers=as_("ada"))
    assert ended.status_code == 200, ended.text
    [patched] = cloud.calls
    assert (patched["authorization"], patched["proof"]) == (None, PROOF)
    assert patched["body"] == {"state": "ended", "why": "ended by its person"}
    # The Operator's own call, with the runtime's token, deletes here and goes through nobody.
    exported = remote.delete(
        address, headers={"Authorization": f"Bearer {runtime_token()}"}
    )
    assert exported.status_code == 200, exported.text
    assert len(cloud.calls) == 1


def test_a_visitor_and_an_embed_have_no_credentials_and_a_person_never_sends_the_proof(
    deployed: None,
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
) -> None:
    _proved()
    for kind in ("visitor", "embed", "local"):
        assert (
            platform.credentials_of(Caller(kind=kind, uid="v"), "a-token", "dep-1")
            == {}
        )
    assert platform.credentials_of(
        Caller(kind="person", uid="ada"), "ada", "dep-1"
    ) == {"Authorization": "Bearer ada"}
    assert platform.credentials_of(Caller(kind="person", uid="ada"), "", "dep-1") == {}
    for kind in platform.THROUGH_THE_DEPLOYMENT:
        assert platform.credentials_of(
            Caller(kind=kind, uid="principal-7"), "its-token", "dep-1"
        ) == {principal.RUNTIME_PROOF_HEADER: PROOF}


def _fork_opening_of(cloud: Runtimes, source: str) -> Dict[str, Any]:
    """The opening posted for a fork: the one posted after the source's."""
    posted = cloud.of("POST")
    assert posted[0]["body"]["session_uid"] == source
    [forked] = posted[1:]
    return forked


@pytest.mark.parametrize("held", [True, False], ids=["held", "kept"])
def test_a_fork_is_opened_on_the_platform_like_any_session(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
    held: bool,
) -> None:
    runtime.make(
        "notes-assistant", ASSISTANT, {"agentspec_uid": "app-1", "purpose": "test"}
    )
    source = uid("cloud-fork1" if held else "cloud-fork2")
    _opened(remote, source)
    if not held:
        # Kept in the store, held by no process: its details say what it runs.
        sessions._SESSIONS.pop(source)
    forked = remote.post(
        f"{S()}/{source}/fork", headers=as_("ada"), json={"at": 1, "name": "A fork"}
    )
    assert forked.status_code == 201, forked.text
    fork = forked.json()["session_uid"]
    opened = _fork_opening_of(cloud, source)
    assert opened["path"] == platform.SESSIONS_PATH
    assert opened["authorization"] == "Bearer ada"
    assert opened["body"] == {
        "session_uid": fork,
        "agent_uid": agent_uid_of("notes-assistant"),
        "runs": {
            "kind": "agent",
            "agentSpecId": "notes-assistant",
            "agentspecUid": "app-1",
        },
        "placement": {"engine": "datalayer", "runtimeUid": RUNTIME},
        "opened_by": "ada",
        "purpose": "test" if held else "",
        "mode": "team",
        "name": "A fork",
    }


def test_a_fork_on_a_local_runtime_tells_the_platform_nothing(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,
    monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    monkeypatch.delenv(platform.RUNTIME_ID_VARIABLE)
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    _opened(remote, uid("cloud-fork3"))
    forked = remote.post(
        f"{S()}/{uid('cloud-fork3')}/fork", headers=as_("ada"), json={}
    )
    assert forked.status_code == 201 and cloud.calls == []


@pytest.mark.parametrize("held", [True, False], ids=["held", "kept"])
def test_a_rename_is_reported_to_the_platform_at_once(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
    held: bool,
) -> None:
    runtime.make("notes-assistant", ASSISTANT, {"agentspec_uid": "app-1"})
    session = uid("cloud-name1" if held else "cloud-name2")
    _opened(remote, session)
    if not held:
        sessions._SESSIONS.pop(session)
    cloud.calls.clear()
    renamed = remote.put(
        f"{S()}/{session}", headers=as_("ada"), json={"name": "Renamed"}
    )
    assert renamed.status_code == 200, renamed.text
    _soon(lambda: cloud.of("PATCH"))
    [said] = cloud.of("PATCH")
    assert said["path"] == f"{platform.SESSIONS_PATH}/{session}"
    assert said["authorization"] == "Bearer ada"
    assert said["body"] == {"name": "Renamed"}


def test_a_codes_question_counts_the_persons_messages_on_the_platform_at_once(
    runtime: Runtime,
    remote: TestClient,
    cloud: Runtimes,  # noqa: F811
) -> None:
    """A code that waits for an answer has not ended its turn, so no
    ``turn.completed`` is said yet: the person's messages so far are
    reported as ``turns`` as it asks, and a listing in between says them."""
    from agentspecs.agents import dump_agent
    from agentspecs.agents import get_agent as spec_of

    runtime.make(
        "customer-interview",
        dump_agent(spec_of("customer-interview")),
        {"agentspec_uid": "app-ci", "version": 1, "purpose": "test"},
    )
    session = uid("cloud-asks")
    events_of(
        remote.post(
            S("customer-interview"),
            headers=as_("ada"),
            json={"session_uid": session, "opener": "Hello"},
        )
    )
    told = lambda: [  # noqa: E731
        c["body"]["turns"] for c in cloud.of("PATCH") if "turns" in c["body"]
    ]
    _soon(lambda: told() == [1])
    events_of(
        remote.post(
            f"{S('customer-interview')}/{session}/messages",
            headers=as_("ada"),
            json={"text": "Yes"},
        )
    )
    _soon(lambda: told() == [1, 2])
    [said] = [c for c in cloud.of("PATCH") if c["body"].get("turns") == 2]
    assert said["path"] == f"{platform.SESSIONS_PATH}/{session}"
    assert said["authorization"] == "Bearer ada"


def _team_turn_session(deployment: str = "dep-1") -> Any:
    """A session a team's turn started: its poster a person whose sign-in is not here."""
    from types import SimpleNamespace

    from agent_teams.mentions.contract import RELAYED

    return SimpleNamespace(
        uid="01J0000000000000000000000S",
        agent_uid="01J0000000000000000000000A",
        address="01J0000000000000000000000A:01J0000000000000000000000S",
        agent_spec="notes-assistant",
        deployment_uid=deployment,
        instance={"deployment_uid": deployment},
        harness="",
        opened_by=Caller(kind="person", uid="ada"),
        acts_as={"kind": "principal", "uid": "principal-7"},
        runs_on={"kind": RELAYED, "address": "01J0000000000000000000000B:TEAM"},
        info=SimpleNamespace(mode="chat"),
        name="Member in a team",
    )


def test_a_team_turns_session_is_opened_with_the_runtimes_proof_as_its_principals(
    deployed: None,
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
) -> None:
    _proved()
    live = _team_turn_session()
    assert platform.is_team_turn(live) and not platform.off_the_platform(live)
    # Its poster's sign-in is not here, and none is used: the proof alone.
    for bearer in ("", "a-token"):
        assert platform.credentials_of_session(live, bearer) == {
            principal.RUNTIME_PROOF_HEADER: PROOF
        }
    opening = platform.opening_of(live)
    assert opening["opened_by"] == "principal:principal-7"
    assert opening["owner"] == {"principalUid": "principal-7"}
    assert opening["runs"]["deploymentUid"] == "dep-1"
    assert asyncio.run(platform.open_on_platform(live, "")) is True
    (call,) = cloud.calls
    assert call["proof"] == PROOF and call["authorization"] is None
    assert call["body"]["opened_by"] == "principal:principal-7"
    # A person's own session is still theirs, with their bearer.
    live.runs_on = {"kind": "runtime", "uid": "rt"}
    assert platform.credentials_of_session(live, "ada") == {
        "Authorization": "Bearer ada"
    }


def test_a_team_turns_session_with_no_proof_of_a_deployment_stays_on_its_runtime(
    deployed: None,
    remote: TestClient,  # noqa: F811
    cloud: Runtimes,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # An agent its owner runs with no deployment: the Operator has no object
    # for its team turns, and ai-agents would refuse each event (404).
    live = _team_turn_session(deployment="")
    assert platform.off_the_platform(live)
    assert platform.credentials_of_session(live, "a-token") == {}
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(platform.open_on_platform(live, "")) is False
    assert cloud.calls == [] and caplog.text == ""
    sent: List[str] = []
    monkeypatch.setattr(
        sessions.session_events, "emit", lambda address, kind, **_: sent.append(kind)
    )
    sessions.LiveSession._platform_event(live, "run.finished", run="r-1")
    assert sent == []
    # Opened on the platform, its events are sent as its deployment's.
    _proved()
    live.deployment_uid = "dep-1"
    sessions.LiveSession._platform_event(live, "run.finished", run="r-1")
    assert sent == ["run.finished"]
