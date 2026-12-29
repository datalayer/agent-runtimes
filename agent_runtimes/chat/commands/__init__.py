# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Commands package - one file per slash command.

Each command module exports:
    NAME: str - primary command name
    ALIASES: list[str] - alternative names
    DESCRIPTION: str - help text
    SHORTCUT: Optional[str] - keyboard shortcut (e.g., "escape x")
    GROUP: Optional[str] - grouping for /help (defaults to "General")
    ARGS: Optional[tuple[CommandArgSpec, ...]] - arguments, for completion
    OFFERED: Optional[Callable[[CliTux], bool]] - whether the command is offered
        now (listed in /help and the / menu); a command without it always is.
        One that is not offered still answers when typed, to say why.
    execute(tux) -> Optional[str] - async handler, returns optional next prompt

The modules are the built-in commands. They are no longer the *only* commands:
they are registered into a :class:`~agent_runtimes.agent.SlashCommandRegistry`,
alongside whatever plugins the reactor discovers, so a package outside this
repository can ship a slash command without editing this file.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any, Callable, Iterator, Optional

from reactor.slash import (
    CommandArgSpec,
    CommandCollisionError,
    SlashCommandRegistry,
    SlashCommandSpec,
    spec_from_module,
)

from agent_runtimes.agent.discovery import discover_slash_commands

if TYPE_CHECKING:
    from ..tux import CliTux

__all__ = [
    "CommandArgSpec",
    "CommandCollisionError",
    "SlashCommandRegistry",
    "SlashCommandSpec",
    "build_commands",
    "build_registry",
]

#: Built-in command modules and the `/help` group each belongs to. Grouping
#: lives here rather than in twenty modules so the shape of the help screen is
#: visible in one place.
_BUILTIN_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Session",
        (
            "help",
            "about",
            "status",
            "whoami",
            "clear",
            "cls",
            "exit",
            "suggestions",
            "spinner",
            "output",
        ),
    ),
    # List, pause, resume: the three verbs of a session, together.
    (
        "Sessions",
        (
            "sessions",
            # This session's information, its title, whom it is shared with.
            "info",
            "rename",
            "sharing",
            "pause",
            "resume",
            "transfer",
            "swap",
            # Every message of it, in order.
            "history",
            # Who a session is with, who is in it now, and where else it is part of.
            "collaborators",
            "who",
            "channels",
        ),
    ),
    # What waits on an approval in this conversation, and its decision.
    ("Approvals", ("approvals", "approve", "reject")),
    ("Context", ("context", "export")),
    (
        "Agents",
        (
            "agents",
            "agentspec",
            "models",
            "decisions",
            "tools",
            "tools_last",
            "codemode",
            "policy",
            "policy_all",
        ),
    ),
    ("Capabilities", ("mcp_servers", "skills", "code_sandbox")),
    (
        "Open",
        (
            "browser",
            "browser_notebook",
            "browser_document",
            "jupyter",
            "datalayer",
            "surface",
        ),
    ),
    ("Fun", ("matrix", "gif")),
)


class SessionCommands(SlashCommandRegistry):
    """A session's commands: every one answers, only those offered now are listed.

    A command module may say ``OFFERED(tux)`` — ``/decisions`` is offered only
    for an agent whose spec names decisions. `/help` and the `/` menu read the
    registry by iterating it, so what is not offered now is left out of both,
    while its name still resolves: typed, it says why it is not offered.
    """

    def __init__(self) -> None:
        super().__init__()
        self._offered: dict[str, Callable[[], bool]] = {}

    def offer_when(self, name: str, offered: Callable[[], bool]) -> None:
        """List the command ``name`` only while ``offered()`` holds."""
        self._offered[name] = offered

    def __iter__(self) -> Iterator[SlashCommandSpec]:
        return iter(
            spec
            for spec in super().__iter__()
            if spec.name not in self._offered or self._offered[spec.name]()
        )


def _group_for(module_name: str) -> str:
    """The `/help` group a built-in module belongs to."""
    for group, members in _BUILTIN_GROUPS:
        if module_name in members:
            return group
    return "General"


def build_registry(
    tux: "CliTux",
    eggs: bool = False,
    jupyter_url: Optional[str] = None,
    discover: bool = True,
) -> SlashCommandRegistry:
    """Build the registry for a session.

    Args:
        tux: The CliTux instance handlers are bound to.
        eggs: Enable Easter egg commands.
        jupyter_url: Jupyter URL (enables /jupyter when set).
        discover: Also let discovered plugins register their commands.

    Returns:
        A registry holding the built-ins and, unless disabled, everything the
        installed plugins contributed.
    """
    from . import (
        about,
        agents,
        approvals,
        approve,
        browser,
        browser_document,
        browser_notebook,
        channels,
        clear,
        cls,
        code_sandbox,
        codemode,
        collaborators,
        context,
        datalayer,
        decisions,
        exit,
        export,
        help,
        history,
        info,
        mcp_servers,
        models,
        output,
        pause,
        policy,
        policy_all,
        reject,
        rename,
        resume,
        sessions,
        sharing,
        skills,
        spinner,
        status,
        suggestions,
        surface,
        swap,
        tools,
        tools_last,
        transfer,
        voice,
        who,
        whoami,
    )

    # Core commands always registered
    modules = [
        about,
        context,
        clear,
        help,
        status,
        whoami,
        exit,
        agents,
        tools,
        mcp_servers,
        models,
        decisions,
        skills,
        code_sandbox,
        codemode,
        export,
        datalayer,
        tools_last,
        cls,
        browser,
        surface,
        browser_notebook,
        browser_document,
        suggestions,
        spinner,
        output,
        voice,
        # The session's verbs: this conversation as a session.
        sessions,
        info,
        rename,
        sharing,
        pause,
        resume,
        transfer,
        swap,
        history,
        # What waits on an approval here, and its decision.
        approvals,
        approve,
        reject,
        # Who works with the agent, who is in its session now, where else
        # its session is, what governs it.
        collaborators,
        who,
        channels,
        policy,
        policy_all,
    ]

    # Conditionally add egg commands
    if eggs:
        from . import gif, matrix

        modules.extend([matrix, gif])

    # Conditionally add jupyter command
    if jupyter_url:
        from . import jupyter

        modules.append(jupyter)

    registry = SessionCommands()

    for mod in modules:
        module_name = mod.__name__.rsplit(".", 1)[-1]
        spec = spec_from_module(mod, _make_handler(mod.execute, tux))
        if not getattr(mod, "GROUP", None):
            spec.group = _group_for(module_name)
        # A built-in colliding with a built-in is a bug in this file, so it is
        # allowed to raise; a plugin colliding is handled below.
        registry.register(spec)
        offered = getattr(mod, "OFFERED", None)
        if offered is not None:
            registry.offer_when(spec.name, partial(offered, tux))

    if discover:
        discover_slash_commands(registry)

    return registry


def build_commands(
    tux: "CliTux",
    eggs: bool = False,
    jupyter_url: Optional[str] = None,
) -> dict[str, SlashCommandSpec]:
    """Build all slash commands, binding handlers to the tux instance.

    Returns:
        Dict mapping command names (including aliases) to commands — the shape
        the terminal UI and its completer consume. The registry behind it is
        available through :func:`build_registry`.
    """
    return build_registry(tux, eggs=eggs, jupyter_url=jupyter_url).as_mapping()


def _make_handler(execute_fn: Callable[..., Any], tux: "CliTux") -> Callable[..., Any]:
    """Create a handler closure that passes tux — and arguments — to a command.

    Most commands take only the session UI. A command that declares a second
    parameter also receives what was typed after its name (`/models <id>`), so
    argument-taking commands are opt-in and the twenty existing ones are
    untouched.
    """
    import inspect

    try:
        takes_args = len(inspect.signature(execute_fn).parameters) > 1
    except (TypeError, ValueError):  # pragma: no cover - builtins, C functions
        takes_args = False

    async def handler(argv: str = "") -> Any:
        if takes_args:
            return await execute_fn(tux, argv)
        return await execute_fn(tux)

    return handler
