# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`snapshots`: what is kept of a running thing, to start it again from.

`snapshots sandboxes` keeps a code sandbox's files and state; `snapshots
agents` lists and deletes the checkpoints of an agent's runtime (a CRIU
checkpoint of the whole runtime, taken by `runtimes pause --criu`).
"""

import typer

from agent_runtimes.commands import checkpoints, sandbox_snapshots

app = typer.Typer(
    name="snapshots",
    help="Manage snapshots of sandboxes and agents.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def snapshots_callback(ctx: typer.Context) -> None:
    """Show the snapshots of sandboxes and agents."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


app.add_typer(
    sandbox_snapshots.app,
    name="sandboxes",
    help="Snapshots of code sandboxes: ls, create, delete.",
)
app.add_typer(
    checkpoints.app,
    name="agents",
    help="Snapshots of agents' runtimes (CRIU checkpoints): ls, delete.",
)
