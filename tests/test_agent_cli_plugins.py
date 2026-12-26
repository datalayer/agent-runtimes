# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The `agent` CLI takes command groups from plugins advertised under `agent.cli`."""

from __future__ import annotations

from importlib.metadata import EntryPoint

import pytest
import typer
from reactor import PluginManifest
from typer.testing import CliRunner

from agent_runtimes import reactor_extension
from agent_runtimes.reactor_extension import AGENT_CLI_GROUP, register_agent_cli_plugins

runner = CliRunner()

greetings = typer.Typer(name="greetings", help="Say things.", no_args_is_help=True)


@greetings.command()
def hello() -> None:
    """Say hello."""
    typer.echo("hello from a plugin")


class _Extension:
    def provide_cli(self, cli: typer.Typer) -> None:
        cli.add_typer(greetings, name="greet")


def _plugin() -> tuple[PluginManifest, _Extension]:
    return PluginManifest(
        name="greeter", version="1.0.0", description="Says hello."
    ), _Extension()


def test_the_group_is_the_agent_clis_own() -> None:
    assert AGENT_CLI_GROUP == "agent.cli"


def test_a_plugin_under_agent_cli_adds_its_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def entry_points(*, group: str) -> list[EntryPoint]:
        asked.append(group)
        return [EntryPoint(name="greeter", value=f"{__name__}:_plugin", group=group)]

    monkeypatch.setattr("importlib.metadata.entry_points", entry_points)
    host = typer.Typer(name="agent")
    host.command("other")(lambda: None)

    assert register_agent_cli_plugins(host) == ["greeter"]
    assert asked == ["agent.cli"]
    result = runner.invoke(host, ["greet", "hello"])
    assert result.exit_code == 0, result.output
    assert "hello from a plugin" in result.output


def test_a_plugin_that_fails_does_not_cost_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken() -> None:
        raise RuntimeError("cannot load")

    monkeypatch.setattr(reactor_extension, "_broken", broken, raising=False)
    monkeypatch.setattr(
        "importlib.metadata.entry_points",
        lambda *, group: [
            EntryPoint(
                name="broken",
                value="agent_runtimes.reactor_extension:_broken",
                group=group,
            )
        ],
    )
    host = typer.Typer(name="agent")
    host.command("other")(lambda: typer.echo("still here"))
    host.command("more")(lambda: None)

    assert register_agent_cli_plugins(host) == []
    assert "still here" in runner.invoke(host, ["other"]).output
