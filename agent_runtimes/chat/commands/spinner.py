# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /spinner - the spinners, each by its name; /spinner <name> chooses one.

One spinner for every wait of the terminal (`chat.spinners`): ``pulse`` until
another is chosen, which is kept in ``~/.datalayer/settings.json`` for this
session and the next ones.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "spinner"
ALIASES: list[str] = []
DESCRIPTION = "Show the spinners; /spinner <name> uses one from now on"
SHORTCUT = None

#: How long the spinners play side by side.
SHOW_SECONDS = 3.0


def showcase(current: str):  # type: ignore[no-untyped-def]
    """Every spinner beside its name, the one in use marked."""
    from rich.console import Group

    from ..spinners import SPINNERS, Spin

    width = max(len(name) for name in SPINNERS)
    return Group(
        *(
            Spin(
                f"{name:<{width}}" + ("  (in use)" if name == current else ""),
                name=name,
            )
            for name in SPINNERS
        )
    )


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    from rich.live import Live

    from ..spinners import (
        FRAME_SECONDS,
        SETTINGS,
        SPINNERS,
        current_spinner,
        set_spinner,
    )
    from ..tux import STYLE_MUTED, STYLE_PRIMARY, STYLE_WARNING

    name = (argv or "").strip().lower()
    console = tux.console
    if name:
        if name not in SPINNERS:
            console.print(
                f"  There is no spinner {name!r}. One of: {', '.join(SPINNERS)}",
                style=STYLE_WARNING,
            )
            return None
        try:
            set_spinner(name)
        except OSError as refused:
            console.print(
                f"  Could not keep it in {SETTINGS}: {refused}", style=STYLE_WARNING
            )
            return None
        console.print(f"● Spinner: {name}", style=STYLE_PRIMARY)
        console.print(
            f"  Every wait spins it, in this session and the next ones (kept in {SETTINGS}).",
            style=STYLE_MUTED,
        )
        return None

    console.print()
    if console.is_terminal:
        with Live(
            showcase(current_spinner()),
            console=console,
            refresh_per_second=1 / FRAME_SECONDS,
        ):
            await asyncio.sleep(SHOW_SECONDS)
    else:
        console.print(showcase(current_spinner()))
    console.print()
    console.print(
        "  /spinner <name> uses one for every wait, in this session and the next ones.",
        style=STYLE_MUTED,
    )
    return None
