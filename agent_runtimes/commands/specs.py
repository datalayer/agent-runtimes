# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agent specs: `agent specs …`.

The catalogue of agent specs this package carries
(`agent_runtimes.specs.agents`, generated from agentspecs).

- ``agent specs list`` shows every agent spec as a table — its id, its name
  with its emoji, whether it is enabled, its description and its tags — the
  enabled first, then by name, and how many there are.
- ``agent specs search <words>`` shows the same table for the specs that say
  every word given (case does not matter), in their id, name, description,
  tags, tagline, domain, presentation, goal, skills or MCP servers; the words
  found are highlighted. Nothing found is said, and is not an error.

Both take ``--enabled-only`` and ``--json``.

Its lifecycle, from `agent_runtimes.commands.agentspecs`: ``validate``,
``init``, ``eject``, ``build``, ``package``, ``run``, ``deploy``, ``pull``,
``protocols``, ``push``, ``threads`` and ``feedback`` (was ``agent apps …``).

- ``agent specs default`` shows your default agentspec: the one ``agent``,
  ``agent serve`` and ``agents`` start when none is named, and says when it
  is the shipped one (``chat-agent``). ``agent specs default <id>`` sets it,
  checked against the catalogue. It is kept in ``~/.datalayer/agent.json``
  as ``{"default_agentspec": "<id>"}``.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Sequence

import typer
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

app = typer.Typer(
    name="specs",
    help=(
        "Agent specs: list the catalogue, search it, show and set your default; "
        "validate, build, run and deploy an agent spec."
    ),
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console()


@app.callback()
def specs_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


def catalogue(*, enabled_only: bool = False) -> List[Any]:
    """The agent specs, the enabled first, then by name."""
    from agent_runtimes.specs.agents import list_agentspecs

    specs = list_agentspecs()
    if enabled_only:
        specs = [spec for spec in specs if spec.enabled]
    return sorted(
        specs, key=lambda spec: (not spec.enabled, spec.name.lower(), spec.id)
    )


def searched_texts(spec: Any) -> Dict[str, str]:
    """The descriptive texts of a spec a search reads, by field."""
    return {
        "id": spec.id,
        "name": spec.name,
        "description": spec.description or "",
        "tags": " ".join(spec.tags),
        "tagline": spec.tagline or "",
        "domain": spec.domain or "",
        "presentation": spec.presentation or "",
        "goal": spec.goal or "",
        "skills": " ".join(spec.skills),
        "mcp_servers": " ".join(server.id for server in spec.mcp_servers),
    }


def matched_fields(spec: Any, words: Sequence[str]) -> List[str]:
    """The fields saying any of the words, when the spec says every one; else none."""
    texts = {field: text.lower() for field, text in searched_texts(spec).items()}
    lowered = [word.lower() for word in words if word.strip()]
    if not lowered:
        return []
    if not all(any(word in text for text in texts.values()) for word in lowered):
        return []
    return [
        field for field, text in texts.items() if any(word in text for word in lowered)
    ]


def search(words: Sequence[str], *, enabled_only: bool = False) -> List[Any]:
    """The specs saying every word, in the catalogue's order."""
    return [
        spec
        for spec in catalogue(enabled_only=enabled_only)
        if matched_fields(spec, words)
    ]


def spec_record(spec: Any, words: Sequence[str] = ()) -> Dict[str, Any]:
    """A spec as the JSON output shows it."""
    record: Dict[str, Any] = {
        "id": spec.id,
        "name": spec.name,
        "emoji": spec.emoji,
        "enabled": spec.enabled,
        "description": spec.description,
        "tags": list(spec.tags),
        "tagline": spec.tagline,
        "skills": list(spec.skills),
        "mcp_servers": [server.id for server in spec.mcp_servers],
    }
    if words:
        record["matched"] = matched_fields(spec, words)
    return record


def _cell(text: str, words: Sequence[str], style: str = "") -> Text:
    cell = Text(text, style=style)
    for word in words:
        if word.strip():
            cell.highlight_words([word], style="bold reverse", case_sensitive=False)
    return cell


def print_specs(specs: List[Any], words: Sequence[str] = ()) -> None:
    """The table of specs and their count."""
    table = Table(
        box=box.ROUNDED,
        header_style="bold cyan",
        border_style="blue",
        padding=(0, 1),
    )
    names = [f"{spec.emoji} {spec.name}" if spec.emoji else spec.name for spec in specs]
    tags = [", ".join(spec.tags) for spec in specs]
    # The id, the name and the mark whole, the tags wrapped at 24 columns, and
    # the description on one line, cut with an ellipsis to what is left of the
    # terminal's width (each column takes 3 more: its padding and a border).
    id_width = max([2] + [Text(spec.id).cell_len for spec in specs])
    name_width = max([4] + [Text(name).cell_len for name in names])
    tags_width = min(24, max([4] + [len(tag) for tag in tags]))
    used = id_width + name_width + 7 + tags_width + 5 * 3 + 1
    description_width = max(11, console.width - used)
    table.add_column("ID", style="green", no_wrap=True, width=id_width)
    table.add_column("Name", no_wrap=True, width=name_width)
    table.add_column("Enabled", justify="center", no_wrap=True, width=7)
    table.add_column(
        "Description",
        style="dim",
        no_wrap=True,
        overflow="ellipsis",
        width=description_width,
    )
    table.add_column("Tags", style="yellow", width=tags_width)
    for spec, name, tag in zip(specs, names, tags):
        table.add_row(
            _cell(spec.id, words),
            _cell(name, words, "bold"),
            Text("✓", style="green") if spec.enabled else Text("–", style="dim"),
            _cell(spec.description or "", words),
            _cell(tag, words),
        )
    console.print(table)
    enabled = sum(1 for spec in specs if spec.enabled)
    console.print(f"{len(specs)} agent spec(s), {enabled} enabled.", highlight=False)


EnabledOnly = typer.Option(
    False, "--enabled-only", help="Only the enabled agent specs."
)
AsJson = typer.Option(False, "--json", help="Print the agent specs as JSON.")


@app.command(name="list")
def specs_list(
    enabled_only: bool = EnabledOnly,
    as_json: bool = AsJson,
) -> None:
    """List every agent spec, the enabled first, then by name."""
    specs = catalogue(enabled_only=enabled_only)
    if as_json:
        typer.echo(
            json.dumps(
                [spec_record(spec) for spec in specs], indent=2, ensure_ascii=False
            )
        )
        return
    print_specs(specs)


@app.command(name="search")
def specs_search(
    words: List[str] = typer.Argument(
        ..., help="The words to find; a spec must say every one."
    ),
    enabled_only: bool = EnabledOnly,
    as_json: bool = AsJson,
) -> None:
    """Search the agent specs for every word given.

    A spec is shown when each word is found, whatever its case, in its id,
    name, description, tags, tagline, domain, presentation, goal, skills or
    MCP servers: `agent specs search odoo invoice` shows the specs that say
    both. They are listed as `agent specs list` lists them.
    """
    specs = search(words, enabled_only=enabled_only)
    if as_json:
        typer.echo(
            json.dumps(
                [spec_record(spec, words) for spec in specs],
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    if not specs:
        console.print(
            f"No agent spec says {' and '.join(repr(w) for w in words)}.",
            highlight=False,
        )
        return
    print_specs(specs, words)


@app.command(name="default")
def specs_default(
    spec_id: str = typer.Argument(
        "", help="The agentspec to make your default; without one, yours is shown."
    ),
) -> None:
    """Show your default agentspec, or set it.

    The default agentspec is what `agent`, `agent serve` and `agents` start
    when no agentspec is named; until you set one it is the shipped one,
    chat-agent. `agent specs default crawler` sets it, refused in a sentence
    when the catalogue has no such agent spec. It is kept in
    ~/.datalayer/agent.json.
    """
    from agent_runtimes.agent.launch import (
        PREFERENCES,
        SHIPPED_AGENTSPEC,
        default_agentspec,
        default_agentspec_is_set,
        set_default_agentspec,
    )

    wanted = spec_id.strip()
    if not wanted:
        current = default_agentspec()
        if default_agentspec_is_set():
            typer.echo(f"Your default agentspec is {current}.")
        else:
            typer.echo(
                f"Your default agentspec is {current}, the shipped one: "
                "`agent specs default <id>` sets another."
            )
        return
    known = {spec.id for spec in catalogue()}
    if wanted not in known:
        typer.echo(
            f"There is no agent spec {wanted} in the catalogue: "
            "`agent specs list` lists them. Your default is still "
            f"{default_agentspec()}.",
            err=True,
        )
        raise typer.Exit(1)
    try:
        set_default_agentspec(wanted)
    except OSError as error:
        typer.echo(
            f"Your default agentspec could not be kept in {PREFERENCES}: {error}",
            err=True,
        )
        raise typer.Exit(1)
    said = " (the shipped one)" if wanted == SHIPPED_AGENTSPEC else ""
    typer.echo(f"Your default agentspec is now {wanted}{said}.")


def _with_the_lifecycle() -> None:
    """`agent specs` takes the lifecycle commands (`validate`, `build`, `run`, …) beside its own."""
    from agent_runtimes.commands.agentspecs import app as lifecycle

    own = {command.name for command in app.registered_commands}
    app.registered_commands.extend(
        command for command in lifecycle.registered_commands if command.name not in own
    )


_with_the_lifecycle()
