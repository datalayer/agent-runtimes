# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Command groups another distribution adds to `agent` through the `agent_runtimes.cli` entry points."""

from __future__ import annotations

from importlib.metadata import EntryPoint
from typing import Any

import typer
from typer.testing import CliRunner

from agent_runtimes import __main__ as cli


def _with_entries(monkeypatch: Any, *entries: EntryPoint) -> None:
    def found(*, group: str) -> list[EntryPoint]:
        assert group == cli.AGENT_CLI_GROUP
        return list(entries)

    monkeypatch.setattr(cli, "entry_points", found)


teams_app = typer.Typer(name="agent-teams", no_args_is_help=True)


@teams_app.command("ls")
def teams_ls() -> None:
    """The teams."""
    typer.echo("the teams")


@teams_app.command("show")
def teams_show() -> None:
    """A team."""
    typer.echo("a team")


not_an_app = object()


def test_a_group_is_registered_under_its_entry_point_name(monkeypatch: Any) -> None:
    _with_entries(monkeypatch, EntryPoint("teams", f"{__name__}:teams_app", cli.AGENT_CLI_GROUP))
    host = typer.Typer()

    @host.command("about")
    def about() -> None:
        """About."""

    assert cli.register_cli_plugins(host) == ["teams"]
    result = CliRunner().invoke(host, ["teams", "ls"])
    assert result.exit_code == 0, result.output
    assert "the teams" in result.output


def test_one_that_cannot_load_costs_its_own_command_only(monkeypatch: Any, caplog: Any) -> None:
    _with_entries(
        monkeypatch,
        EntryPoint("broken", "agent_runtimes_no_such_module:app", cli.AGENT_CLI_GROUP),
        EntryPoint("odd", f"{__name__}:not_an_app", cli.AGENT_CLI_GROUP),
        EntryPoint("teams", f"{__name__}:teams_app", cli.AGENT_CLI_GROUP),
    )
    host = typer.Typer()
    assert cli.register_cli_plugins(host) == ["teams"]
    said = caplog.text
    assert "`agent broken` is unavailable" in said
    assert "`agent odd` is unavailable" in said and "not a Typer application" in said
