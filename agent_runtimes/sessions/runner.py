# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The runner: a native agent answers a session's messages with nobody at the keyboard.

A native agent (Claude Code, Codex) connects to the Datalayer MCP server by
itself while its person has it open. The runner (``agent sessions attach
<address> --drive <client>``) is for the rest of the time: it waits on the
MCP server in the agent's place and starts one turn of the agent per
message, in a folder its sponsor named. It is a client of the MCP server and
nothing else: it calls the team tools, signed in with the machine's key
(`agent_runtimes.mcp.auth.runner_key`), and reaches no runtime.

`Runner` is the session's side of that loop, as
`agent_teams.mentions.drive.drive` asks it:

- `Runner.next_mention` holds one ``team_wait`` at a time (50 seconds, called
  again): the runner is present while it waits, and the call that ends with a
  message is the one that hands it over;
- `Runner.read` is ``team_read`` in session mode, where the agent reads what
  was said since its last turn; in team mode the message handed is all the
  agent is told, and nothing is read;
- `Runner.post` is one ``team_reply`` for the answer, which the server takes
  once whoever sends it twice.

**What a message costs.** One MCP session for the runner's life, one sign-in
per five minutes, and per message: the ``team_wait`` that hands it and one
``team_reply`` in team mode, one ``team_read`` more in session mode. Nothing
is asked of anybody between them: `Runner.counts` says what was called.

**When it stops.** A revoked or ended invite, or a sponsor who writes in the
session no more, is refused by the identity service at the next sign-in and
by the MCP server at the next call: the wait ends with that sentence
(`agent_teams.mentions.attach.AttachRefused`) and the runner stops. A server
that cannot be reached is tried again `RECONNECTS` times, each after a longer
wait, then said.

@module agent_runtimes.sessions.runner
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from agent_runtimes.mcp.auth.machine import MachineAuthError
from agent_runtimes.mcp.team_client import TeamRefusal, TeamUnreachable

__all__ = [
    "RECONNECTS",
    "RETRY_S",
    "SESSION_MODE",
    "WAIT_S",
    "Runner",
]

#: How long one ``team_wait`` is held: the most a plain call waits.
WAIT_S = 50

#: How many times in a row a wait that did not reach the server is tried again.
RECONNECTS = 3

#: The first wait before a wait is tried again, in seconds; each next one doubles.
RETRY_S = 2.0

#: The mode in which a member reads the whole session.
SESSION_MODE = "session"


def _stopped(sentence: str) -> Exception:
    """
    Make the refusal the driven loop stops on.

    Parameters
    ----------
    sentence : str
        Why the runner stops.

    Returns
    -------
    Exception
        `agent_teams.mentions.attach.AttachRefused`, which the loop reads.
    """
    from agent_teams.mentions.attach import AttachRefused  # noqa: PLC0415

    return AttachRefused(sentence)


class Runner:
    """
    One session's messages for one native agent, through the team tools.

    Parameters
    ----------
    client : Any
        The MCP session held (`agent_runtimes.mcp.team_client.TeamClient`):
        ``call(tool, again=…, **arguments)`` and ``close()``.
    address : str
        The session, ``<agent>:<session>``.
    agent_uid : str
        The native agent the runner starts.
    mode : str
        The session's mode, as the invite says it: ``team`` or ``session``.
    clock : Callable[[], float]
        The wall clock, epoch seconds.
    sleep : Callable[[float], Awaitable[None]]
        What waits before a wait is tried again (a test's stand-in).
    """

    def __init__(
        self,
        client: Any,
        address: str,
        agent_uid: str,
        *,
        mode: str,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self.address = address.upper()
        self.agent_uid = agent_uid.upper()
        self.mode = mode
        self._clock = clock
        self._sleep = sleep
        #: Why the runner stopped, ``""`` while it runs.
        self.stopped = ""
        #: The text of the message being answered: never said twice to the agent.
        self._handed = ""
        #: How many times each tool was called.
        self.counts: Dict[str, int] = {}

    async def _call(self, tool: str, /, *, again: bool = False, **said: Any) -> Any:
        self.counts[tool] = self.counts.get(tool, 0) + 1
        return await self._client.call(tool, again=again, session=self.address, **said)

    def _stop(self, sentence: str) -> Exception:
        self.stopped = sentence
        return _stopped(sentence)

    async def next_mention(
        self, timeout: Optional[float] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Wait for the next message for the agent, one ``team_wait`` at a time.

        Parameters
        ----------
        timeout : float, optional
            How long to wait in all, in seconds; None waits until a message
            comes or the runner stops.

        Returns
        -------
        dict or None
            The message as the driven loop reads one (``uid`` what its answer
            replies to, ``to``, ``text``, ``by``, ``session``, ``deadline``);
            None when none came in time.

        Raises
        ------
        agent_teams.mentions.attach.AttachRefused
            When the runner stops: its invite ended, its sponsor writes in
            the session no more, or the server was not reached.
        """
        until = None if timeout is None else self._clock() + timeout
        failures = 0
        while True:
            seconds = WAIT_S
            if until is not None:
                left = until - self._clock()
                if left <= 0:
                    return None
                seconds = max(1, min(WAIT_S, int(left)))
            try:
                answered = await self._call("team_wait", seconds=seconds)
            except TeamRefusal as refused:
                raise self._stop(refused.sentence) from None
            except MachineAuthError as refused:
                raise self._stop(str(refused)) from None
            except TeamUnreachable as unreached:
                failures += 1
                if failures > RECONNECTS:
                    raise self._stop(
                        f"The MCP server was not reached {failures} times in a row "
                        f"({unreached}): the runner stops. Start it again."
                    ) from None
                await self._sleep(RETRY_S * 2 ** (failures - 1))
                continue
            failures = 0
            message = (answered or {}).get("message")
            if not isinstance(message, dict) or not message.get("request_id"):
                continue
            self._handed = str(message.get("text") or "")
            due = self._clock() + float(message.get("answer_within_s") or 0)
            return {
                "uid": str(message["request_id"]),
                "to": self.agent_uid,
                "text": self._handed,
                "by": str(message.get("by") or ""),
                "session": str(message.get("session") or self.address),
                "deadline": datetime.fromtimestamp(due, timezone.utc).isoformat(),
            }

    async def read(self, since: Optional[str] = None) -> Dict[str, Any]:
        """
        Read what the agent has not seen of the session.

        In team mode the agent is told the message handed to it and nothing
        else: no call is made. In session mode, one ``team_read`` answers the
        session since the agent's last turn (the whole of it the first time),
        after the shared summary when there is one.

        Parameters
        ----------
        since : str, optional
            The cursor an earlier read answered, to read on from.

        Returns
        -------
        dict
            ``{"messages": [{id, author, content}], "last": cursor}``, oldest
            first, without the message being answered.

        Raises
        ------
        agent_teams.mentions.attach.AttachRefused
            When the server refuses the read, in its sentence.
        """
        if self.mode != SESSION_MODE:
            return {"messages": [], "last": since or ""}
        said: Dict[str, Any] = {}
        if since and since.isdigit():
            said["after"] = int(since)
        try:
            answered = await self._call("team_read", **said) or {}
        except (TeamRefusal, TeamUnreachable, MachineAuthError) as refused:
            raise _stopped(str(refused)) from None
        messages: List[Dict[str, Any]] = []
        summary = str(answered.get("summary") or "").strip()
        if summary:
            messages.append(
                {"id": "summary", "author": "Summary so far", "content": summary}
            )
        for message in answered.get("messages") or []:
            text = str(message.get("text") or "")
            if text == self._handed:
                continue
            messages.append(
                {
                    "id": str(message.get("request_id") or message.get("seq") or ""),
                    "author": "you"
                    if message.get("mine")
                    else str(message.get("by") or ""),
                    "content": text,
                }
            )
        cursor = answered.get("cursor")
        return {
            "messages": messages,
            "last": str(cursor) if cursor is not None else (since or ""),
        }

    async def post(self, text: str, reply_to: str = "") -> Dict[str, Any]:
        """
        Post the agent's answer to the message it was handed: one ``team_reply``.

        Parameters
        ----------
        text : str
            The answer.
        reply_to : str
            The message answered, as `next_mention` named it.

        Returns
        -------
        dict
            What the server answered: the post's ``message_id``, and ``late``.

        Raises
        ------
        agent_teams.mentions.attach.AttachRefused
            When the server refuses the answer, in its sentence.
        """
        try:
            answered = await self._call(
                "team_reply", again=True, request_id=reply_to, text=text
            )
        except (TeamRefusal, TeamUnreachable, MachineAuthError) as refused:
            raise _stopped(str(refused)) from None
        return dict(answered or {})

    async def aclose(self) -> None:
        """Close the MCP session held."""
        await self._client.close()
