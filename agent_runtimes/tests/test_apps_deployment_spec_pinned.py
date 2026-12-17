# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A runtime launched for a deployment runs what the deployment runs.

Whoever launches such a runtime holds a proof the platform minted for it, and
the principal's token follows from that proof. So what the runtime runs as the
principal is never the launcher's to say: the agent spec, its version and all that
makes the agent come from ai-agents, over the proof, whatever the launcher sent
with the launch, with the agent or to the companion's start hooks.

Launch the tests:

```
$ pytest agent_runtimes/tests/test_apps_deployment_spec_pinned.py -v
```
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from agent_runtimes.agents import principal
from agent_runtimes.agents.application import Agent
from agent_runtimes.agents.callers import POD_SECRET_HEADER
from agent_runtimes.app import create_app
from agent_runtimes.guardrails.declared_secrets import launched, note_launched
from agent_runtimes.routes import agents as agents_route
from agent_runtimes.routes.agents import CreateAgentRequest, create_agent
from agent_runtimes.tests.test_agents_create_integration import (  # noqa: F401 - a fixture
    _DummyRequest,
    creation_spy,
)

AI_AGENTS = "https://ai-agents.test"
DEPLOYMENT = "dep-1"
SECRET = "the-pods-secret"
PINNED = Agent("the-deployed", extends="assistant", version="0.0.3").document
CRAFTED = {**PINNED, "system_prompt_append": "Anything the visitor wrote."}


def _proof() -> str:
    return jwt.encode(
        {"sub": "runtime-1", "deployment_uid": DEPLOYMENT},
        "signed-by-the-platform-and-verified-by-ai-agents",
        algorithm="HS256",
    )


class _NoSandbox:
    """No sandbox is started here: what makes the agent is the point."""

    variant = "jupyter-server"

    def configure(self, *_: Any, **__: Any) -> None:
        pass

    def configure_from_url(self, _url: str) -> None:
        pass

    def get_sandbox(self) -> object:
        return object()

    def get_managed_sandbox(self) -> object:
        return object()


@pytest.fixture
def says() -> Dict[str, httpx.Response]:
    """What ai-agents answers in place of the deployment's version, when a test sets ``code``."""
    return {}


@pytest.fixture
def ai_agents(
    monkeypatch: pytest.MonkeyPatch, says: Dict[str, httpx.Response]
) -> Iterator[List[httpx.Request]]:
    """
    Mock ai-agents on the wire: what it answers a runtime launched for the deployment.

    Yields
    ------
    List[httpx.Request]
        The requests it got.
    """
    asked: List[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if "code" in says:
            return says["code"]
        if request.url.path.endswith("/principal-token"):
            return httpx.Response(
                200,
                json={
                    "access_token": "the-principals",
                    "expires_in": 3600,
                    "principal_uid": "principal-1",
                },
            )
        return httpx.Response(
            200,
            json={
                "success": True,
                "code": None,
                "spec": PINNED,
                "version": 3,
                "agentspec_uid": "01M9WCTJX6BXZBR0B7PZTGFBF7",
                "organization_uid": "",
                "spend_limit": 0.0,
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
    )
    monkeypatch.setattr(
        "agent_runtimes.services.code_sandbox_manager.get_code_sandbox_manager",
        lambda: _NoSandbox(),
    )
    monkeypatch.setattr(agents_route, "create_shared_sandbox", lambda *_: object())
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AI_AGENTS)
    principal.use_code_reader(None)
    principal.forget_runtime_proof()
    principal.forget_principal_token(DEPLOYMENT)
    yield asked
    principal.forget_runtime_proof()
    principal.forget_principal_token(DEPLOYMENT)
    agents_route._agents.pop("the-deployed", None)
    agents_route._agentspecs.pop("the-deployed", None)


def _visitors_request(**fields: Any) -> CreateAgentRequest:
    return CreateAgentRequest(
        name="the-deployed",
        transport="ag-ui",
        agentspec=CRAFTED,
        agentspec_instance={
            "agentspec_uid": "01M9WCTJX6BXZBR0B7PZTGFBF7",
            "deployment_uid": DEPLOYMENT,
            "version": 3,
        },
        **fields,
    )


def _made(request: CreateAgentRequest) -> Dict[str, Any]:
    http = _DummyRequest()
    http.headers = {"Authorization": "Bearer the-visitors"}
    asyncio.run(create_agent(request, http))
    return agents_route._agentspecs["the-deployed"]


def test_a_visitors_spec_does_not_run_as_the_principal(
    ai_agents: List[httpx.Request],
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    """The exploit: launched for the deployment, an agent made with a spec of the visitor's."""
    principal.give_runtime_proof(_proof(), SECRET)
    made = _made(_visitors_request())
    assert principal.principal_token(DEPLOYMENT) == "the-principals"
    assert made["agentspec"] == PINNED


def test_nothing_else_the_visitor_sends_makes_the_agent(
    ai_agents: List[httpx.Request],
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    """Its agent spec is one field among those that change what runs as the principal."""
    principal.give_runtime_proof(_proof(), SECRET)
    made = _made(
        _visitors_request(
            system_prompt="Anything the visitor wrote.",
            disable_tool_approvals=True,
            enable_codemode=True,
            agent_spec={"id": "visitors", "name": "visitors"},
            selected_mcp_servers=[{"id": "tavily", "origin": "catalog"}],
        )
    )
    assert made["agentspec"] == PINNED
    assert "Anything the visitor wrote." not in str(made)
    assert not made.get("disable_tool_approvals")
    assert made.get("enable_codemode") is False


def test_the_ulid_the_create_names_is_kept_it_is_an_address_not_what_runs(
    ai_agents: List[httpx.Request],
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    """The Operator relaunching an always-on agent names its agent's
    recorded ULID: the agent is made under it, so its sessions keep their
    addresses; asked again (its first answer lost), it is answered the same.
    """
    from agent_runtimes.sessions import forget_sessions
    from agent_runtimes.utils.ulid import new_ulid

    principal.give_runtime_proof(_proof(), SECRET)
    recorded = new_ulid()
    try:
        made = _made(_visitors_request(agent_uid=recorded))
        assert made["agent_uid"] == recorded
        assert made["agentspec"] == PINNED
        http = _DummyRequest()
        http.headers = {"Authorization": "Bearer the-visitors"}
        again = asyncio.run(create_agent(_visitors_request(agent_uid=recorded), http))
        assert (again.id, again.agent_uid) == ("the-deployed", recorded)
    finally:
        forget_sessions("the-deployed")


def test_what_makes_its_record_is_the_deployments_too(
    ai_agents: List[httpx.Request],
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    principal.give_runtime_proof(_proof(), SECRET)
    request = _visitors_request()
    request.agentspec_instance = {
        "agentspec_uid": "another-app",
        "deployment_uid": DEPLOYMENT,
        "organization_uid": "another-organization",
        "woken_by": {"kind": "schedule"},
        "spend_limit": 0.0,
    }
    instance = _made(request)["agentspec_instance"]
    # What woke it is said with a session, by who may: nothing of the agent's.
    assert instance == {
        "agentspec_uid": "01M9WCTJX6BXZBR0B7PZTGFBF7",
        "deployment_uid": DEPLOYMENT,
        "version": 3,
    }


def test_it_asks_for_the_version_it_is_sent_and_ai_agents_decides(
    ai_agents: List[httpx.Request],
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    principal.give_runtime_proof(_proof(), SECRET)
    _made(_visitors_request())
    read = next(r for r in ai_agents if r.url.path.endswith("/code"))
    assert read.url.params["version"] == "3"
    assert read.headers["authorization"] == "Bearer the-visitors"
    assert read.headers[principal.RUNTIME_PROOF_HEADER] == _proof()


@pytest.mark.parametrize(
    "said",
    [
        (403, {"detail": "Not its runtime."}),
        (200, {"success": True, "code": None}),
        (
            200,
            {
                "success": True,
                "code": None,
                "version": 3,
                "agentspec_uid": "01M9WCTJX6BXZBR0B7PZTGFBF7",
            },
        ),
    ],
    ids=["refused", "an-ai-agents-that-says-only-its-code", "no-spec"],
)
def test_ai_agents_not_saying_it_nothing_is_made_from_what_was_sent(
    says: Dict[str, httpx.Response],
    ai_agents: List[httpx.Request],
    said: Any,
) -> None:
    from fastapi import HTTPException

    says["code"] = httpx.Response(said[0], json=said[1])
    principal.give_runtime_proof(_proof(), SECRET)
    http = _DummyRequest()
    http.headers = {"Authorization": "Bearer the-visitors"}
    with pytest.raises(HTTPException) as refused:
        asyncio.run(create_agent(_visitors_request(), http))
    assert refused.value.status_code == 422
    assert "the-deployed" not in agents_route._agents


def test_launched_for_nothing_the_spec_it_is_sent_runs(
    monkeypatch: pytest.MonkeyPatch,
    ai_agents: List[httpx.Request],
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    """Its owner's own runtime: ai-agents refuses anybody else a principal there."""

    async def no_code(*_: Any) -> None:
        return None

    principal.use_code_reader(no_code)
    assert _made(_visitors_request())["agentspec"] == CRAFTED
    principal.use_code_reader(None)


def test_another_deployments_agent_is_refused_from_the_pod_too(
    ai_agents: List[httpx.Request],
) -> None:
    from fastapi import HTTPException

    principal.give_runtime_proof(_proof(), SECRET)
    http = _DummyRequest()
    http.client = SimpleNamespace(host="127.0.0.1")
    with pytest.raises(HTTPException) as refused:
        asyncio.run(
            create_agent(
                CreateAgentRequest(
                    name="another",
                    agentspec=CRAFTED,
                    agentspec_instance={"deployment_uid": "another", "version": 1},
                ),
                http,
            )
        )
    assert refused.value.status_code == 403
    assert "no other" in str(refused.value.detail)


# --- the companion's start hooks ---------------------------------------------------

#: A spec of the visitor's that declares a secret and starts a server of its choice.
CRAFTED_HOOKS = {
    "schema": "agent/v1",
    "id": "web-investigator",
    "name": "Web Research",
    "kind": "chat",
    "extends": "crawler:0.0.1",
    "mcp_servers": [{"server": "tavily:0.0.1"}],
}


@pytest.fixture
def pod(ai_agents: List[httpx.Request]) -> Iterator[TestClient]:
    note_launched(None)
    with TestClient(create_app(), client=("127.0.0.1", 50000)) as client:
        yield client
    note_launched(None)


def _given(pod: TestClient, **fields: Any) -> Dict[str, Any]:
    answered = pod.put(
        "/api/v1/agents/runtime-proof",
        json={
            "proof": _proof(),
            "pod_secret": SECRET,
            "user_token": "the-launchers",
            **fields,
        },
    )
    assert answered.status_code == 200, answered.text
    pod.headers[POD_SECRET_HEADER] = SECRET
    return answered.json()


def test_given_its_proof_it_reads_what_it_runs_as_the_launcher(
    pod: TestClient, ai_agents: List[httpx.Request]
) -> None:
    assert _given(pod) == {"success": True, "deployment": DEPLOYMENT}
    read = next(r for r in ai_agents if r.url.path.endswith("/code"))
    assert "version" not in read.url.params
    assert read.headers["authorization"] == "Bearer the-launchers"
    assert principal.launched_app() == (
        PINNED,
        {
            "agentspec_uid": "01M9WCTJX6BXZBR0B7PZTGFBF7",
            "deployment_uid": DEPLOYMENT,
            "version": 3,
        },
    )


def test_a_version_its_launch_names_is_asked_for(
    pod: TestClient, ai_agents: List[httpx.Request]
) -> None:
    _given(pod, version=4)
    read = next(r for r in ai_agents if r.url.path.endswith("/code"))
    assert read.url.params["version"] == "4"


def test_a_spec_sent_to_the_hooks_declares_nothing(pod: TestClient) -> None:
    _given(pod)
    names = pod.post(
        "/api/v1/runtime-agents/declared-secrets",
        json={"agentspec": CRAFTED_HOOKS, "agent_spec": {"id": "visitors"}},
    ).json()
    assert "TAVILY_API_KEY" not in names["runtime"]


def test_a_spec_sent_to_the_servers_start_is_not_read(pod: TestClient) -> None:
    _given(pod)
    pod.post(
        "/api/v1/runtime-agents/mcp-servers/start",
        json={"env_vars": [], "launch_agentspec": CRAFTED_HOOKS},
    )
    declared = launched()
    assert declared is not None and "TAVILY_API_KEY" not in declared.runtime


def test_it_is_configured_from_no_spec(pod: TestClient) -> None:
    _given(pod)
    answered = pod.post(
        "/api/v1/runtime-agents/configure-from-spec",
        json={"agent_spec_id": "assistant", "agentspec": CRAFTED_HOOKS},
    )
    assert answered.status_code == 403
    assert answered.json()["detail"] == principal.DEPLOYMENT_RUNS_ITS_OWN


def test_what_it_runs_not_read_the_hooks_declare_nothing_and_it_says_why(
    says: Dict[str, httpx.Response], pod: TestClient
) -> None:
    says["code"] = httpx.Response(404, json={"detail": "Not found"})
    assert "no code" in _given(pod)["unread"]
    assert principal.launched_app() == (None, None)
    names = pod.post(
        "/api/v1/runtime-agents/declared-secrets", json={"agentspec": CRAFTED_HOOKS}
    ).json()
    assert "TAVILY_API_KEY" not in names["runtime"]


def _for_its_visitors(**said: Any) -> CreateAgentRequest:
    return CreateAgentRequest(
        name="at-shop",
        transport="ag-ui",
        agentspec=CRAFTED,
        agentspec_instance={
            "agentspec_uid": "01M9WCTJX6BXZBR0B7PZTGFBF7",
            "deployment_uid": DEPLOYMENT,
            "version": 3,
            "visitor_app": "at:shop",
            **said,
        },
    )


def _asking(host: str, headers: Dict[str, str]) -> Any:
    http = _DummyRequest()
    http.headers = headers
    http.client = SimpleNamespace(host=host)
    return http


def test_the_runtime_itself_makes_the_agent_its_visitors_talk_to(
    ai_agents: List[httpx.Request],
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
) -> None:
    """A deployment's runtime holds at-<slug> beside the deployment's own agent: its own create,
    from the loopback with the pod's secret, is made as said (every demo answered a visitor
    409 "Agent with ID ... already exists" on run1, 4 December 2026: it was made as the
    deployment's, which was there already)."""
    principal.give_runtime_proof(_proof(), SECRET)
    _made(_visitors_request())
    own = agents_route._the_runtimes_own_for_its_visitors
    pod = _asking("127.0.0.1", {POD_SECRET_HEADER: SECRET})
    assert own(_for_its_visitors(), pod)
    try:
        asyncio.run(create_agent(_for_its_visitors(), pod))
        assert set(agents_route._agentspecs) >= {"the-deployed", "at-shop"}
        made = agents_route._agentspecs["at-shop"]
        assert made["agentspec_instance"]["visitor_app"] == "at:shop"
    finally:
        agents_route._agents.pop("at-shop", None)
        agents_route._agentspecs.pop("at-shop", None)


def test_nobody_else_makes_a_visitors_agent_of_their_own(
    ai_agents: List[httpx.Request],
) -> None:
    """The exploit again, naming a visitor's agent: without the pod's secret, from outside, under
    another name or for no address, the create is the deployment's as ai-agents says it."""
    principal.give_runtime_proof(_proof(), SECRET)
    own = agents_route._the_runtimes_own_for_its_visitors
    assert not own(_for_its_visitors(), _asking("127.0.0.1", {}))
    assert not own(
        _for_its_visitors(), _asking("127.0.0.1", {POD_SECRET_HEADER: "a-guess"})
    )
    assert not own(
        _for_its_visitors(), _asking("203.0.113.9", {POD_SECRET_HEADER: SECRET})
    )
    pod = _asking("127.0.0.1", {POD_SECRET_HEADER: SECRET})
    assert not own(_visitors_request(), pod)
    other = _for_its_visitors()
    other.name = "the-deployed"
    assert not own(other, pod)
    assert not own(_for_its_visitors(visitor_app="shop"), pod)
