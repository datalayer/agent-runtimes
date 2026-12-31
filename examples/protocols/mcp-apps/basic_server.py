# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# Modelled on the `basic-server-react` example of MCP Apps
# (https://github.com/modelcontextprotocol/ext-apps, Apache-2.0 / MIT): the
# same tool and the same four actions, written anew in Python with a page
# that needs no build.

"""An MCP server whose tool tells the time in an app that calls it again, says
something in the conversation and opens a link, each through its host.

Run over stdio, as an agent's runtime starts it::

    python examples/protocols/mcp-apps/basic_server.py
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver import MCPServer

#: The page of the app, by its address.
PAGE = "ui://basic/app.html"

#: Where the page loads the MCP Apps SDK from: declared, else its frame blocks it.
SDK_ORIGIN = "https://unpkg.com"


def create_server() -> MCPServer:
    """
    The server: one tool with a page.

    Returns
    -------
    MCPServer
        A server with ``get_time`` and the page it is drawn in.
    """
    apps = Apps()

    @apps.tool(
        resource_uri=PAGE,
        title="Get Time",
        description="Returns the current server time as an ISO 8601 string.",
    )
    def get_time() -> str:
        """
        The time on the server.

        Returns
        -------
        str
            The time in UTC, ISO 8601: what a host without apps shows.
        """
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    apps.add_html_resource(
        PAGE,
        Path(__file__).with_name("basic_app.html").read_text(encoding="utf-8"),
        title="Server time",
        description="The server's time, with what an app can ask of its host.",
        csp=ResourceCsp(resource_domains=[SDK_ORIGIN]),
        prefers_border=True,
    )
    return MCPServer("Basic MCP App", extensions=[apps])


if __name__ == "__main__":
    create_server().run(transport="stdio")
