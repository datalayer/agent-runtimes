# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The terminal's spinners, each by its name, and the one it uses.

One spinner for every wait, so they all look alike: starting, reading the
credits and the sessions, looking for the running agents, a runtime launched
and set up, the model's answer, the exit. ``pulse`` (a green dot fading in and
out) unless another was chosen with ``/spinner <name>``, which is kept in
``~/.datalayer/settings.json`` for this session and the next ones.

A spinner is drawn by rich (`Spin`, `spinning`) or by a thread writing to the
terminal (`cli.Spinner`); both read their frames here.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Optional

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

#: The spinner used until another is chosen.
DEFAULT_SPINNER = PULSE

#: The terminal's settings, beside the other files kept for Datalayer.
SETTINGS = Path.home() / ".datalayer" / "settings.json"
#: The key of the chosen spinner in `SETTINGS`.
SPINNER_KEY = "spinner"

#: How long each frame shows.
FRAME_SECONDS = 0.12

STYLE_MESSAGE = "bold"


def _read_settings(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object.")
    return data


def chosen_spinner(settings: Optional[Path] = None) -> str:
    """The spinner kept in the settings, else `DEFAULT_SPINNER`.

    A name the terminal does not know fails, naming the file to correct.
    """
    path = settings or SETTINGS
    name = _read_settings(path).get(SPINNER_KEY) or DEFAULT_SPINNER
    if name not in SPINNERS:
        raise ValueError(
            f"{path} names the spinner {name!r}; one of: {', '.join(SPINNERS)}."
        )
    return name


_current: Optional[str] = None


def current_spinner() -> str:
    """The spinner every wait of this session draws: read once, then as set."""
    global _current
    if _current is None:
        _current = chosen_spinner()
    return _current


def set_spinner(name: str, settings: Optional[Path] = None) -> None:
    """Use ``name`` from now on, and keep it for the next sessions.

    An unknown name raises ``KeyError``; an ``OSError`` writing the settings
    is the caller's to say.
    """
    global _current
    SPINNERS[name]
    path = settings or SETTINGS
    data = {**_read_settings(path), SPINNER_KEY: name}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    _current = name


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

    The session's spinner (`current_spinner`), read as each frame is drawn, so
    one chosen while it spins takes over; ``name`` draws that one instead
    (``/spinner`` showing them all). Given to a ``Live`` that refreshes on its
    own, it animates with no loop of the caller's.
    """

    def __init__(self, message: str = "", name: Optional[str] = None) -> None:
        if name is not None:
            SPINNERS[name]  # an unknown name fails here, not at the first frame
        self.name = name
        self.message = message

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        line = spinner_frame(self.name or current_spinner())
        if self.message:
            line.append(f" {self.message}", style=STYLE_MESSAGE)
        yield line


def spinning(message: str = "", console: Optional[Console] = None) -> Live:
    """The session's spinner beside ``message`` while the block it opens runs, gone after.

    Animated on a terminal only: away from one it says nothing.
    """
    return Live(
        Spin(message),
        console=console or Console(),
        refresh_per_second=1 / FRAME_SECONDS,
        transient=True,
    )


__all__ = [
    "BLOCKS",
    "BOUNCE",
    "CIRCLE",
    "DEFAULT_SPINNER",
    "DOTS",
    "FRAME_SECONDS",
    "GROWING",
    "PULSE",
    "SETTINGS",
    "SPINNERS",
    "Spin",
    "chosen_spinner",
    "current_spinner",
    "glyphs",
    "set_spinner",
    "spinner_frame",
    "spinning",
]
