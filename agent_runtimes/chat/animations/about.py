# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""About/logo animation for Agent TUX."""

import asyncio
import sys
import time

from rich.console import Console, Group
from rich.live import Live
from rich.markup import escape
from rich.style import Style
from rich.text import Text

from ..banner import agent_heading
from .utils import check_escape_pressed, raw_terminal

# Primary accent color (matches tux.py)
STYLE_PRIMARY = Style(color="rgb(26,188,156)")


def _about_panel(content: Text) -> Group:
    """Compose the about page: the mark and its text, no box around; the title is in the text."""
    return Group(content)


def about_tagline() -> str:
    """The about page's text: what Agent Runtimes is, a blank line, its name and version, then its address."""
    title = escape(agent_heading())
    return (
        "[bold white]AI agents for teams[/bold white]\n"
        "[dim]Work with your team in the same agent session with a policy[/dim]\n"
        "\n"
        f"[bold rgb(26,188,156)]{title}[/bold rgb(26,188,156)]\n"
        "[dim]─────────────────────────────────────────────[/dim]\n"
        "[link=https://datalayer.ai][cyan]https://datalayer.ai[/cyan][/link]"
    )


async def about_animation(console: Console) -> None:
    """Display About Datalayer animation with walking logo.

    Args:
        console: Rich Console instance for output.
    """
    # Simple Datalayer logo animation frames with tagline
    tagline = about_tagline()
    frames = [
        # Frame 1
        Text.from_markup(f"""
[cyan]▄▄▄▄▄▄[/cyan]
[cyan]▄▄▄▄▄▄[/cyan]
[cyan]▄▄▄▄▄▄[/cyan]
[cyan]▀    ▀[/cyan]

{tagline}
"""),
        # Frame 2
        Text.from_markup(f"""
[green]▄▄[/green][cyan]▄▄▄▄[/cyan]
[green]▄▄▄[/green][cyan]▄▄▄[/cyan]
[green]▄▄▄▄[/green][cyan]▄▄[/cyan]
[green]▀[/green]    [cyan]▀[/cyan]

{tagline}
"""),
        # Frame 3
        Text.from_markup(f"""
[bright_green]▄▄[/bright_green][green]▄▄▄▄[/green]
[bright_green]▄▄▄[/bright_green][green]▄▄▄[/green]
[bright_green]▄▄▄▄[/bright_green][green]▄▄[/green]
[bright_green]▀[/bright_green]    [green]▀[/green]

{tagline}
"""),
        # Frame 4 - pulse
        Text.from_markup(f"""
[bold bright_green]▄▄[/bold bright_green][bright_green]▄▄▄▄[/bright_green]
[bold bright_green]▄▄▄[/bold bright_green][bright_green]▄▄▄[/bright_green]
[bold bright_green]▄▄▄▄[/bold bright_green][bright_green]▄▄[/bright_green]
[bold bright_green]▀[/bold bright_green]    [bright_green]▀[/bright_green]

{tagline}
"""),
        # Frame 5
        Text.from_markup(f"""
[bright_green]▄▄[/bright_green][green]▄▄▄▄[/green]
[bright_green]▄▄▄[/bright_green][green]▄▄▄[/green]
[bright_green]▄▄▄▄[/bright_green][green]▄▄[/green]
[bright_green]▀[/bright_green]    [green]▀[/green]

{tagline}
"""),
        # Frame 6
        Text.from_markup(f"""
[green]▄▄[/green][cyan]▄▄▄▄[/cyan]
[green]▄▄▄[/green][cyan]▄▄▄[/cyan]
[green]▄▄▄▄[/green][cyan]▄▄[/cyan]
[green]▀[/green]    [cyan]▀[/cyan]

{tagline}
"""),
    ]

    # Each frame opens with one blank line: that is the only space above the mark.

    def _initial_static_panel() -> Group:
        initial = Text.from_markup(f"""
[rgb(46,204,113)]▄▄[/rgb(46,204,113)][rgb(22,160,133)]▄▄▄▄[/rgb(22,160,133)]
[rgb(46,204,113)]▄▄▄[/rgb(46,204,113)][rgb(22,160,133)]▄▄▄[/rgb(22,160,133)]
[rgb(46,204,113)]▄▄▄▄[/rgb(46,204,113)][rgb(22,160,133)]▄▄[/rgb(22,160,133)]
[rgb(46,204,113)]▀[/rgb(46,204,113)][rgb(22,160,133)]    ▀[/rgb(22,160,133)]

{tagline}
""")
        return _about_panel(initial)

    escaped = False

    if not (console.is_terminal and sys.stdin.isatty()):
        # A pipe or a file: nothing moves, the page is printed once.
        console.print(_initial_static_panel())
        console.print()
        return

    try:
        with (
            raw_terminal(),
            Live(console=console, refresh_per_second=8, transient=True) as live,
        ):
            # Phase 1: Blinking for 2 seconds
            start_time = time.time()
            duration = 2.0

            while time.time() - start_time < duration:
                if check_escape_pressed():
                    escaped = True
                    break
                for frame in frames:
                    if check_escape_pressed():
                        escaped = True
                        break
                    if time.time() - start_time >= duration:
                        break
                    live.update(_about_panel(frame))
                    await asyncio.sleep(0.15)
                if escaped:
                    break

            # Phase 2: Walking animation - logo moves right
            # Each step: feet move, then layer 3, then layer 2, then layer 1
            # Logo layers (from top to bottom):
            # Line 1: ▄▄▄▄▄▄
            # Line 2: ▄▄▄▄▄▄
            # Line 3: ▄▄▄▄▄▄
            # Line 4: ▀    ▀  (feet)

            base_offset = 0  # Starting offset (spaces before logo)

            if not escaped:
                for step in range(22):  # 22 steps to the right
                    if check_escape_pressed():
                        escaped = True
                        break
                    offset = base_offset + step

                    # Sub-frame 1: Feet move first
                    frame = Text.from_markup(f"""
{" " * offset}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * offset}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * offset}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▀    ▀[/bright_green]

{tagline}
""")
                    live.update(_about_panel(frame))
                    await asyncio.sleep(0.08)

                    if check_escape_pressed():
                        escaped = True
                        break

                    # Sub-frame 2: Layer 3 moves
                    frame = Text.from_markup(f"""
{" " * offset}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * offset}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▀    ▀[/bright_green]

{tagline}
""")
                    live.update(_about_panel(frame))
                    await asyncio.sleep(0.08)

                    if check_escape_pressed():
                        escaped = True
                        break

                    # Sub-frame 3: Layer 2 moves
                    frame = Text.from_markup(f"""
{" " * offset}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▀    ▀[/bright_green]

{tagline}
""")
                    live.update(_about_panel(frame))
                    await asyncio.sleep(0.08)

                    if check_escape_pressed():
                        escaped = True
                        break

                    # Sub-frame 4: Layer 1 (top) moves - logo fully shifted
                    frame = Text.from_markup(f"""
{" " * (offset + 1)}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▄▄▄▄▄▄[/bright_green]
{" " * (offset + 1)}[bright_green]▀    ▀[/bright_green]

{tagline}
""")
                    live.update(_about_panel(frame))
                    await asyncio.sleep(0.08)

            # Phase 3: Blinking for 2 seconds at final position
            final_offset = base_offset + 22
            start_time = time.time()
            duration = 2.0

            # Create frames at the final position
            final_frames = [
                Text.from_markup(f"""
{" " * final_offset}[cyan]▄▄▄▄▄▄[/cyan]
{" " * final_offset}[cyan]▄▄▄▄▄▄[/cyan]
{" " * final_offset}[cyan]▄▄▄▄▄▄[/cyan]
{" " * final_offset}[cyan]▀    ▀[/cyan]

{tagline}
"""),
                Text.from_markup(f"""
{" " * final_offset}[green]▄▄[/green][cyan]▄▄▄▄[/cyan]
{" " * final_offset}[green]▄▄▄[/green][cyan]▄▄▄[/cyan]
{" " * final_offset}[green]▄▄▄▄[/green][cyan]▄▄[/cyan]
{" " * final_offset}[green]▀[/green]    [cyan]▀[/cyan]

{tagline}
"""),
                Text.from_markup(f"""
{" " * final_offset}[bright_green]▄▄[/bright_green][green]▄▄▄▄[/green]
{" " * final_offset}[bright_green]▄▄▄[/bright_green][green]▄▄▄[/green]
{" " * final_offset}[bright_green]▄▄▄▄[/bright_green][green]▄▄[/green]
{" " * final_offset}[bright_green]▀[/bright_green]    [green]▀[/green]

{tagline}
"""),
                Text.from_markup(f"""
{" " * final_offset}[bold bright_green]▄▄[/bold bright_green][bright_green]▄▄▄▄[/bright_green]
{" " * final_offset}[bold bright_green]▄▄▄[/bold bright_green][bright_green]▄▄▄[/bright_green]
{" " * final_offset}[bold bright_green]▄▄▄▄[/bold bright_green][bright_green]▄▄[/bright_green]
{" " * final_offset}[bold bright_green]▀[/bold bright_green]    [bright_green]▀[/bright_green]

{tagline}
"""),
                Text.from_markup(f"""
{" " * final_offset}[bright_green]▄▄[/bright_green][green]▄▄▄▄[/green]
{" " * final_offset}[bright_green]▄▄▄[/bright_green][green]▄▄▄[/green]
{" " * final_offset}[bright_green]▄▄▄▄[/bright_green][green]▄▄[/green]
{" " * final_offset}[bright_green]▀[/bright_green]    [green]▀[/green]

{tagline}
"""),
                Text.from_markup(f"""
{" " * final_offset}[green]▄▄[/green][cyan]▄▄▄▄[/cyan]
{" " * final_offset}[green]▄▄▄[/green][cyan]▄▄▄[/cyan]
{" " * final_offset}[green]▄▄▄▄[/green][cyan]▄▄[/cyan]
{" " * final_offset}[green]▀[/green]    [cyan]▀[/cyan]

{tagline}
"""),
            ]

            if not escaped:
                while time.time() - start_time < duration:
                    if check_escape_pressed():
                        escaped = True
                        break
                    for frame in final_frames:
                        if check_escape_pressed():
                            escaped = True
                            break
                        if time.time() - start_time >= duration:
                            break
                        live.update(_about_panel(frame))
                        await asyncio.sleep(0.15)
                    if escaped:
                        break

    except KeyboardInterrupt:
        pass

    console.print(_initial_static_panel())
    console.print()
