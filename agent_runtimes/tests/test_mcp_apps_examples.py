# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The MCP Apps examples: each server ships a page the runtime lists, reads
and calls, and the examples' sandbox proxy is served under the policy a page
declares.

Each Python server of ``examples/protocols/mcp-apps`` is connected to in
process, as an agent's server: its app tools name a ``ui://`` page, the page
is an MCP App's and declares the origins it loads from, and its tools answer
in words too. No network: nothing is fetched, and the map's search is not
called.
"""

from __future__ import annotations

import importlib.util
import json
import re
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from starlette.testclient import TestClient

from agent_runtimes.mcp.apps import (
    APP_MIME_TYPE,
    AppRefused,
    app_resource_read,
    app_tool_call,
    apps_of_agent,
)
from agent_runtimes.mcp.displays import DisplayMCPToolset
from agent_runtimes.routes import acp

EXAMPLES = Path(__file__).parents[2] / "examples" / "protocols" / "mcp-apps"

#: Where every page loads the MCP Apps SDK from, pinned.
SDK = "https://unpkg.com/@modelcontextprotocol/ext-apps@2.2.0/app-with-deps"


def example(name: str) -> ModuleType:
    """A module of the examples' folder, loaded by its file."""
    spec = importlib.util.spec_from_file_location(
        f"mcp_apps_{name}", EXAMPLES / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: Each Python server: the tool the model calls, its input, the words its
#: result has, the tools its page calls, and the origins its page declares.
SERVERS: dict[str, dict[str, Any]] = {
    "basic_server": {
        "tool": "get_time",
        "input": {},
        "says": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$",
        "apps": {"get_time": ["model", "app"]},
        "page_calls": ["get_time"],
        "resource_domains": ["https://unpkg.com"],
    },
    "qr_server": {
        "tool": "generate_qr",
        "input": {"text": "https://datalayer.ai", "error_correction": "h"},
        "says": r"QR code of 'https://datalayer\.ai' \(error correction H",
        "apps": {"generate_qr": ["model", "app"]},
        "page_calls": [],
        "resource_domains": ["https://unpkg.com"],
    },
    "system_monitor_server": {
        "tool": "get_system_info",
        "input": {},
        "says": r" runs .+ on \d+ cores .+ of memory\.$",
        "apps": {
            "get_system_info": ["model", "app"],
            "poll_system_stats": ["app"],
        },
        "page_calls": ["poll_system_stats"],
        "resource_domains": ["https://unpkg.com"],
    },
    "map_server": {
        "tool": "show_map",
        "input": {"west": 4.24, "south": 50.76, "east": 4.48, "north": 50.91},
        "says": r"^Map of W:4\.2400, S:50\.7600, E:4\.4800, N:50\.9100\.$",
        "apps": {"show_map": ["model", "app"]},
        "page_calls": ["geocode"],
        "resource_domains": ["https://unpkg.com", "https://tile.openstreetmap.org"],
    },
}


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
    # The runtime's own table, which holds its adapters: a stand-in here.
    agents: dict[str, Any] = acp._agents

    def hold(agent_id: str, toolsets: list[Any]) -> None:
        agent: Agent = Agent(TestModel())
        adapter = SimpleNamespace(
            pydantic_agent=agent, _get_runtime_toolsets=lambda: list(toolsets)
        )
        agents[agent_id] = (adapter, SimpleNamespace(id=agent_id))
        added.append(agent_id)

    yield hold
    for agent_id in added:
        agents.pop(agent_id, None)


def text_of(result: dict[str, Any]) -> str:
    return str(result["content"][0]["text"])


# --- the servers --------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(SERVERS))
async def test_a_server_ships_a_page_the_runtime_lists_reads_and_calls(
    name: str, held: Any
) -> None:
    expected = SERVERS[name]
    module = example(name)
    held("desk", [DisplayMCPToolset(module.create_server(), id=name)])

    # Listed: each app tool names the server's page, a ui:// address.
    apps = await apps_of_agent("desk")
    assert {app["toolName"]: app["visibility"] for app in apps} == expected["apps"]
    for app in apps:
        assert app["serverId"] == name
        assert app["resourceUri"] == module.PAGE
        assert app["resourceUri"].startswith("ui://")
        assert app["title"] and app["description"]

    # Read: an MCP App's page, which declares the origins it loads from.
    read = await app_resource_read("desk", name, module.PAGE)
    (page,) = read["contents"]
    assert page["mimeType"] == APP_MIME_TYPE == "text/html;profile=mcp-app"
    csp = page["_meta"]["ui"]["csp"]
    assert csp["resourceDomains"] == expected["resource_domains"]
    assert "connectDomains" not in csp
    html = page["text"]
    assert f"import {{ App }} from '{SDK}'" in html
    # Everything the page loads is from an origin it declared.
    for url in re.findall(r"""['"](https://[^'"]+)['"]""", html):
        origin = "/".join(url.split("/")[:3])
        loaded = "import" in html[max(0, html.index(url) - 120) : html.index(url)]
        if loaded or url.endswith(".css") or "{z}" in url:
            assert origin in csp["resourceDomains"], url
    # The tools the page calls are tools of its server, by their names.
    for tool in expected["page_calls"]:
        assert f"name: '{tool}'" in html

    # Called, as the app or a host without a model calls it: words too.
    result = await app_tool_call("desk", name, expected["tool"], expected["input"])
    assert not result.get("isError")
    assert re.search(expected["says"], text_of(result)), text_of(result)


@pytest.mark.asyncio
async def test_the_qr_code_is_an_image_or_its_settings_for_the_page(held: Any) -> None:
    held("desk", [DisplayMCPToolset(example("qr_server").create_server(), id="qr")])
    result = await app_tool_call("desk", "qr", "generate_qr", {"text": "hello"})
    settings = result["structuredContent"]
    assert settings["text"] == "hello"
    assert settings["errorCorrection"] == "M"
    images = [part for part in result["content"] if part["type"] == "image"]
    if importlib.util.find_spec("qrcode") is None:
        # The page draws it, from the settings.
        assert images == []
    else:
        (image,) = images
        assert image["mimeType"] == "image/png"
        assert image["data"].startswith("iVBOR")


@pytest.mark.asyncio
async def test_the_monitor_s_poll_is_for_its_app_and_reads_the_machine(
    held: Any,
) -> None:
    held(
        "desk",
        [
            DisplayMCPToolset(
                example("system_monitor_server").create_server(), id="monitor"
            )
        ],
    )
    result = await app_tool_call("desk", "monitor", "poll_system_stats", {})
    stats = result["structuredContent"]
    assert "Memory in use" in text_of(result)
    assert set(stats) == {"cpu", "memory", "uptime", "timestamp"}
    for core in stats["cpu"]["cores"]:
        assert 0 <= core["idle"] <= core["total"]
    assert 0 <= stats["memory"]["usedPercent"] <= 100
    info = (await app_tool_call("desk", "monitor", "get_system_info", {}))[
        "structuredContent"
    ]
    assert info["cpu"]["count"] >= 1
    assert set(info) == {"hostname", "platform", "arch", "cpu", "memory"}


def test_the_monitor_reads_proc_without_psutil(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = example("system_monitor_server")
    (tmp_path / "stat").write_text(
        "cpu  40 0 20 140 0 0 0 0 0 0\n"
        "cpu0 10 0 10 80 0 0 0 0 0 0\n"
        "cpu1 30 0 10 60 0 0 0 0 0 0\n"
        "intr 1\n"
    )
    (tmp_path / "meminfo").write_text(
        "MemTotal:       8000000 kB\nMemFree:        1000000 kB\n"
        "MemAvailable:   6000000 kB\n"
    )
    (tmp_path / "uptime").write_text("3600.50 7000.00\n")
    monkeypatch.setattr(module, "psutil", None)
    monkeypatch.setattr(module, "_PROC", tmp_path)
    monkeypatch.setattr(module.os, "sysconf", lambda _name: 100)
    assert module.cpu_cores() == [
        {"idle": 0.8, "total": 1.0},
        {"idle": 0.6, "total": 1.0},
    ]
    assert module.memory() == {
        "totalBytes": 8000000 * 1024,
        "usedBytes": 2000000 * 1024,
        "freeBytes": 6000000 * 1024,
        "usedPercent": 25,
    }
    assert module.uptime_seconds() == 3600.5
    # A machine that tells nothing reads as nothing, never as an error.
    monkeypatch.setattr(module, "_PROC", tmp_path / "absent")
    assert module.cpu_cores() == []
    assert module.memory()["usedPercent"] == 0
    assert module.uptime_seconds() == 0.0


@pytest.mark.asyncio
async def test_the_map_s_search_is_a_tool_without_a_page_its_app_may_call(
    monkeypatch: pytest.MonkeyPatch, held: Any
) -> None:
    module = example("map_server")

    async def found(query: str) -> list[dict[str, Any]]:
        box = {"west": 4.24, "south": 50.76, "east": 4.48, "north": 50.91}
        return [
            {
                "displayName": f"{query}, Belgium",
                "lat": 50.85,
                "lon": 4.35,
                "boundingBox": box,
            }
        ]

    monkeypatch.setattr(module, "search_places", found)
    held("desk", [DisplayMCPToolset(module.create_server(), id="map")])
    assert [app["toolName"] for app in await apps_of_agent("desk")] == ["show_map"]
    result = await app_tool_call("desk", "map", "geocode", {"query": "Brussels"})
    assert text_of(result).startswith("1. Brussels, Belgium\n   Coordinates: 50.85")
    assert "W:4.2400, S:50.7600, E:4.4800, N:50.9100" in text_of(result)
    assert result["structuredContent"]["places"][0]["lon"] == 4.35
    labelled = await app_tool_call(
        "desk", "map", "show_map", {"west": -200, "north": 95, "label": "Edge"}
    )
    assert labelled["structuredContent"]["west"] == -180.0
    assert labelled["structuredContent"]["north"] == 90.0
    assert text_of(labelled).endswith("(Edge).")


@pytest.mark.asyncio
async def test_an_app_reaches_its_own_server_alone(held: Any) -> None:
    held(
        "desk",
        [DisplayMCPToolset(example("basic_server").create_server(), id="basic")],
    )
    with pytest.raises(AppRefused) as refused:
        await app_tool_call("desk", "qr", "generate_qr", {})
    assert refused.value.status == 404


def test_the_typescript_server_ships_the_same_kind_of_page() -> None:
    # Started by `npx tsx`, never here: what it serves is read as written.
    server = (EXAMPLES / "budget_server.ts").read_text(encoding="utf-8")
    assert "export const PAGE = 'ui://budget-allocator/app.html';" in server
    assert "csp: { resourceDomains: [SDK_ORIGIN] }" in server
    assert "export const SDK_ORIGIN = 'https://unpkg.com';" in server
    assert "'get_budget_data'" in server
    page = (EXAMPLES / "budget_app.html").read_text(encoding="utf-8")
    assert f"import {{ App }} from '{SDK}'" in page
    assert set(re.findall(r"""['"](https://[^/'"]+)""", page)) == {"https://unpkg.com"}


# --- the sandbox proxy --------------------------------------------------------

SANDBOX = example("sandbox_server")

NO_DOMAINS = (
    "default-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob: data:; "
    "style-src 'self' 'unsafe-inline' blob: data:; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data: blob:; "
    "media-src 'self' data: blob:; "
    "connect-src 'self'; "
    "worker-src 'self' blob:; "
    "frame-src 'none'; "
    "object-src 'none'; "
    "base-uri 'none'"
)


def test_the_policy_declares_no_domain_when_the_page_declared_none() -> None:
    assert SANDBOX.build_csp_header() == NO_DOMAINS
    assert SANDBOX.build_csp_header({}) == NO_DOMAINS
    # What is no object, or no list of strings, declares nothing.
    assert SANDBOX.build_csp_header("https://evil.example") == NO_DOMAINS
    assert SANDBOX.build_csp_header({"resourceDomains": "https://a.example"}) == (
        NO_DOMAINS
    )


def test_the_policy_holds_the_domains_a_page_declared() -> None:
    header = SANDBOX.build_csp_header(
        {
            "resourceDomains": ["https://unpkg.com", "https://tile.openstreetmap.org"],
            "connectDomains": ["https://api.example"],
            "frameDomains": ["https://frames.example"],
            "baseUriDomains": ["https://base.example"],
        }
    )
    directives = dict(part.split(" ", 1) for part in header.split("; "))
    both = "https://unpkg.com https://tile.openstreetmap.org"
    assert directives["script-src"] == (
        f"'self' 'unsafe-inline' 'unsafe-eval' blob: data: {both}"
    )
    assert directives["style-src"] == f"'self' 'unsafe-inline' blob: data: {both}"
    assert directives["img-src"] == f"'self' data: blob: {both}"
    assert directives["font-src"] == f"'self' data: blob: {both}"
    assert directives["media-src"] == f"'self' data: blob: {both}"
    assert directives["worker-src"] == f"'self' blob: {both}"
    assert directives["connect-src"] == "'self' https://api.example"
    assert directives["frame-src"] == "https://frames.example"
    assert directives["base-uri"] == "https://base.example"
    assert directives["object-src"] == "'none'"
    assert directives["default-src"] == "'self' 'unsafe-inline'"


@pytest.mark.parametrize(
    "domain",
    [
        "https://a.example; script-src *",
        "https://a.example 'unsafe-eval'",
        "'unsafe-eval'",
        '"https://a.example"',
        "https://a.example\nscript-src *",
        "https://a.example\r",
        "https://a.example https://b.example",
        7,
        None,
    ],
)
def test_a_domain_that_could_leave_its_directive_is_dropped(domain: Any) -> None:
    assert SANDBOX.sanitize_csp_domains([domain, "https://ok.example"]) == [
        "https://ok.example"
    ]
    header = SANDBOX.build_csp_header(
        {"resourceDomains": [domain], "connectDomains": [domain]}
    )
    assert header == NO_DOMAINS


def test_the_proxy_page_is_served_under_the_policy_of_its_address() -> None:
    client = TestClient(SANDBOX.create_app())
    declared = {"resourceDomains": ["https://unpkg.com", "x; script-src *"]}
    for path in ("/sandbox.html", "/"):
        answer = client.get(path, params={"csp": json.dumps(declared)})
        assert answer.status_code == 200
        assert answer.headers["content-type"].startswith("text/html")
        assert answer.headers["content-security-policy"] == (
            SANDBOX.build_csp_header({"resourceDomains": ["https://unpkg.com"]})
        )
        assert answer.headers["cache-control"] == (
            "no-cache, no-store, must-revalidate"
        )
    # No policy asked, or one that is no JSON: the one that declares nothing.
    for query in ({}, {"csp": "{not json"}):
        answer = client.get("/sandbox.html", params=query)
        assert answer.headers["content-security-policy"] == NO_DOMAINS
    assert client.get("/index.html").status_code == 404


def test_the_proxy_page_is_upstream_s_protocol_in_one_page() -> None:
    page = SANDBOX.SANDBOX_PAGE.read_text(encoding="utf-8")
    # Embedded by a page of this machine alone, as upstream's.
    assert r"/^http:\/\/(localhost|127\.0\.0\.1)(:|\/|$)/" in page
    assert "'ui/notifications/sandbox-proxy-ready'" in page
    assert "'ui/notifications/sandbox-resource-ready'" in page
    assert "'allow-scripts allow-same-origin allow-forms'" in page
    # One page, no module and nothing fetched: the policy allows 'self' alone.
    assert "<script>" in page and 'type="module"' not in page
    assert " src=" not in page and "import " not in page
    assert (SANDBOX.HOST, SANDBOX.PORT) == ("127.0.0.1", 8770)
