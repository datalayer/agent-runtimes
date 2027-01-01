# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /exit - Exit the agent-runtimes CLI assistant."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "exit"
ALIASES = ["quit", "q"]
DESCRIPTION = "Exit agent"
SHORTCUT = "escape q"


async def execute(tux: "CliTux") -> Optional[str]:
    """Exit the agent."""
    from ...agent.launch import leave_session, session_paused_said
    from ..banner import print_goodbye

    tux.running = False

    # Clean up AG-UI client
    if tux._agui_client is not None:
        await tux._agui_client.disconnect()
        tux._agui_client = None

    # The farewell first; then what becomes of the open session.
    print_goodbye(tux.console)
    # A session open as the prompt leaves is not lost: its runtime pauses it
    # as it stops, and it is listed, and resumed, from there. On a cloud
    # agent it is said with the question whether to stop it (`finish_cloud`).
    uid = getattr(getattr(tux, "session", None), "session_uid", None)
    if uid:
        cloud_runtime = getattr(tux, "cloud_runtime", None)
        if cloud_runtime:
            leave_session(cloud_runtime, uid)
        else:
            await keep_or_delete_local(tux, uid, session_paused_said(uid))
    return None


#: What a local agent's session is asked as the prompt leaves.
KEEP_QUESTION = "Keep this session, to resume it later?"


async def keep_or_delete_local(tux: "CliTux", uid: str, kept_said: str) -> None:
    """On this machine, as the prompt leaves: keep the session (paused, as
    /pause does, with how to resume it) or delete it. Nobody to ask: it is
    kept, and ``kept_said`` says how it is gone on with.
    """
    from ...agent.launch import _confirm, interactive
    from . import pause
    from .sessions_shared import ask

    if not interactive():
        tux.console.print(kept_said, markup=False)
        return
    if _confirm(KEEP_QUESTION, True) is not False:
        await pause.execute(tux, "--yes")
        return
    try:
        ask(tux, "DELETE", f"/{uid}")
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]Could not delete session {uid}: {refused}[/red]")
        return
    tux.console.print(f"Session {uid} deleted.", markup=False)
