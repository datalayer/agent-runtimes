# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""/datalayer registers its server where the runtime keeps them.

It posted to /api/v1/mcp, which no route answers: every /datalayer said
"Could not connect to Datalayer: 404 Not Found".
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from agent_runtimes.chat.commands.datalayer import SERVERS_PATH
from agent_runtimes.routes.mcp import router


def test_the_command_posts_and_puts_where_the_runtime_answers() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    paths = app.openapi()["paths"]
    assert "post" in paths[SERVERS_PATH]
    assert "put" in paths[f"{SERVERS_PATH}/{{server_id}}"]


def test_the_command_uses_that_path() -> None:
    from pathlib import Path

    from agent_runtimes.chat.commands import datalayer

    assert 'f"{tux.server_url}{SERVERS_PATH}"' in Path(datalayer.__file__).read_text()


def test_it_says_the_mark_and_datalayer_and_points_to_mcp() -> None:
    from pathlib import Path

    from agent_runtimes.chat.commands import datalayer

    source = Path(datalayer.__file__).read_text()
    assert '"name": "Datalayer",' in source and "🪐" not in source
    assert "run /mcp to see" in source and "run /mcp-servers" not in source


def test_browser_s_button_says_open_browser() -> None:
    from agent_runtimes.chat.commands import browser

    assert browser.BUTTON_WORDS["chat"] == "Browser"
    assert set(browser.BUTTON_WORDS) == set(browser.VIEWS)


def _tux(printed: list) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(
        server_url="http://runtime",
        agent_id="assistant",
        console=SimpleNamespace(
            print=lambda *a, **k: printed.append(" ".join(map(str, a)))
        ),
    )


def _run_with(monkeypatch, answers: dict) -> tuple[list, list]:
    """/datalayer against a runtime answering ``answers`` by (method, path)."""
    import asyncio

    import httpx

    from agent_runtimes.chat.commands import datalayer

    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        status = answers.get((request.method, request.url.path), 404)
        return httpx.Response(status, json={"name": "Datalayer", "detail": "refused"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setenv("DATALAYER_API_KEY", "the-key")
    printed: list = []
    asyncio.run(datalayer.execute(_tux(printed)))
    return calls, printed


def test_registered_then_started_and_attached_to_the_agent(monkeypatch) -> None:
    attach = "/api/v1/runtime-agents/assistant/mcp-servers/datalayer-mcp"
    calls, printed = _run_with(
        monkeypatch, {("POST", SERVERS_PATH): 201, ("POST", attach): 200}
    )
    assert calls == [("POST", SERVERS_PATH), ("POST", attach)]
    assert any("☰ Datalayer" in line for line in printed)


def test_a_changed_token_updates_it_and_attach_restarts_it(monkeypatch) -> None:
    attach = "/api/v1/runtime-agents/assistant/mcp-servers/datalayer-mcp"
    calls, _ = _run_with(
        monkeypatch,
        {
            ("POST", SERVERS_PATH): 409,
            ("PUT", f"{SERVERS_PATH}/datalayer-mcp"): 200,
            ("POST", attach): 200,
        },
    )
    assert calls[1:] == [("PUT", f"{SERVERS_PATH}/datalayer-mcp"), ("POST", attach)]


def test_not_attached_is_not_said_connected(monkeypatch) -> None:
    attach = "/api/v1/runtime-agents/assistant/mcp-servers/datalayer-mcp"
    _, printed = _run_with(
        monkeypatch, {("POST", SERVERS_PATH): 201, ("POST", attach): 502}
    )
    assert any("Could not connect to Datalayer: 502" in line for line in printed)
    assert not any("☰ Datalayer" in line for line in printed)


def test_a_registered_server_is_started_by_the_attach(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from agent_runtimes.routes import agents as routes

    started: list = []

    class Lifecycle:
        def is_server_running(self, server_id, is_config=None):
            return False

        async def start_server(self, server_id, config):
            started.append((server_id, config))

    registered = SimpleNamespace(is_config=False)
    monkeypatch.setattr(
        routes,
        "get_mcp_manager",
        lambda: SimpleNamespace(
            get_server=lambda sid: registered if sid == "datalayer-mcp" else None
        ),
    )
    selection = routes.McpServerSelection(id="datalayer-mcp", origin="catalog")
    asyncio.run(routes._ensure_mcp_server_running(Lifecycle(), selection))
    assert started == [("datalayer-mcp", registered)]


def test_what_it_registers_is_a_remote_server_with_its_bearer(monkeypatch) -> None:
    """It answered 502 "names no command to run and no url to reach it at":
    its `http` transport was not read as remote, and its bearer went in `env`,
    which a remote server never sends."""
    import asyncio
    import json

    import httpx

    from agent_runtimes.chat.commands import datalayer
    from agent_runtimes.mcp.lifecycle import is_remote
    from agent_runtimes.types import MCPServer

    posted: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SERVERS_PATH:
            posted.append(json.loads(request.content))
        return httpx.Response(201, json={"name": "Datalayer"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setenv("DATALAYER_API_KEY", "the-key")
    asyncio.run(datalayer.execute(_tux([])))
    server = MCPServer.model_validate(posted[0])
    assert is_remote(server)
    assert server.headers == {"Authorization": "Bearer the-key"}
    assert "Authorization" not in (server.env or {})
