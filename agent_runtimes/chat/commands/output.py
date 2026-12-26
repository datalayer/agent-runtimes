# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /output - how the answers are written; /output <format> switches.

``markdown`` (drawn: tables, lists, code, the tools' displays), ``plain`` (the
text as it comes), ``json`` (each turn as one JSON object) or ``yaml`` (the
same object as YAML), as ``agent --output`` says it at the start
(`chat.output`). An unknown name is refused in a sentence.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

from ..output import OUTPUT_FORMATS, output_format

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "output"
ALIASES: list[str] = []
DESCRIPTION = (
    "Show how the answers are written; /output <markdown|plain|json|yaml> switches"
)
SHORTCUT = None
ARGS = (
    CommandArgSpec(
        name="format",
        description="markdown, plain, json or yaml",
        choices=OUTPUT_FORMATS,
    ),
)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    from ..tux import STYLE_MUTED, STYLE_PRIMARY

    asked = (argv or "").strip()
    if not asked:
        tux.console.print(f"● Output: {tux.output}", style=STYLE_PRIMARY)
        tux.console.print(
            f"  /output <format> switches: {', '.join(OUTPUT_FORMATS)}.",
            style=STYLE_MUTED,
        )
        return None
    try:
        tux.output = output_format(asked)
    except ValueError as refused:
        tux._failed(str(refused))
        return None
    tux.console.print(f"● Output: {tux.output}", style=STYLE_PRIMARY)
    return None
