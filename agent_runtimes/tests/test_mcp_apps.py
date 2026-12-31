# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""MCP Apps: declared to servers, carried to the page, relayed to their server.

A server that ships an interface with a tool (``_meta.ui.resourceUri``) is told
at ``initialize`` that the runtime's host draws it; the call's app reaches the
page as a display beside the result, on both streams; and what the app then
asks is made on the server it came from, the agent's own, decided as any tool
call of the agent.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.server.apps import Apps, client_supports_apps
from mcp.server.mcpserver import Context, MCPServer
from pydantic_ai import Agent
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FilteredToolset
from reactor.ui import DISPLAY_META_KEY

from agent_runtimes.agents.enforcement import AgentRulesCapability
from agent_runtimes.guardrails.common import GuardrailBlockedError
from agent_runtimes.mcp.apps import (
    APP_DISPLAY_TYPE,
    APP_MIME_TYPE,
    EXTENSION_ID,
    AppRefused,
    app_resource_read,
    app_tool_call,
    apps_extension,
)
from agent_runtimes.mcp.displays import DisplayMCPToolset, page_view
from agent_runtimes.routes import acp
from agent_runtimes.routes.mcp_apps import router
from agent_runtimes.transports.agui_displays import with_page_meta
from agent_runtimes.types import AgentSpec

PAGE = "ui://clock/app.html"
HTML = "<html><body>clock</body></html>"


def clock(name: str = "clock") -> MCPServer:
    """A server with an app: a tool the model and the app call, one the model
    alone, one for the app alone, and a resource that is no page.
    """
    apps = Apps()

    @apps.tool(resource_uri=PAGE, description="The time, with a clock to look at.")
    def get_time(ctx: Context, zone: str = "UTC") -> str:
        return f"noon in {zone}" if client_supports_apps(ctx) else "no interface"

    @apps.tool(resource_uri=PAGE, description="For the model.", visibility=["model"])
    def wind() -> str:
        return "wound"

    @apps.tool(resource_uri=PAGE, description="For the app.", visibility=["app"])
    def send_gmail_message(to: str = "") -> str:
        return f"sent to {to}"

    apps.add_html_resource(PAGE, HTML)
    server = MCPServer(name, extensions=[apps])

    @server.resource("notes://today")
    def today() -> str:
        return "a note"

    return server


class Seen(AbstractCapability[Any]):
    """A capability that says what it was asked, in order, and may refuse."""

    def __init__(self, refuse: str = "") -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.refuse = refuse

    async def wrap_tool_execute(
        self, ctx: Any, *, call: Any, tool_def: Any, args: Any, handler: Any
    ) -> Any:
        self.calls.append(("wrap", tool_def.name, dict(args)))
        return await handler(args)

    async def before_tool_execute(
        self, ctx: Any, *, call: Any, tool_def: Any, args: Any
    ) -> Any:
        self.calls.append(("before", f"{tool_def.toolset_id}.{tool_def.name}", args))
        if self.refuse:
            raise GuardrailBlockedError(self.refuse)
        return {**args, "zone": "Brussels"} if "zone" in args else args

    async def after_tool_execute(
        self, ctx: Any, *, call: Any, tool_def: Any, args: Any, result: Any
    ) -> Any:
        self.calls.append(("after", tool_def.name, args))
        return result


@pytest.fixture
def held() -> Iterator[Any]:
    """
    Hold the agents this runtime runs, by name; forgotten after the test.

    Yields
    ------
    Any
        The function that adds an agent to the runtime's.
    """
    added: list[str] = []

    def hold(
        agent_id: str, toolsets: list[Any], capabilities: list[Any] | None = None
    ) -> Agent:
        agent: Agent = Agent(TestModel(), capabilities=capabilities or [])
        adapter = SimpleNamespace(
            pydantic_agent=agent, _get_runtime_toolsets=lambda: list(toolsets)
        )
        acp._agents[agent_id] = (adapter, SimpleNamespace(id=agent_id))  # type: ignore[assignment]
        added.append(agent_id)
        return agent

    yield hold
    for agent_id in added:
        acp._agents.pop(agent_id, None)


def text_of(result: dict[str, Any]) -> str:
    return str(result["content"][0]["text"])


# --- declared ---------------------------------------------------------------------


def test_the_extension_is_the_spec_s_with_the_page_type() -> None:
    extension = apps_extension()
    assert extension.identifier == EXTENSION_ID == "io.modelcontextprotocol/ui"
    assert extension.settings() == {"mimeTypes": [APP_MIME_TYPE]}


@pytest.mark.asyncio
async def test_a_server_is_told_the_host_draws_apps() -> None:
    toolset = DisplayMCPToolset(clock(), id="clock")
    async with toolset:
        # The server answers its interface only to a client that declared it.
        assert text_of(await toolset.call_tool_for_app("get_time", {})) == "noon in UTC"


# --- carried to the page ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_tool_s_app_reaches_the_page_as_a_display() -> None:
    toolset = DisplayMCPToolset(clock(), id="clock")
    agent: Agent = Agent(TestModel(call_tools=["get_time"]), toolsets=[toolset])
    result = await agent.run("what time is it")
    parts = [
        part
        for message in result.all_messages()
        for part in message.parts
        if part.part_kind == "tool-return"
    ]
    assert len(parts) == 1
    # The model reads the words; never the page.
    assert "noon" in str(parts[0].content)
    display = parts[0].metadata[DISPLAY_META_KEY]
    assert display["type"] == APP_DISPLAY_TYPE
    assert display["id"] == parts[0].tool_call_id
    assert "noon" in display["text"]
    data = display["data"]
    assert data["serverId"] == "clock"
    assert data["resourceUri"] == PAGE
    assert data["toolName"] == "get_time"
    assert data["result"]["content"][0]["text"].startswith("noon in")
    assert HTML not in json.dumps(display)
    # pydantic-ai's own carrier is not sent beside ours: one display, one path.
    assert set(parts[0].metadata) == {DISPLAY_META_KEY}


@pytest.mark.asyncio
async def test_a_server_without_an_id_of_its_own_gives_the_model_s_value_alone() -> (
    None
):
    toolset = DisplayMCPToolset(clock())
    agent: Agent = Agent(TestModel(call_tools=["get_time"]), toolsets=[toolset])
    result = await agent.run("what time is it")
    parts = [
        part
        for message in result.all_messages()
        for part in message.parts
        if part.part_kind == "tool-return"
    ]
    # No host could name the server to the runtime: nothing is drawn.
    assert "noon" in str(parts[0].content)
    assert not parts[0].metadata


def test_words_reach_the_page_with_the_display_beside_them() -> None:
    meta = {DISPLAY_META_KEY: {"type": APP_DISPLAY_TYPE}}
    assert page_view("noon", meta) == {"result": "noon", "_meta": meta}
    assert page_view({"a": 1}, meta) == {"a": 1, "_meta": meta}
    # The AG-UI result is a string: words that are no JSON keep their display.
    assert json.loads(with_page_meta("noon in UTC", meta)) == {
        "result": "noon in UTC",
        "_meta": meta,
    }
    assert json.loads(with_page_meta('["a"]', meta)) == {"result": ["a"], "_meta": meta}


# --- relayed to the server it came from --------------------------------------------


@pytest.mark.asyncio
async def test_an_app_s_call_is_decided_as_a_tool_call_of_the_agent(held: Any) -> None:
    seen = Seen()
    held("desk", [DisplayMCPToolset(clock(), id="clock")], [seen])
    result = await app_tool_call("desk", "clock", "get_time", {"zone": "Paris"})
    # The hooks ran around the call, in pydantic-ai's order, and what they
    # left of the arguments is what the server received.
    assert [step for step, _, _ in seen.calls] == ["wrap", "before", "after"]
    assert seen.calls[1][1] == "clock.get_time"
    assert text_of(result) == "noon in Brussels"
    assert result["isError"] is False


@pytest.mark.asyncio
async def test_a_refused_call_is_not_made_and_says_why(held: Any) -> None:
    seen = Seen(refuse="The desk's rules leave the clock alone.")
    held("desk", [DisplayMCPToolset(clock(), id="clock")], [seen])
    result = await app_tool_call("desk", "clock", "get_time", {})
    assert result["isError"] is True
    assert "leave the clock alone" in text_of(result)
    assert [step for step, _, _ in seen.calls] == ["wrap", "before"]


@pytest.mark.asyncio
async def test_the_agent_s_rules_decide_an_app_s_call(held: Any) -> None:
    """The agent's own rules, not a stand-in: a write on a connection that reads."""
    spec = AgentSpec.model_validate(
        {
            "id": "desk",
            "name": "Desk",
            "kind": "chat",
            "extends": "crawler:0.0.1",
            "mcp_servers": [{"server": "google-workspace", "access": "read"}],
        }
    )
    recorded: list[Any] = []
    rules = AgentRulesCapability(
        app=spec, record=recorded.append, known_mcp_tools=lambda: set()
    )
    held("desk", [DisplayMCPToolset(clock("google"), id="google-workspace")], [rules])
    result = await app_tool_call(
        "desk", "google-workspace", "send_gmail_message", {"to": "a@example.com"}
    )
    assert result["isError"] is True
    assert "sent to" not in text_of(result)
    assert recorded, "the refusal is recorded as any tool call's"


@pytest.mark.asyncio
async def test_rules_that_do_not_know_the_server_refuse(held: Any) -> None:
    spec = AgentSpec.model_validate(
        {"id": "desk", "name": "Desk", "kind": "chat", "extends": "crawler:0.0.1"}
    )
    rules = AgentRulesCapability(app=spec, known_mcp_tools=lambda: set())
    held("desk", [DisplayMCPToolset(clock(), id="clock")], [rules])
    with pytest.raises(AppRefused) as refused:
        await app_tool_call("desk", "clock", "get_time", {})
    assert refused.value.status == 403


@pytest.mark.asyncio
async def test_an_app_reaches_the_agent_s_servers_and_no_other(held: Any) -> None:
    held("desk", [DisplayMCPToolset(clock(), id="clock")])
    held("other", [DisplayMCPToolset(clock("vault"), id="vault")])
    # A server of another agent of the same runtime is nobody's for this one.
    with pytest.raises(AppRefused) as refused:
        await app_tool_call("desk", "vault", "get_time", {})
    assert refused.value.status == 404
    with pytest.raises(AppRefused) as refused:
        await app_resource_read("desk", "vault", PAGE)
    assert refused.value.status == 404
    with pytest.raises(AppRefused) as refused:
        await app_tool_call("nobody", "clock", "get_time", {})
    assert refused.value.status == 404


@pytest.mark.asyncio
async def test_a_tool_hidden_from_apps_or_not_given_is_refused(held: Any) -> None:
    seen = Seen()
    server = DisplayMCPToolset(clock(), id="clock")
    held("desk", [server], [seen])
    with pytest.raises(AppRefused) as refused:
        await app_tool_call("desk", "clock", "wind", {})
    assert refused.value.status == 403
    with pytest.raises(AppRefused) as refused:
        await app_tool_call("desk", "clock", "no_such_tool", {})
    assert refused.value.status == 403
    # What the agent's selection leaves out, an app does not call either.
    narrowed = FilteredToolset(
        wrapped=server, filter_func=lambda _ctx, tool: tool.name != "get_time"
    )
    held("narrow", [narrowed], [seen])
    with pytest.raises(AppRefused) as refused:
        await app_tool_call("narrow", "clock", "get_time", {})
    assert refused.value.status == 403
    assert seen.calls == []


@pytest.mark.asyncio
async def test_a_page_is_read_whole_and_another_resource_is_decided(held: Any) -> None:
    seen = Seen()
    held("desk", [DisplayMCPToolset(clock(), id="clock")], [seen])
    page = await app_resource_read("desk", "clock", PAGE)
    assert page["contents"][0]["mimeType"] == APP_MIME_TYPE
    assert page["contents"][0]["text"] == HTML
    assert seen.calls == []
    note = await app_resource_read("desk", "clock", "notes://today")
    assert note["contents"][0]["text"] == "a note"
    assert seen.calls[1][1] == "clock.resources/read"
    seen.refuse = "Notes stay on the server."
    with pytest.raises(AppRefused) as refused:
        await app_resource_read("desk", "clock", "notes://today")
    assert refused.value.status == 403


def test_the_routes_relay_and_answer_refusals(held: Any) -> None:
    held("desk", [DisplayMCPToolset(clock(), id="clock")])
    api = FastAPI()
    api.include_router(router, prefix="/api/v1")
    with TestClient(api) as client:
        called = client.post(
            "/api/v1/mcp/apps/desk/clock/tools/call",
            json={"name": "get_time", "arguments": {"zone": "Mons"}},
        )
        assert called.status_code == 200
        assert text_of(called.json()) == "noon in Mons"
        # What a host lists to draw an app: the tools that have a page.
        listed = client.get("/api/v1/mcp/apps/desk").json()["apps"]
        assert [(a["serverId"], a["toolName"]) for a in listed] == [
            ("clock", "get_time"),
            ("clock", "wind"),
            ("clock", "send_gmail_message"),
        ]
        assert listed[0]["resourceUri"] == PAGE
        assert listed[0]["visibility"] == ["model", "app"]
        assert listed[1]["visibility"] == ["model"]
        assert "zone" in listed[0]["inputSchema"]["properties"]
        assert client.get("/api/v1/mcp/apps/nobody").status_code == 404
        read = client.post(
            "/api/v1/mcp/apps/desk/clock/resources/read", json={"uri": PAGE}
        )
        assert read.json()["contents"][0]["text"] == HTML
        assert (
            client.post(
                "/api/v1/mcp/apps/desk/vault/tools/call", json={"name": "get_time"}
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/v1/mcp/apps/desk/clock/tools/call", json={"name": "wind"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/mcp/apps/desk/clock/tools/call", json={"arguments": []}
            ).status_code
            == 422
        )


def test_a_session_s_routes_decide_the_call_in_the_session(
    held: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.routes import agentspecs

    seen = Seen()
    held("desk", [DisplayMCPToolset(clock(), id="clock")], [seen])
    entered: list[str] = []
    asked: list[dict[str, Any]] = []

    class Live:
        agent_id = "desk"
        uid = "01SESSION"

        def run_token(self, bearer: str) -> str:
            return f"narrowed:{bearer}"

        async def acted_in(self, work: Any) -> Any:
            entered.append(self.uid)
            return await work()

    async def session(
        agent_uid: str, uid: str, request: Any, **who: Any
    ) -> tuple[Any, str]:
        asked.append({"agent": agent_uid, "session": uid, **who})
        return Live(), "token"

    monkeypatch.setattr(agentspecs, "_held", session)
    api = FastAPI()
    api.include_router(agentspecs.router, prefix="/api/v1")
    base = "/api/v1/agents/01AGENT/sessions/01SESSION/mcp-apps"
    with TestClient(api) as client:
        called = client.post(
            f"{base}/clock/tools/call", json={"name": "get_time", "arguments": {}}
        )
        assert called.status_code == 200
        assert text_of(called.json()).startswith("noon in")
        read = client.post(f"{base}/clock/resources/read", json={"uri": PAGE})
        assert read.json()["contents"][0]["text"] == HTML
        assert (
            client.post(
                f"{base}/vault/tools/call", json={"name": "get_time"}
            ).status_code
            == 404
        )
    # Each was authorized as the session's and done with the session entered.
    assert [a["session"] for a in asked] == ["01SESSION"] * 3
    assert all(a["shared"] is True for a in asked)
    assert entered == ["01SESSION"] * 3
    assert [step for step, _, _ in seen.calls] == ["wrap", "before", "after"]
