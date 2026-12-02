# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The ``mcp servers`` command group (under ``mcp``): the MCP servers of the catalogue and of
your config, and starting or stopping them for the agents of a running server
(``agent mcp servers start``, ``agent mcp servers stop``).
"""

from __future__ import annotations

from typing import Annotated, Optional

import typer

from agent_runtimes.commands.agent_mcp_servers import (
    AgentMcpServersError,
    parse_env_vars,
    print_mcp_servers_result,
    start_agent_mcp_servers,
    stop_agent_mcp_servers,
)
from agent_runtimes.commands.mcp_servers_catalog import (
    OutputFormat as CatalogOutputFormat,
)
from agent_runtimes.commands.mcp_servers_catalog import list_mcp_servers_catalog
from agent_runtimes.commands.mcp_servers_config import (
    OutputFormat as ConfigOutputFormat,
)
from agent_runtimes.commands.mcp_servers_config import list_mcp_servers_config

app = typer.Typer(
    name="servers",
    help="List the catalogue's and your config's MCP servers, and start or stop them.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.command("catalog")
def mcp_servers_catalog(
    output: Annotated[
        CatalogOutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = CatalogOutputFormat.table,
) -> None:
    """
    List MCP servers from the catalog.

    Shows predefined MCP server configurations with their availability status.
    Availability depends on whether required environment variables are set.

    Examples:

        # List catalog MCP servers
        agent mcp servers catalog

        # Output as JSON
        agent mcp servers catalog --output json
    """
    list_mcp_servers_catalog(output=output)


@app.command("config")
def mcp_servers_config(
    output: Annotated[
        ConfigOutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = ConfigOutputFormat.table,
) -> None:
    """
    List MCP servers from the user's config file.

    Shows MCP servers configured in ~/.datalayer/mcp.json.

    Examples:

        # List config MCP servers
        agent mcp servers config

        # Output as JSON
        agent mcp servers config --output json
    """
    list_mcp_servers_config(output=output)


@app.command("start")
def start_mcp_servers_cmd(
    agent_id: Annotated[
        Optional[str],
        typer.Option(
            "--agent-id",
            "-a",
            help="The agent identifier (if not provided, operates on all agents)",
        ),
    ] = None,
    env_vars: Annotated[
        Optional[str],
        typer.Option(
            "--env-vars",
            "-e",
            help="Environment variables in format VAR1:VALUE1;VAR2:VALUE2",
        ),
    ] = None,
    host: Annotated[
        str,
        typer.Option("--host", "-h", help="Agent-runtimes server host"),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option("--port", "-p", help="Agent-runtimes server port"),
    ] = 8000,
) -> None:
    """
    Start MCP servers for running agent(s).

    Starts the catalog MCP servers configured for the specified agent,
    or for all agents if no agent-id is provided.

    Environment variables can be provided to configure the servers
    (e.g., API keys).

    If an agent has Codemode enabled, the toolset will be rebuilt
    to include the newly started servers as programmatic tools.

    Examples:

        # Start MCP servers for all agents
        agent mcp servers start

        # Start MCP servers for a specific agent
        agent mcp servers start --agent-id my-agent

        # Start with environment variables
        agent mcp servers start --agent-id my-agent \\
            --env-vars "TAVILY_API_KEY:xxx;OTHER_KEY:yyy"

        # Start for all agents with environment variables
        agent mcp servers start \\
            --env-vars "TAVILY_API_KEY:xxx"

        # Connect to a different server
        agent mcp servers start --agent-id my-agent \\
            --host 0.0.0.0 --port 8080
    """
    try:
        parsed_env_vars = parse_env_vars(env_vars)
        result = start_agent_mcp_servers(
            agent_id=agent_id,
            env_vars=parsed_env_vars,
            host=host,
            port=port,
        )
        print_mcp_servers_result(result, operation="start")
    except AgentMcpServersError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=1)
    except ValueError as e:
        typer.echo(f"Invalid input: {e}", err=True)
        raise typer.Exit(code=1)


@app.command("stop")
def stop_mcp_servers_cmd(
    agent_id: Annotated[
        Optional[str],
        typer.Option(
            "--agent-id",
            "-a",
            help="The agent identifier (if not provided, operates on all agents)",
        ),
    ] = None,
    host: Annotated[
        str,
        typer.Option("--host", "-h", help="Agent-runtimes server host"),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option("--port", "-p", help="Agent-runtimes server port"),
    ] = 8000,
) -> None:
    """
    Stop MCP servers for running agent(s).

    Stops the catalog MCP servers configured for the specified agent,
    or for all agents if no agent-id is provided.

    Examples:

        # Stop MCP servers for all agents
        agent mcp servers stop

        # Stop MCP servers for a specific agent
        agent mcp servers stop --agent-id my-agent

        # Connect to a different server
        agent mcp servers stop --agent-id my-agent \\
            --host 0.0.0.0 --port 8080
    """
    try:
        result = stop_agent_mcp_servers(
            agent_id=agent_id,
            host=host,
            port=port,
        )
        print_mcp_servers_result(result, operation="stop")
    except AgentMcpServersError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=1)
