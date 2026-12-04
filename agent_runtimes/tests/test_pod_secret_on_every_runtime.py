# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The companion is known by the pod's secret on every runtime it runs beside.

A person's own pool runtime was given no secret (only a deployment's was, with
its proof), so its companion's start hooks reached it as the loopback alone,
which proves nothing (``loopback-no-credential``). The companion now gives the
secret to any runtime, first, and is known by it from then on; the same secret
again is no change, another is refused. A harness's handle, sent as a token
to the routes that ask it themselves, is passed to them unread.

Launch the tests:

```
$ pytest agent_runtimes/tests/test_pod_secret_on_every_runtime.py -v
```
"""

from __future__ import annotations

import asyncio
from typing import Any, Iterator

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_runtimes.agents import callers, principal
from agent_runtimes.agents.callers import POD_SECRET_HEADER, proves_the_runtime
from agent_runtimes.app import create_app

OUTSIDE = ("203.0.113.9", 50000)
POD = ("127.0.0.1", 50000)
SECRET = "the-pods-secret"
SAID = {POD_SECRET_HEADER: SECRET}


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    async def nothing_read(*_: Any) -> None:
        return None

    monkeypatch.setattr(principal, "read_launched_app", nothing_read)
    principal.forget_runtime_proof()
    yield
    principal.forget_runtime_proof()


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


def _scope(
    path: str,
    headers: dict[str, str] | None = None,
    client: tuple[str, int] = POD,
    method: str = "PUT",
) -> dict[str, Any]:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "client": client,
        "headers": [
            (k.lower().encode("latin-1"), v.encode("latin-1"))
            for k, v in (headers or {}).items()
        ],
        "query_string": b"",
    }


def _proof(scope: dict[str, Any]) -> callers.Proof:
    return asyncio.run(proves_the_runtime(scope))


def test_a_persons_runtime_takes_the_companions_secret(app: FastAPI) -> None:
    given = TestClient(app, client=POD).put(
        "/api/v1/agents/pod-secret", json={"pod_secret": SECRET}
    )
    assert given.status_code == 200, given.text
    assert given.json() == {"success": True}
    assert principal.holds_a_pod_secret()
    # It is no deployment's runtime for that: it answers as a person's own.
    assert principal.launched_for() == ""
    assert SECRET not in given.text


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/configure/inference/token",
        "/api/v1/configure/social/token",
        "/api/v1/runtime-agents/declared-secrets",
        "/api/v1/runtime-agents/mcp-servers/start",
    ],
)
def test_the_start_hooks_prove_the_pod_once_it_is_given(path: str) -> None:
    """The four calls the access log named ``loopback-no-credential`` on 27 November 2026."""
    assert _proof(_scope(path, SAID)).reason == "loopback-no-credential"
    principal.give_pod_secret(SECRET)
    assert _proof(_scope(path, SAID)) == callers.Proof(True, kind="pod")
    assert _proof(_scope(path)).reason == "loopback-no-credential"
    assert not _proof(_scope(path, {POD_SECRET_HEADER: "a-guess"})).sufficient
    assert not _proof(_scope(path, SAID, client=OUTSIDE)).sufficient
    passed_on = {**SAID, "X-Forwarded-For": "198.51.100.7"}
    assert not _proof(_scope(path, passed_on)).sufficient


def test_it_is_given_once(app: FastAPI) -> None:
    """What the sandbox would ask, to put a secret of its own once the companion gave one."""
    pod = TestClient(app, client=POD)
    principal.give_pod_secret(SECRET)
    assert (
        pod.put(
            "/api/v1/agents/pod-secret", json={"pod_secret": "the-sandboxes"}
        ).status_code
        == 403
    )
    another = pod.put(
        "/api/v1/agents/pod-secret", json={"pod_secret": "the-sandboxes"}, headers=SAID
    )
    assert another.status_code == 422
    again = pod.put(
        "/api/v1/agents/pod-secret", json={"pod_secret": SECRET}, headers=SAID
    )
    assert again.status_code == 200
    assert principal.pod_secret_is(SECRET)
    assert not principal.pod_secret_is("the-sandboxes")


@pytest.mark.parametrize(
    "client, headers",
    [
        (OUTSIDE, {}),
        (POD, {"X-Forwarded-For": "198.51.100.7"}),
        (POD, {"Origin": "https://elsewhere.example"}),
        (POD, {"Sec-Fetch-Mode": "cors"}),
    ],
)
def test_only_the_pod_itself_gives_it(
    app: FastAPI, client: tuple[str, int], headers: dict[str, str]
) -> None:
    refused = TestClient(app, client=client).put(
        "/api/v1/agents/pod-secret", json={"pod_secret": SECRET}, headers=headers
    )
    assert refused.status_code == 403
    assert not principal.holds_a_pod_secret()


def test_a_blank_secret_is_none(app: FastAPI) -> None:
    blank = TestClient(app, client=POD).put(
        "/api/v1/agents/pod-secret", json={"pod_secret": "  "}
    )
    assert blank.status_code == 422
    assert not principal.holds_a_pod_secret()


def _runtime_proof(deployment: str = "dep-1") -> str:
    return jwt.encode(
        {"sub": "runtime-1", "deployment_uid": deployment},
        "signed-by-the-platform-and-verified-by-ai-agents",
        algorithm="HS256",
    )


def test_a_deployments_proof_comes_after_with_the_same_secret(app: FastAPI) -> None:
    pod = TestClient(app, client=POD)
    principal.give_pod_secret(SECRET)
    unsaid = pod.put(
        "/api/v1/agents/runtime-proof",
        json={"proof": _runtime_proof(), "pod_secret": SECRET},
    )
    assert unsaid.status_code == 403
    another = pod.put(
        "/api/v1/agents/runtime-proof",
        json={"proof": _runtime_proof(), "pod_secret": "another"},
        headers=SAID,
    )
    assert another.status_code == 422
    assert principal.launched_for() == ""
    given = pod.put(
        "/api/v1/agents/runtime-proof",
        json={"proof": _runtime_proof(), "pod_secret": SECRET},
        headers=SAID,
    )
    assert given.status_code == 200, given.text
    assert principal.launched_for() == "dep-1"
    assert principal.pod_secret_is(SECRET)


def test_a_harnesss_handle_is_the_relays_to_ask() -> None:
    """opencode sends its handle as a token: IAM is never asked of it (``token-refused``)."""
    relay = "/api/v1/inference/relay/v1/chat/completions"
    handle = {"Authorization": "Bearer dl-relay-handle"}
    assert _proof(_scope(relay, handle, method="POST")) == callers.Proof(
        True, kind="handle"
    )
    lent = "/api/v1/mcp/lent/github/mcp"
    assert _proof(_scope(lent, handle, method="POST")).kind == "handle"
    assert not _proof(_scope(relay, handle, client=OUTSIDE, method="POST")).sufficient
    passed_on = {**handle, "X-Forwarded-For": "198.51.100.7"}
    assert not _proof(_scope(relay, passed_on, method="POST")).sufficient


def test_the_runtime_makes_its_visitors_agent_as_the_pod(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A deployment's runtime makes the agent a visitor of its address talks to through its own API:
    that call says the pod's secret, or the gate that holds the runtime to its agent's routes
    refuses it (404), as it did on run1 on 4 December 2026 (every demo answered a visitor 503)."""
    from agent_runtimes.agents import visitors
    from agent_runtimes.agents.own_routes import OwnRoutesOnly
    from agent_runtimes.models.models import remember_agentspec_instance

    sent: dict[str, Any] = {}

    class _Client:
        def __init__(self, **kwargs: Any) -> None:
            sent.update(kwargs.get("headers") or {})

        async def __aenter__(self) -> "_Client":
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

        async def post(self, *_: Any, **__: Any) -> Any:
            return type("R", (), {"status_code": 200, "text": ""})()

    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    principal.give_pod_secret(SECRET)
    remember_agentspec_instance(
        "shop-shipped",
        {"agentspec_uid": "01APP", "deployment_uid": "dep-7", "version": 1},
    )
    try:
        assert asyncio.run(visitors._make_agent("at-shop", {"name": "at-shop"})) == (
            200,
            "",
        )
        assert sent[POD_SECRET_HEADER] == SECRET

        def through(headers: dict[str, str]) -> bool:
            reached: list[str] = []

            async def inner(scope: Any, receive: Any, send: Any) -> None:
                reached.append(scope["path"])

            async def receive() -> dict[str, Any]:
                return {"type": "http.request", "body": b""}

            async def send(message: dict[str, Any]) -> None:
                return None

            scope = _scope("/api/v1/runtime-agents", headers, method="POST")
            asyncio.run(OwnRoutesOnly(inner)(scope, receive, send))
            return bool(reached)

        assert through(sent)
        # Without the pod's secret the loopback is anybody in the pod: refused.
        assert not through({k: v for k, v in sent.items() if k != POD_SECRET_HEADER})
        assert not through({POD_SECRET_HEADER: "a-guess"})
    finally:
        remember_agentspec_instance("shop-shipped", None)


def test_a_runtime_with_no_pod_secret_says_none() -> None:
    assert principal.pod_secret_headers() == {}
