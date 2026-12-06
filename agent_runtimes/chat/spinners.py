# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The terminal's spinners, each by its name.

``blocks``
    A block turning through the four corners of its cell: every wait at the
    start (starting, reading the credits and the sessions, looking for the
    running agents, a runtime launched and set up) and at the exit.
``pulse``
    A green dot fading in and out: the wait for the model's answer.
``dots``, ``circle``, ``bounce``, ``growing``
    The thread-drawn spinner's other looks (`cli.Spinner`), for the commands
    that ask for them by name.

A spinner is drawn by rich (`Spin`, `spinning`) or by a thread writing to the
terminal (`cli.Spinner`); both read their frames here, so a name looks the
same wherever it is used.
"""

from __future__ import annotations

import time
from typing import Optional

from rich.console import Console, ConsoleOptions, RenderResult
from rich.live import Live
from rich.text import Text

GREEN = "rgb(46,204,113)"

BLOCKS = "blocks"
PULSE = "pulse"
DOTS = "dots"
CIRCLE = "circle"
BOUNCE = "bounce"
GROWING = "growing"

#: Each spinner's frames: a glyph and its style. Kept on the bright end of the
#: palette so they stay visible on light themes.
SPINNERS: dict[str, tuple[tuple[str, str], ...]] = {
    BLOCKS: tuple((glyph, GREEN) for glyph in "▖▘▝▗"),
    PULSE: (
        ("·", "rgb(22,160,133)"),
        ("•", "rgb(26,188,156)"),
        ("●", GREEN),
        ("⬤", f"bold {GREEN}"),
        ("●", GREEN),
        ("•", "rgb(26,188,156)"),
    ),
    DOTS: tuple((glyph, GREEN) for glyph in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"),
    CIRCLE: tuple((glyph, GREEN) for glyph in "◐◓◑◒"),
    BOUNCE: tuple((glyph, GREEN) for glyph in "⠁⠂⠄⡀⢀⠠⠐⠈"),
    GROWING: tuple((glyph, GREEN) for glyph in "○◔◑◕●◕◑◔"),
}

#: How long each frame shows.
FRAME_SECONDS = 0.12

STYLE_MESSAGE = "bold"


def glyphs(name: str) -> tuple[str, ...]:
    """The spinner's glyphs, unstyled: for the thread-drawn spinner."""
    return tuple(glyph for glyph, _ in SPINNERS[name])


def spinner_frame(name: str, now: Optional[float] = None) -> Text:
    """The spinner as it is at ``now`` (the monotonic clock by default)."""
    frames = SPINNERS[name]
    moment = time.monotonic() if now is None else now
    glyph, style = frames[int(moment / FRAME_SECONDS) % len(frames)]
    return Text(glyph, style=style)


class Spin:
    """The spinner and what is waited on, drawn at the frame of the moment.

    Given to a ``Live`` that refreshes on its own, it animates with no loop of
    the caller's.
    """

    def __init__(self, name: str, message: str = "") -> None:
        SPINNERS[name]  # an unknown name fails here, not at the first frame
        self.name = name
        self.message = message

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        line = spinner_frame(self.name)
        if self.message:
            line.append(f" {self.message}", style=STYLE_MESSAGE)
        yield line


def spinning(name: str, message: str = "", console: Optional[Console] = None) -> Live:
    """The spinner beside ``message`` while the block it opens runs, gone after.

    Animated on a terminal only: away from one it says nothing.
    """
    return Live(
        Spin(name, message),
        console=console or Console(),
        refresh_per_second=1 / FRAME_SECONDS,
        transient=True,
    )


__all__ = [
    "BLOCKS",
    "BOUNCE",
    "CIRCLE",
    "DOTS",
    "FRAME_SECONDS",
    "GROWING",
    "PULSE",
    "SPINNERS",
    "Spin",
    "glyphs",
    "spinner_frame",
    "spinning",
]
