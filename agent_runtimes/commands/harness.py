# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent harness`: the harnesses of the catalogue, and `agent harness setup <id>`.

Alone, the list with each harness's terms (``--json``: the offered ones as
``GET /api/v1/harnesses`` answers them). ``setup <id>`` installs the
harness's adapter at the catalogue's pinned version into the harness home
(``~/.datalayer/harnesses/<id>@<version>``), where `agent --harness <id>`
and a local runtime launch it from.
"""

from __future__ import annotations

import typer

app = typer.Typer(
    name="harness",
    help="The harnesses of the catalogue: list them, set one up.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def harness_command(
    ctx: typer.Context,
    as_json: bool = typer.Option(
        False,
        "--json",
        help="The offered harnesses as GET /api/v1/harnesses answers them.",
    ),
) -> None:
    """List the harnesses of the catalogue, each with its terms.

    A harness — Claude Code, Codex, OpenCode, Gemini CLI, or any program
    speaking the Agent Client Protocol — runs on this machine with
    `agent --harness <id>`, in the directory you run from; one the catalogue
    describes and does not offer is listed with why. `agent harness setup
    <id>` installs its adapter.
    """
    if ctx.invoked_subcommand is not None:
        return
    from agent_runtimes.chat.cli import harness

    harness(as_json=as_json)


@app.command("setup")
def harness_setup_command(
    harness_id: str = typer.Argument(
        ..., metavar="ID", help="The harness: claude-code, codex, opencode, pi, …"
    ),
) -> None:
    """Install a harness's adapter at the catalogue's pinned version.

    Into ~/.datalayer/harnesses/<id>@<version> (or
    $AGENT_RUNTIMES_HARNESS_HOME/harnesses), where `agent --harness <id>`
    launches it from.
    """
    from agent_runtimes.chat.cli import harness_setup

    harness_setup(harness_id)
