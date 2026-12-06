# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The steps of a longer wait: a runtime being launched, set up, reached.

A finished step is kept on screen with a check; the one under way spins
(`spinners.BLOCKS`, the spinner of every wait at the start).
"""

from __future__ import annotations

from types import TracebackType
from typing import Optional

from rich.console import Console
from rich.live import Live
from rich.text import Text

from .spinners import BLOCKS, FRAME_SECONDS, Spin

STYLE_DONE = "rgb(46,204,113)"
STYLE_STEP = "bold"
STYLE_DONE_TEXT = "dim"
STYLE_FAILED = "bold red"


class Activity:
    """Steps of a wait, one line each: the current one spinning, the finished ones checked.

    >>> with Activity() as activity:          # doctest: +SKIP
    ...     activity.step("Waiting for runtime r1…")
    ...     activity.step("Waiting for Datalayer to set it up…")

    ``note`` says a line between steps. Leaving the block checks the
    last step; leaving it on an exception marks it failed. Off a terminal the
    steps are printed as plain lines, unanimated.
    """

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()
        self._spin = Spin(BLOCKS)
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
        """Check the step under way, and spin beside this one."""
        self._settle("✓", STYLE_DONE)
        self._current = message
        self._spin_beside(message)

    def wait(self, message: str) -> None:
        """Spin beside what is waited on, a line that leaves nothing once
        what follows is printed (`clear`, a step, a note): reading the
        credits, looking for the running agents.
        """
        self._settle("✓", STYLE_DONE)
        self._spin_beside(message)

    def clear(self) -> None:
        """Stop the animation, leaving no line: before a question, which an
        animation redrawing the line would garble, or before what was waited for
        is printed. A step under way is checked by the next one.
        """
        if self._live is not None:
            self._live.stop()
            self._live = None

    def _spin_beside(self, message: str) -> None:
        if not self.console.is_terminal:
            return
        self._spin.message = message
        if self._live is None:
            self._live = Live(
                self._spin,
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


__all__ = ["Activity"]
