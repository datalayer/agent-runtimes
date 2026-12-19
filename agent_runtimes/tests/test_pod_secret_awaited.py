# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A process in a platform runtime pod serves nothing until it holds the pod's secret.

- in a platform pod, holding no secret: only health and the giving of the
  secret answer, everything else 503 (HTTP and websocket); not given in time,
  the process stops and ``serve`` exits non-zero;
- in a platform pod, given the secret: it serves;
- not in a platform pod: it serves as before.

$ pytest agent_runtimes/tests/test_pod_secret_awaited.py -v
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Iterator

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.testclient import TestClient
from starlette.websockets import WebSocket, WebSocketDisconnect

from agent_runtimes.agents import pod_secret_awaited as awaited
from agent_runtimes.agents import principal
from agent_runtimes.agents.pod_secret_awaited import (
    GIVEN_AT,
    NOT_GIVEN,
    PodSecretAwaited,
    await_from_start,
    refused_for_want_of_a_secret,
    secret_awaited,
    stop_awaiting,
    stop_unless_given,
)

POD = ("127.0.0.1", 50000)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No secret held, nothing awaited, the process never made private.

    Yields
    ------
    None
        While the test runs.
    """
    monkeypatch.setattr(principal, "_PROOF", {})
    monkeypatch.setattr(principal, "_keep_from_this_user", lambda: None)
    monkeypatch.setattr(awaited, "_STATE", {"awaited": False, "refused": False})
    monkeypatch.delenv("DATALAYER_RUNTIME_ID", raising=False)
    yield
    stop_awaiting()


def _gated() -> Starlette:
    async def answered(request: Any) -> PlainTextResponse:
        return PlainTextResponse("served")

    async def given(request: Any) -> PlainTextResponse:
        principal.give_pod_secret((await request.json())["pod_secret"])
        return PlainTextResponse("given")

    async def socket(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_text("served")
        await websocket.close()

    app = Starlette(
        routes=[
            Route("/health", answered),
            Route("/health/ready", answered),
            Route("/api/v1/configure", answered, methods=["GET"]),
            Route("/api/v1/runtime-agents", answered, methods=["POST"]),
            Route(GIVEN_AT, given, methods=["PUT", "POST"]),
            WebSocketRoute("/api/v1/acp/ws/assistant", socket),
        ]
    )
    app.add_middleware(PodSecretAwaited)
    return app


def test_in_a_pod_with_no_secret_only_health_and_the_giving_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    assert await_from_start()
    client = TestClient(_gated(), client=POD)

    assert client.get("/health").status_code == 200
    assert client.get("/health/ready").status_code == 200
    for refused in (
        client.get("/api/v1/configure"),
        client.post("/api/v1/runtime-agents", json={}),
        # The giving route by another method is not the giving of it.
        client.post(GIVEN_AT, json={"pod_secret": "s"}),
    ):
        assert refused.status_code == 503
        assert refused.json() == {"detail": NOT_GIVEN}
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/acp/ws/assistant"):
            pass
    assert secret_awaited()

    # The companion gives it: from then on everything is served.
    assert client.put(GIVEN_AT, json={"pod_secret": "the-pods"}).status_code == 200
    assert not secret_awaited()
    assert client.get("/api/v1/configure").text == "served"
    with client.websocket_connect("/api/v1/acp/ws/assistant") as ws:
        assert ws.receive_text() == "served"


def test_in_a_pod_holding_its_secret_serves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    principal._PROOF["pod_secret"] = "the-pods"
    assert not await_from_start()
    client = TestClient(_gated(), client=POD)
    assert client.get("/api/v1/configure").text == "served"


def test_outside_a_pod_it_serves_as_before() -> None:
    assert not await_from_start()
    client = TestClient(_gated(), client=POD)
    assert client.get("/api/v1/configure").text == "served"
    assert client.post("/api/v1/runtime-agents", json={}).text == "served"
    with client.websocket_connect("/api/v1/acp/ws/assistant") as ws:
        assert ws.receive_text() == "served"


def test_not_given_in_time_the_process_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    assert await_from_start()
    stopped: list[bool] = []
    assert not asyncio.run(
        stop_unless_given(patience=0.05, poll=0.01, stop=lambda: stopped.append(True))
    )
    assert stopped == [True]
    assert refused_for_want_of_a_secret()
    # Still refusing while it shuts down.
    assert secret_awaited()


def test_given_in_time_it_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    assert await_from_start()
    stopped: list[bool] = []

    async def given_meanwhile() -> bool:
        waiting = asyncio.create_task(
            stop_unless_given(
                patience=5.0, poll=0.01, stop=lambda: stopped.append(True)
            )
        )
        await asyncio.sleep(0.05)
        principal.give_pod_secret("the-pods")
        return await waiting

    assert asyncio.run(given_meanwhile())
    assert stopped == []
    assert not refused_for_want_of_a_secret()


def test_outside_a_pod_nothing_is_awaited() -> None:
    stopped: list[bool] = []
    assert asyncio.run(
        stop_unless_given(patience=0.0, stop=lambda: stopped.append(True))
    )
    assert stopped == [] and not refused_for_want_of_a_secret()


def test_the_agent_addresses_refuse_while_awaited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.addresses.servers import _Slot

    slot = _Slot("api")

    async def served(scope: Any, receive: Any, send: Any) -> None:
        await PlainTextResponse("served")(scope, receive, send)

    slot.app = served
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    assert await_from_start()
    answer = TestClient(slot, client=POD).get("/anything")
    assert answer.status_code == 503 and answer.json() == {"detail": NOT_GIVEN}
    principal._PROOF["pod_secret"] = "the-pods"
    assert TestClient(slot, client=POD).get("/anything").text == "served"


def test_the_runtime_app_awaits_the_secret_in_a_pod(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server's own app: from its start in a pod to the companion's giving."""
    from agent_runtimes.app import create_app

    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    with TestClient(create_app(), client=POD) as client:
        assert secret_awaited()
        assert client.get("/health").status_code == 200
        refused = client.get("/api/v1/configure")
        assert refused.status_code == 503 and refused.json() == {"detail": NOT_GIVEN}
        given = client.put(GIVEN_AT, json={"pod_secret": "the-pods"})
        assert given.status_code == 200, given.text
        assert not secret_awaited()
        assert client.get("/api/v1/configure").status_code != 503
    assert not secret_awaited()


def test_the_runtime_app_outside_a_pod_awaits_nothing() -> None:
    from agent_runtimes.app import create_app

    with TestClient(create_app(), client=POD) as client:
        assert not secret_awaited()
        assert client.get("/api/v1/configure").status_code != 503


def test_serve_exits_non_zero_when_stopped_for_want_of_a_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import uvicorn

    from agent_runtimes.commands.serve import serve_server

    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "01RUNTIME")
    saved = dict(os.environ)

    def stopped_for_want_of_it(*args: Any, **kwargs: Any) -> None:
        awaited._STATE["refused"] = True

    monkeypatch.setattr(uvicorn, "run", stopped_for_want_of_it)
    try:
        with pytest.raises(SystemExit) as exited:
            serve_server(port=18765)
        assert exited.value.code == 1

        awaited._STATE["refused"] = False
        monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
        assert serve_server(port=18765) == 18765
    finally:
        os.environ.clear()
        os.environ.update(saved)
