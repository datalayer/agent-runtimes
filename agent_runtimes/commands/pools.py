# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Runtime pool administration commands for Datalayer CLI."""

import os
from typing import Any, Optional

import requests
import typer
from datalayer_core.utils.urls import DatalayerURLs
from rich.console import Console
from rich.table import Table

from agent_runtimes.client import AgentClient

app = typer.Typer(
    name="pools",
    help="Administer runtime pools.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console()


def _resolve_token(token: Optional[str] = None) -> str:
    if token:
        return token
    env_token = os.environ.get("DATALAYER_API_KEY")
    if env_token:
        return env_token
    try:
        client = AgentClient()
        return client._get_api_key() or ""
    except Exception:
        return ""


def _runtimes_base_url(runtimes_url: Optional[str] = None) -> str:
    urls = DatalayerURLs.from_environment(runtimes_url=runtimes_url)
    return urls.runtimes_url.rstrip("/")


def _api_get(path: str, *, token: Optional[str], runtimes_url: Optional[str]) -> Any:
    resolved_token = _resolve_token(token)
    if not resolved_token:
        raise RuntimeError(
            "No authentication token found. Pass --api-key, set DATALAYER_API_KEY, or run 'datalayer sign in'."
        )
    url = f"{_runtimes_base_url(runtimes_url)}/api/runtimes/v1{path}"
    headers = {"Authorization": f"Bearer {resolved_token}"}
    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.json()


def _api_post(
    path: str,
    payload: dict[str, Any],
    *,
    token: Optional[str],
    runtimes_url: Optional[str],
) -> Any:
    resolved_token = _resolve_token(token)
    if not resolved_token:
        raise RuntimeError(
            "No authentication token found. Pass --api-key, set DATALAYER_API_KEY, or run 'datalayer sign in'."
        )
    url = f"{_runtimes_base_url(runtimes_url)}/api/runtimes/v1{path}"
    headers = {"Authorization": f"Bearer {resolved_token}"}
    response = requests.post(url, headers=headers, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()


@app.callback()
def pools_callback(ctx: typer.Context) -> None:
    """Runtime pool administration commands."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command(name="ls")
def show_pools(
    token: Optional[str] = typer.Option(
        None,
        "--api-key",
        help="API key (Bearer token for API requests).",
    ),
    runtimes_url: Optional[str] = typer.Option(
        None,
        "--runtimes-url",
        help="Datalayer Runtimes server URL",
    ),
) -> None:
    """List runtime pools with details."""

    try:
        payload = _api_get(
            "/cluster/admin/pools",
            token=token,
            runtimes_url=runtimes_url,
        )
        pools = payload.get("pools", []) if isinstance(payload, dict) else []

        table = Table(title="Runtime Pools")
        table.add_column("Pool", style="bold")
        table.add_column("Desired", justify="right")
        table.add_column("Available", justify="right")
        table.add_column("Pending", justify="right")
        table.add_column("Assigned", justify="right")

        for pool in pools:
            table.add_row(
                str(pool.get("name") or "-"),
                str(pool.get("desired") if pool.get("desired") is not None else "-"),
                str(
                    pool.get("available") if pool.get("available") is not None else "-"
                ),
                str(pool.get("pending") if pool.get("pending") is not None else "-"),
                str(pool.get("assigned") if pool.get("assigned") is not None else "-"),
            )

        console.print(table)
    except Exception as exc:
        console.print(f"[red]Error listing pools: {exc}[/red]")
        raise typer.Exit(1)
    try:
        assigned = _api_get(
            "/admin/assigned-runtimes",
            token=token,
            runtimes_url=runtimes_url,
        )
    except Exception as exc:  # noqa: BLE001 - the pools are still said
        console.print(
            f"[yellow]The assigned runtimes could not be read: {exc}[/yellow]"
        )
        return
    rows = assigned.get("runtimes", []) if isinstance(assigned, dict) else []
    rows = [*rows, *anonymous_shared_rows(assigned)]
    console.print(assigned_table(rows))
    for line in warnings_of(rows):
        console.print(line)


def anonymous_shared_rows(assigned: Any) -> list[dict[str, Any]]:
    """The Anonymous Shared Runtimes of the admin listing (`anonymous_shared_runtimes`)
    as rows of the assigned runtimes' table: agents' runtimes like the others,
    under their display name, always on and anonymous shared."""
    listed = (
        assigned.get("anonymous_shared_runtimes") if isinstance(assigned, dict) else []
    )
    return [
        {
            "given_name": str(one.get("display_name") or one.get("name") or ""),
            "runtime_uid": str(one.get("runtime_uid") or ""),
            "kind": "agent",
            "always_on": True,
            "anonymous_shared": True,
            "state": str(one.get("phase") or ""),
            "started_at": one.get("since"),
        }
        for one in listed or []
        if isinstance(one, dict)
    ]


def warnings_of(rows: list[dict[str, Any]]) -> list[str]:
    """What a deployment's record warns of (the ⚠ of the table), one line each."""
    lines = []
    for row in rows:
        deployment = row.get("deployment") or {}
        why = str((deployment.get("record") or {}).get("why") or "").strip()
        if why:
            name = (
                deployment.get("slug")
                or row.get("given_name")
                or row.get("runtime_uid")
            )
            lines.append(f"[yellow]⚠ {name}[/yellow]: {why}")
    return lines


def _age(started_at: Any, now: float) -> str:
    """How long ago a runtime started, as 3d 4h, 5h 12m or 7m."""
    try:
        seconds = max(0, int(now - float(started_at)))
    except (TypeError, ValueError):
        return "-"
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def assigned_table(rows: list[dict[str, Any]], now: Optional[float] = None) -> Table:
    """The assigned runtimes, those of the agents kept always on first: each
    one's deployment, agent, kind (agent or sandbox), whether it is always on,
    whether it is anonymous shared (an Anonymous Shared Runtime: always on too),
    state (and why, when its record says one), runtime, age and spend today
    against its limit.

    Always on is an attribute of an agent, set on its Ship tab with a budget:
    it has a column of its own, and is never a runtime's kind. Anonymous
    shared is a second attribute, in a column of its own beside it.
    """
    import time

    now = time.time() if now is None else now

    def always_on(row: dict[str, Any]) -> bool:
        return bool((row.get("deployment") or {}).get("always_on")) or (
            row.get("always_on") is True
        )

    always = sum(1 for row in rows if always_on(row))
    table = Table(
        title=f"Assigned runtimes ({len(rows)}, {always} always on)",
        show_lines=False,
    )
    table.add_column("Deployment", style="bold")
    table.add_column("Agent")
    table.add_column("Kind")
    table.add_column("Always on")
    table.add_column("Anonymous shared")
    table.add_column("State")
    table.add_column("Runtime", no_wrap=True)
    table.add_column("Up", justify="right")
    table.add_column("Spent today", justify="right")
    for row in sorted(
        rows,
        key=lambda r: (
            not always_on(r),
            str((r.get("deployment") or {}).get("slug") or r.get("given_name") or ""),
        ),
    ):
        deployment = row.get("deployment") or {}
        record = deployment.get("record") or {}
        name = deployment.get("slug") or row.get("given_name") or "-"
        kind = str(row.get("kind") or "-")
        state = str(
            record.get("state") or deployment.get("state") or row.get("state") or "-"
        )
        why = str(record.get("why") or "")
        if why:
            state = f"{state} [yellow]⚠[/yellow]"
        limit = deployment.get("limit")
        spent = deployment.get("spent_today")
        if spent is None:
            spend = "-"
        elif limit:
            over = float(spent) >= float(limit)
            spend = f"{float(spent):,.0f} / {float(limit):,.0f}"
            spend = f"[red]{spend}[/red]" if over else spend
        else:
            spend = f"{float(spent):,.0f}"
        table.add_row(
            str(name),
            str(row.get("agent_spec_id") or "-"),
            kind,
            "yes" if always_on(row) else "",
            "yes" if row.get("anonymous_shared") is True else "",
            state,
            str(row.get("runtime_uid") or row.get("runtime_name") or "-"),
            _age(row.get("started_at"), now),
            spend,
        )
    return table


@app.command(name="set-size")
def set_pool_size(
    size: int = typer.Argument(..., help="Desired pool size (>= 0)."),
    pool: str = typer.Option(..., "--pool", help="Runtime pool name."),
    token: Optional[str] = typer.Option(
        None,
        "--api-key",
        help="API key (Bearer token for API requests).",
    ),
    runtimes_url: Optional[str] = typer.Option(
        None,
        "--runtimes-url",
        help="Datalayer Runtimes server URL",
    ),
) -> None:
    """Update runtime pool size."""

    if size < 0:
        console.print("[red]Size must be >= 0.[/red]")
        raise typer.Exit(1)

    try:
        payload = _api_post(
            "/cluster/admin/pools/set-size",
            {"pool": pool, "size": int(size)},
            token=token,
            runtimes_url=runtimes_url,
        )
        updated_pool = str(payload.get("pool") or pool)
        updated_size = payload.get("size", size)
        console.print(
            f"[green]Updated pool '{updated_pool}' size to {updated_size}.[/green]"
        )
    except Exception as exc:
        console.print(f"[red]Error updating pool size: {exc}[/red]")
        raise typer.Exit(1)
