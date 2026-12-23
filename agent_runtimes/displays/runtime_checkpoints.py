# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Display of the runtimes held by a CRIU pause, with their checkpoint (the runtime's `pause`).
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.table import Table


def _new_runtime_checkpoints_table(title: str = "Runtime Checkpoints") -> Table:
    """
    Create a new runtime checkpoints table.

    Parameters
    ----------
    title : str, default "Runtime Checkpoints"
        The title for the table.

    Returns
    -------
    Table
        A rich Table configured for displaying checkpoints.
    """
    table = Table(title=title)
    table.add_column("Runtime", style="green", no_wrap=True)
    table.add_column("Phase", style="yellow", no_wrap=True)
    table.add_column("Agentspec", style="magenta", no_wrap=True)
    table.add_column("Checkpoint", style="cyan", no_wrap=True)
    table.add_column("Taken", style="dim", no_wrap=True)
    table.add_column("Failed", style="red")
    return table


def _add_runtime_checkpoint_to_table(table: Table, checkpoint: dict[str, Any]) -> None:
    """
    Add a runtime checkpoint row to the table.

    Parameters
    ----------
    table : Table
        The rich Table to add the row to.
    checkpoint : dict[str, Any]
        A runtime as `GET /runtimes` answers it, its `pause` a CRIU one.
    """
    pause = checkpoint.get("pause") or {}
    table.add_row(
        str(checkpoint.get("uid", "")),
        str(checkpoint.get("phase", "")),
        str(pause.get("agentSpecId", "") or checkpoint.get("agent_spec_id", "")),
        str(pause.get("checkpointUid", "") or "-"),
        str(pause.get("timestamp", "") or "-"),
        str(pause.get("failed", "") or ""),
    )


def display_runtime_checkpoints(checkpoints: list[dict[str, Any]]) -> None:
    """
    Display a list of runtime checkpoints in the console.

    Parameters
    ----------
    checkpoints : list[dict[str, Any]]
        The runtimes held by a CRIU pause, as `GET /runtimes` answers them.
    """
    console = Console()
    table = _new_runtime_checkpoints_table()
    for checkpoint in checkpoints:
        _add_runtime_checkpoint_to_table(table, checkpoint)
    console.print(table)
