# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /transfer - Move this session between this machine and
Datalayer, under the same session uid, and go on with it where it was sent.

From a prompt on this machine, ``/transfer`` (or ``/transfer cloud``)
launches a runtime of the same agentspec on Datalayer, imports the session's
conversation into the agent there and deletes it here; from a prompt on
Datalayer, ``/transfer`` (or ``/transfer local``) imports it into the local
agent's files on this machine. Either way the prompt ends and this process
becomes ``agent --resume <new address>``.
"""

from __future__ import annotations

import atexit
import os
import sys
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional

from reactor.slash import CommandArgSpec

from .pause import remembered_line
from .sessions_shared import (
    NOT_A_SESSION,
    ask,
    current_address,
    current_uid,
    session_of,
)

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "transfer"
ALIASES: list[str] = []
DESCRIPTION = (
    "Move this session to Datalayer, or from Datalayer to this machine: the same "
    "session uid, the conversation carried, and the prompt goes on with it there"
)
SHORTCUT = None
GROUP = "Sessions"
ARGS = (
    CommandArgSpec(
        name="to",
        description="cloud or local: the other place, when it is not said",
    ),
    CommandArgSpec(name="--yes", description="Do not ask before it is sent"),
)

#: What goes on with the session once the prompt has ended, for a test to read.
GO_ON: Dict[str, List[str]] = {}


def go_on_command(address: str) -> List[str]:
    """`agent --resume <address>`: the session resumed where it lives now."""
    return ["--resume", address]


def _go_on_at_exit(arguments: List[str]) -> None:
    """Once the prompt has ended — its server on this machine stopped, its
    runtime on Datalayer left running — this process becomes `agent --resume <address>`.
    """
    atexit.register(lambda: os.execvp(sys.argv[0], [sys.argv[0], *arguments]))


def _source(tux: "CliTux") -> Any:
    """The sessions of this prompt's agent on its runtime."""
    from agent_runtimes.sessions.places import RuntimePlace

    from .sessions_shared import signing_headers

    session = session_of(tux)
    return RuntimePlace(
        base=str(tux.server_url),
        agent_uid=session.agent_uid_known(),
        headers=signing_headers(tux),
        where="cloud" if getattr(tux, "cloud_runtime", None) else "local",
    )


def _agent_spec_id(tux: "CliTux") -> str:
    """The agentspec this prompt's agent runs, as the runtime says it."""
    import httpx

    from .sessions_shared import signing_headers

    response = httpx.get(
        f"{str(tux.server_url).rstrip('/')}/api/v1/runtime-agents",
        headers=signing_headers(tux),
        timeout=30.0,
    )
    for agent in (response.json() or {}).get("agents") or []:
        if agent.get("id") == getattr(tux, "agent_id", ""):
            return str(agent.get("agent_spec_id") or agent.get("id") or "")
    return str(getattr(tux, "agent_id", "") or "")


def _destination(tux: "CliTux", to: str, token: str) -> Any:
    """The place the session goes: the local agent's files, or a runtime
    launched on Datalayer for the same agentspec.
    """
    from agent_runtimes.agent.paused import ON_DATALAYER
    from agent_runtimes.agent.transfer import TransferRefused

    spec_id = _agent_spec_id(tux)
    if to != ON_DATALAYER:
        from agent_runtimes.sessions.agents import kept_agent_uid
        from agent_runtimes.sessions.places import LocalPlace

        return LocalPlace(kept_agent_uid(spec_id), agent_spec_id=spec_id)
    if not token:
        raise TransferRefused(
            "Not signed in: a session is transferred to Datalayer with your token (`datalayer sign in`)."
        )
    from agent_runtimes.agent.launch import CLOUD_AGENT_NAME, CloudRefused, launch_cloud
    from agent_runtimes.sessions.places import RuntimePlace
    from agent_runtimes.sessions.remote import AgentNotFound, agent_uid_at

    try:
        launched = launch_cloud(
            spec_id,
            status=lambda message: tux.console.print(f"[cyan]{message}[/cyan]"),
        )
        agent_uid = agent_uid_at(
            launched.server_url,
            CLOUD_AGENT_NAME,
            headers={"Authorization": f"Bearer {token}"},
        )
    except (CloudRefused, AgentNotFound) as refused:
        raise TransferRefused(str(refused)) from None
    return RuntimePlace(
        base=launched.server_url,
        agent_uid=agent_uid,
        headers={"Authorization": f"Bearer {token}"},
        where=ON_DATALAYER,
    )


async def execute(
    tux: "CliTux",
    argv: str = "",
    *,
    destination: Any = None,
    confirm: Optional[Callable[[str], Any]] = None,
    token: Optional[str] = None,
    go_on: Optional[Callable[[List[str]], None]] = None,
) -> Optional[str]:
    """Pause this session, move it to the other place under its session uid,
    end the prompt, and go on with it there.
    """
    from agent_runtimes.agent.paused import ON_DATALAYER, ON_THIS_MACHINE
    from agent_runtimes.agent.transfer import SAID, TransferRefused, transfer

    words = (argv or "").split()
    yes = "--yes" in words or "-y" in words
    named = [word for word in words if not word.startswith("-")]
    uid = current_uid(tux)
    if not uid:
        tux.console.print(NOT_A_SESSION, markup=False)
        return None
    here = ON_DATALAYER if getattr(tux, "cloud_runtime", None) else ON_THIS_MACHINE
    to = ON_THIS_MACHINE if here == ON_DATALAYER else ON_DATALAYER
    if named and named[0] != to:
        tux.console.print(
            f"This session is on {SAID[here]}: it is transferred to {SAID[to]} (`/transfer {to}`).",
            markup=False,
        )
        return None
    if token is None:
        from agent_runtimes.commands.sessions import _token

        token = _token()

    async def asked(question: str) -> bool:
        if yes:
            return True
        if confirm is not None:
            return bool(confirm(question))
        import questionary

        return bool(await questionary.confirm(question, default=False).ask_async())

    address = current_address(tux) or uid
    # Asked before anything is paused or sent: what leaves, in one sentence.
    if not await asked(
        f"Transfer this session ({address}) to {SAID[to]}? Its conversation, title, settings and rules "
        "are sent; the files it was given are named, their contents are not. It is paused first, keeps "
        "its session uid, and is deleted here."
    ):
        tux.console.print("Not transferred: nothing was sent.", markup=False)
        return None
    try:
        # Paused first: what runs is stopped, and the conversation is given
        # to the agent's memory when it has one.
        paused = ask(tux, "POST", f"/{uid}/stop").json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        return None
    said = remembered_line(paused.get("remembered") or {})
    if said:
        tux.console.print(said, markup=False)
    try:
        where = destination if destination is not None else _destination(tux, to, token)
        done = await transfer(uid, source=_source(tux), destination=where)
    except TransferRefused as refused:
        tux.console.print(f"[red]{refused}[/red]")
        tux.console.print(
            f"The session is paused where it was: `/resume {address}` goes on with it here.",
            markup=False,
        )
        return None
    tux.console.print(done.said, markup=False)
    tux.console.print(
        f"Going on with it on {SAID[to]}: `agent --resume {done.to_address}`.",
        markup=False,
    )
    runtime = getattr(tux, "cloud_runtime", None)
    if runtime:
        # Its runtime on Datalayer runs on as the prompt ends, without
        # asking, as after `/pause`: the agent's other sessions are not this
        # transfer's, and `agent runtimes pause` is the agent's own pause.
        from agent_runtimes.agent.launch import session_moved

        session_moved(str(runtime))
    client = getattr(tux, "_agui_client", None)
    if client is not None:
        await client.disconnect()
        tux._agui_client = None
    GO_ON["arguments"] = go_on_command(done.to_address)
    (go_on or _go_on_at_exit)(GO_ON["arguments"])
    tux.running = False
    return None
