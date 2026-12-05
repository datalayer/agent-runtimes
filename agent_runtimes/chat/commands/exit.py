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
            tux.console.print(session_paused_said(uid), markup=False)
    return None
