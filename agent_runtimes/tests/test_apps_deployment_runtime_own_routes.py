# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A runtime that serves a deployment answers only the agent's own routes.

the release gates: a deployment's kept
runtime — and the one a hosted page launched for it — answers anybody but the
pod itself and its owner (who reaches every route: the runtime's page is
theirs) on the agent's own routes only (its sessions, its chat, its
page's plugins and files, its computer, what it remembers, what ai-agents keeps
it with, the agent an agent extends over A2A, the chat's reads of its models,
health). Every other route — configuring it, its inference token, codemode,
its sandbox and its websocket, making, changing, listing or deleting agents,
MCP servers, skills, history, the monitoring stream — answers 404 in a
sentence, whichever agent it names: one gate (`OwnRoutesOnly`).

Every route the app mounts is walked, so a route added later is refused on
such a runtime until it is said to be the agent's own here.

Launch the tests:

```
$ pytest agent_runtimes/tests/test_apps_deployment_runtime_own_routes.py -v
```
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Iterator, List, Tuple

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Mount, WebSocketRoute
from starlette.testclient import WebSocketDenialResponse

from agent_runtimes.agents.own_routes import (
    OwnRoutesOnly,
    path_answered,
)
from agent_runtimes.agents.principal import OWN_ROUTES_ONLY
from agent_runtimes.app import create_app
from agent_runtimes.models.models import remember_agentspec_instance

SHIPPED = "shop-shipped"
BOOTSTRAP = "assistant"
OUTSIDE = ("203.0.113.9", 50000)
POD = ("127.0.0.1", 50000)

#: The agent's own routes, as the decision lists them: (method, path).
OWN = {
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("GET", "/health/live"),
    ("GET", "/health/startup"),
    # The chat's reads of its models (ChatView: useConfig, the model list).
    ("GET", "/api/v1/configure"),
    ("GET", "/api/v1/configure/models"),
    # Its agents' ids and ULIDs, what a session is addressed under (a read;
    # making an agent, POST, stays refused).
    ("GET", "/api/v1/runtime-agents"),
    # Its page's plugins (AgentRuntimePlugins).
    ("GET", "/api/v1/agents/{app_id}/plugins/state"),
    ("GET", "/api/v1/agents/{app_id}/plugins/frontend-extensions"),
    ("GET", "/api/v1/agents/{app_id}/reactor-extensions/{extension}/{asset_path:path}"),
    ("GET", "/api/v1/agents/{app_id}/events/stream"),
    # What ai-agents keeps a deployment with.
    ("PUT", "/api/v1/agents/a2a"),
    ("DELETE", "/api/v1/agents/a2a"),
    ("POST", "/api/v1/agents/principal"),
    ("PUT", "/api/v1/agents/runtime-proof"),
    # The proof of an Agent run with no deployment, which only the pod gives:
    # refused by itself on a runtime that serves a deployment.
    ("PUT", "/api/v1/agents/agent-proof"),
    # The pod's secret, which only the pod gives (refused to anybody else, by itself).
    ("PUT", "/api/v1/agents/pod-secret"),
    ("GET", "/api/v1/agents/agents/{agent}/deployment"),
    # What it runs with, which its composer lists.
    ("GET", "/api/v1/agents/agents/{agent}/equipment"),
    ("GET", "/api/v1/agents"),
    ("GET", "/api/v1/agents/current"),
    ("POST", "/api/v1/agents/decide"),
    ("POST", "/api/v1/agents/feedback"),
    # Each person's own sessions and chat, under the agent's ULID; the
    # session's operations are the person's own too.
    ("POST", "/api/v1/agents/{agent_uid}/sessions"),
    ("GET", "/api/v1/agents/{agent_uid}/sessions"),
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}"),
    # Renamed, and ended for good: deleted, its export answered.
    ("PUT", "/api/v1/agents/{agent_uid}/sessions/{session_uid}"),
    ("DELETE", "/api/v1/agents/{agent_uid}/sessions/{session_uid}"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/fork"),
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/conversation"),
    ("PUT", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/conversation"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/agent"),
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/messages"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/messages"),
    # The session's own context, never the agent's as a whole.
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/context-table"),
    # Who is in a session now, and in each session of the agent.
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/presence"),
    ("GET", "/api/v1/agents/{agent_uid}/presence"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/press"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/page"),
    # What an MCP App drawn in a session asks of its server.
    (
        "POST",
        "/api/v1/agents/{agent_uid}/sessions/{session_uid}/mcp-apps/{server_id}/resources/read",
    ),
    (
        "POST",
        "/api/v1/agents/{agent_uid}/sessions/{session_uid}/mcp-apps/{server_id}/tools/call",
    ),
    ("PUT", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/settings"),
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/switches"),
    ("PUT", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/switches"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/window"),
    # A turn said, and the person speaking over the agent.
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/audio"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/interrupt"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/stop"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/logout"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/resume"),
    # Mentions: the agent over A2A, who may be mentioned in a session, and an
    # attached agent let go of.
    ("POST", "/api/v1/agents/{agent_uid}/team/turns"),
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/mentionable"),
    (
        "DELETE",
        "/api/v1/agents/{agent_uid}/sessions/{session_uid}/attached/{attached_uid}",
    ),
    # A person's rules on their running session.
    ("GET", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/rules"),
    ("POST", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/rules"),
    ("DELETE", "/api/v1/agents/{agent_uid}/sessions/{session_uid}/rules/{name}"),
    # The whole agent's conversations: the platform's alone, refused by the route.
    ("GET", "/api/v1/agents/{agent_uid}/conversations"),
    ("PUT", "/api/v1/agents/{agent_uid}/conversations"),
    ("POST", "/api/v1/agents/agents/{agent}/ag-ui/"),
    ("WS", "/api/v1/agents/ui"),
    ("POST", "/api/v1/agents/agents/{agent}/files"),
    ("GET", "/api/v1/agents/files/{scope}/{ref}"),
    # What it remembers of the caller.
    ("GET", "/api/v1/agents/memories/{app}"),
    ("DELETE", "/api/v1/agents/memories/{app}/{memory_id}"),
    ("PATCH", "/api/v1/agents/memories/{app}/{memory_id}"),
    ("DELETE", "/api/v1/agents/memories/{app}"),
    # Its computer, shown where the person is.
    ("GET", "/api/v1/agents/agents/{agent}/computer"),
    ("GET", "/api/v1/agents/agents/{agent}/computer/files"),
    ("GET", "/api/v1/agents/agents/{agent}/computer/file"),
    ("GET", "/api/v1/agents/agents/{agent}/computer/repository"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/take-over"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/run"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/hand-back"),
    ("GET", "/api/v1/agents/agents/{agent}/computer/browser"),
    ("GET", "/api/v1/agents/agents/{agent}/computer/browser/screenshot"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/browser/click"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/browser/type"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/browser/key"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/browser/scroll"),
    ("POST", "/api/v1/agents/agents/{agent}/computer/browser/open"),
}

#: Mounted as agents are made, not at start: the agent it extends over A2A
#: is its own; any agent's AG-UI mount, and another agent's A2A, are not.
DYNAMIC = [
    ("POST", f"/api/v1/a2a/agents/{SHIPPED}/", True),
    ("GET", f"/api/v1/a2a/agents/{SHIPPED}/.well-known/agent-card.json", True),
    ("POST", f"/api/v1/a2a/agents/{BOOTSTRAP}/", False),
    ("POST", f"/api/v1/ag-ui/{SHIPPED}/", False),
    ("POST", f"/api/v1/ag-ui/{BOOTSTRAP}/", False),
]


def _routes(routes: List[Any], prefix: str = "") -> Iterator[Tuple[str, str]]:
    """Every (method, path) an app mounts, websockets ("WS") and mounts ("MOUNT") included."""
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:  # an included router, as FastAPI keeps it
            yield from _routes(original.routes, prefix + route.include_context.prefix)
        elif isinstance(route, Mount):
            yield "MOUNT", prefix + route.path
        elif isinstance(route, WebSocketRoute) or type(route).__name__.endswith(
            "WebSocketRoute"
        ):
            yield "WS", prefix + route.path
        else:
            for method in sorted((route.methods or set()) - {"HEAD"}):
                yield method, prefix + route.path


def _concrete(path: str) -> str:
    """A path with its parameters said: an agent's the deployment's agent."""

    def said(match: "re.Match[str]") -> str:
        name = match.group(1).split(":", 1)[0]
        return SHIPPED if name in ("agent", "agent_id", "app_id", "app") else "x"

    return re.sub(r"\{([^}]+)\}", said, path)


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def mounted(app: FastAPI) -> List[Tuple[str, str]]:
    return sorted(set(_routes(app.router.routes)))


@pytest.fixture
def deployment() -> Iterator[None]:
    """The runtime serves a deployment: its agent beside the one it was allocated with."""
    remember_agentspec_instance(
        SHIPPED, {"agentspec_uid": "01APP", "deployment_uid": "dep-7", "version": 1}
    )
    try:
        yield
    finally:
        remember_agentspec_instance(SHIPPED, None)


def _through_the_gate(method: str, path: str, client: Tuple[str, int]) -> Any:
    """What the gate does with a request: None when it lets it through, else its answer."""
    reached: List[str] = []
    sent: List[dict[str, Any]] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        reached.append(scope["path"])

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b""}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    kind = "websocket" if method == "WS" else "http"
    scope = {
        "type": kind,
        "path": path,
        "method": "GET" if method == "WS" else method,
        "client": client,
        "headers": [],
        "query_string": b"",
        "extensions": {"websocket.http.response": {}},
    }
    asyncio.run(OwnRoutesOnly(inner)(scope, receive, send))
    if reached:
        return None
    return sent


def test_the_list_names_only_routes_the_app_mounts(
    mounted: List[Tuple[str, str]],
) -> None:
    missing = OWN - set(mounted)
    assert not missing, f"Said to be the agent's own, and not mounted: {missing}"


def test_every_other_route_answers_404_for_a_runtime_that_serves_a_deployment(
    app: FastAPI, mounted: List[Tuple[str, str]], deployment: None
) -> None:
    refused = [(m, p) for m, p in mounted if (m, p) not in OWN]
    assert ("PUT", "/api/v1/configure/inference/token") in refused
    assert ("POST", "/api/v1/runtime-agents") in refused
    assert ("WS", "/api/v1/configure/sandbox/ws") in refused
    outside = TestClient(app, client=OUTSIDE)
    for method, path in refused:
        concrete = _concrete(path)
        answer: Any
        if method == "MOUNT":
            concrete, method = concrete.rstrip("/") + "/index.html", "GET"
        if method == "WS":
            with pytest.raises(WebSocketDenialResponse) as denied:
                with outside.websocket_connect(concrete):
                    pass
            answer = denied.value
        else:
            answer = outside.request(method, concrete, json={})
        assert answer.status_code == 404, (method, path, answer.status_code)
        assert answer.json()["detail"] == OWN_ROUTES_ONLY, (method, path)


def test_the_applications_own_routes_stay_reachable_for_a_deployment(
    mounted: List[Tuple[str, str]], deployment: None
) -> None:
    for method, path in OWN:
        assert _through_the_gate(method, _concrete(path), OUTSIDE) is None, (
            method,
            path,
        )
    for method, path, own in DYNAMIC:
        let_through = _through_the_gate(method, path, OUTSIDE) is None
        assert let_through is own, (method, path)


def test_a_runtime_serving_no_deployment_answers_every_route(
    mounted: List[Tuple[str, str]],
) -> None:
    # A Preview's agent (an agent, no deployment) changes nothing.
    remember_agentspec_instance(
        SHIPPED, {"agentspec_uid": "01APP", "deployment_uid": "", "version": 1}
    )
    try:
        for method, path in mounted:
            assert (
                _through_the_gate(
                    "GET" if method == "MOUNT" else method, _concrete(path), OUTSIDE
                )
                is None
            ), (method, path)
        for method, path, _ in DYNAMIC:
            assert _through_the_gate(method, path, OUTSIDE) is None
    finally:
        remember_agentspec_instance(SHIPPED, None)


def test_generic_routes_answer_a_runtime_serving_no_deployment(app: FastAPI) -> None:
    outside = TestClient(app, client=OUTSIDE)
    listed = outside.get("/api/v1/runtime-agents")
    assert listed.status_code == 200


def test_the_pod_itself_reaches_every_route_of_a_deployments_runtime(
    app: FastAPI, deployment: None
) -> None:
    """The companion (inference token, declared secrets) and the sandbox's MCP proxy calls."""
    assert (
        TestClient(app, client=OUTSIDE).get("/api/v1/runtime/status").status_code == 404
    )
    assert TestClient(app, client=POD).get("/api/v1/runtime/status").status_code == 200
    for method, path in (
        ("PUT", "/api/v1/configure/inference/token"),
        ("POST", "/api/v1/mcp/proxy/x/tools/y"),
        ("WS", "/api/v1/configure/sandbox/ws"),
    ):
        assert _through_the_gate(method, path, POD) is None
        assert _through_the_gate(method, path, OUTSIDE) is not None


def test_the_refusal_is_said_to_a_page_with_cors(
    app: FastAPI, deployment: None
) -> None:
    answer = TestClient(app, client=OUTSIDE).put(
        "/api/v1/configure/inference/token",
        json={"token": "t"},
        headers={"Origin": "https://example.com"},
    )
    assert answer.status_code == 404
    assert answer.json()["detail"] == OWN_ROUTES_ONLY
    assert answer.headers.get("access-control-allow-origin")


def test_the_studio_tools_and_configure_are_not_the_applications() -> None:
    for path in (
        "/api/v1/agents/configure",
        "/api/v1/agents/build",
        "/api/v1/agents/eject",
    ):
        assert not path_answered("POST", path)


def _through_the_gate_with(method: str, path: str, token: str) -> Any:
    """What the gate does with a request that presents a token: None when it lets it through."""
    reached: List[str] = []
    sent: List[dict[str, Any]] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        reached.append(scope["path"])

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b""}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    websocket = method == "WS"
    scope: dict[str, Any] = {
        "type": "websocket" if websocket else "http",
        "path": path,
        "method": "GET" if websocket else method,
        "client": OUTSIDE,
        # A browser opens a websocket without headers of its own: the token
        # query parameter.
        "headers": []
        if websocket
        else [(b"authorization", f"Bearer {token}".encode())],
        "query_string": f"token={token}".encode() if websocket else b"",
        "extensions": {"websocket.http.response": {}},
    }
    asyncio.run(OwnRoutesOnly(inner)(scope, receive, send))
    return None if reached else sent


def _proved(kind: str) -> Any:
    """A `proves_the_runtime` that says the call proved the runtime, by ``kind``."""
    from agent_runtimes.agents import callers

    async def proved(scope: Any, verifier: Any = None) -> Any:
        return callers.Proof(True, kind=kind)

    return proved


#: What the runtime's page calls: its agent, the chat, its history, its tool
#: approvals, the sandbox's websocket, its inference token.
PAGE_ROUTES = [
    ("GET", f"/api/v1/runtime-agents/{SHIPPED}"),
    ("POST", f"/api/v1/ag-ui/{SHIPPED}/"),
    ("POST", f"/api/v1/vercel-ai/{SHIPPED}"),
    ("GET", "/api/v1/history"),
    ("WS", "/api/v1/tool-approvals/ws"),
    ("WS", "/api/v1/configure/sandbox/ws"),
    ("PUT", "/api/v1/configure/inference/token"),
]


def test_its_owner_reaches_every_route_of_an_always_on_runtime(
    deployment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runtime's page is its owner's, an always-on runtime's too (22 December 2026)."""
    from agent_runtimes.agents import callers

    monkeypatch.setattr(callers, "proves_the_runtime", _proved("owner"))
    for method, path in PAGE_ROUTES:
        assert _through_the_gate_with(method, path, "the-owners-token") is None, (
            method,
            path,
        )


@pytest.mark.parametrize(
    "kind", ["sandbox-token", "runtime-token", "handle", "skill", "pod"]
)
def test_what_the_runtime_or_its_sandbox_hold_opens_nothing_more(
    kind: str, deployment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code the agent runs reaches these: they never open every route of an always-on runtime."""
    from agent_runtimes.agents import callers

    monkeypatch.setattr(callers, "proves_the_runtime", _proved(kind))
    for method, path in PAGE_ROUTES:
        answer = _through_the_gate_with(method, path, "held-by-the-runtime")
        assert answer is not None, (kind, method, path)


def test_the_runtimes_own_token_opens_nothing_more(deployment: None) -> None:
    """This process's token, sent from outside, is refused there as before (no network asked)."""
    from agent_runtimes.agents.callers import runtime_token

    for method, path in PAGE_ROUTES:
        assert _through_the_gate_with(method, path, runtime_token()) is not None, (
            method,
            path,
        )


def test_a_token_that_proves_nothing_keeps_the_agents_own_routes(
    deployment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stranger's token (one the platform does not accept for the runtime's owner) is refused."""
    from agent_runtimes.agents import callers

    async def refused(scope: Any, verifier: Any = None) -> Any:
        return callers.Proof(False, reason="another-account")

    monkeypatch.setattr(callers, "proves_the_runtime", refused)
    answer = _through_the_gate_with(
        "POST", f"/api/v1/ag-ui/{SHIPPED}/", "a-strangers-token"
    )
    assert answer is not None
    assert answer[0]["status"] == 404
    assert _through_the_gate_with("GET", "/health", "a-strangers-token") is None
