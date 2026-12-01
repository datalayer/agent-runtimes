# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's run reaches the Datalayer MCP gateway as the agent.

A session's run goes through the agent's AG-UI app, which reached the gateway
with the runtime's key: whatever its launcher may reach. An agent's run
reaches it with the agent's token instead — a deployment's principal's,
a Preview's narrowed to its granted Spaces — which the gateway holds to those
Spaces. Any other agent's toolsets are left as they are.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from agent_runtimes.agents import principal
from agent_runtimes.agents.principal import gateway_toolsets_of_the_run
from agent_runtimes.mcp import datalayer_gateway
from agent_runtimes.models.models import remember_agentspec_instance

AGENT = "agent-r25"
PREVIEW_TOKEN = "preview-token"
PRINCIPAL_TOKEN = "principal-token"


@pytest.fixture
def seen(monkeypatch: Any) -> Any:
    headers_seen: list[dict[str, str]] = []

    def client(
        headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.AsyncClient:
        headers_seen.append(dict(headers or {}))
        return httpx.AsyncClient(headers=headers)

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)
    yield headers_seen
    remember_agentspec_instance(AGENT, None)
    principal.forget_principal_token("dep-1")


@pytest.mark.asyncio
async def test_an_agent_of_no_application_keeps_its_toolsets(seen: list) -> None:
    process = SimpleNamespace(id="datalayer")
    assert await gateway_toolsets_of_the_run(AGENT, [process], "persons-token") == [
        process
    ]
    assert seen == []


@pytest.mark.asyncio
async def test_a_previews_run_reaches_the_gateway_with_its_narrowed_token(
    seen: list,
) -> None:
    remember_agentspec_instance(AGENT, {"agentspec_uid": "01APP"})
    chart = SimpleNamespace(id="chart")
    toolsets = await gateway_toolsets_of_the_run(
        AGENT, [chart, SimpleNamespace(id="datalayer")], PREVIEW_TOKEN
    )
    assert toolsets[0] is chart and len(toolsets) == 2
    assert seen == [{"Authorization": f"Bearer {PREVIEW_TOKEN}"}]


@pytest.mark.asyncio
async def test_a_preview_without_a_token_leaves_the_gateway_out(seen: list) -> None:
    # Nobody to reach it in the name of: never an empty Bearer (e0280f71), and
    # never the process's own server, with the runtime's key, in its place.
    remember_agentspec_instance(AGENT, {"agentspec_uid": "01APP"})
    chart = SimpleNamespace(id="chart")
    toolsets = await gateway_toolsets_of_the_run(
        AGENT, [chart, SimpleNamespace(id="datalayer")], None
    )
    assert toolsets == [chart]
    assert seen == []


@pytest.mark.asyncio
async def test_a_deployments_run_reaches_it_as_its_principal(seen: list) -> None:
    remember_agentspec_instance(
        AGENT, {"agentspec_uid": "01APP", "deployment_uid": "dep-1"}
    )
    principal.give_principal_token("dep-1", PRINCIPAL_TOKEN, expires_in=3600)
    await gateway_toolsets_of_the_run(
        AGENT, [SimpleNamespace(id="datalayer")], "openers-token"
    )
    assert seen == [{"Authorization": f"Bearer {PRINCIPAL_TOKEN}"}]


@pytest.mark.asyncio
async def test_a_deployments_ended_execution_is_renewed_with_the_runs_token(
    seen: list, monkeypatch: Any
) -> None:
    """The principal's token is held in one place for a signed-in deployment's runtime
    and the visitors' alike: the gateway's refusal of an ended execution renews it once,
    asked with the token the run's request carries."""
    made: list[dict[str, Any]] = []

    class Gateway:
        def __init__(self, url: str, **kwargs: Any) -> None:
            made.append(kwargs)

    asked: list[tuple[str, str]] = []

    async def ask(deployment_uid: str, bearer: str) -> dict[str, Any]:
        asked.append((deployment_uid, bearer))
        return {"access_token": "renewed", "expires_in": 3600, "principal_uid": "p"}

    monkeypatch.setattr(datalayer_gateway, "DisplayMCPToolset", Gateway)
    principal.use_asker(ask)
    try:
        remember_agentspec_instance(
            AGENT, {"agentspec_uid": "01APP", "deployment_uid": "dep-1"}
        )
        principal.give_principal_token("dep-1", PRINCIPAL_TOKEN, expires_in=3600)
        await gateway_toolsets_of_the_run(
            AGENT, [SimpleNamespace(id="datalayer")], "openers-token"
        )
        (gateway,) = made
        assert await gateway["renew_token"](PRINCIPAL_TOKEN) == "renewed"
        assert asked == [("dep-1", "openers-token")]
        assert principal.principal_token("dep-1") == "renewed"
    finally:
        principal.use_asker(None)


@pytest.mark.asyncio
async def test_a_previews_token_is_never_renewed(seen: list, monkeypatch: Any) -> None:
    made: list[dict[str, Any]] = []

    class Gateway:
        def __init__(self, url: str, **kwargs: Any) -> None:
            made.append(kwargs)

    monkeypatch.setattr(datalayer_gateway, "DisplayMCPToolset", Gateway)
    remember_agentspec_instance(AGENT, {"agentspec_uid": "01APP"})
    await gateway_toolsets_of_the_run(
        AGENT, [SimpleNamespace(id="datalayer")], PREVIEW_TOKEN
    )
    assert [m.get("renew_token") for m in made] == [None]
