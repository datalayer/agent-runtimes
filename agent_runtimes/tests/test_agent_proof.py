# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A runtime its owner runs an Agent on, with no deployment, holds a proof of it.

The Operator mints a proof that names the runtime and the Agent and no
deployment; the companion gives it over the pod's loopback. The runtime
serves no deployment by it (its routes stay its owner's): it registers its
Agent's key for the MCP server's team tools with it, and asks ai-agents to
forget that key as it stops.

Launch the tests:

```
$ pytest agent_runtimes/tests/test_agent_proof.py -v
```
"""

from __future__ import annotations

import json
import os
from typing import Any, Iterator

import httpx
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_runtimes.agents import principal
from agent_runtimes.agents.callers import POD_SECRET_HEADER
from agent_runtimes.agents.principal import (
    RUNTIME_PROOF_HEADER,
    forget_runtime_proof,
    give_agent_proof,
    give_runtime_proof,
    holds_a_runtime_proof,
    launched_agent,
    launched_for,
    runtime_proof_header,
)
from agent_runtimes.app import create_app
from agent_runtimes.guardrails import managed_policies
from agent_runtimes.mcp.auth import agent_key
from agent_runtimes.sessions import team_turns

OUTSIDE = ("203.0.113.9", 50000)
POD = ("127.0.0.1", 50000)
AI_AGENTS = "https://ai-agents.test"
AGENT = "01M8P53TTBQCWPW690WYN6S5HM"
OTHER = "01M8P53TTBQCWPW690WYN6S5HN"
SECRET = "the-pods-secret"
GIVEN = {"pod_secret": SECRET}
KEY_URL = f"{AI_AGENTS}/api/ai-agents/v1/machines/agents/{AGENT}/key"


def _proof(agent: str = AGENT, deployment: str = "") -> str:
    claims = {"sub": "runtime-1", "agent_uid": agent}
    if deployment:
        claims["deployment_uid"] = deployment
    return jwt.encode(
        claims,
        "signed-by-the-platform-and-verified-by-ai-agents",
        algorithm="HS256",
    )


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AI_AGENTS)
    monkeypatch.setenv("DATALAYER_IAM_URL", "https://iam.test")
    monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", "https://mcp.test/mcp")
    monkeypatch.delenv(managed_policies.AGENT_UID_VARIABLE, raising=False)

    async def nothing_read(*_: Any) -> None:
        return None

    monkeypatch.setattr(principal, "read_launched_app", nothing_read)
    forget_runtime_proof()
    agent_key.forget_sign_in()
    yield
    forget_runtime_proof()
    agent_key.forget_sign_in()


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


def test_only_the_pod_gives_it_and_the_runtime_serves_no_deployment(
    app: FastAPI,
) -> None:
    proof = _proof()
    outside = TestClient(app, client=OUTSIDE).put(
        "/api/v1/agents/agent-proof", json={"proof": proof, **GIVEN}
    )
    assert outside.status_code == 403
    assert not holds_a_runtime_proof() and launched_agent() == ""
    pod = TestClient(app, client=POD).put(
        "/api/v1/agents/agent-proof", json={"proof": proof, **GIVEN}
    )
    assert pod.status_code == 200, pod.text
    assert pod.json() == {"success": True, "agent_uid": AGENT}
    # Kept: the token, the Agent and the ai-agents it goes to. No deployment.
    assert holds_a_runtime_proof() and launched_agent() == AGENT
    assert launched_for() == ""
    assert runtime_proof_header(AI_AGENTS + "/") == {RUNTIME_PROOF_HEADER: proof}
    assert runtime_proof_header("http://127.0.0.1:9999") == {}
    assert proof not in pod.text and proof not in json.dumps(dict(os.environ))


def test_the_pod_is_told_by_its_secret_from_then_on(app: FastAPI) -> None:
    pod = TestClient(app, client=POD)
    first = pod.put("/api/v1/agents/agent-proof", json={"proof": _proof(), **GIVEN})
    assert first.status_code == 200, first.text
    # The pod's loopback alone no longer tells it: the secret is asked.
    again = pod.put("/api/v1/agents/agent-proof", json={"proof": _proof(), **GIVEN})
    assert again.status_code == 403
    told = pod.put(
        "/api/v1/agents/agent-proof",
        json={"proof": _proof(), **GIVEN},
        headers={POD_SECRET_HEADER: SECRET},
    )
    assert told.status_code == 200, told.text
    forwarded = pod.put(
        "/api/v1/agents/agent-proof",
        json={"proof": _proof(), **GIVEN},
        headers={POD_SECRET_HEADER: SECRET, "X-Forwarded-For": "1.2.3.4"},
    )
    assert forwarded.status_code == 403


def test_a_proof_that_is_not_an_agents_alone_is_refused(app: FastAPI) -> None:
    pod = TestClient(app, client=POD)
    for proof in ("not-a-token", "", _proof(agent=""), _proof(deployment="dep-1")):
        answered = pod.put("/api/v1/agents/agent-proof", json={"proof": proof, **GIVEN})
        assert answered.status_code == 422, answered.text
    assert (
        pod.put(
            "/api/v1/agents/agent-proof", json={"proof": _proof(), "pod_secret": " "}
        ).status_code
        == 422
    )
    assert not holds_a_runtime_proof() and principal._PROOF == {}


def test_it_names_the_agent_the_runtime_was_launched_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(managed_policies.AGENT_UID_VARIABLE, OTHER)
    with pytest.raises(ValueError, match="launched for the agent"):
        give_agent_proof(_proof(), SECRET)
    assert principal._PROOF == {}
    monkeypatch.setenv(managed_policies.AGENT_UID_VARIABLE, AGENT.lower())
    assert give_agent_proof(_proof(), SECRET) == AGENT


def test_it_never_replaces_another_proof_nor_is_replaced_by_a_deployments() -> None:
    assert give_agent_proof(_proof(), SECRET) == AGENT
    with pytest.raises(ValueError, match="takes no other's"):
        give_agent_proof(_proof(agent=OTHER), SECRET)
    # Its owner's runtime never becomes a deployment's.
    with pytest.raises(ValueError, match="takes no deployment's proof"):
        give_runtime_proof(_proof(deployment="dep-1"), SECRET)
    assert launched_for() == "" and launched_agent() == AGENT
    # The same Agent's proof, minted again, is kept.
    assert give_agent_proof(_proof(), SECRET) == AGENT
    forget_runtime_proof()
    assert give_runtime_proof(_proof(deployment="dep-1"), SECRET) == "dep-1"
    with pytest.raises(ValueError, match="launched for a deployment"):
        give_agent_proof(_proof(), SECRET)
    assert launched_for() == "dep-1"


def test_its_agent_signs_in_with_no_deployment() -> None:
    assert agent_key.sign_in_of_this_runtime() is None
    assert team_turns._no_key() == team_turns.NO_PROOF
    give_agent_proof(_proof(), SECRET)
    sign_in = agent_key.sign_in_of_this_runtime()
    assert sign_in is not None and sign_in.client_id == f"agent:{AGENT}"
    assert sign_in.agent_uid == AGENT and not sign_in.registered


def _ai_agents(monkeypatch: pytest.MonkeyPatch, status: int = 200) -> list[Any]:
    sent: list[httpx.Request] = []

    async def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(status, json={"success": status == 200})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        agent_key.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer)),
    )
    return sent


@pytest.mark.asyncio
async def test_its_key_is_registered_and_forgotten_with_no_deployment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _ai_agents(monkeypatch)
    proof = _proof()
    # No key registered: nothing is asked.
    assert await agent_key.unregister_key() is False and sent == []
    principal._PROOF.update(token=proof, agent_uid=AGENT, ai_agents_url=AI_AGENTS)
    sign_in = agent_key.sign_in_of_this_runtime()
    assert sign_in is not None
    assert await agent_key.unregister_key() is False and sent == []
    await sign_in._ensure_registered()
    assert sign_in.registered
    put = sent[0]
    assert (put.method, str(put.url)) == ("PUT", KEY_URL)
    assert put.headers[RUNTIME_PROOF_HEADER] == proof
    assert json.loads(put.content) == {"deployment_uid": "", "jwk": sign_in._key.jwk}
    assert await agent_key.unregister_key() is True
    delete = sent[1]
    assert (delete.method, str(delete.url)) == ("DELETE", KEY_URL)
    assert delete.headers[RUNTIME_PROOF_HEADER] == proof
    assert "Authorization" not in delete.headers


@pytest.mark.asyncio
async def test_a_deployments_key_is_forgotten_for_its_deployment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _ai_agents(monkeypatch, status=503)
    monkeypatch.setenv(managed_policies.AGENT_UID_VARIABLE, AGENT)
    principal._PROOF.update(
        token="the-proof", deployment_uid="dep-1", ai_agents_url=AI_AGENTS
    )
    sign_in = agent_key.sign_in_of_this_runtime()
    assert sign_in is not None
    sign_in._registered = True
    # ai-agents did not answer it: said, and nothing raised.
    assert await agent_key.unregister_key() is False
    assert str(sent[0].url) == KEY_URL + "?deployment_uid=dep-1"
