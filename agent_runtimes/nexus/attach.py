# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The bridge between a session and a coding agent on its sponsor's machine.

``agent sessions attach <code>`` runs it for Claude Code, Codex or VS Code
(`nexus.attach_tools` speaks MCP to them over stdio). It holds the
session's ui socket with the attached token (`sessions.said.listen`, what
``agent sessions join`` reads), and:

- keeps each mention handed to its agent (the ``nexus_mention`` op whose
  ``to`` is its uid), once, until it is answered or its deadline passes;
- hands the next one to whoever waits (`next_mention`): the coding agent's
  ``session_wait`` tool, ``agent sessions wait`` (a hook) through a local
  socket (`serve_waits`), or the channel push of Claude Code;
- reads the session from a cursor (`read`) and posts in it (`post`), the
  answer to a mention replying to it, once.

Nothing polls: mentions are pushed on the socket and waiters are woken. The
attached token lives `ATTACHED_TOKEN_S`; the bridge renews it with the
sponsor's own credential a minute before it ends and connects again. An
invite revoked, expired or removed stops the bridge, its reason said.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional, Set, cast

from agent_runtimes.nexus.contract import MENTION_OP, AttachedMention
from agent_runtimes.nexus.invites import Grant

__all__ = [
    "AttachRefused",
    "Bridge",
    "RECONNECTS",
    "RENEW_EARLY_S",
    "WAIT_MAX_S",
    "ask_waits",
    "waits_dir",
    "waits_path",
]

logger = logging.getLogger(__name__)

#: How long before its end the attached token is renewed, in seconds.
RENEW_EARLY_S = 60.0

#: The longest one wait answers in (a coding agent's tool call times out at 60 s).
WAIT_MAX_S = 50.0

#: How many times in a row a closed socket is connected again.
RECONNECTS = 3

#: The close codes of a token the runtime refuses: once more after a renewal, then stop.
REFUSED_CODES = (4401, 4403)


class AttachRefused(RuntimeError):
    """The runtime refused the attached agent, or the bridge stopped: in a sentence.

    Parameters
    ----------
    said : str
        The sentence.
    status : int
        The status the runtime answered, ``0`` for none.
    """

    def __init__(self, said: str, status: int = 0) -> None:
        super().__init__(said)
        self.status = status


def _deadline_of(mention: AttachedMention) -> float:
    """When a mention's answer is due, epoch seconds; never for a deadline unsaid."""
    try:
        return datetime.fromisoformat(str(mention.get("deadline") or "")).timestamp()
    except ValueError:
        return float("inf")


class Bridge:
    """
    One attached agent in one session, on its sponsor's machine.

    Parameters
    ----------
    base : str
        The address of the runtime that holds the session.
    grant : Grant
        The attached token, and what it is for.
    renew : callable
        ``await renew(invite_uid) -> Grant``: a new token, asked with the sponsor's credential.
    http : httpx.AsyncClient, optional
        The client the runtime is called with (a test's).
    connect : callable, optional
        The socket's ``connect`` (a test's).
    clock : callable
        The wall clock, epoch seconds.
    """

    def __init__(
        self,
        base: str,
        grant: Grant,
        renew: Callable[[str], Awaitable[Grant]],
        *,
        http: Optional[Any] = None,
        connect: Optional[Callable[..., Any]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.base = base.rstrip("/")
        self.grant = grant
        self._renew = renew
        self._http = http
        self._connect = connect
        self._clock = clock
        agent, _, session = grant.address.partition(":")
        self.session_uid = session
        self.url = f"{self.base}/api/v1/agents/{agent}/sessions/{session}"
        #: The mentions handed and not yet taken by a waiter, oldest first.
        self.waiting: Deque[AttachedMention] = deque()
        #: Every mention heard, by uid: one is kept once.
        self.known: Set[str] = set()
        #: The mentions answered here.
        self.answered: Set[str] = set()
        #: The id of the last message read (`read`): the next read starts after it.
        self.cursor = ""
        #: Why the bridge stopped, ``""`` while it runs.
        self.stopped = ""
        #: Told of each mention as it comes (the channel push).
        self.pushers: List[Callable[[AttachedMention], Awaitable[None]]] = []
        self._arrived = asyncio.Event()

    @property
    def agent_uid(self) -> str:
        """The attached agent's ULID."""
        return str(self.grant.agent["uid"]).upper()

    @property
    def address(self) -> str:
        """The session's address."""
        return self.grant.address

    # --- mentions --------------------------------------------------------------------------

    def heard(self, mention: Any) -> bool:
        """
        Keep a mention the socket told, when it is this agent's, new and not late.

        Parameters
        ----------
        mention : dict
            The op's `AttachedMention`.

        Returns
        -------
        bool
            Whether it was kept.
        """
        if not isinstance(mention, dict):
            return False
        kept = cast(AttachedMention, mention)
        uid = str(kept.get("uid") or "")
        if (
            not uid
            or str(kept.get("to") or "").upper() != self.agent_uid
            or uid in self.known
            or _deadline_of(kept) <= self._clock()
        ):
            return False
        self.known.add(uid)
        self.waiting.append(kept)
        self._arrived.set()
        for push in self.pushers:
            asyncio.ensure_future(push(kept))
        return True

    def _drop_late(self) -> None:
        """Let go of the mentions whose deadline passed, or answered already."""
        now = self._clock()
        self.waiting = deque(
            one
            for one in self.waiting
            if _deadline_of(one) > now and one["uid"] not in self.answered
        )

    async def next_mention(
        self, timeout: Optional[float] = WAIT_MAX_S
    ) -> Optional[AttachedMention]:
        """
        The next mention not yet taken, as soon as there is one.

        Parameters
        ----------
        timeout : float or None
            How long to wait, in seconds; ``None`` for as long as the bridge runs.

        Returns
        -------
        AttachedMention or None
            The mention, taken; ``None`` when none came in time.
        """
        loop = asyncio.get_running_loop()
        end = None if timeout is None else loop.time() + max(0.0, timeout)
        while True:
            if self.stopped:
                raise AttachRefused(self.stopped)
            self._drop_late()
            if self.waiting:
                return self.waiting.popleft()
            self._arrived.clear()
            if end is None:
                await self._arrived.wait()
                continue
            left = end - loop.time()
            if left <= 0:
                return None
            try:
                await asyncio.wait_for(self._arrived.wait(), left)
            except asyncio.TimeoutError:
                return None

    def drain(self) -> List[AttachedMention]:
        """
        Every mention not yet taken, taken now, without waiting.

        Returns
        -------
        list of AttachedMention
            Oldest first.
        """
        self._drop_late()
        taken = list(self.waiting)
        self.waiting.clear()
        return taken

    # --- the runtime ----------------------------------------------------------------------

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """One call to the session's routes with the attached token."""
        import httpx

        headers = {"Authorization": f"Bearer {self.grant.token}"}
        if self._http is None:
            # One client for the bridge's life: its connection is kept, no
            # handshake per read or post.
            self._http = httpx.AsyncClient(timeout=30.0)
        try:
            return await self._http.request(
                method, f"{self.url}{path}", headers=headers, **kwargs
            )
        except httpx.HTTPError as error:
            raise AttachRefused(
                f"The session's runtime did not answer: {error}"
            ) from None

    @staticmethod
    def _refusal(response: Any) -> AttachRefused:
        try:
            detail = (response.json() or {}).get("detail")
        except ValueError:
            detail = None
        return AttachRefused(
            str(detail or f"The runtime answered {response.status_code}.")[:300],
            response.status_code,
        )

    async def read(self, since: Optional[str] = None) -> Dict[str, Any]:
        """
        What was said in the session after a message, bounded by the runtime.

        Parameters
        ----------
        since : str or None
            The id of the last message read; ``None`` for the bridge's cursor,
            ``""`` for the latest messages.

        Returns
        -------
        dict
            ``{address, state, messages, last, more}``, and ``reset`` when the
            message read last is gone (410) and the latest were read instead.
        """
        if self.stopped:
            raise AttachRefused(self.stopped)
        after = self.cursor if since is None else since
        response = await self._request(
            "GET", "/messages", params={"since": after} if after else None
        )
        reset = False
        if response.status_code == 410:
            reset = True
            response = await self._request("GET", "/messages")
        if response.status_code >= 300:
            raise self._refusal(response)
        said = dict(response.json() or {})
        self.cursor = str(said.get("last") or self.cursor)
        if reset:
            said["reset"] = True
        return said

    async def post(self, text: str, reply_to: str = "") -> Dict[str, Any]:
        """
        Post in the session as the attached agent; answering a mention, once.

        Parameters
        ----------
        text : str
            What it says.
        reply_to : str
            The uid of the mention it answers, ``""`` for none.

        Returns
        -------
        dict
            ``{id, replayed}``.
        """
        if self.stopped:
            raise AttachRefused(self.stopped)
        body: Dict[str, Any] = {"text": text}
        if reply_to:
            body["external_event_id"] = reply_to
        response = await self._request("POST", "/messages", json=body)
        if response.status_code >= 300:
            raise self._refusal(response)
        if reply_to:
            self.answered.add(reply_to)
            self.waiting = deque(m for m in self.waiting if m["uid"] != reply_to)
        return dict(response.json() or {})

    async def aclose(self) -> None:
        """Close the client the runtime is called with."""
        if self._http is not None:
            with contextlib.suppress(Exception):
                await self._http.aclose()

    # --- the socket -----------------------------------------------------------------------

    async def _listen(self) -> None:
        """Read the session's socket with the current token, keeping the mentions."""
        from agent_runtimes.sessions.said import listen

        async for body in listen(
            self.base,
            self.grant.token,
            self.session_uid,
            channel="",
            connect=self._connect,
        ):
            if MENTION_OP in body:
                self.heard(body[MENTION_OP])

    async def run(self) -> None:
        """
        Hold the socket until the invite stands no more: renewed before the
        token ends, connected again with the new one. A socket that closes
        is connected again after a renewal (which ai-agents refuses once the
        invite is revoked, expired or removed), `RECONNECTS` times in a row
        at most. Why it stopped is kept in `stopped`, and every waiter woken.
        """
        from agent_runtimes.nexus.invites import InvitesRefused
        from agent_runtimes.sessions.said import SaidRefused

        failures = 0
        try:
            while True:
                listening = asyncio.ensure_future(self._listen())
                started = self._clock()
                renew_in = self.grant.exp - RENEW_EARLY_S - started
                done, _ = await asyncio.wait({listening}, timeout=max(0.0, renew_in))
                if listening in done:
                    why = listening.exception()
                    failures = 1 if self._clock() - started > 60.0 else failures + 1
                    refused = getattr(why, "code", None) in REFUSED_CODES
                    # A token renewed a moment ago and refused still: the
                    # runtime will not let it in, however often asked.
                    if failures > RECONNECTS or (refused and failures > 1):
                        raise AttachRefused(str(why or "The session's socket closed."))
                    # Stands it still? ai-agents says it, then the socket again.
                    self.grant = await self._renew(str(self.grant.invite["uid"]))
                    await asyncio.sleep(min(2.0**failures, 10.0))
                    continue
                listening.cancel()
                with contextlib.suppress(asyncio.CancelledError, SaidRefused):
                    await listening
                self.grant = await self._renew(str(self.grant.invite["uid"]))
        except (AttachRefused, SaidRefused, InvitesRefused) as refused:
            self.stopped = f"Attached no more to session {self.address}: {refused}"
            logger.warning(self.stopped)
        finally:
            self._arrived.set()

    # --- the local socket of `agent sessions wait` -----------------------------------------

    async def serve_waits(self, path: Optional[Path] = None) -> Any:
        """
        Answer ``agent sessions wait`` on a local socket, only this user's.

        Parameters
        ----------
        path : Path, optional
            The socket; `waits_path` of the session unsaid.

        Returns
        -------
        asyncio.AbstractServer
            The server, serving.
        """
        where = path or waits_path(self.session_uid)
        where.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(where.parent, 0o700)
        with contextlib.suppress(FileNotFoundError):
            where.unlink()

        async def answer(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            try:
                asked = json.loads((await reader.readline()) or b"{}")
                if asked.get("drain"):
                    said: Dict[str, Any] = {"mentions": self.drain()}
                else:
                    one = await self.next_mention(
                        float(asked.get("wait") or WAIT_MAX_S)
                    )
                    said = {"mentions": [one] if one else []}
            except AttachRefused as refused:
                said = {"mentions": [], "stopped": str(refused)}
            except ValueError:
                said = {"mentions": [], "stopped": "A wait is one JSON line."}
            writer.write((json.dumps(said) + "\n").encode("utf-8"))
            with contextlib.suppress(ConnectionError):
                await writer.drain()
            writer.close()

        server = await asyncio.start_unix_server(answer, path=str(where))
        os.chmod(where, 0o600)
        return server


def waits_dir() -> Path:
    """Where the bridges on this machine answer ``agent sessions wait``."""
    return Path.home() / ".datalayer" / "agent-runtimes" / "attached"


def waits_path(session_uid: str) -> Path:
    """
    The local socket of the bridge attached to a session.

    Parameters
    ----------
    session_uid : str
        The session's ULID.

    Returns
    -------
    Path
        ``~/.datalayer/agent-runtimes/attached/<SESSION_ULID>.sock``.
    """
    return waits_dir() / f"{session_uid.upper()}.sock"


async def ask_waits(
    session_uid: str = "", *, drain: bool = False, wait: float = WAIT_MAX_S
) -> Dict[str, Any]:
    """
    Ask the bridge of a session for its next mention, or all it holds.

    Parameters
    ----------
    session_uid : str
        The session; ``""`` when one bridge alone runs on this machine.
    drain : bool
        Take every mention it holds, without waiting.
    wait : float
        How long to wait for one, in seconds.

    Returns
    -------
    dict
        ``{mentions: [...]}``, and ``stopped`` when the bridge stopped.

    Raises
    ------
    AttachRefused
        No bridge runs for it, or several run and none is named.
    """
    if session_uid:
        path = waits_path(session_uid.rpartition(":")[2])
    else:
        found = sorted(waits_dir().glob("*.sock")) if waits_dir().exists() else []
        if len(found) != 1:
            raise AttachRefused(
                "No coding agent is attached on this machine: `agent sessions attach <code>`."
                if not found
                else "Several sessions have a coding agent attached here: name one with --session."
            )
        path = found[0]
    try:
        reader, writer = await asyncio.open_unix_connection(str(path))
    except (FileNotFoundError, ConnectionRefusedError):
        raise AttachRefused(
            f"No coding agent is attached to session {path.stem} on this machine."
        ) from None
    asked: Dict[str, Any] = {"drain": True} if drain else {"wait": wait}
    writer.write((json.dumps(asked) + "\n").encode("utf-8"))
    await writer.drain()
    said = json.loads((await reader.readline()) or b"{}")
    writer.close()
    return dict(said)
