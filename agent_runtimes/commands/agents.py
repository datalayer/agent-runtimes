# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents: the `agents` program.

`agents` lists your sessions in one picker, those on this machine (the
folders of ``~/.datalayer/sessions``) and those on Datalayer (your account's
record), and asks whether to join one or start a new one: *Start a new
session on Datalayer* with your default agentspec, highlighted, or *on this
machine*. Enter on a session goes on with it where it lives, as
`agent --connect <address>` (open) or `agent --resume <address>` (paused)
does; on a launch row, `agent` (or `agent --local`)
starts. The picker's other keys (pause, end, transfer, export, delete,
start over) are `agent sessions`' own.

Without a terminal, or with ``--json``, the two groups are printed and
nothing is started. `agent sessions` with nothing else and `agent --resume`
with no uid are this same picker (`pick_or_start`).
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional

import typer

app = typer.Typer(
    name="agents",
    help=(
        "Your sessions, on this machine and on Datalayer: join one, or start a new "
        "one with your default agentspec."
    ),
    add_completion=False,
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)


def pick_or_start(
    as_json: bool = False,
    everything: bool = False,
    run: Optional[Callable[[List[str]], Any]] = None,
) -> None:
    """The picker of `agents`: a session to join, or a new one to start.

    In a terminal, the launch rows come first (`start_choices`): on
    Datalayer with the default agentspec, highlighted, then on this machine;
    signed out, this machine's only. What is chosen goes on as `agent`
    (``run``, by default this process becoming it): ``--connect <address>``
    for an open session, ``--resume <address>`` for a paused one, nothing
    for a new one on Datalayer, ``--local`` for one here. With no session
    listed, the highlighted launch row starts at once.
    Without a terminal, or ``as_json``, the sessions are printed, nothing
    started.
    """
    from agent_runtimes.agent.launch import LOCAL, interactive, start_choices
    from agent_runtimes.commands.sessions import (
        _run_loop,
        _token,
        resume_command,
        run_picker,
    )

    go_on = run or _run_loop
    if as_json or not interactive():
        run_picker(as_json, everything)
        return
    launch, highlighted = start_choices(cloud_offered=bool(_token()))
    chosen = run_picker(as_json, everything, launch=launch, highlighted=highlighted)
    if chosen is None:
        return
    picked, session = chosen
    if session is not None:
        go_on(resume_command(session))
        return
    go_on(["--local"] if picked == LOCAL else [])


@app.callback()
def agents(
    as_json: bool = typer.Option(
        False, "--json", help="Print the sessions as JSON, and start nothing."
    ),
    everything: bool = typer.Option(
        False,
        "--all",
        help="The ended sessions too: they are not joined, and are cloned, exported or deleted.",
    ),
) -> None:
    """Your sessions, on this machine and on Datalayer: join one, or start a new one.

    One picker, two groups, each a table: a session's uid, state, kind,
    agent or agent, turns, age and title. Above them, the launch rows:
    a new session on Datalayer with your default agentspec (`agent specs
    default`), highlighted, and a new session on this machine. Enter on a
    session goes on with it where it lives (`agent --connect <address>` when
    open, `agent --resume <address>` when paused); on a
    launch row, `agent` starts there. Signed out, only this machine's
    sessions are listed and only this machine is offered. Piped, the tables
    are printed and nothing starts.
    """
    pick_or_start(as_json, everything)
