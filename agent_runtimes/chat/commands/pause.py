# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /pause - Pause this conversation's session, and leave.

The session is paused on its runtime: what its conversation holds is given
to its agent's memory first, when the agent has one, and its store says
``paused``. The prompt ends: on Datalayer the runtime runs on with its other
sessions (a session's pause is never its agent's: ``agent runtimes pause``
is); on this machine the server stops with the prompt. The session is
resumed with ``agent sessions resume <address>``, ``agent --resume
<address>``, or ``/resume <address>`` in a new prompt of its agent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional

from reactor.slash import CommandArgSpec

from .sessions_shared import (
    ask,
    confirmed,
    current_address,
    current_uid,
    leave_prompt,
)

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "pause"
ALIASES: list[str] = []
DESCRIPTION = (
    "Pause this session and leave (asks first): its conversation is kept, /resume "
    "goes on with it"
)
SHORTCUT = None
GROUP = "Sessions"
ARGS = (CommandArgSpec(name="--yes", description="Do not ask"),)

NOTHING_TO_PAUSE = (
    "Nothing to pause: this conversation has no message yet. `/sessions` lists "
    "your sessions, and `/sessions <n or address>` goes on with one."
)


def remembered_line(remembered: Dict[str, Any]) -> str:
    """What the pause gave the agent's memory, in a sentence; '' without memory."""
    if not remembered:
        return ""
    if remembered.get("refused"):
        return f"Its memory took nothing: {remembered['refused']}"
    saved = int(remembered.get("saved") or 0)
    if not saved:
        return "Its memory had the conversation already."
    return f"Its memory was given {saved} message{'s' if saved != 1 else ''} of the conversation."


def resume_line(tux: "CliTux", address: str, agent: str) -> str:
    """How the session is gone on with, in a sentence."""
    on_datalayer = bool(getattr(tux, "cloud_runtime", None))
    start = f"agent{'' if on_datalayer else ' --local'} -a {agent}"
    return (
        f"Resume it: `agent --resume` lists it; or `agent --resume {address}`; "
        f"or `{start}`, then `/resume {address}`."
    )


def web_line(tux: "CliTux") -> str:
    """Where it is on the web, when it is on Datalayer; '' on this machine."""
    from agent_runtimes.agent.paused import WEB_SESSIONS

    on_platform = bool(getattr(tux, "cloud_runtime", None))
    return f"On the web: {WEB_SESSIONS}, under Paused sessions." if on_platform else ""


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Pause the session this conversation is, say how to resume it, and end the prompt."""
    uid = current_uid(tux)
    if not uid:
        tux.console.print(NOTHING_TO_PAUSE, markup=False)
        return None
    if not await confirmed(
        tux,
        "pause",
        argv,
        f"Pause this session ({current_address(tux) or uid}) and leave? "
        "Its conversation is kept, and it can be resumed.",
        "Not paused.",
    ):
        return None
    try:
        paused = ask(tux, "POST", f"/{uid}/stop").json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return None
    address = str(paused.get("address") or current_address(tux) or uid)
    agent = str(paused.get("agent") or getattr(tux, "agent_id", ""))
    turns = int(paused.get("turns") or 0)
    tux.console.print(
        f"Paused {address} ({agent}, {turns} turn{'s' if turns != 1 else ''}, {paused.get('locality', 'local')}): "
        "its conversation is kept.",
        markup=False,
    )
    said = remembered_line(paused.get("remembered") or {})
    if said:
        tux.console.print(said, markup=False)
    tux.console.print(resume_line(tux, address, agent), markup=False)
    web = web_line(tux)
    if web:
        tux.console.print(web, markup=False)
    runtime = getattr(tux, "cloud_runtime", None)
    if runtime:
        # Its runtime runs on as the prompt ends, without asking: the
        # agent's other sessions are not this pause's.
        from agent_runtimes.agent.launch import session_paused

        session_paused(str(runtime))
    await leave_prompt(tux)
    return None
