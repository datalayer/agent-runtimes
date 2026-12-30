# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Slash command: /resume <address> - Go on with a session here, its conversation loaded."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Optional

from reactor.slash import CommandArgSpec

from .sessions_shared import ask, load_conversation, session_of

if TYPE_CHECKING:
    from ..tux import CliTux

NAME = "resume"
ALIASES: list[str] = []
DESCRIPTION = "Resume a paused session here, by its number in /sessions or its address"
SHORTCUT = None
GROUP = "Sessions"
ARGS = (
    CommandArgSpec(
        name="address",
        description="The session's number in /sessions, or its address <agent>:<session>",
    ),
)


async def execute(tux: "CliTux", argv: str = "") -> Optional[str]:
    """Resume the session, replaying its conversation, and make it this conversation's."""
    from agent_runtimes.sessions.addresses import NotAnAddress, parse_address

    named = (argv or "").strip().split()
    if not named:
        tux.console.print("  /resume <n or address>")
        return None
    session = session_of(tux)
    given = named[0]
    # Its number in the last `/sessions`, as well as its address.
    listed = (
        list(session.extras.get("listed_sessions") or []) if session is not None else []
    )
    if given.isdigit() and len(given) < 8:
        if not 1 <= int(given) <= len(listed):
            said = (
                f"There is no session {given} in the last /sessions: list them first, "
                "or give the session's address."
            )
            tux.console.print(said, markup=False)
            # Lines run after it (`agent --prompt`) would start afresh: stopped.
            tux.last_error = said
            return None
        given = listed[int(given) - 1]
    uid = given
    if ":" in given:
        try:
            address = parse_address(given)
        except NotAnAddress as wrong:
            tux.console.print(f"[red]{wrong}[/red]")
            tux.last_error = str(wrong)
            return None
        uid = address.session_uid
        mine = ""
        if session is not None:
            try:
                mine = session.agent_uid_known()
            except Exception:  # noqa: BLE001 - said below by the runtime, if it refuses
                mine = ""
        if mine and address.agent_uid != mine.upper():
            said = (
                f"Session {given} is another agent's ({address.agent_uid}); this prompt's agent is {mine}. "
                f"Start `agent --connect {given}` if it is open, `agent --resume {given}` if paused: "
                "its agent is reached there."
            )
            tux.console.print(said, markup=False)
            tux.last_error = said
            return None
    try:
        described = ask(tux, "GET", f"/{uid}").json()
        # A paused session is resumed; an open one — left by `/sessions <n>`
        # as it was — is simply gone on with.
        resumed = described.get("state") == "paused" or not described.get("held")
        replay = ask(tux, "POST", f"/{uid}/resume", json={}).text if resumed else ""
        thread = ask(tux, "GET", f"/{uid}/messages").json()
    except (RuntimeError, OSError) as refused:
        tux.console.print(f"[red]{refused}[/red]")
        tux.last_error = str(refused)
        return None
    replayed = sum(1 for m in thread.get("messages") or [] if m.get("role") == "user")
    for block in replay.split("\n\n"):
        data = "".join(
            line[len("data:") :].strip()
            for line in block.splitlines()
            if line.startswith("data:")
        )
        if not data:
            continue
        try:
            event = json.loads(data)
        except ValueError:
            continue
        if event.get("type") == "MESSAGES_SNAPSHOT":
            replayed = sum(
                1 for m in event.get("messages") or [] if m.get("role") == "user"
            )
    if session is not None:
        session.session_uid = uid
        session.conversation_id = uid
        session.agent_uid = str(described.get("agent_uid") or session.agent_uid)
        if described.get("agent"):
            session.agent_id = str(described["agent"])
    cloud_runtime = getattr(tux, "cloud_runtime", None)
    if cloud_runtime:
        # Said with `agent --connect <agent-ulid>:<session-ulid>` if the
        # runtime is left running, even with no message sent after it.
        from agent_runtimes.agent.launch import session_open

        session_open(cloud_runtime, uid)
    agent = (
        described.get("agent")
        or described.get("agent_spec_id")
        or getattr(tux, "agent_id", "")
    )
    # The prompt goes on with it: its next message is the session's next
    # turn, sent with the conversation so far.
    await load_conversation(tux, uid, thread.get("messages") or [])
    tux.console.print(
        f"{'Resumed' if resumed else 'Connected'} "
        f"{described.get('address') or uid} ({agent}, {described.get('locality', 'local')}): "
        f"{replayed} turn{'s' if replayed != 1 else ''} replayed. "
        "Your next message goes on with it; /pause, /swap and the /sessions family act on it.",
        markup=False,
    )
    return None
