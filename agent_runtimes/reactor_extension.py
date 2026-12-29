# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What agent-runtimes contributes to the Datalayer CLI, as a reactor plugin.

`datalayer <command>` is the way into the platform, whichever distribution
implements the command — nobody should have to know that the sandboxes live
here. The Datalayer CLI discovers extensions through the reactor, and this
module is the extension: the command
groups of agent-runtimes, registered in-process into the host application.

The plugin is advertised by this distribution's entry point::

    [project.entry-points."datalayer.cli"]
    agent-runtimes = "agent_runtimes.reactor_extension:plugin"

so installing agent-runtimes next to the Datalayer CLI is all it takes.
"""

from __future__ import annotations

import logging

import typer
from reactor import PluginManifest

logger = logging.getLogger(__name__)

#: The identity of the extension, for the reactor.
manifest = PluginManifest(
    name="agent-runtimes",
    version="1.0.0",
    description=(
        "The agent CLI's command groups in the Datalayer CLI: sessions, "
        "specs, runtimes, sandboxes, environments and the rest."
    ),
    author="Datalayer",
    emoji="🤖",
    tags=["cli", "agents", "sandboxes"],
)

#: The command groups of the `agent` CLI, each by its import path: the one
#: list, which `agent` registers (``agent_runtimes.__main__``) and this plugin
#: contributes to the host, so `datalayer sessions` is `agent sessions`.
#:
#: Named rather than imported: a group is loaded when the CLI starts, and one
#: that cannot load — a missing optional dependency, a broken provider — must
#: cost the host a warning, not the whole command line. A group under a name
#: the host has already (`mcp`, `works`) joins it, the host's own commands
#: kept. `commands.agents` is not a group: it is the `agents` program.
COMMAND_GROUPS: tuple[str, ...] = (
    "agent_runtimes.commands.agent_nodes",
    "agent_runtimes.commands.agentcore",
    "agent_runtimes.commands.attached",
    "agent_runtimes.commands.benchmarks",
    "agent_runtimes.commands.channels",
    "agent_runtimes.commands.conformance",
    "agent_runtimes.commands.console",
    "agent_runtimes.commands.envs",
    "agent_runtimes.commands.events",
    "agent_runtimes.commands.executions",
    "agent_runtimes.commands.harness",
    "agent_runtimes.commands.kagent",
    "agent_runtimes.commands.mcp",
    "agent_runtimes.commands.memory",
    "agent_runtimes.commands.permissions",
    "agent_runtimes.commands.plugins",
    "agent_runtimes.commands.pools",
    "agent_runtimes.commands.ray",
    "agent_runtimes.commands.runtimes",
    "agent_runtimes.commands.sandboxes",
    "agent_runtimes.commands.scenes",
    "agent_runtimes.commands.schedules",
    "agent_runtimes.commands.sessions",
    "agent_runtimes.commands.snapshots",
    "agent_runtimes.commands.specs",
    "agent_runtimes.commands.stages",
    "agent_runtimes.commands.tool_approvals",
)


#: The entry-point group the `agent` CLI reads for commands other
#: distributions add to it: `agent ready …` comes from agent-ready this way.
#: Not `datalayer.cli`: this package is in that one, and `agent` would then
#: contain itself.
AGENT_CLI_GROUP = "agent.cli"


def register_agent_cli_plugins(cli: typer.Typer) -> list[str]:
    """Add to the `agent` CLI the commands installed plugins bring.

    A distribution advertises a reactor plugin under ``agent.cli``; its
    ``provide_cli(cli)`` adds its command group. Returns the names of the
    plugins that added something. One that fails is skipped with a warning
    (the reactor's rule): a broken extension never costs the command line.
    """
    from reactor import PluginPlatform
    from reactor.cli import extend

    platform = PluginPlatform()
    platform.discover(AGENT_CLI_GROUP)
    return extend(cli, platform)


class AgentRuntimesCliExtension:
    """The plugin: registers every command group into the host CLI."""

    def provide_cli(self, cli: typer.Typer) -> None:
        from importlib import import_module

        for module_path in COMMAND_GROUPS:
            try:
                module = import_module(module_path)
                cli.add_typer(module.app)
            except Exception as error:  # noqa: BLE001
                logger.warning(
                    "The command group %s could not be registered: %s",
                    module_path,
                    error,
                )
        cli.command(
            "agent",
            help="Open the agent workspace, or run any command of the agent CLI.",
            context_settings={
                "allow_extra_args": True,
                "ignore_unknown_options": True,
                "help_option_names": [],
            },
        )(run_agent_cli)


def run_agent_cli(ctx: typer.Context) -> None:
    """`datalayer agent …` is `agent …`: its workspace, `run`, `chat`, `exec`
    and every other command, with its own options and help.

    Loaded when it runs, not when the host starts: the agent CLI's top imports
    the chat, which every other `datalayer` command would otherwise pay for.
    """
    import sys

    from agent_runtimes import main

    sys.argv = ["agent", *ctx.args]
    main.main()


def plugin() -> tuple[PluginManifest, AgentRuntimesCliExtension]:
    """What the `datalayer.cli` entry point resolves to."""
    return manifest, AgentRuntimesCliExtension()
