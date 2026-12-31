# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A run sent to an agent that is not on the runtime is told which agent.

An agent's AG-UI address is mounted when the agent is made. A page that posts
before then (the agent still being made), or after the runtime was restarted,
reached no route and was answered the framework's bare ``Not Found``.
"""

from __future__ import annotations

from typing import Any

import pytest
from starlette.testclient import TestClient

from agent_runtimes.agents import callers
from agent_runtimes.routes import agui

TOKEN = "the-runtime-token"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from agent_runtimes.app import create_app

    monkeypatch.setenv("AGENT_RUNTIMES_ACCESS_MODE", "enforce")
    monkeypatch.setitem(callers._RUNTIME_TOKEN, "token", TOKEN)
    return TestClient(
        create_app(),
        client=("127.0.0.1", 40001),
        raise_server_exceptions=False,
        headers={"Authorization": f"Bearer {TOKEN}"},
    )


def test_a_run_to_an_agent_nobody_made_names_it(client: TestClient) -> None:
    answered = client.post("/api/v1/ag-ui/budget-example-agent-ab12cd/", json={})
    assert answered.status_code == 404
    said = answered.json()["detail"]
    assert said == agui.no_agent_said("budget-example-agent-ab12cd", "/api/v1")
    assert "budget-example-agent-ab12cd" in said and "/api/v1/runtime-agents" in said
    assert said != "Not Found"


def test_an_agent_unregistered_under_its_mount_is_named_too(
    client: TestClient,
) -> None:
    agui.ensure_agui_dispatch(client.app, "/api/v1/ag-ui/gone", "gone")
    answered = client.post("/api/v1/ag-ui/gone/", json={})
    assert answered.status_code == 404
    assert "gone" in answered.json()["detail"]


def test_any_other_missing_route_is_answered_as_before(client: TestClient) -> None:
    elsewhere = client.get("/api/v1/no-such-route")
    assert elsewhere.status_code == 404
    assert elsewhere.json() == {"detail": "Not Found"}
    # The AG-UI router's own routes are no agent's.
    listed: Any = client.get("/api/v1/ag-ui/agents")
    assert listed.status_code == 200
