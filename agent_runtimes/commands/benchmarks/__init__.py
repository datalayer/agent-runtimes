# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent benchmarks`: benchmarks on Datalayer, and the eval catalogue that grades them.

A benchmark is a versioned suite of tasks (an evalset of the AI Agents
service); each task is graded by evals of the catalogue; experiments run it
as launches of runs; a report compares them; a publication feeds its
leaderboard. The commands are grouped by job in `--help`: Suites, Run,
Compare, Publish, Evals and Live.

`group` holds the group and what its commands share; each module adds its
commands to it.
"""

from agent_runtimes.commands.benchmarks import (
    adapters,
    cases,
    evals,
    live,
    publications,
    runs,
    suites,
)
from agent_runtimes.commands.benchmarks.group import (
    EVALS,
    LIVE,
    PUBLISH,
    RUN,
    SUITES,
    app,
)

app.add_typer(cases.app, rich_help_panel=SUITES)
app.add_typer(publications.app, rich_help_panel=PUBLISH)
app.add_typer(adapters.app, rich_help_panel=RUN)
app.add_typer(evals.app, rich_help_panel=EVALS)
app.add_typer(live.app, rich_help_panel=LIVE)

__all__ = ["app", "runs", "suites"]
