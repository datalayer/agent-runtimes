# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Every route the Jupyter server extension serves asks for a signed-in user.

`/agent_runtimes/chat` once answered anybody who reached the server: it runs
the chat agent, with the server's MCP tools, on the server's model keys. Each
method of each handler the extension registers is `@authenticated`, and an
anonymous POST to the chat is refused (403) before anything runs.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any, List, Tuple

import pytest
from tornado.web import HTTPError

from agent_runtimes.jupyter.handlers import chat_handler
from agent_runtimes.jupyter.serverapplication import AgentRuntimesExtensionApp

METHODS = ("get", "head", "post", "put", "patch", "delete")


def _routes() -> List[Tuple[str, Any]]:
    """The routes the extension registers, as `initialize_handlers` lists them."""
    app: Any = SimpleNamespace(name=AgentRuntimesExtensionApp.name, handlers=[])
    AgentRuntimesExtensionApp.initialize_handlers(app)
    return [(str(route[0]), route[1]) for route in app.handlers]


def test_every_method_of_every_route_asks_for_a_signed_in_user() -> None:
    open_methods = []
    for path, handler in _routes():
        for method in METHODS:
            defined = handler.__dict__.get(method)
            if defined is None:
                # Inherited from a handler of jupyter_server's own.
                for base in handler.__mro__[1:]:
                    if (
                        base.__module__.startswith("agent_runtimes")
                        and method in base.__dict__
                    ):
                        defined = base.__dict__[method]
                        break
            if defined is None:
                continue
            source = inspect.getsource(defined)
            if (
                "@authenticated" not in source
                and "@tornado.web.authenticated" not in source
            ):
                open_methods.append(f"{method.upper()} {path} ({handler.__name__})")
    assert open_methods == []


def test_the_login_route_is_gone() -> None:
    assert not [path for path, _ in _routes() if path.endswith("/login")]


@pytest.mark.asyncio
async def test_an_anonymous_chat_post_is_refused_before_anything_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: List[str] = []

    def mcp_server(*_: Any) -> None:
        ran.append("mcp")

    monkeypatch.setattr(chat_handler, "create_mcp_server", mcp_server)
    handler: Any = SimpleNamespace(
        current_user=None,
        settings={"chat_agent": object()},
        request=SimpleNamespace(method="POST", path="/agent_runtimes/chat"),
    )
    with pytest.raises(HTTPError) as refused:
        await chat_handler.VercelAIChatHandler.post(handler)
    assert refused.value.status_code == 403
    assert ran == []
