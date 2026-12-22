# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Persisted memory management commands for the Datalayer CLI.

These commands call the memory endpoints of the datalayer-runtimes service,
which query the pgvector memory database that backs the Datalayer AI agents
(mem0ai). A person lists and inspects their own memories; a platform
administrator lists another person's (``--user``) or everyone's
(``--everyone``) by asking, and reads the statistics of all.

Memory belongs to the session it was made in: ``--session`` takes a session's
address (``<AGENT_ULID>:<SESSION_ULID>``, as ``agent sessions`` lists it) or
its ULID, and reads that session's memories only. The rows are filtered here
too: a service that does not filter by session (one before ``?session_id=``)
never has another session's memories printed as this one's, and a count it
does not make by session is refused.
"""

import os
from typing import Any, Optional

import typer
from datalayer_core.utils.urls import DatalayerURLs
from rich.console import Console

from agent_runtimes.displays.memories import display_memories, display_memory

# Create a Typer app for memory commands.
app = typer.Typer(
    name="memory",
    help="Manage persisted agent memory.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console()
errors = Console(stderr=True)

#: What ``--session`` takes, in its help.
SESSION_HELP = (
    "Only the memories of this session: its address <AGENT_ULID>:<SESSION_ULID> "
    "(as 'agent sessions' lists it) or its ULID."
)


def session_ulid(session: str) -> str:
    """The session's ULID from its address or its ULID; `NotAnAddress` otherwise."""
    # Here, not at the top: the sessions package loads pydantic_ai, and every
    # `datalayer` command registers this group before it runs.
    from agent_runtimes.sessions.addresses import parse_address, ulid_of

    given = str(session or "").strip()
    if ":" in given:
        return parse_address(given).session_uid
    return ulid_of(given, "A session's uid")


def _session_param(session: Optional[str]) -> Optional[str]:
    """``--session`` as the service takes it, or exit 2 with why."""
    if session is None:
        return None
    from agent_runtimes.sessions.addresses import NotAnAddress

    try:
        return session_ulid(session)
    except NotAnAddress as wrong:
        console.print(f"[red]{wrong}[/red]")
        raise typer.Exit(2)


def _resolve_token(token: Optional[str] = None) -> str:
    """Resolve the authentication token from argument, env var, or AgentClient."""
    if token:
        return token
    env_token = os.environ.get("DATALAYER_API_KEY")
    if env_token:
        return env_token
    # Fall back to AgentClient's token resolution (keyring, config file, etc.)
    try:
        from agent_runtimes.client import AgentClient

        client = AgentClient()
        return client._get_api_key() or ""
    except Exception:
        return ""


def _fetch_api(
    path: str,
    *,
    method: str = "GET",
    params: Optional[dict[str, Any]] = None,
    token: Optional[str] = None,
    runtimes_url: Optional[str] = None,
) -> Any:
    """Make an authenticated request to the runtimes memory API."""
    import requests

    resolved_token = _resolve_token(token)
    if not resolved_token:
        raise RuntimeError(
            "No authentication token found. Pass --api-key, set DATALAYER_API_KEY, or run 'datalayer sign in'."
        )
    urls = DatalayerURLs.from_environment(runtimes_url=runtimes_url)
    url = f"{urls.runtimes_url}/api/runtimes/v1{path}"
    headers = {"Authorization": f"Bearer {resolved_token}"}

    response = requests.request(method, url, headers=headers, params=params, timeout=30)
    response.raise_for_status()
    return response.json()


def of_session(memories: list[Any], session_id: str) -> tuple[list[Any], int]:
    """The memories made in the session ``session_id``, and how many others
    the service answered with (one that does not filter by session yet).
    """
    kept = [
        memory
        for memory in memories
        if isinstance(memory, dict) and memory.get("session_id") == session_id
    ]
    return kept, len(memories) - len(kept)


#: Said when the service answered other sessions' memories to a session's listing.
UNFILTERED = (
    "[yellow]The runtimes service did not filter by session: {left} memories "
    "of other sessions (or of none) are left out.[/yellow]"
)


@app.callback()
def memory_callback(ctx: typer.Context) -> None:
    """Persisted agent memory management commands."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command(name="ls")
def memory_list(
    user_id: Optional[str] = typer.Option(
        None,
        "--user",
        "-u",
        help="Another person's memories, by their user id (platform administrators only).",
    ),
    everyone: bool = typer.Option(
        False,
        "--everyone",
        help="Every person's memories (platform administrators only); yours unsaid.",
    ),
    agent_id: Optional[str] = typer.Option(
        None,
        "--agent",
        "-a",
        help="Filter memories by agent id.",
    ),
    session: Optional[str] = typer.Option(
        None,
        "--session",
        "-s",
        help=SESSION_HELP,
    ),
    limit: int = typer.Option(
        100,
        "--limit",
        "-l",
        help="Maximum number of memories to return.",
    ),
    offset: int = typer.Option(
        0,
        "--offset",
        help="Number of memories to skip.",
    ),
    token: Optional[str] = typer.Option(
        None,
        "--api-key",
        help="API key (Bearer token for API requests).",
    ),
    runtimes_url: Optional[str] = typer.Option(
        None,
        "--runtimes-url",
        help="Datalayer Runtimes server URL.",
    ),
) -> None:
    """List your persisted agent memories, each with the session it was made in.

    A platform administrator lists another person's with --user, everyone's
    with --everyone.
    """
    session_id = _session_param(session)
    if everyone and user_id:
        console.print(
            "[red]List one person's memories (--user) or everyone's (--everyone), not both.[/red]"
        )
        raise typer.Exit(2)
    try:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if user_id:
            params["user_id"] = user_id
        if everyone:
            params["everyone"] = "true"
        if agent_id:
            params["agent_id"] = agent_id
        if session_id:
            params["session_id"] = session_id
        data = _fetch_api(
            "/memories", params=params, token=token, runtimes_url=runtimes_url
        )
        memories = data.get("memories", [])
        if session_id:
            memories, left = of_session(memories, session_id)
            if left:
                errors.print(UNFILTERED.format(left=left))
        if not memories:
            console.print(
                f"[yellow]No memories found in session {session_id}.[/yellow]"
                if session_id
                else "[yellow]No memories found.[/yellow]"
            )
            raise typer.Exit(0)
        display_memories(memories)
    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[red]Error listing memories: {e}[/red]")
        raise typer.Exit(1)


@app.command(name="inspect")
def memory_inspect(
    memory_id: str = typer.Argument(..., help="Memory id to inspect."),
    session: Optional[str] = typer.Option(
        None,
        "--session",
        "-s",
        help="The session it must belong to: its address or ULID. "
        "One of another session is not found.",
    ),
    token: Optional[str] = typer.Option(
        None,
        "--api-key",
        help="API key (Bearer token for API requests).",
    ),
    runtimes_url: Optional[str] = typer.Option(
        None,
        "--runtimes-url",
        help="Datalayer Runtimes server URL.",
    ),
) -> None:
    """Inspect a single persisted memory by id."""
    session_id = _session_param(session)
    try:
        data = _fetch_api(
            f"/memories/{memory_id}",
            params={"session_id": session_id} if session_id else None,
            token=token,
            runtimes_url=runtimes_url,
        )
        memory = data.get("memory")
        if memory and session_id and memory.get("session_id") != session_id:
            # A service that does not check the session answered it anyway.
            memory = None
        if not memory:
            console.print(f"[red]Memory {memory_id} not found.[/red]")
            raise typer.Exit(1)
        display_memory(memory)
    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[red]Error inspecting memory: {e}[/red]")
        raise typer.Exit(1)


@app.command(name="stats")
def memory_stats(
    session: Optional[str] = typer.Option(
        None,
        "--session",
        "-s",
        help="Count the memories of this session (its address or ULID): "
        "your own, for anyone; without it, everyone's, for platform administrators.",
    ),
    token: Optional[str] = typer.Option(
        None,
        "--api-key",
        help="API key (Bearer token for API requests).",
    ),
    runtimes_url: Optional[str] = typer.Option(
        None,
        "--runtimes-url",
        help="Datalayer Runtimes server URL.",
    ),
) -> None:
    """Show aggregate statistics about persisted memories, or one session's."""
    session_id = _session_param(session)
    try:
        data = _fetch_api(
            "/memories/stats",
            params={"session_id": session_id} if session_id else None,
            token=token,
            runtimes_url=runtimes_url,
        )
        stats = data.get("stats", {})
        if session_id and stats.get("session_id") != session_id:
            console.print(
                f"[red]The runtimes service did not count by session: its counts are "
                f"not session {session_id}'s, and are not printed.[/red]"
            )
            raise typer.Exit(1)
        console.print(
            (f"[cyan]Session:[/cyan] {session_id}\n" if session_id else "")
            + f"[cyan]Collection:[/cyan] {stats.get('collection')}\n"
            f"[cyan]Total memories:[/cyan] {stats.get('total')}\n"
            f"[cyan]Distinct users:[/cyan] {stats.get('distinct_users')}\n"
            f"[cyan]Distinct agents:[/cyan] {stats.get('distinct_agents')}\n"
            f"[cyan]Distinct sessions:[/cyan] {stats.get('distinct_sessions')}"
        )
    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[red]Error fetching memory stats: {e}[/red]")
        raise typer.Exit(1)
