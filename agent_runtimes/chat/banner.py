# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agent terminal's colours, wordmark and goodbye."""

from typing import Any

# ANSI color codes - Datalayer brand colors
# Using True Color (24-bit) for precise color matching
#
# Brand color reference (from BRAND_MANUAL.md):
# - Green brand #16A085 (dark) - Brand accent, icons, dividers, headings
# - Green accent #1ABC9C (medium) - Icons, charts, highlights on dark surfaces
# - Green text #117A65 - Accessible green for text & buttons (AA+ on white)
# - Green bright #2ECC71 (light) - Highlights and glow on dark backgrounds
# - Green tint #E9F7F1 - Soft background for success / callouts
# - Gray #59595C - Supporting text, hints, metadata (AA on white)
# - Black #000000 - Primary text
# - White #FFFFFF - Primary app background
#
# For dark terminal backgrounds, use brighter greens (#1ABC9C, #2ECC71) for visibility
GREEN_DARK = "\033[38;2;22;160;133m"  # 0x16A085 - Green brand
GREEN_MEDIUM = "\033[38;2;26;188;156m"  # 0x1ABC9C - Green accent
GREEN_LIGHT = "\033[38;2;46;204;113m"  # 0x2ECC71 - Green bright
GREEN_TEXT = "\033[38;2;17;122;101m"  # 0x117A65 - Accessible green text
RED = "\033[38;2;231;76;60m"  # 0xE74C3C - Error / missing
GRAY = "\033[38;2;89;89;92m"  # 0x59595C - Secondary text
WHITE = "\033[38;2;255;255;255m"  # 0xFFFFFF - Primary text (dark mode)

# Basic ANSI codes
BLUE = "\033[0;34m"
CYAN = "\033[0;36m"
GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
MAGENTA = "\033[0;35m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"

# Goodbye shown on exit. A single, inviting line. The ☰ mark (three stacked
# bars) is the Datalayer logo. Keep this centralized and render it everywhere
# via ``print_goodbye`` so the message stays consistent.
GOODBYE_URL = "https://datalayer.ai"

#: The wordmark the terminal writes: the library's name, Agent Runtimes; one
#: string so the welcome and the about screen cannot drift apart.
AGENT_WORDMARK = "Agent Runtimes"
#: What the goodbye line wishes, for a line that reads as a sentence.
AGENT_WORDMARK_VERB = "GOING"
#: The version the terminal shows: the library's own, so it cannot drift from
#: what is installed. (`agent_runtimes.__init__` does not import this package,
#: so reading it here is no cycle.)
AGENT_VERSION = __import__("agent_runtimes").__version__


def agent_heading(mark: str = "\u2630", by: bool = False) -> str:
    """The first line inside the welcome and the about box, never in its border:
    ``☰ Agent Runtimes 1.13.26``, with ``by Datalayer`` on the welcome.
    """
    return f"{mark} {AGENT_WORDMARK} {AGENT_VERSION}" + (" by Datalayer" if by else "")


#: Datalayer's mark, before the wordmark in the prompt's header.
DATALAYER_MARK = "\u2630"
#: A glyph every terminal draws in one cell, standing for the mark while a
#: line holding it is measured.
DATALAYER_MARK_STAND_IN = "\u2261"

_drawn_cells: dict[str, int] = {}


def drawn_cells(glyph: str) -> int:
    """How many cells this terminal draws a glyph in, asked of the terminal itself.

    Terminals disagree with the Unicode tables on a few glyphs (the mark is
    wide in the tables and drawn in one cell by most terminals), and a box's
    corner is out of line by the difference. The glyph is written, the
    cursor's column asked for and the line erased. Away from a terminal, or
    when it does not answer in time, the answer is one cell.
    """
    if glyph in _drawn_cells:
        return _drawn_cells[glyph]
    cells = 1
    try:
        import os
        import re
        import select
        import sys
        import termios
        import tty

        if sys.stdin.isatty() and sys.stdout.isatty():
            fd = sys.stdin.fileno()
            kept = termios.tcgetattr(fd)
            try:
                tty.setcbreak(fd)
                sys.stdout.write(f"\r{glyph}\x1b[6n")
                sys.stdout.flush()
                answer = ""
                while select.select([fd], [], [], 0.2)[0]:
                    answer += os.read(fd, 32).decode(errors="replace")
                    if answer.endswith("R"):
                        break
                found = re.search(r"\x1b\[\d+;(\d+)R", answer)
                if found:
                    cells = max(1, int(found.group(1)) - 1)
            finally:
                sys.stdout.write("\r\x1b[2K")
                sys.stdout.flush()
                termios.tcsetattr(fd, termios.TCSADRAIN, kept)
    except Exception:  # noqa: BLE001 - no terminal to ask: one cell
        cells = 1
    _drawn_cells[glyph] = cells
    return cells


def mark_to_lay_out() -> str:
    """The mark a box is laid out with: the mark, or its one-cell stand-in.

    Where the tables say two cells and this terminal draws the mark in one, a
    box laid out with the mark ends a cell short of its right border; laid out
    with the stand-in and drawn with the mark (`WithMark`), its corner is in
    line. Asked of the terminal before any live display takes the screen.
    """
    from rich.cells import cell_len

    if drawn_cells(DATALAYER_MARK) != cell_len(DATALAYER_MARK):
        return DATALAYER_MARK_STAND_IN
    return DATALAYER_MARK


class WithMark:
    """A renderable laid out with the stand-in, drawn with the mark in a terminal.

    The welcome and the about box both: the lines are measured and padded as
    laid out, then the first stand-in is written as the mark it stands for.
    The mark goes out as a control segment, which rich counts as no cell:
    counted as the tables say (two), rich would crop the line's right border
    to fit the width. Away from a terminal too (a file, a pipe), where rich
    writes a control segment only when it carries a style: it is given one.
    """

    def __init__(self, renderable: object) -> None:
        self.renderable = renderable

    def __rich_console__(self, console, options):  # type: ignore[no-untyped-def]
        from rich.segment import ControlType, Segment
        from rich.style import Style

        swapped = False
        for segment in console.render(self.renderable, options):
            if not swapped and DATALAYER_MARK_STAND_IN in segment.text:
                before, _, after = segment.text.partition(DATALAYER_MARK_STAND_IN)
                if before:
                    yield Segment(before, segment.style)
                # Written as it is; its control code is never sent (rich writes a control segment's text).
                yield Segment(
                    DATALAYER_MARK,
                    segment.style or Style(bold=False),
                    [(ControlType.BELL,)],
                )
                if after:
                    yield Segment(after, segment.style)
                swapped = True
                continue
            yield segment


#: Which way the tokens went: up to the server, back down from it.
TOKENS_UP = "\u25b2"
TOKENS_DOWN = "\u25bc"
GOODBYE_MESSAGE = (
    f"Keep {AGENT_WORDMARK_VERB} — Your agents stay warm. See you at ☰ Datalayer"
)


def _osc8_link(url: str, label: str | None = None) -> str:
    """Return an OSC-8 terminal hyperlink for raw ANSI output."""
    return f"\033]8;;{url}\033\\{label or url}\033]8;;\033\\"


def format_goodbye() -> str:
    """Return the one-line, colorized goodbye for raw ANSI terminals."""
    return f"{GREEN_LIGHT}{GOODBYE_MESSAGE} {GRAY}· {_osc8_link(GOODBYE_URL)}{RESET}"


def print_goodbye(console: Any = None) -> None:
    """Print the centralized goodbye message on a single line.

    Renders through a Rich ``Console`` when one is provided, otherwise falls
    back to a plain ``print`` with an OSC-8 hyperlink. A blank line is added
    above and below for breathing room.
    """
    if console is not None:
        console.print()
        console.print(
            f"[#2ECC71]{GOODBYE_MESSAGE}[/#2ECC71] "
            f"[#59595C]· [link={GOODBYE_URL}]{GOODBYE_URL}[/link][/#59595C]"
        )
        console.print()
    else:
        print(f"\n{format_goodbye()}\n")
