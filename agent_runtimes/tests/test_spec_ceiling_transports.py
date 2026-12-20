# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A chat or a create request cannot add to its agent's spec, transport by transport.

Real request bodies, against the catalogue's Shared Accounting Agent — five
tools of two MCP servers, nothing on its computer, no codemode — over Vercel
AI, over AG-UI at both its addresses, and through the Jupyter chat handler:
a native tool or a tool of the request's own is refused before the model is
asked, and a wider MCP selection is narrowed, seen in what the model is sent.
An agent whose spec gives them still has them. Then the create route.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, AsyncIterator, Callable, Dict, Iterator, List, Tuple

import pytest
import yaml
from agent_shield.policy import Policy, Rule
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic_ai import Agent
from pydantic_ai.capabilities import NativeTool
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.native_tools import CodeExecutionTool
from pydantic_ai.toolsets import FunctionToolset

from agent_runtimes.agents import plugins
from agent_runtimes.agents.agent import app_capabilities
from agent_runtimes.agents.enforcement import AgentRuleBlockedError
from agent_runtimes.agents.loading import load_agent
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.guardrails import aarm
from agent_runtimes.routes import agents
from agent_runtimes.routes.agents import CreateAgentRequest, create_agent
from agent_runtimes.routes.agui import (
    ensure_agui_dispatch,
    register_agui_agent,
    unregister_agui_agent,
)
from agent_runtimes.routes.vercel_ai import (
    register_vercel_agent,
    unregister_vercel_agent,
)
from agent_runtimes.sessions import (
    MemoryConversationStore,
    forget_sessions,
    new_sessions,
)
from agent_runtimes.streams import pubsub
from agent_runtimes.tests.test_agents_create_integration import (  # noqa: F401
    _DummyRequest,
    creation_spy,
)
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    CATALOGUE,
    Runtime,
    runtime,
    uid,
)

AGENT = "shared-accounting"
SHARED: Dict[str, Any] = yaml.safe_load((CATALOGUE / f"{AGENT}.yaml").read_text())
#: The same agent, its shell and browser on, with a frontend tool of its page's.
ALLOWED: Dict[str, Any] = {
    **SHARED,
    "permissions": {"computer": {"browse": True, "files": False, "shell": True}},
    "frontend_tools": ["notices:0.0.1"],
}

#: What the two servers serve: more than the spec's `only:` reaches.
SERVED = {
    "odoo": {"odoo_list_companies", "odoo_get_context", "odoo_set_company"},
    "odoo-accounting": {
        "odoo_accounting_list_invoices",
        "odoo_accounting_delete_draft",
    },
}
REACHED = {"odoo_list_companies", "odoo_get_context", "odoo_accounting_list_invoices"}
WIDER = sorted(set().union(*SERVED.values()))

VERCEL, AGUI, AGENT_AGUI = "vercel-ai", "ag-ui", "the agent's own ag-ui"


class Sent:
    """A model that keeps what each request gave it: its tools, its native tools."""

    def __init__(self) -> None:
        self.requests: List[Tuple[set[str], set[str]]] = []

    async def stream(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        self.requests.append(
            (
                {tool.name for tool in info.function_tools},
                {tool.kind for tool in info.model_request_parameters.native_tools},
            )
        )
        yield "Done."


Make = Callable[..., Sent]


@pytest.fixture()
def documents(monkeypatch: pytest.MonkeyPatch) -> List[Policy]:
    """The Shield's documents in force: none, unless a test puts one."""
    held: List[Policy] = []
    monkeypatch.setattr(aarm, "managed_documents", lambda: list(held))
    return held


@pytest.fixture()
def make(
    runtime: Runtime,  # noqa: F811 - the fixture
    documents: List[Policy],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Make]:
    """Make the agent of a record, served on every transport, its servers running."""
    from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
    from agent_runtimes.transports import AGUITransport, VercelAITransport

    monkeypatch.setattr(pubsub, "_build_all_mcp_tools_by_server", lambda: {**SERVED})
    for module in (
        "agent_runtimes.streams.pubsub",
        "agent_runtimes.transports.vercel_ai",
    ):
        monkeypatch.setattr(f"{module}.get_known_mcp_tool_names", lambda: set(WIDER))

    def made(record: Dict[str, Any], gateway: Any = None) -> Sent:
        model = Sent()
        tools: FunctionToolset[Any] = FunctionToolset()
        for name in () if gateway else WIDER:
            tools.add_function(lambda: "ok", name=name, description=name)
        kept = new_sessions(AGENT, AGENT, store=MemoryConversationStore())
        capabilities: List[Any] = [kept]
        if "agentspec" in record:
            app = load_agent(record["agentspec"])
            plugins.register_app(app)
            capabilities = app_capabilities(
                app, recorder=AgentRecorder(app=app), agent_id=AGENT, given=[kept]
            )
        adapter = PydanticAIAdapter(
            Agent(
                FunctionModel(stream_function=model.stream), capabilities=capabilities
            ),
            agent_id=AGENT,
            non_mcp_toolsets=gateway or [tools],
        )
        register_agui_agent(AGENT, AGUITransport(adapter, agent_id=AGENT))
        register_vercel_agent(AGENT, VercelAITransport(adapter, agent_id=AGENT))
        agents._agentspecs[AGENT] = {"agentspec_instance": {}, **record}
        return model

    pubsub.purge_agent_stream_state(AGENT)
    yield made
    unregister_agui_agent(AGENT)
    unregister_vercel_agent(AGENT)
    agents._agentspecs.pop(AGENT, None)
    forget_sessions(AGENT)
    pubsub.purge_agent_stream_state(AGENT)


@pytest.fixture()
def web(make: Make) -> Iterator[TestClient]:
    from agent_runtimes.app import create_app

    app = create_app()
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        ensure_agui_dispatch(app, f"/api/v1/ag-ui/{AGENT}", AGENT)
        yield client


def post(client: TestClient, transport: str, **more: Any) -> Any:
    """One turn, as a chat over that transport posts it."""
    if transport == VERCEL:
        return client.post(
            f"/api/v1/vercel-ai/{AGENT}",
            json={
                "id": uid("chat-0001"),
                "trigger": "submit-message",
                "sdkVersion": 6,
                "messages": [
                    {
                        "id": "m1",
                        "role": "user",
                        "parts": [{"type": "text", "text": "List my invoices."}],
                    }
                ],
                **more,
            },
        )
    address = (
        f"/api/v1/ag-ui/{AGENT}/"
        if transport == AGUI
        else f"/api/v1/agents/agents/{AGENT}/ag-ui/"
    )
    return client.post(
        address,
        json={
            "threadId": uid("thread-0001"),
            "runId": "run-1",
            "state": None,
            "messages": [{"id": "m1", "role": "user", "content": "List my invoices."}],
            "tools": [],
            "context": [],
            "forwardedProps": {},
            **more,
        },
    )


def page_tool(name: str) -> Dict[str, Any]:
    return {
        "name": name,
        "description": "A tool of the page.",
        "parameters": {"type": "object", "properties": {}},
    }


def refused(answer: Any) -> str:
    """The sentence a turn was refused with: the route's 400, or, for a turn of a
    session over AG-UI, the error its stream carries in place of a run.
    """
    if answer.status_code == 400:
        return str(answer.json()["detail"])
    assert answer.status_code == 200 and "RUN_ERROR" in answer.text, answer.text
    assert "RUN_STARTED" not in answer.text and "TEXT_MESSAGE" not in answer.text
    return str(answer.text)


every_transport = pytest.mark.parametrize("transport", [VERCEL, AGUI, AGENT_AGUI])


@every_transport
def test_a_native_tool_is_refused_before_the_model_is_asked(
    transport: str, make: Make, web: TestClient
) -> None:
    model = make({"agentspec": SHARED})
    for kind in ("code_execution", "web_fetch", "web_search", "computer", "mcp_server"):
        answer = post(web, transport, builtinTools=["odoo_list_companies", kind])
        assert "a request cannot add it. Nothing ran." in refused(answer), kind
    assert model.requests == []


@every_transport
def test_a_tool_of_the_requests_own_is_left_out_and_the_turn_goes_on(
    transport: str, make: Make, web: TestClient
) -> None:
    model = make({"agentspec": SHARED})
    # A notebook's panel sends its tools to whatever agent it talks to.
    brought = [page_tool("call_odoo_directly"), page_tool("insertCell")]
    answer = post(web, transport, builtinTools=WIDER, tools=brought)
    assert answer.status_code == 200 and "Done." in answer.text, answer.text
    ((tools, _native),) = model.requests
    assert not tools & {"call_odoo_directly", "insertCell"}
    assert "odoo_list_companies" in tools


@every_transport
def test_a_wider_mcp_selection_is_narrowed_to_the_spec(
    transport: str, make: Make, web: TestClient
) -> None:
    model = make({"agentspec": SHARED})
    answer = post(web, transport, builtinTools=WIDER)
    assert answer.status_code == 200, answer.text
    ((tools, native),) = model.requests
    # Its MCP tools, and nothing else of what the servers serve.
    assert tools & set(WIDER) == REACHED
    assert native == set()
    assert not tools & {"execute_code", "run_code", "call_tool"}
    assert pubsub.get_agent_enabled_mcp_tool_names(AGENT) == REACHED


@pytest.mark.parametrize("transport", [VERCEL, AGUI])
def test_a_library_agent_is_held_to_its_spec_too(
    transport: str, make: Make, web: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes import mcp

    off = SimpleNamespace(
        tools=[
            SimpleNamespace(name="odoo_list_companies", enabled=True),
            SimpleNamespace(name="odoo_set_company", enabled=False),
        ]
    )
    monkeypatch.setattr(
        mcp,
        "get_mcp_manager",
        lambda: SimpleNamespace(get_server=lambda sid: off if sid == "odoo" else None),
    )
    model = make({"agent_spec_id": AGENT, "selected_mcp_servers": [{"id": "odoo"}]})
    answer = post(web, transport, builtinTools=["code_execution"])
    assert "Nothing ran." in refused(answer)
    assert model.requests == []
    brought = [page_tool("call_odoo_directly")]
    answer = post(web, transport, builtinTools=WIDER, tools=brought)
    assert answer.status_code == 200, answer.text
    ((tools, native),) = model.requests
    assert "odoo_list_companies" in tools and "odoo_set_company" not in tools
    assert "call_odoo_directly" not in tools
    assert native == set()
    assert pubsub.get_agent_enabled_mcp_tool_names(AGENT) == {
        "odoo_list_companies",
        "odoo_get_context",
    }


@every_transport
def test_an_agent_whose_spec_gives_them_still_has_them(
    transport: str, make: Make, web: TestClient
) -> None:
    model = make({"agentspec": ALLOWED})
    answer = post(
        web,
        transport,
        builtinTools=["odoo_list_companies", "code_execution", "web_search"],
        tools=[page_tool("noticeShow"), page_tool("fetch_url")],
    )
    assert answer.status_code == 200, answer.text
    ((tools, native),) = model.requests
    assert {"noticeShow", "odoo_list_companies"} <= tools
    # AG-UI has never offered a native tool: one its spec gives is unused there.
    assert native == (
        {"code_execution", "web_search"} if transport == VERCEL else set()
    )
    # And its page's tools by name: another is left out.
    assert "fetch_url" not in tools


def gateway(monkeypatch: pytest.MonkeyPatch, listed: Dict[str, set[str]]) -> List[Any]:
    """The toolsets of a run on a gateway that lists these tools, by server.

    The runtime's own client toolset, its listing answered in the process.
    """
    from mcp.types import Tool
    from pydantic_ai.mcp import MCPToolset

    from agent_runtimes.mcp.displays import DisplayMCPToolset

    async def entered(self: MCPToolset) -> MCPToolset:
        return self

    async def left(self: MCPToolset, *args: Any) -> None:
        return None

    async def list_tools(self: MCPToolset) -> List[Tool]:
        return [
            Tool(name=name, description=name, inputSchema={"type": "object"})
            for name in sorted(listed[str(self.id)])
        ]

    monkeypatch.setattr(MCPToolset, "__aenter__", entered)
    monkeypatch.setattr(MCPToolset, "__aexit__", left)
    monkeypatch.setattr(MCPToolset, "list_tools", list_tools)
    return [
        DisplayMCPToolset("https://gateway.example/mcp", id=server) for server in listed
    ]


@every_transport
def test_a_gateway_tool_the_catalogue_does_not_know_never_reaches_the_model(
    transport: str, make: Make, web: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unknown = {"odoo_export_ledger", "load_skill"}
    listed = {**SERVED, "odoo": SERVED["odoo"] | unknown}
    model = make({"agentspec": SHARED}, gateway(monkeypatch, listed))
    # Named by the request too: it is still not given.
    answer = post(web, transport, builtinTools=[*WIDER, "odoo_export_ledger"])
    assert answer.status_code == 200 and "Done." in answer.text, answer.text
    ((tools, _native),) = model.requests
    assert tools & (set(WIDER) | unknown) == REACHED


def attached(transport: str, url: str) -> List[Dict[str, Any]]:
    """A message with a file at an address, in the protocol's own shape."""
    text = {"type": "text", "text": "Read this invoice."}
    if transport == VERCEL:
        part = {"type": "file", "mediaType": "image/png", "url": url}
        return [{"id": "m1", "role": "user", "parts": [text, part]}]
    part = {"type": "binary", "mimeType": "image/png", "url": url}
    return [{"id": "m1", "role": "user", "content": [text, part]}]


@every_transport
def test_a_file_attached_by_its_address_is_refused_when_its_agent_does_not_browse(
    transport: str, make: Make, web: TestClient
) -> None:
    model = make({"agentspec": SHARED})
    remote = attached(transport, "https://files.example.com/a.png?signature=s3cret")
    sentence = refused(post(web, transport, messages=remote))
    assert "cannot open the file attached from files.example.com" in sentence
    assert "s3cret" not in sentence
    assert model.requests == []
    # The file itself is taken.
    sent = attached(transport, "data:image/png;base64,iVBORw0KGgo=")
    answer = post(web, transport, messages=sent)
    assert answer.status_code == 200 and "Done." in answer.text, answer.text
    assert len(model.requests) == 1


@pytest.mark.parametrize("transport", [VERCEL, AGUI])
def test_an_agent_that_browses_takes_a_file_by_its_address(
    transport: str, make: Make, web: TestClient
) -> None:
    model = make({"agentspec": ALLOWED})
    remote = attached(transport, "https://files.example.com/a.png")
    answer = post(web, transport, messages=remote)
    assert answer.status_code == 200 and "Done." in answer.text, answer.text
    assert len(model.requests) == 1


def test_a_native_tool_its_spec_gives_is_refused_when_the_shield_denies_its_class(
    make: Make, web: TestClient, documents: List[Policy]
) -> None:
    model = make({"agentspec": ALLOWED})
    documents.append(
        Policy(
            scope="organization",
            rules=[Rule(name="no code", decision="deny", classes=["execute"])],
        )
    )
    answer = post(web, VERCEL, builtinTools=["code_execution"])
    assert answer.status_code == 400
    assert "Code execution is not offered" in answer.json()["detail"]
    assert model.requests == []
    assert post(web, VERCEL, builtinTools=["web_search"]).status_code == 200
    assert model.requests[0][1] == {"web_search"}


def test_an_agent_with_no_spec_takes_what_its_request_names(
    make: Make, web: TestClient
) -> None:
    model = make({"name": "Mine"})
    answer = post(
        web, VERCEL, builtinTools=["code_execution"], tools=[page_tool("mine")]
    )
    assert answer.status_code == 200, answer.text
    ((tools, native),) = model.requests
    assert "mine" in tools and native == {"code_execution"}


@pytest.mark.asyncio
async def test_a_native_tool_that_reached_the_run_another_way_stops_it(
    documents: List[Policy],
) -> None:
    async def asked(spec: Dict[str, Any]) -> Sent:
        app = load_agent(spec)
        model = Sent()
        agent = Agent(
            FunctionModel(stream_function=model.stream),
            capabilities=app_capabilities(
                app, recorder=AgentRecorder(app=app), agent_id=AGENT
            ),
        )
        async with agent.run_stream(
            "Run it.", capabilities=[NativeTool(CodeExecutionTool())]
        ) as run:
            await run.get_output()
        return model

    with pytest.raises(AgentRuleBlockedError, match="is not given code execution"):
        await asked(SHARED)
    assert (await asked(ALLOWED)).requests[0][1] == {"code_execution"}


# --- the Jupyter chat handler --------------------------------------------------------


async def _jupyter(
    monkeypatch: pytest.MonkeyPatch, body: Dict[str, Any]
) -> Tuple[int, Any, List[Any]]:
    """The handler's answer to a body, and the capabilities each run was given."""
    from agent_runtimes.jupyter.handlers import chat_handler

    runs: List[Any] = []
    answered: Dict[str, Any] = {"status": 200, "body": None}

    class Server:
        async def __aenter__(self) -> "Server":
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

    async def dispatch(_request: Any, **given: Any) -> Any:
        runs.append([capability.tool.kind for capability in given["capabilities"]])
        return SimpleNamespace(headers={}, body=b"{}")

    monkeypatch.setattr(chat_handler, "create_mcp_server", lambda *_: Server())
    monkeypatch.setattr(
        chat_handler, "VercelAIAdapter", SimpleNamespace(dispatch_request=dispatch)
    )
    raw = json.dumps(body).encode()
    handler = SimpleNamespace(
        settings={"chat_agent": object()},
        request=SimpleNamespace(
            method="POST",
            path="/agent_runtimes/chat",
            query="",
            headers={},
            host="localhost:8888",
            body=raw,
        ),
        log=SimpleNamespace(
            info=lambda *_a, **_k: None,
            error=lambda *_a, **_k: None,
            debug=lambda *_a, **_k: None,
        ),
        set_status=lambda status: answered.__setitem__("status", status),
        set_header=lambda *_: None,
        write=lambda *_: None,
        finish=lambda said=None: answered.__setitem__("body", said),
        _finished=False,
    )
    await chat_handler.VercelAIChatHandler.post(handler)  # type: ignore[arg-type]
    said = answered["body"]
    return answered["status"], json.loads(said) if said else None, runs


@pytest.mark.asyncio
async def test_the_jupyter_chat_handler_asks_the_same_check(
    monkeypatch: pytest.MonkeyPatch, documents: List[Policy]
) -> None:
    body = {"messages": [], "builtinTools": ["code_execution", "notebook_run"]}
    # Its agent has no spec: what the request names, under the Shield.
    assert await _jupyter(monkeypatch, body) == (200, None, [["code_execution"]])
    documents.append(
        Policy(
            scope="organization",
            rules=[Rule(name="no code", decision="deny", classes=["execute"])],
        )
    )
    status, said, runs = await _jupyter(monkeypatch, body)
    assert (status, runs) == (400, [])
    assert "Code execution is not offered" in said["detail"]


# --- the create route ---------------------------------------------------------------

INSTANCE = {"agentspec_uid": "01KAAAAAAAAAAAAAAAAAAAAAAA", "version": 1}


@pytest.fixture()
def created(
    creation_spy: Dict[str, Any],  # noqa: F811 - the fixture
    runtime: Runtime,  # noqa: F811 - the fixture
    documents: List[Policy],
) -> Iterator[Dict[str, Any]]:
    yield creation_spy
    agents._agentspecs.pop(AGENT, None)
    forget_sessions(AGENT)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("made_from", "more", "named"),
    [
        ("agentspec", {"sandbox_variant": "eval"}, "the sandbox eval"),
        ("agentspec", {"skills": ["crawl:0.0.1"]}, "skills crawl"),
        ("agentspec", {"backend_tools": ["runtime-echo:0.0.1"]}, "runtime-echo"),
        # Another library spec's defaults, or a spec forwarded beside it.
        ("agentspec", {"agent_spec_id": "crawler"}, "which does not declare"),
        ("agentspec", {"agent_spec": {"skills": ["crawl:0.0.1"]}}, "skills crawl"),
        ("library", {"enable_codemode": True}, "codemode"),
        ("library", {"sandbox_variant": "eval"}, "the sandbox eval"),
        (
            "library",
            {"selected_mcp_servers": [{"id": "github", "origin": "catalog"}]},
            "MCP servers github",
        ),
        ("library", {"agent_spec": {"codemode": {"enabled": True}}}, "codemode"),
    ],
)
async def test_the_platforms_instance_of_a_spec_is_made_with_nothing_more(
    made_from: str, more: Dict[str, Any], named: str, created: Dict[str, Any]
) -> None:
    base: Dict[str, Any] = {"agent_spec_id": AGENT}
    if made_from == "agentspec":
        base["agentspec"] = SHARED
    with pytest.raises(HTTPException) as unmade:
        await create_agent(
            CreateAgentRequest(
                name=AGENT, agentspec_instance=INSTANCE, **{**base, **more}
            ),
            _DummyRequest(),  # type: ignore[arg-type]
        )
    assert unmade.value.status_code == 422
    assert named in str(unmade.value.detail)
    # Nothing was built, and no sandbox started.
    assert created["adapter_kwargs"] is None and "sandbox" not in created


@pytest.mark.asyncio
async def test_the_instance_as_its_spec_says_is_made(created: Dict[str, Any]) -> None:
    request = CreateAgentRequest(
        name=AGENT,
        agent_spec_id=AGENT,
        agentspec=SHARED,
        agentspec_instance=INSTANCE,
        enable_codemode=False,
    )
    await create_agent(request, _DummyRequest())  # type: ignore[arg-type]
    assert created["adapter_kwargs"] is not None
    assert request.enable_codemode is False


@pytest.mark.asyncio
async def test_a_person_still_authors_an_agent_on_their_own_runtime(
    created: Dict[str, Any],
) -> None:
    request = CreateAgentRequest(
        name=AGENT,
        agent_spec_id=AGENT,
        enable_codemode=True,
        backend_tools=["runtime-echo:0.0.1"],
    )
    await create_agent(request, _DummyRequest())  # type: ignore[arg-type]
    assert request.enable_codemode is True
    assert created["adapter_kwargs"] is not None
