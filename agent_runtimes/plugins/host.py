# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The runtime's plugin host for the session: the points read, the
refusals kept, ``agent plugins`` answered.

The platform is the runtime's own (``agents.plugins.PLATFORM``, one per
process) with the ``agent-runtimes`` reactor extension registered on it, as
the protocols register theirs (``protocols_platform``), and every other
extension installed beside it discovered under
``datalayer.reactor.extensions`` — the reactor's group, nothing of our own.
A package whose entry point does not resolve is listed as refused with the
entry point and the error (Omnigent's ``extensions doctor``, borrowed); the
host runs with the rest.

A point is read through :func:`accepted`: what passed :func:`points.check`,
in order; what did not is in :func:`refusals` and said by ``agent plugins``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Any, Dict, List, Optional

from reactor import ContributionPoint, PluginPlatform
from reactor.extensions import EXTENSION_ENTRY_POINT_GROUP

from agent_runtimes.plugins.points import POINTS, Refusal, check

logger = logging.getLogger(__name__)

#: The name of the runtime's own extension and of its built-in plugin.
EXTENSION = "agent-runtimes"
BUILTIN_PLUGIN = "agent-runtimes.sessions"


@dataclass
class HostState:
    """What the host knows beyond the platform: the refusals."""

    #: Entry points that did not resolve: ``name -> (entry point, error)``.
    failed: Dict[str, tuple[str, str]] = field(default_factory=dict)
    #: Whether discovery ran on this platform.
    discovered: bool = False


_STATES: Dict[int, HostState] = {}


def _state(platform: PluginPlatform) -> HostState:
    return _STATES.setdefault(id(platform), HostState())


def discover(platform: PluginPlatform, group: str = "") -> List[str]:
    """Register every extension installed under ``group`` — the platform's
    own (``datalayer.reactor.extensions``, the reactor's) when none is named
    — that the platform does not hold yet; one that does not load is kept as
    failed with its entry point and error, never retried as fatal. The names
    registered.
    """
    group = (
        group or getattr(platform, "extension_group", "") or EXTENSION_ENTRY_POINT_GROUP
    )
    state = _state(platform)
    registered: List[str] = []
    held = {entry["name"] for entry in platform.list_extensions()}
    for entry_point in entry_points(group=group):
        try:
            extension = entry_point.load()()
            name = getattr(extension, "name", None)
            if not isinstance(name, str) or not name:
                raise TypeError(
                    f"{entry_point.value} did not answer a ReactorExtension"
                )
            if name in held:
                state.failed.pop(entry_point.name, None)
                continue
            platform.register_extension_object(extension)
            held.add(name)
            registered.append(name)
            state.failed.pop(entry_point.name, None)
        except Exception as error:  # noqa: BLE001 - one broken extension is one missing extension
            reported = f"{type(error).__name__}: {error}"
            if state.failed.get(entry_point.name) != (entry_point.value, reported):
                logger.warning(
                    "Extension %r (%s) could not be loaded: %s",
                    entry_point.name,
                    entry_point.value,
                    reported,
                )
            state.failed[entry_point.name] = (entry_point.value, reported)
    state.discovered = True
    return registered


def session_platform(
    platform: Optional[PluginPlatform] = None, *, discover_installed: bool = True
) -> PluginPlatform:
    """The platform with the ``agent-runtimes`` extension on it, and what is
    installed beside it discovered once.
    """
    from agent_runtimes.agents.plugins import PLATFORM
    from agent_runtimes.plugins.extension import extension

    platform = PLATFORM if platform is None else platform
    if EXTENSION not in {entry["name"] for entry in platform.list_extensions()}:
        platform.register_extension_object(extension())
    if discover_installed and not _state(platform).discovered:
        discover(platform)
    return platform


def accepted(
    platform: PluginPlatform,
    point: ContributionPoint[Any],
    tenant_id: Optional[str] = None,
) -> List[Any]:
    """The contributions of a point the seam accepts, in order."""
    passed, _ = check(point, platform.get_contributions(point, tenant_id))
    return passed


def refusals(platform: PluginPlatform) -> List[Refusal]:
    """Every contribution refused at the seam, over every point."""
    refused: List[Refusal] = []
    for point in POINTS:
        refused.extend(check(point, platform.get_contributions(point))[1])
    return refused


def describe_plugins(platform: PluginPlatform, name: str = "") -> Dict[str, Any]:
    """What ``agent plugins [<name>]`` says: every extension, its plugins and
    their contributions, and what was refused — one name given, that
    extension (or that failed entry point) alone.
    """
    by_plugin: Dict[str, List[Dict[str, Any]]] = {}
    for point in POINTS:
        passed, _ = check(point, platform.get_contributions(point))
        for contribution in passed:
            by_plugin.setdefault(contribution.plugin, []).append(
                {"point": point.id, "id": contribution.id, "order": contribution.order}
            )
    for described in platform.describe_contributions():
        if described["point"] in {point.id for point in POINTS}:
            continue
        for entry in described["contributions"]:
            by_plugin.setdefault(entry["plugin"], []).append(
                {
                    "point": described["point"],
                    "id": entry["id"],
                    "order": entry["order"],
                }
            )
    plugins = {held["name"]: held for held in platform.list_plugins()}
    extensions = []
    # By name: the order the entry points happened to load in says nothing.
    for extension in sorted(
        platform.list_extensions(), key=lambda each: each["name"].lower()
    ):
        if name and extension["name"] != name:
            continue
        extensions.append(
            {
                "name": extension["name"],
                "version": extension["version"],
                "description": extension["description"],
                "emoji": extension.get("emoji") or "",
                "plugins": [
                    {
                        "name": plugin_name,
                        "emoji": plugins.get(plugin_name, {}).get("emoji") or "",
                        "enabled": plugins.get(plugin_name, {}).get("enabled", False),
                        "contributions": by_plugin.get(plugin_name, []),
                    }
                    for plugin_name in extension["plugins"]
                ],
            }
        )
    refused = [
        {
            "plugin": r.plugin,
            "point": r.point,
            "id": r.contribution_id,
            "reason": r.reason,
        }
        for r in refusals(platform)
        if not name or r.plugin == name or r.plugin.startswith(name + ".")
    ]
    failed = [
        {"name": entry_name, "entry_point": entry_point, "error": error}
        for entry_name, (entry_point, error) in _state(platform).failed.items()
        if not name or entry_name == name
    ]
    cli = sorted(
        (each for each in describe_cli_plugins() if not name or each["name"] == name),
        key=lambda each: each["name"].lower(),
    )
    return {
        "extensions": extensions,
        "cli": cli,
        "refused": refused,
        "failed": failed,
        "name": name,
        "known": [entry["name"] for entry in platform.list_extensions()]
        + sorted((each["name"] for each in describe_cli_plugins()), key=str.lower),
    }


#: The entry-point group of the plugins that add commands to the Datalayer CLI.
CLI_PLUGINS_GROUP = "datalayer.cli"


def describe_cli_plugins() -> List[Dict[str, Any]]:
    """The plugins installed under ``datalayer.cli``: each with its manifest's
    name, version, description and emoji, and the commands it adds (read by
    letting it register into a host of its own, as the Datalayer CLI does).
    One that does not load is said with its error.
    """
    from importlib.metadata import entry_points

    import typer
    from typer.main import get_command

    described: List[Dict[str, Any]] = []
    for entry in sorted(
        entry_points(group=CLI_PLUGINS_GROUP), key=lambda each: each.name
    ):
        try:
            manifest, plugin = entry.load()()
            host = typer.Typer(name="datalayer")
            plugin.provide_cli(host)
            commands = sorted(getattr(get_command(host), "commands", {}) or {})
        except Exception as error:  # noqa: BLE001 - said in the listing
            described.append(
                {
                    "name": entry.name,
                    "version": "",
                    "description": "",
                    "emoji": "",
                    "commands": [],
                    "error": f"{type(error).__name__}: {error}",
                }
            )
            continue
        described.append(
            {
                "name": manifest.name,
                "version": manifest.version,
                "description": manifest.description,
                "emoji": manifest.emoji,
                "commands": commands,
                "error": "",
            }
        )
    return described


#: The emoji of an extension that declares none.
EXTENSION_EMOJI = "🧩"


def contributions_said(contributions: List[Dict[str, Any]]) -> str:
    """A plugin's contributions, grouped by point: ``harness (claude-code)``,
    ``session.hook (audit, otel)``; ``nothing contributed`` for none.
    """
    by_point: Dict[str, List[str]] = {}
    for contribution in contributions:
        by_point.setdefault(contribution["point"], []).append(contribution["id"])
    return (
        ", ".join(f"{point} ({', '.join(ids)})" for point, ids in by_point.items())
        or "nothing contributed"
    )


#: The emoji of a command-line plugin that declares none.
CLI_PLUGIN_EMOJI = "⌨️"


def plugins_lines(description: Dict[str, Any], *, styled: bool = False) -> List[str]:
    """The description, as ``agent plugins`` and ``datalayer plugins`` print it.

    Two sections: the runtime's extensions, each with its emoji (as its
    manifest declares it, else `EXTENSION_EMOJI`), name and version, its
    description under it, then its plugins, each with its emoji (its
    extension's when it declares none) and what it contributes, aligned; then
    the command-line plugins (``datalayer.cli``), each with the commands it
    adds. ``styled``: Rich markup, the headings bold and the descriptions dim,
    for a terminal; plain otherwise.
    """
    from rich.markup import escape

    def plain(text: str) -> str:
        return escape(text) if styled else text

    def bold(text: str) -> str:
        return f"[bold]{escape(text)}[/bold]" if styled else text

    def dim(text: str) -> str:
        return f"[dim]{escape(text)}[/dim]" if styled else text

    lines: List[str] = []
    extensions = description["extensions"]
    cli = description.get("cli") or []
    if extensions and cli:
        lines.append(bold("Extensions"))
        lines.append("")
    for index, extension in enumerate(extensions):
        if index:
            lines.append("")
        emoji = extension.get("emoji") or EXTENSION_EMOJI
        lines.append(f"{emoji} {bold(extension['name'])} {plain(extension['version'])}")
        if extension["description"]:
            lines.append(f"   {dim(extension['description'])}")
        named = [
            f"{plugin['name']}{'' if plugin['enabled'] else ' (disabled)'}"
            for plugin in extension["plugins"]
        ]
        width = max((len(name) for name in named), default=0)
        for plugin, name in zip(extension["plugins"], named):
            lines.append(
                f"   {plugin.get('emoji') or emoji} {plain(name.ljust(width))}  "
                f"{plain(contributions_said(plugin['contributions']))}"
            )
    if cli:
        if lines:
            lines.append("")
        if extensions:
            lines.append(bold("Command-line plugins"))
            lines.append("")
        for index, each in enumerate(cli):
            if index:
                lines.append("")
            emoji = each.get("emoji") or CLI_PLUGIN_EMOJI
            lines.append(
                f"{emoji} {bold(each['name'])} {plain(each['version'])}".rstrip()
            )
            if each["description"]:
                lines.append(f"   {dim(each['description'])}")
            if each["error"]:
                lines.append(f"   {plain('did not load: ' + each['error'])}")
            else:
                lines.append(
                    # The commands it adds to the Datalayer CLI (`datalayer decks`):
                    # its name is the plugin's, not a program of its own.
                    f"   {plain('datalayer commands: ' + (', '.join(each['commands']) or 'none'))}"
                )
    if description["refused"] or description["failed"]:
        lines.append("Refused:")
        for failed in description["failed"]:
            lines.append(
                f"  {failed['name']} (entry point {failed['entry_point']}): {failed['error']}"
            )
        for refused in description["refused"]:
            lines.append(f"  {refused['reason']}")
    if (
        description["name"]
        and not description["extensions"]
        and not description["refused"]
        and not description["failed"]
    ):
        lines.append(
            f"There is no extension named {description['name']!r}: one of "
            + ", ".join(description["known"])
            + "."
        )
    return lines


__all__ = [
    "BUILTIN_PLUGIN",
    "EXTENSION",
    "HostState",
    "accepted",
    "describe_plugins",
    "discover",
    "plugins_lines",
    "refusals",
    "session_platform",
]
