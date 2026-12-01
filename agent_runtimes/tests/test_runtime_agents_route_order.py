# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.
"""No route under /api/v1/runtime-agents is shadowed by the catch-alls.

``GET /{agent_id:path}`` and ``DELETE /{agent_id:path}`` match every path
under the prefix: registered before a specific route of the same method, they
take its requests (``GET /sandbox/status`` answered 404 "Agent not found:
sandbox/status").
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from agent_runtimes.routes.agents import router as agents_router

CATCH_ALL = "/runtime-agents/{agent_id:path}"


def test_the_catch_alls_are_the_routers_last_of_their_method() -> None:
    routes = [route for route in agents_router.routes if isinstance(route, APIRoute)]
    for method in ("GET", "DELETE"):
        of_method = [route.path for route in routes if method in route.methods]
        assert of_method[-1] == CATCH_ALL, method
        assert of_method.count(CATCH_ALL) == 1, method


def test_a_specific_sub_route_is_reached() -> None:
    app = FastAPI()
    app.include_router(agents_router, prefix="/api/v1")
    client = TestClient(app)
    answer = client.get("/api/v1/runtime-agents/sandbox/status")
    assert answer.status_code == 200, answer.text
    assert "variant" in answer.json()
    # And the catch-all still answers an agent by its id.
    gone = client.get("/api/v1/runtime-agents/no-such-agent")
    assert gone.status_code == 404
    assert "Agent not found: no-such-agent" in gone.json()["detail"]


def test_the_runtimes_webhook_is_reached_before_the_catch_all() -> None:
    from agent_runtimes.app import create_app
    from agent_runtimes.routes import triggers_webhook_router

    if triggers_webhook_router is None:
        return
    client = TestClient(create_app())
    answer = client.get("/api/v1/runtime-agents/desk/webhook")
    assert answer.status_code == 200, answer.text
    assert answer.json()["webhook_url"] == "/api/v1/runtime-agents/desk/webhook"
    assert answer.json()["agent_id"] == "desk"
    status = client.get("/api/v1/runtime-agents/sandbox/status")
    assert status.status_code != 404, status.text
