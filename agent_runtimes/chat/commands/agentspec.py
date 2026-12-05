# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /agentspec - the spec of the agent you talk to: its emoji, name, model, tools…"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "agentspec"
ALIASES: list[str] = []
DESCRIPTION = "The spec of the current agent: emoji, name, model, tools and skills"
SHORTCUT = None

#: The fields said first, in this order, each with its label; the rest follow.
FIELDS: tuple[tuple[str, str], ...] = (
    ("id", "Id"),
    ("version", "Version"),
    ("description", "Description"),
    ("model", "Model"),
    ("tags", "Tags"),
    ("mcp_servers", "MCP servers"),
    ("skills", "Skills"),
    ("tools", "Tools"),
    ("sandbox_variant", "Sandbox"),
    ("codemode", "Codemode"),
    ("welcome_message", "Welcome"),
    ("suggestions", "Suggestions"),
    ("system_prompt", "System prompt"),
)
#: Said in the heading, not as fields.
HEADING = ("emoji", "name")
#: A field's value is cut to this many characters.
WIDTH = 100


def _named(item: Any) -> str:
    """A list entry in words: its id or name when it is a mapping."""
    if isinstance(item, dict):
        return str(item.get("id") or item.get("name") or item)
    return str(item)


def _words(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(_named(item) for item in value) if value else "none"
    if isinstance(value, dict):
        return ", ".join(f"{key}: {_named(item)}" for key, item in value.items())
    if isinstance(value, bool):
        return "on" if value else "off"
    text = " ".join(str(value).split())
    return text if len(text) <= WIDTH else text[: WIDTH - 1].rstrip() + "…"


def heading_of(spec: dict[str, Any], agent_id: str) -> str:
    """The emoji and the name, else the agent's id."""
    emoji = str(spec.get("emoji") or "").strip()
    name = str(spec.get("name") or "").strip() or agent_id
    return f"{emoji}  {name}" if emoji else name


def spec_lines(spec: dict[str, Any]) -> list[str]:
    """The spec's fields, one line each: the known ones in order, then the rest."""
    lines: list[str] = []
    shown = set(HEADING)
    width = max(len(label) for _, label in FIELDS) + 1
    for key, label in FIELDS:
        shown.add(key)
        value = spec.get(key)
        if value in (None, "", [], {}):
            continue
        lines.append(f"  {label + ':':<{width}} {_words(value)}")
    for key in sorted(spec):
        value = spec[key]
        if key in shown or value in (None, "", [], {}):
            continue
        label = key.replace("_", " ").capitalize()
        lines.append(f"  {label + ':':<{width}} {_words(value)}")
    return lines


async def execute(tux: "CliTux") -> Optional[str]:
    """Print the spec of the agent this terminal talks to."""
    import httpx

    from ..runtime_auth import runtime_headers
    from ..tux import STYLE_MUTED, STYLE_PRIMARY

    url = f"{tux.server_url}/api/v1/configure/agents/{tux.agent_id}/spec"
    tux.console.print()
    try:
        async with httpx.AsyncClient(headers=runtime_headers()) as client:
            response = await client.get(url, timeout=10.0)
        response.raise_for_status()
        spec = response.json()
    except Exception as error:  # noqa: BLE001 - said, not raised
        tux.console.print(
            f"● The spec of {tux.agent_id} could not be read: {error}",
            style=STYLE_MUTED,
        )
        tux.console.print()
        return None
    if not isinstance(spec, dict):
        spec = {}
    tux.console.print(f"● {heading_of(spec, tux.agent_id)}", style=STYLE_PRIMARY)
    tux.console.print()
    for line in spec_lines(spec) or ["  The agent's spec says nothing more."]:
        tux.console.print(line, style=STYLE_MUTED, markup=False)
    tux.console.print()
    return None
