# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The terminal's waiting indicator: a pulsing green dot, and what is waited on.

One animation for every wait, so they all look alike: the dot shown while an
answer is awaited from the model (``Pulse``), and the same dot beside each
step of a longer wait (``Activity``) — a runtime being launched, set up,
reached. A finished step is kept on screen with a check; the one under way
pulses.
"""

from __future__ import annotations

import time
from types import TracebackType
from typing import Optional

from rich.console import Console, ConsoleOptions, RenderResult
from rich.live import Live
from rich.text import Text

#: Glyph size and brightness, fading in and out. Kept on the bright end of the
#: palette so it stays visible on light themes.
PULSE_FRAMES: tuple[tuple[str, str], ...] = (
    ("·", "rgb(22,160,133)"),
    ("•", "rgb(26,188,156)"),
    ("●", "rgb(46,204,113)"),
    ("⬤", "bold rgb(46,204,113)"),
    ("●", "rgb(46,204,113)"),
    ("•", "rgb(26,188,156)"),
)
#: How long each frame shows.
FRAME_SECONDS = 0.12

STYLE_DONE = "rgb(46,204,113)"
STYLE_STEP = "bold"
STYLE_DONE_TEXT = "dim"
STYLE_FAILED = "bold red"


def pulse_frame(now: Optional[float] = None) -> Text:
    """The dot as it is at ``now`` (the monotonic clock by default)."""
    moment = time.monotonic() if now is None else now
    glyph, style = PULSE_FRAMES[int(moment / FRAME_SECONDS) % len(PULSE_FRAMES)]
    return Text(glyph, style=style)


class Pulse:
    """The dot alone, drawn at the frame of the moment it is rendered.

    Given to a ``Live`` that refreshes on its own, it animates with no loop of
    the caller's.
    """

    def __init__(self, message: str = "") -> None:
        self.message = message

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        line = pulse_frame()
        if self.message:
            line.append(f" {self.message}", style=STYLE_STEP)
        yield line


class Activity:
    """Steps of a wait, one line each: the current one pulsing, the finished ones checked.

    >>> with Activity() as activity:          # doctest: +SKIP
    ...     activity.step("Waiting for runtime r1…")
    ...     activity.step("Waiting for Datalayer to set it up…")

    ``note`` says a line between steps. Leaving the block checks the
    last step; leaving it on an exception marks it failed. Off a terminal the
    steps are printed as plain lines, unanimated.
    """

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()
        self._pulse = Pulse()
        self._live: Optional[Live] = None
        self._current: Optional[str] = None

    def _settle(self, mark: str, style: str) -> None:
        if self._current is None:
            return
        line = Text(mark, style=style)
        line.append(f" {self._current}", style=STYLE_DONE_TEXT)
        self.console.print(line)
        self._current = None

    def step(self, message: str) -> None:
        """Check the step under way, and pulse beside this one."""
        self._settle("✓", STYLE_DONE)
        self._current = message
        self._pulse_beside(message)

    def wait(self, message: str) -> None:
        """Pulse beside what is waited on, a line that leaves nothing once
        what follows is printed (`clear`, a step, a note): reading the
        credits, looking for the running agents.
        """
        self._settle("✓", STYLE_DONE)
        self._pulse_beside(message)

    def clear(self) -> None:
        """Stop the animation, leaving no line: before a question, which an
        animation redrawing the line would garble, or before what was waited for
        is printed. A step under way is checked by the next one.
        """
        if self._live is not None:
            self._live.stop()
            self._live = None

    def _pulse_beside(self, message: str) -> None:
        if not self.console.is_terminal:
            return
        self._pulse.message = message
        if self._live is None:
            self._live = Live(
                self._pulse,
                console=self.console,
                refresh_per_second=1 / FRAME_SECONDS,
                transient=True,
            )
            self._live.start()

    def note(self, message: str, style: str = "dim") -> None:
        """A line said between steps: the animation stops until the next step.

        Stopped because what follows a note may be a question (an environment,
        the minutes), which an animation redrawing the line would garble. The
        step under way is left unmarked: the note says how it went.
        """
        if self._live is not None:
            self._live.stop()
            self._live = None
        self._settle("·", STYLE_DONE_TEXT)
        self.console.print(message, style=style)

    def stop(self, failed: bool = False) -> None:
        """End the animation: the last step checked, or marked failed."""
        if self._live is not None:
            self._live.stop()
            self._live = None
        if failed:
            self._settle("✗", STYLE_FAILED)
        else:
            self._settle("✓", STYLE_DONE)

    def __enter__(self) -> "Activity":
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        self.stop(failed=exc_type is not None)


__all__ = ["Activity", "PULSE_FRAMES", "Pulse", "pulse_frame"]
