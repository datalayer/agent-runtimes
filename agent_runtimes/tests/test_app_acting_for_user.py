# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A deployment's connections in the name of who uses it.

The gateway's servers an agent reaches in each user's name are reached
with the token of the person talking to it, which IAM mints from what they let
it do; the others with its principal's. Without one, nothing of theirs is sent.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from agent_runtimes.agents import acting
from agent_runtimes.mcp import datalayer_gateway
from agent_runtimes.mcp.datalayer_gateway import toolsets_for_the_run

PRINCIPAL = "principal-token"
PERSON = "persons-token"


def _connection(server: str, acts_as: str) -> Any:
    return SimpleNamespace(server=server, acts_as=acts_as)


@pytest.fixture(autouse=True)
def fresh() -> Any:
    acting.forget_acting()
    yield
    acting.forget_acting()
    acting.use_iam(None)
    acting.remember_servers_in_users_name("agent-1", None)


def test_it_remembers_the_gateways_servers_in_each_users_name_only() -> None:
    acting.remember_servers_in_users_name(
        "agent-1",
        [
            _connection("datalayer:0.0.1", "user"),
            _connection("google-workspace", "user"),
            _connection("datalayer-mcp", "owner"),
        ],
    )
    # Another server is reached where it runs, never through the gateway.
    assert acting.servers_in_users_name("agent-1") == frozenset({"datalayer"})
    acting.remember_servers_in_users_name(
        "agent-1", [_connection("datalayer", "owner")]
    )
    assert acting.servers_in_users_name("agent-1") == frozenset()


@pytest.mark.asyncio
async def test_the_persons_token_is_asked_once_and_kept_until_it_runs_short() -> None:
    asked: list = []

    async def iam(deployment: str, bearer: str) -> dict[str, Any] | None:
        asked.append((deployment, bearer))
        return {"access_token": PERSON, "expires_in": 900}

    acting.use_iam(iam)
    assert await acting.acting_token("dep-1", "bearer") == PERSON
    assert await acting.acting_token("dep-1", "bearer") == PERSON
    assert asked == [("dep-1", "bearer")]
    # Another person is asked for on their own.
    assert await acting.acting_token("dep-1", "another") == PERSON
    assert len(asked) == 2


@pytest.mark.asyncio
async def test_nobody_signed_in_or_not_let_or_iam_failing_is_no_token() -> None:
    async def not_let(deployment: str, bearer: str) -> dict[str, Any] | None:
        return None

    async def failing(deployment: str, bearer: str) -> dict[str, Any] | None:
        raise httpx.ConnectError("down")

    acting.use_iam(not_let)
    assert await acting.acting_token("dep-1", None) == ""
    assert await acting.acting_token("dep-1", "bearer") == ""
    acting.use_iam(failing)
    assert await acting.acting_token("dep-1", "bearer") == ""


def test_the_servers_in_the_users_name_are_reached_with_their_token(
    monkeypatch: Any,
) -> None:
    seen: list = []

    def client(
        headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.AsyncClient:
        seen.append(dict(headers or {}))
        return httpx.AsyncClient(headers=headers)

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)
    toolsets_for_the_run(
        [SimpleNamespace(id="datalayer")],
        PRINCIPAL,
        in_users_name=frozenset({"datalayer"}),
        users_token=PERSON,
    )
    toolsets_for_the_run([SimpleNamespace(id="datalayer")], PRINCIPAL)
    # Not let act in their name: nothing of theirs, and never the principal's either — the
    # server is left out of the run (an empty Bearer broke the whole run),
    # never handed back as the process holds it.
    other = SimpleNamespace(id="tavily")
    assert toolsets_for_the_run(
        [SimpleNamespace(id="datalayer"), other],
        PRINCIPAL,
        in_users_name=frozenset({"datalayer"}),
    ) == [other]
    assert seen == [
        {"Authorization": f"Bearer {PERSON}"},
        {"Authorization": f"Bearer {PRINCIPAL}"},
    ]


def test_a_company_in_each_persons_name_is_left_out_of_a_turn_nobody_signed_in_to_datalayer_asked(
    monkeypatch: Any,
) -> None:
    """A company agent's turn for a personal agent runs as its deployment's
    principal; its own company connection in each person's name has no token,
    so that company is left out of the turn; one reached as the owner stays."""
    seen: list = []

    def client(
        headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.AsyncClient:
        seen.append(dict(headers or {}))
        return httpx.AsyncClient(headers=headers)

    from agent_runtimes.agents import poppy_connections

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)
    app = SimpleNamespace(
        pap=SimpleNamespace(
            connections=[
                {"company": "manzanita.example", "access": "write"},
                {"company": "ledgerly.example", "access": "read"},
            ]
        )
    )
    poppy_connections.remember(app)
    try:
        mine = poppy_connections.server_id("manzanita.example")
        owners = poppy_connections.server_id("ledgerly.example")
        toolsets = toolsets_for_the_run(
            [], PRINCIPAL, companies=((mine, "user"), (owners, "owner"))
        )
    finally:
        poppy_connections.forget()
    assert [toolset.wrapped.id for toolset in toolsets] == [owners]
    assert seen == [{"Authorization": f"Bearer {PRINCIPAL}"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("minted", [200, 403])
async def test_iam_is_asked_with_the_persons_own_bearer_both_times(
    monkeypatch: Any, minted: int
) -> None:
    """A member's session on a shared agent: their grant listed, then their token minted, as them.

    IAM asks whom the agent is shown to with the same ``Authorization`` before
    it mints a token for a connection its owner lends; refused, there is no token.
    """
    from datalayer_core.utils.urls import DatalayerURLs

    asked: list[tuple[str, str, str]] = []

    def iam(request: httpx.Request) -> httpx.Response:
        asked.append(
            (request.method, request.url.path, request.headers["Authorization"])
        )
        if request.method == "GET":
            standing = {"deployment_uid": "dep-1", "state": "standing"}
            return httpx.Response(
                200,
                json={
                    "acting": [
                        {**standing, "uid": "g-other", "deployment_uid": "dep-2"},
                        {**standing, "uid": "g-ended", "state": "ended"},
                        {**standing, "uid": "g-1"},
                    ]
                },
            )
        return httpx.Response(minted, json={"access_token": PERSON, "expires_in": 900})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(iam), **kwargs),
    )
    monkeypatch.setattr(
        DatalayerURLs,
        "from_environment",
        lambda: SimpleNamespace(iam_url="https://iam.example"),
    )
    token = await acting.acting_token("dep-1", "members-bearer")
    assert token == (PERSON if minted == 200 else "")
    route = "/api/iam/v1/oauth/task-grants/acting"
    assert asked == [
        ("GET", route, "Bearer members-bearer"),
        ("POST", f"{route}/g-1/token", "Bearer members-bearer"),
    ]


def test_a_lent_connection_is_one_in_each_users_name() -> None:
    """The shared accounting agent's servers are reached with the token of whoever asks."""
    from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

    shared = AGENT_CATALOGUE["shared-accounting"]
    assert [(c.acts_as, c.lent) for c in shared.mcp_servers] == [("user", True)] * 2
    acting.remember_servers_in_users_name("agent-1", shared.mcp_servers)
    assert acting.servers_in_users_name("agent-1") == {"odoo", "odoo-accounting"}


def _headers_seen(monkeypatch: Any) -> list:
    seen: list = []

    def client(
        headers: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.AsyncClient:
        seen.append(dict(headers or {}))
        return httpx.AsyncClient(headers=headers)

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)
    return seen


def test_a_server_in_each_users_name_the_process_never_started_is_added_to_the_run(
    monkeypatch: Any,
) -> None:
    """The Bills Reviewer's Odoo servers: no process holds them, each run reaches them as who asks."""
    seen = _headers_seen(monkeypatch)
    # Set, and never sent: the account's key reaches none of them.
    monkeypatch.setenv("DATALAYER_API_KEY", "the-accounts-key")
    other = SimpleNamespace(id="tavily")
    toolsets = toolsets_for_the_run(
        [other],
        PRINCIPAL,
        in_users_name=frozenset({"odoo", "odoo-accounting"}),
        users_token=PERSON,
    )
    assert toolsets[0] is other
    assert sorted(toolset.id for toolset in toolsets[1:]) == ["odoo", "odoo-accounting"]
    assert seen == [{"Authorization": f"Bearer {PERSON}"}] * 2
    # Nobody to reach them in the name of: left out, the run goes on without them.
    seen.clear()
    assert toolsets_for_the_run(
        [other], PRINCIPAL, in_users_name=frozenset({"odoo", "odoo-accounting"})
    ) == [other]
    assert seen == []


def test_the_only_of_a_connection_in_each_users_name_holds_on_the_run(
    monkeypatch: Any,
) -> None:
    _headers_seen(monkeypatch)
    acting.remember_servers_in_users_name(
        "agent-1", acting.catalogue_connections("bills-reviewer")
    )
    only = acting.tools_in_users_name("agent-1")
    assert only["odoo"] == ("odoo_list_companies", "odoo_get_context")
    [odoo] = toolsets_for_the_run(
        [],
        PRINCIPAL,
        in_users_name=frozenset({"odoo"}),
        tools_in_users_name=only,
        users_token=PERSON,
    )
    # Under its server's id still: a held call is resumed on it.
    assert odoo.id == "odoo"
    offered = odoo.filter_func
    assert offered(None, SimpleNamespace(name="odoo_list_companies"))
    assert not offered(None, SimpleNamespace(name="odoo_search_read"))


def test_the_process_path_reaches_a_server_in_each_users_name_as_who_asks_alone(
    monkeypatch: Any,
) -> None:
    """An agent with no instance of its own: its other toolsets as the process holds them."""
    from agent_runtimes.mcp.datalayer_gateway import (
        toolsets_in_users_name_for_the_run,
    )

    seen = _headers_seen(monkeypatch)
    monkeypatch.setenv("DATALAYER_API_KEY", "the-accounts-key")
    held = SimpleNamespace(id="datalayer")
    assert toolsets_in_users_name_for_the_run(
        [held], frozenset({"odoo"}), users_token=""
    ) == [held]
    toolsets = toolsets_in_users_name_for_the_run(
        [held], frozenset({"odoo"}), users_token=PERSON
    )
    assert toolsets[0] is held and toolsets[1].id == "odoo"
    assert seen == [{"Authorization": f"Bearer {PERSON}"}]


def test_only_a_gateway_server_connected_in_each_users_name_alone_is_kept_out_of_the_process() -> (
    None
):
    connections = [
        {"server": "odoo:0.0.1", "as": "user"},
        {"server": "odoo-accounting", "as": "user"},
        {"server": "odoo-accounting", "as": "owner"},
        {"server": "google-workspace", "as": "user"},
    ]
    assert acting.only_in_users_name(connections) == {"odoo"}
