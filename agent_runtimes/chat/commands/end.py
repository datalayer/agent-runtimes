# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /end - end this session for good, and leave.

Nobody posts in it again: its conversation is kept read only and the invites
into it are revoked, as ``agent sessions end <address>`` does. Asked before it
is done. Its agent runs on with its other sessions.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

from .sessions_shared import confirmed, current_address, current_uid, leave_prompt

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "end"
ALIASES: list[str] = []
DESCRIPTION = (
    "End this session for good and leave (asks first): its conversation is kept, "
    "read only"
)
SHORTCUT = None
GROUP = "Sessions"
ARGS = (CommandArgSpec(name="--yes", description="Do not ask"),)

NOTHING_TO_END = "Nothing to end: this conversation has no message yet."
ON_THIS_MACHINE = (
    "A session on this machine is not ended: /pause keeps it to resume later, "
    "`/sessions rm` deletes it."
)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """End the session this conversation is, once confirmed, and end the prompt."""
    from agent_runtimes.commands.sessions import SessionsRefused, _token, end_session

    if not current_uid(tux):
        tux.console.print(NOTHING_TO_END, markup=False)
        return None
    runtime = getattr(tux, "cloud_runtime", None)
    if not runtime:
        tux.console.print(ON_THIS_MACHINE, markup=False)
        return None
    address = current_address(tux)
    if not await confirmed(
        tux,
        "end",
        argv,
        f"End this session ({address}) for good? Nobody posts in it again; "
        "its conversation is kept.",
        "Not ended.",
    ):
        return None
    try:
        said = await asyncio.to_thread(end_session, address, _token())
    except SessionsRefused as refused:
        tux.console.print(f"[red]{refused}[/red]")
        tux.last_error = str(refused)
        return None
    tux.console.print(said, markup=False)
    from agent_runtimes.agent.launch import session_ended

    session_ended(str(runtime))
    await leave_prompt(tux)
    return None
