# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The `agent` command line's groups and commands, each imported when it runs.

`agent` holds some thirty command groups, and importing all of them before
anything runs cost a second and a half: `agent sessions attach`, started by a
coding agent as its MCP server, waited that long before it answered. Each
group (and each root command of a heavy module: `ls`, `get`, `ask`, …) is
named here with the module that holds it and the line `agent --help` lists
it with, so that:

- `agent <name> …` imports that one module, and nothing else of the others;
- `agent --help` lists every name from here, importing none of them, and
  reads the same as when they were all imported (the plugins of other
  distributions, `agent ready` or `agent shield`, are loaded then: their
  names are theirs to say);
- a name that is none of these loads the plugins, then is refused as Click
  refuses it, with Typer's suggestions over every name.

`test_cli_groups` holds this table to the modules: the same names, the same
lines, every group of `COMMAND_GROUPS`.

This module imports neither the reactor nor any command: it is read at the
start of every `agent`. Nor Click: Typer drives Click's classes up to 0.2x and
its own copy of them (`typer._click`) after, so every class here is Typer's
(`TyperCommand`, `TyperGroup`) and nothing is tested against Click's.
"""

from __future__ import annotations

import inspect
from importlib import import_module
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from typer.core import TyperCommand, TyperGroup

if TYPE_CHECKING:
    # For the annotations only: the classes are Typer's copy of them from 0.29.
    import click

#: Each lazy name of `agent`: the module that holds it, the attribute (`app`,
#: a group's Typer; else a command's function, registered under the name) and
#: the line `agent --help` lists it with (its help's first paragraph).
LAZY: Dict[str, Tuple[str, str, str]] = {
    "agentcore": (
        "agent_runtimes.commands.agentcore",
        "app",
        "Deploy an agentspec to your own Amazon Bedrock AgentCore, and run it there.",
    ),
    "approvals": (
        "agent_runtimes.commands.tool_approvals",
        "app",
        "List, approve and reject what waits on your approval: tool calls and deferred calls.",
    ),
    "ask": (
        "agent_runtimes.commands.ask",
        "ask",
        "Ask an agent one question at its address, as yourself.",
    ),
    "attached": (
        "agent_runtimes.commands.attached",
        "app",
        "Your own coding agents (Claude Code, Codex, Copilot), attached to sessions by invite.",
    ),
    "benchmarks": (
        "agent_runtimes.commands.benchmarks",
        "app",
        "Run, compare and publish benchmarks, and grade with the eval catalogue.",
    ),
    "channels": (
        "agent_runtimes.commands.channels",
        "app",
        "Ship your agents to chat channels and prove they answer.",
    ),
    "conformance": (
        "agent_runtimes.commands.conformance",
        "app",
        "Your agents against a standard: AARM, AIUC-1, ISO/IEC 42001.",
    ),
    "console": (
        "agent_runtimes.commands.console",
        "app",
        "Open the agent console.",
    ),
    "envs": ("agent_runtimes.commands.envs", "app", "Manage environments."),
    "events": ("agent_runtimes.commands.events", "app", "Manage agent events."),
    "get": (
        "agent_runtimes.commands.agent_list",
        "get_agent_command",
        "Show one agent, yours or shared with you: your access, who it runs as, its addresses, who it is shared with.",
    ),
    "harness": (
        "agent_runtimes.commands.harness",
        "app",
        "The harnesses of the catalogue: list them, set one up.",
    ),
    "kagent": (
        "agent_runtimes.commands.kagent",
        "app",
        "The kagent bridge's Datalayer runtime: launch it for an Agent, pause it.",
    ),
    "limits": (
        "agent_runtimes.commands.agent_list",
        "limits_command",
        "Show how many agents you hold as drafts, running and paused, against each limit.",
    ),
    "ls": (
        "agent_runtimes.commands.agent_list",
        "list_agents_command",
        "Your agents and those shared with you: uid, name, phase, your access, engine, who each runs as, its address, who it is shared with.",
    ),
    "mcp": (
        "agent_runtimes.commands.mcp",
        "app",
        "Talk to the Datalayer MCP gateway or any MCP server, on one session.",
    ),
    "memory": (
        "agent_runtimes.commands.memory",
        "app",
        "Manage persisted agent memory.",
    ),
    "nodes": ("agent_runtimes.commands.agent_nodes", "app", "Manage agent nodes."),
    "permissions": (
        "agent_runtimes.commands.permissions",
        "app",
        "Show and set which skills, guards and gateway tools apply to your agents.",
    ),
    "plugins": (
        "agent_runtimes.commands.plugins",
        "app",
        "What extends this runtime, and what was refused.",
    ),
    "pools": ("agent_runtimes.commands.pools", "app", "Administer runtime pools."),
    "ray": ("agent_runtimes.commands.ray", "app", "Manage Ray clusters and Ray jobs."),
    "rm": (
        "agent_runtimes.commands.agent_list",
        "remove_agents_command",
        "Delete agents of yours, as the Studio's Delete: their runtimes end, their definition goes.",
    ),
    "run-as": (
        "agent_runtimes.commands.agent_list",
        "run_as_command",
        "Run an agent of yours as another account: yours, an organization or a team.",
    ),
    "runtimes": (
        "agent_runtimes.commands.runtimes",
        "app",
        "Agent runtimes on Datalayer: create, drive, pause, resume and delete them.",
    ),
    "sandboxes": (
        "agent_runtimes.commands.sandboxes",
        "app",
        "Manage sandboxes, their providers and environments.",
    ),
    "scenes": (
        "agent_runtimes.commands.scenes",
        "app",
        "List the catalogue's scenes, show one, and rehearse it.",
    ),
    "schedules": (
        "agent_runtimes.commands.schedules",
        "app",
        "Manage schedules.",
    ),
    "sessions": (
        "agent_runtimes.commands.sessions",
        "app",
        "Your agent sessions, on this machine and on Datalayer, by address.",
    ),
    "share": (
        "agent_runtimes.commands.agent_list",
        "share_command",
        "Share a deployed agent with a team, an organization or a person.",
    ),
    "snapshots": (
        "agent_runtimes.commands.snapshots",
        "app",
        "Manage snapshots of sandboxes and agents.",
    ),
    "specs": (
        "agent_runtimes.commands.specs",
        "app",
        "List, search, validate, build, run and deploy agentspecs.",
    ),
    "stages": (
        "agent_runtimes.commands.stages",
        "app",
        "List the Stages, show what a benchmark Stage plays, and rehearse it.",
    ),
    "workers": (
        "agent_runtimes.commands.executions",
        "app",
        "Run, watch and steer the work delegated to agents.",
    ),
}

#: The command groups of the `agent` CLI, each by its import path: the ones
#: `agent` loads as they run, and the Datalayer CLI's plugin
#: (`reactor_extension`) contributes to its host, so `datalayer sessions` is
#: `agent sessions`.
COMMAND_GROUPS: Tuple[str, ...] = tuple(
    sorted({module for module, attribute, _ in LAZY.values() if attribute == "app"})
)


def listed_line(command: click.Command) -> str:
    """The line `agent --help` lists a command with: its help's first paragraph."""
    return inspect.cleandoc(command.short_help or command.help or "").split("\n\n")[0]


def built(name: str, group: Optional[TyperGroup] = None) -> click.Command:
    """The command `name` of `LAZY`, imported and built as registering it on `agent` builds it.

    On a reactor `Typer`, as `agent` is: its options (and a group's commands) list
    alphabetically, with `group`'s markup.
    """
    import typer.main
    from reactor.cli import Typer

    module, attribute, _ = LAZY[name]
    target: Any = getattr(import_module(module), attribute)
    holder = Typer(
        rich_markup_mode=getattr(group, "rich_markup_mode", None) or "rich",
        pretty_exceptions_show_locals=False,
    )
    if attribute == "app":
        holder.add_typer(target)
    else:
        holder.command(name)(target)
    command = typer.main.get_group(holder).commands.get(name)
    if command is None:
        raise LookupError(f"{module} holds no command {name}.")
    return command


def plugin_commands(group: Optional[TyperGroup] = None) -> Dict[str, click.Command]:
    """The commands other distributions add to `agent` (`agent.cli`), built."""
    import typer.main
    from reactor.cli import Typer

    from agent_runtimes.reactor_extension import register_agent_cli_plugins

    holder = Typer(
        rich_markup_mode=getattr(group, "rich_markup_mode", None) or "rich",
        pretty_exceptions_show_locals=False,
    )
    # A group of none is no click group: one command keeps it one.
    holder.command("-")(lambda: None)
    register_agent_cli_plugins(holder)
    return {
        name: command
        for name, command in typer.main.get_group(holder).commands.items()
        if name != "-"
    }


class LazyGroups(TyperGroup):
    """`agent`'s root: the names of `LAZY` imported when they run, listed without importing.

    The plugins of other distributions are loaded once, when every name is
    listed (`--help`, completion) or a name is none of `agent`'s own.
    """

    _with_plugins = False

    def _plugins(self) -> None:
        if self._with_plugins:
            return
        self._with_plugins = True
        for name, command in plugin_commands(self).items():
            if name not in self.commands and name not in LAZY:
                self.commands[name] = command

    def load(self, name: str) -> click.Command:
        """The command `name` of `LAZY`, imported once."""
        command = self.commands.get(name)
        if command is None:
            command = built(name, self)
            self.commands[name] = command
        return command

    def list_commands(self, ctx: click.Context) -> List[str]:
        self._plugins()
        names = list(super().list_commands(ctx))
        return names + [name for name in LAZY if name not in self.commands]

    def get_command(self, ctx: click.Context, cmd_name: str) -> Optional[click.Command]:
        command = self.commands.get(cmd_name)
        if command is not None:
            return command
        if cmd_name in LAZY:
            # Listed, not run: its name and its line, nothing imported.
            return TyperCommand(cmd_name, help=LAZY[cmd_name][2])
        self._plugins()
        return self.commands.get(cmd_name)

    def resolve_command(
        self, ctx: click.Context, args: List[str]
    ) -> Tuple[Optional[str], Optional[click.Command], List[str]]:
        name = str(args[0]) if args else ""
        if name in LAZY:
            self.load(name)
        elif name and name not in self.commands:
            self._plugins()
            if name not in self.commands:
                # Refused as Click refuses it, with Typer's suggestions over
                # every name: the lazy ones stand in for themselves.
                for other, (_, _, line) in LAZY.items():
                    self.commands.setdefault(other, TyperCommand(other, help=line))
        return super().resolve_command(ctx, args)
