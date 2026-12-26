# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`snapshots agents`: the agents' runtimes held by a CRIU pause.

A CRIU checkpoint is the record of a runtime's pause (`runtimes pause --criu`), kept on its Runtime object
(`status.pause`) and answered as the runtime's `pause` by `GET /api/runtimes/v1/runtimes`. A runtime keeps one,
the one of its last pause; it goes when the runtime is resumed or removed, so there is nothing to delete here.
"""

import os
from typing import Any, Optional

import typer
from datalayer_core.utils.urls import DatalayerURLs
from rich.console import Console

from agent_runtimes.displays.runtime_checkpoints import display_runtime_checkpoints

# Create a Typer app for checkpoint commands
app = typer.Typer(
    name="checkpoints",
    help="The agents' runtimes held by a CRIU pause.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console()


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
    token: Optional[str] = None,
    runtimes_url: Optional[str] = None,
) -> Any:
    """Make an authenticated request to the Runtimes API."""
    import requests

    resolved_token = _resolve_token(token)
    if not resolved_token:
        raise RuntimeError(
            "No authentication token found. Pass --api-key, set DATALAYER_API_KEY, or run 'datalayer sign in'."
        )
    urls = DatalayerURLs.from_environment(runtimes_url=runtimes_url)
    url = f"{urls.runtimes_url}/api/runtimes/v1{path}"
    headers = {"Authorization": f"Bearer {resolved_token}"}

    response = requests.request(method, url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.json()


@app.callback()
def checkpoints_callback(ctx: typer.Context) -> None:
    """The agents' runtimes held by a CRIU pause."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


def criu_paused(runtimes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The runtimes whose pause is a CRIU one, each with its pause record."""
    return [r for r in runtimes if (r.get("pause") or {}).get("mode") == "criu"]


@app.command(name="ls")
def checkpoints_list(
    agent_uid: Optional[str] = typer.Option(
        None,
        "--agent",
        "-a",
        help="Only this runtime, by its uid; every runtime held by a CRIU pause when omitted.",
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
    """List the runtimes held by a CRIU pause, with their checkpoint."""
    try:
        data = _fetch_api("/runtimes", token=token, runtimes_url=runtimes_url)
        held = criu_paused(data.get("runtimes") or [])
        if agent_uid:
            held = [
                r for r in held if str(r.get("uid", "")).upper() == agent_uid.upper()
            ]
        if not held:
            console.print("[yellow]No runtime is held by a CRIU pause.[/yellow]")
            raise typer.Exit(0)
        display_runtime_checkpoints(held)
    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[red]Error listing the CRIU checkpoints: {e}[/red]")
        raise typer.Exit(1)
