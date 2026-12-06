# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Every stop is a pause: the callers done with a cloud runtime pause it.

``teardown_agent_execution_resources`` (examples, GitHub Actions) and the
once invoker pause the runtime through ``AgentClient.pause_runtime``, as
``agent runtimes pause`` does; none of them deletes it, and none falls back
to a delete when the pause is not accepted.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from agent_runtimes.client import AgentClient
from agent_runtimes.invoker.once import OnceInvoker
from agent_runtimes.services import runtime_lifecycle
from agent_runtimes.utils.agent_utils import (
    pause_cloud_agent_runtime,
    teardown_agent_execution_resources,
)

UID = "01KREQKAGENTRUNTIME0000001"
RUN_URL = "https://run.example"


class Client:
    """Answers ``pause_runtime`` and refuses to be asked for a delete."""

    def __init__(self, accepted: bool = True) -> None:
        self.accepted = accepted
        self.paused: list[str] = []

    def pause_runtime(self, runtime: str) -> bool:
        self.paused.append(runtime)
        return self.accepted

    def stop_runtime(self, runtime: str) -> bool:
        raise AssertionError(f"{runtime} was deleted, not paused")


def test_teardown_pauses_the_cloud_runtime() -> None:
    client = Client()
    result = teardown_agent_execution_resources(
        client, execution_target="cloud", cloud_runtime_or_runtime_name=UID
    )
    assert client.paused == [UID]
    assert result == {
        "cloud_runtime_paused": True,
        "local_agent_deleted": False,
        "local_runtime_terminated": False,
    }


def test_a_runtime_object_is_paused_by_its_name() -> None:
    client = Client()

    class Runtime:
        runtime_name = f" {UID} "

    assert pause_cloud_agent_runtime(client, Runtime()) is True
    assert client.paused == [UID]


def test_a_refused_pause_is_said_and_never_becomes_a_delete() -> None:
    client = Client(accepted=False)
    assert pause_cloud_agent_runtime(client, UID) is False
    with pytest.raises(RuntimeError, match="pause was not accepted"):
        pause_cloud_agent_runtime(client, UID, raise_on_error=True)
    with pytest.raises(RuntimeError, match="runtime_name is missing"):
        pause_cloud_agent_runtime(client, "", raise_on_error=True)
    assert client.paused == [UID, UID]


def test_the_once_invoker_pauses_its_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    client = Client()
    made: list[tuple[str, str]] = []

    def client_for(runtime_base_url: str, token: str) -> Client:
        made.append((runtime_base_url, token))
        return client

    monkeypatch.setattr(runtime_lifecycle, "_client_for", client_for)
    invoker = OnceInvoker(
        agent_id="reviewer",
        agent_spec_id="blank",
        token="key",
        runtime_base_url=RUN_URL,
        runtime_id=UID,
    )
    asyncio.run(invoker._pause_runtime())
    assert made == [(RUN_URL, "key")]
    assert client.paused == [UID]


def test_a_pause_that_cannot_be_asked_for_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refused = Client(accepted=False)

    def client_for(runtime_base_url: str, token: str) -> Client:
        return refused

    monkeypatch.setattr(runtime_lifecycle, "_client_for", client_for)
    with pytest.raises(RuntimeError, match="no Datalayer token"):
        asyncio.run(runtime_lifecycle.pause_runtime(UID, RUN_URL, None))
    with pytest.raises(RuntimeError, match="uid is missing"):
        asyncio.run(runtime_lifecycle.pause_runtime("", RUN_URL, "key"))
    with pytest.raises(RuntimeError, match="pause was not accepted"):
        asyncio.run(runtime_lifecycle.pause_runtime(UID, RUN_URL, "key"))
    assert refused.paused == [UID]


def test_the_client_pause_posts_the_pause_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, Any]] = []

    class Response:
        status_code = 202
        text = "{}"

        def json(self) -> Any:
            return {"success": True, "phase": "pausing"}

    def fetch(self: Any, request: str, **kwargs: Any) -> Response:
        calls.append((kwargs.get("method", "GET"), request, kwargs.get("json")))
        return Response()

    monkeypatch.setattr(AgentClient, "_fetch", fetch)
    client = runtime_lifecycle._client_for(RUN_URL, "key")
    assert pause_cloud_agent_runtime(client, UID, raise_on_error=True) is True
    assert calls == [("POST", f"{RUN_URL}/api/runtimes/v1/runtimes/{UID}/pause", {})]
