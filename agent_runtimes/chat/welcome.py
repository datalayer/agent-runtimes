# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The welcome panel, drawn before anything heavy is imported.

`agent` imports pydantic-ai, the transports, the Datalayer client and every
command group before it can run a command: seconds. The welcome panel needs
none of that — rich, the key on this machine and the name of whoever it is —
so `agent` draws it first (``agent_runtimes.main``), then imports the rest.

Nothing here calls the network before the panel is drawn: the name is the one
remembered from the last start (``~/.datalayer/agent-runtimes/welcome.json``,
for the key it was looked up with), looked up again after the panel for the
next start. Without a remembered name the start draws the panel the long way
(``CliTux.show_welcome``), which looks it up, as it always did.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Optional

#: Whether the panel was drawn in this process, here or by ``CliTux``.
drawn = False

#: The pulse under the panel while the command line is imported (`wait_under`),
#: stopped by whatever prints next (`stop_waiting`).
_waiting: Any = None

#: The environment variables a Datalayer key is read from, in the client's
#: order (``agent_runtimes.agent.launch.KEY_ENVIRONMENT``).
KEY_ENVIRONMENT = (
    "DATALAYER_API_KEY",
    "TEST_DATALAYER_API_KEY",
    "DATALAYER_EXTERNAL_TOKEN",
)

#: The IAM a sign-in is kept for when neither the environment nor
#: ``~/.datalayer/url.json`` names one (datalayer_core's default).
DEFAULT_IAM_URL = "https://core1.datalayer.run"


def remembered_path() -> Path:
    """Where the name greeted at the last start is kept."""
    return Path.home() / ".datalayer" / "agent-runtimes" / "welcome.json"


def iam_url() -> str:
    """The IAM the client signs in with, as ``DatalayerURLs.from_environment``
    resolves it: the environment, ``~/.datalayer/url.json``, the default.
    Read without importing datalayer_core (a second, with pydantic-ai).
    """
    named = os.environ.get("DATALAYER_IAM_URL")
    if not named:
        try:
            config = json.loads(
                (Path.home() / ".datalayer" / "url.json").read_text(encoding="utf-8")
            )
            named = config.get("iam_url") if isinstance(config, dict) else None
        except Exception:  # noqa: BLE001 - no config: the default
            named = None
    return str(named or DEFAULT_IAM_URL).rstrip("/")


def key() -> Optional[str]:
    """The key the Datalayer client would use, as it finds it: the
    environment, then the one kept by `datalayer sign in`. Nothing is called.
    """
    for name in KEY_ENVIRONMENT:
        if os.environ.get(name):
            return os.environ[name]
    try:
        import keyring

        return keyring.get_password(iam_url(), "access_token") or None
    except Exception:  # noqa: BLE001 - no keyring: not signed in
        return None


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def remembered_name(token: str) -> Optional[str]:
    """The name greeted at the last start, when it was looked up with this key."""
    try:
        kept = json.loads(remembered_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - nothing remembered
        return None
    if not isinstance(kept, dict) or kept.get("key") != _fingerprint(token):
        return None
    name = kept.get("name")
    return name if isinstance(name, str) and name.strip() else None


def remember_name(token: str, name: str) -> None:
    """Keep the name for the next start; a file that cannot be written is let go."""
    try:
        path = remembered_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"key": _fingerprint(token), "name": name}), encoding="utf-8"
        )
    except Exception:  # noqa: BLE001 - the next start looks it up again
        pass


def look_up_name(timeout: float = 1.5) -> Optional[str]:
    """The signed-in person's display name, asked of IAM, time-bounded."""
    import concurrent.futures

    def _lookup() -> Optional[str]:
        try:
            from datalayer_core.client.client import DatalayerClient
            from datalayer_core.utils.handles import format_display_name

            profile = DatalayerClient()._get_profile()
            if not isinstance(profile, dict):
                return None
            user = profile.get("profile")
            if not isinstance(user, dict):
                user = profile
            name = format_display_name(
                user.get("first_name_t") or user.get("first_name"),
                user.get("last_name_t") or user.get("last_name"),
                user.get("handle_s") or user.get("handle"),
            )
            return name if name and name != "unknown" else None
        except Exception:
            return None

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        return executor.submit(_lookup).result(timeout=timeout)
    except Exception:
        return None
    finally:
        executor.shutdown(wait=False)


def refresh_name_later(token: str) -> None:
    """Look the name up again behind the start, for the next one."""

    def refresh() -> None:
        name = look_up_name(timeout=10.0)
        if name:
            remember_name(token, name)

    threading.Thread(target=refresh, daemon=True, name="welcome-name").start()


def welcome_lines(signed_in: bool, display_name: str) -> list[str]:
    """Who the terminal greets: signed out, a sign-in to run agents on
    Datalayer (this machine's alone run until then); signed in, by name.
    """
    if not signed_in:
        return [
            "Welcome!",
            "Run `datalayer sign in` to authenticate;",
            "until then, agents run on this machine.",
        ]
    return [f"Welcome back {display_name}!"]


def short_cwd() -> str:
    """The working directory, under ``~`` when it is in the home folder."""
    cwd = Path.cwd()
    try:
        return f"~/{cwd.relative_to(Path.home())}"
    except ValueError:
        return str(cwd)


def truncate_middle(text: str, max_len: int) -> str:
    """Truncate ``text`` to ``max_len`` chars, keeping both ends."""
    if max_len <= 1 or len(text) <= max_len:
        return text
    keep = max_len - 1  # room for the ellipsis
    head = (keep + 1) // 2
    tail = keep - head
    return f"{text[:head]}…{text[-tail:]}" if tail else f"{text[:keep]}…"


def draw(console: Any, lines: list[str], cwd: str) -> None:
    """Draw the welcome panel: the mark, the greeting, the tips, the folder."""
    from rich.box import ROUNDED
    from rich.cells import cell_len
    from rich.columns import Columns
    from rich.console import Group
    from rich.panel import Panel
    from rich.style import Style
    from rich.text import Text

    from .banner import (
        DATALAYER_MARK,
        DATALAYER_MARK_STAND_IN,
        agent_heading,
        drawn_cells,
    )

    primary = Style(color="rgb(26,188,156)")
    secondary = Style(color="rgb(22,160,133)")
    accent = Style(color="rgb(46,204,113)")
    muted = Style(color="rgb(89,89,92)")
    white = Style(color="white")

    # ASCII art logo - Datalayer inspired (3 horizontal bars + feet).
    logo = Text()
    logo.append("   ▄▄", style=accent)
    logo.append("▄▄▄▄\n", style=secondary)
    logo.append("   ▄▄▄", style=accent)
    logo.append("▄▄▄\n", style=secondary)
    logo.append("   ▄▄▄▄", style=accent)
    logo.append("▄▄\n", style=secondary)
    logo.append("   ▀", style=accent)
    logo.append("    ▀\n", style=secondary)

    left_content = Text()
    left_content.append(logo)
    left_content.append("\n", style=muted)
    for line in lines:
        left_content.append(f"  {line}\n", style=white)
    left_content.append("\n", style=muted)
    left_content.append("  ", style=muted)
    left_content.append(
        "https://datalayer.ai\n",
        style=Style(
            color="rgb(26,188,156)", underline=True, link="https://datalayer.ai"
        ),
    )

    right_content = Text()
    right_content.append("Tips for getting started\n", style=white)
    right_content.append("Type ", style=muted)
    right_content.append("/", style=primary)
    right_content.append(" to see all commands\n", style=muted)
    right_content.append("─" * 40 + "\n", style=muted)
    right_content.append("\n", style=muted)

    tips = (
        ("/context", "View context usage"),
        ("/status", "Check connection status"),
        ("/clear", "Start fresh conversation"),
        ("/exit", "Exit from agent"),
    )
    for index, (command, description) in enumerate(tips):
        right_content.append(f"{command:<9}", style=primary)
        last = index == len(tips) - 1
        right_content.append(
            f"- {description}" if last else f"- {description}\n", style=muted
        )

    inner_panel_height = 11
    left_panel = Panel(
        left_content, border_style=secondary, width=40, height=inner_panel_height
    )
    right_panel = Panel(
        right_content, border_style=secondary, width=50, height=inner_panel_height
    )
    footer = Text(" Always-on AI Agents for your Business", style=muted)

    # The mark is measured as this terminal draws it: where the tables say
    # two cells and the terminal draws one, the line is laid out with a
    # one-cell stand-in and the mark put back, so the corner is in line.
    stands_in = drawn_cells(DATALAYER_MARK) != cell_len(DATALAYER_MARK)
    mark = DATALAYER_MARK_STAND_IN if stands_in else DATALAYER_MARK
    # The title is the box's first line, not its border's.
    heading = Text(f" {agent_heading(mark, by=True)}", style=primary + Style(bold=True))

    main_panel = Panel(
        Group(
            heading,
            Columns([left_panel, right_panel], equal=False, expand=True),
            footer,
        ),
        border_style=primary,
        box=ROUNDED,
    )

    if stands_in and console.is_terminal:
        with console.capture() as captured:
            console.print(main_panel)
        console.file.write(
            captured.get().replace(DATALAYER_MARK_STAND_IN, DATALAYER_MARK, 1)
        )
        console.file.flush()
    else:
        console.print(main_panel)
    # The working directory, full-width beneath the box, truncated (keeping
    # both ends) only if it overflows the terminal.
    console.print(f" {truncate_middle(cwd, max(10, console.width - 2))}", style=muted)
    console.print()


def wait_under(console: Any) -> None:
    """Pulse under the panel while the command line is imported: the pulse
    of every wait (`chat.activity`), on a terminal only, gone without a line.
    """
    global _waiting
    if not console.is_terminal or _waiting is not None:
        return
    import atexit

    from rich.live import Live

    from .activity import FRAME_SECONDS, Pulse

    _waiting = Live(
        Pulse("Starting…"),
        console=console,
        refresh_per_second=1 / FRAME_SECONDS,
        transient=True,
    )
    _waiting.start()
    atexit.register(stop_waiting)


def stop_waiting() -> None:
    """Stop the pulse under the panel, if it runs; before anything is printed."""
    global _waiting
    if _waiting is not None:
        waiting, _waiting = _waiting, None
        waiting.stop()


def draw_first() -> bool:
    """Draw the panel now, before the heavy imports, when nothing has to be
    asked of the network for it; say whether it was drawn.
    """
    global drawn
    token = key()
    name: Optional[str] = None
    if token:
        name = remembered_name(token)
        if name is None:
            # Never greeted with this key: the long way looks the name up.
            return False
    from rich.console import Console

    console = Console()
    draw(console, welcome_lines(bool(token), name or getpass.getuser()), short_cwd())
    drawn = True
    wait_under(console)
    if token:
        refresh_name_later(token)
    return True
