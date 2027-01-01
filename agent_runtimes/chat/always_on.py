# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The chat with a deployed agent, in a new session of the person's.

A deployed agent's runtime also runs the agent every runtime starts with
(``default``), so the prompt is never attached to the runtime itself: it reaches
the deployed agent, by its ULID, and the session it opens is the deployment's.
The prompt is the one of every other agent: colors, slash commands, approvals.
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

#: What a new session is asked: Enter alone leaves it unnamed.
NAME_QUESTION = "Name of the new session (Enter for none):"


def ask_session_name() -> str:
    """The name of a session about to be opened, asked at the terminal;
    ``""`` for none, and where nobody is there to answer.
    """
    from agent_runtimes.agent.launch import _text, interactive

    from .session_commands import SessionCommandRefused, checked_name

    if not interactive():
        return ""

    def valid(said: str) -> Any:
        try:
            checked_name(said)
        except SessionCommandRefused as refused:
            return str(refused)
        return True

    return checked_name(_text(NAME_QUESTION, "", valid) or "")


@dataclass(frozen=True)
class Opened:
    """A session opened on a deployed agent, and where its turns are sent."""

    agent_id: str
    """The agent's id on its runtime."""
    session_uid: str
    address: str


async def open_session(place: Any, name: str) -> Opened:
    """Open the person's session on the agent: its id and the session are asked at once."""
    listed, opened = await asyncio.gather(
        place._read("/api/v1/runtime-agents"), place.open(name=name)
    )
    agents: Sequence[Mapping[str, Any]] = (
        (listed.json() or {}).get("agents") or [] if listed.status_code < 300 else []
    )
    agent_id = next(
        (
            str(agent.get("id") or "")
            for agent in agents
            if str(agent.get("agent_uid") or "").upper() == place.agent_uid.upper()
        ),
        str(opened.get("agent") or ""),
    )
    uid = str(opened.get("session_uid") or opened.get("uid") or "")
    return Opened(
        agent_id=agent_id,
        session_uid=uid,
        address=str(opened.get("address") or f"{place.agent_uid}:{uid}"),
    )


async def _delete(place: Any, opened: Opened, token: str) -> None:
    """Delete the session for good: on Datalayer with the person's token, as
    `agent sessions rm` does (the runtime's own delete ends it, and the platform
    keeps an ended one); on its runtime for one reached with no token, a
    visitor's, which the platform never held.
    """
    from agent_runtimes.agent.cloud_sessions import delete_session

    if token:
        await delete_session(token, opened.address)
    else:
        await place.delete(opened.session_uid)


async def leave(place: Any, opened: Opened, now: str = "", *, token: str = "") -> str:
    """What becomes of the session as the prompt ends: one nobody wrote in is
    deleted (it was opened by this prompt, and holds nothing); any other is
    left as it is. The sentence that says so, ``""`` for one that is no longer
    open (paused or ended from the prompt, which said it).

    ``now`` is the session the prompt is on as it ends, when it went to another
    (`/sessions`): that one is left as it is and said. ``token`` is the
    person's, which deletes their session on Datalayer.
    """
    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused
    from agent_runtimes.sessions.refused import SessionsRefused

    switched = bool(now) and now != opened.session_uid
    try:
        session = await place.get(opened.session_uid)
        held = session.get("state") == "open"
        if held and session.get("turns") == 0:
            await _delete(place, opened, token)
            if not switched:
                return "Nothing was said: the session is not kept."
        if not held and not switched:
            return ""
    except CloudSessionsRefused as refused:
        return f"Session {opened.address} was not deleted: {refused}"
    except SessionsRefused as refused:
        if refused.status == 404 and not switched:
            return ""
        if refused.status != 404:
            return f"Session {opened.address} could not be read: {refused.reason}"
    from agent_runtimes.agent.launch import command_line

    address = f"{place.agent_uid}:{now}" if switched else opened.address
    connect = f"agent --connect {address}"
    return "\n".join(
        [
            "The agent keeps running, and the session stays open.",
            command_line(connect, "Reconnect to this session"),
            command_line(
                f"agent --connect {place.agent_uid}", "Create a new session on it"
            ),
        ]
    )


def chat(
    place: Any,
    *,
    agent_name: str,
    token: str,
    runtime_uid: str = "",
    prompts: Sequence[str] = (),
    name: Optional[str] = None,
    output: Optional[str] = None,
) -> int:
    """Open a session on the deployed agent and chat in it, through a relay
    that carries the person's token; the exit code.

    ``name`` is asked when it is not given; ``prompts`` are run in order and
    ask nothing, as ``agent --prompt``. ``runtime_uid`` is the runtime the
    agent is on, when the caller may know it: its approvals are read with it.
    """
    from agent_runtimes.agent.launch import Relay, session_left
    from agent_runtimes.agent.session import session_agui_url

    from .tux import CliTux, run_tux

    if name is None:
        name = "" if prompts else ask_session_name()
    opened = asyncio.run(open_session(place, name))
    relay = Relay(target=place.base, token=token).start()
    url = session_agui_url(relay.url, opened.agent_id)
    told: dict[str, Any] = {
        "agent_id": opened.agent_id,
        "where": f"{agent_name} on Datalayer",
        # An agent shared with the person does not say its runtime: what
        # waits on an approval is then matched by the agent and the session.
        "cloud_runtime": runtime_uid or place.agent_uid,
        "output": output,
    }
    try:
        if prompts:
            from .cli import _run_lines

            tux = CliTux(url, relay.url, **told)
            return asyncio.run(
                _run_lines(tux, [f"/resume {opened.session_uid}", *prompts])
            )
        asyncio.run(
            run_tux(
                url,
                relay.url,
                startup_message=f"{agent_name} is always on, on Datalayer",
                resume=opened.session_uid,
                **told,
            )
        )
        return 0
    finally:
        now, gone = session_left(told["cloud_runtime"])
        said = asyncio.run(leave(place, opened, now, token=token))
        relay.stop()
        # One the prompt paused or ended: it said so itself.
        if said and not gone:
            print(said, file=sys.stderr)
