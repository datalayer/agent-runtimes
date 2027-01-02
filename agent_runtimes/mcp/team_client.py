# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""One connection to the team tools of the Datalayer MCP server, held and reused.

Whoever calls the team tools from a long-lived process (the runtime of an
agent the platform runs, which answers its turns with ``team_reply``; the
runner beside a native agent, which waits with ``team_wait``) calls them
many times. `TeamClient` holds one MCP session for all of them:

- **One sign-in.** The session's requests are signed by what it is given
  (`agent_runtimes.mcp.auth.agent_key.AgentKeyAuth` for a machine): a token
  asked once and kept until 60 seconds before its end, a local proof per
  request, and no call to anybody.
- **One session.** Opened by the first call (the MCP handshake, once) and
  kept: a call after it is one request, ``tools/call``, and nothing else.
- **Reopened, not retried.** A session the server closed is dropped and the
  next call opens another. A call is sent once: only one that says it may
  be sent again (``again=True``: an answer to one message, which the server
  takes once whoever sends it twice) is sent once more on the new session.

`opened` and `calls` count what was done, for whoever measures it.

@module agent_runtimes.mcp.team_client
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

from agent_runtimes.mcp.hosted_client import (
    HostedMCPClient,
    MCPConnectError,
    MCPHeldError,
    MCPToolError,
    connect,
)

logger = logging.getLogger(__name__)

__all__ = ["TEAMS_TOOLSET", "TeamClient", "TeamRefusal", "TeamUnreachable"]

#: The gateway's toolset the team tools are (``…/mcp?only=teams``).
TEAMS_TOOLSET = "teams"


class TeamRefusal(RuntimeError):
    """
    A team tool refused the call, in the server's own sentence.

    Parameters
    ----------
    tool : str
        The tool called.
    sentence : str
        What the server said.
    why : str
        The server's word for the refusal (``no_session``), when it said one.
    """

    def __init__(self, tool: str, sentence: str, why: str = "") -> None:
        super().__init__(sentence)
        self.tool = tool
        self.sentence = sentence
        self.why = why


class TeamUnreachable(RuntimeError):
    """The MCP server could not be reached, or closed the session under a call."""


class TeamClient:
    """
    One MCP session to the team tools, opened by its first call and kept.

    Parameters
    ----------
    auth : Any
        What signs each request (an ``httpx.Auth``); None to use ``token``.
    token : str, optional
        A bearer token, for a caller that holds one.
    url : str, optional
        The MCP endpoint; the Datalayer gateway when omitted.
    opening : Callable, optional
        What opens a session, as `agent_runtimes.mcp.hosted_client.connect`
        does (a test's stand-in).
    """

    def __init__(
        self,
        auth: Any = None,
        *,
        token: Optional[str] = None,
        url: Optional[str] = None,
        opening: Callable[..., Any] = connect,
    ) -> None:
        self._auth = auth
        self._token = token
        self._url = url
        self._opening = opening
        self._client: Optional[HostedMCPClient] = None
        self._holder: Optional[asyncio.Task[None]] = None
        self._closing: Optional[asyncio.Event] = None
        self._lock: Optional[asyncio.Lock] = None
        #: How many sessions were opened, and how many calls were sent.
        self.opened = 0
        self.calls = 0

    async def _held(self) -> HostedMCPClient:
        """Answer the session held, opened first when there is none."""
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if self._client is not None and self._holder and not self._holder.done():
                return self._client
            await self._dropped()
            ready: asyncio.Future[HostedMCPClient] = (
                asyncio.get_running_loop().create_future()
            )
            closing = asyncio.Event()

            async def hold() -> None:
                # The session is entered and left by this one task: its
                # transport's scopes are a task's own.
                try:
                    async with self._opening(
                        self._url,
                        toolsets=[TEAMS_TOOLSET],
                        only=True,
                        token=self._token,
                        auth=self._auth,
                    ) as client:
                        if not ready.done():
                            ready.set_result(client)
                        await closing.wait()
                except BaseException as error:  # noqa: BLE001 - said to whoever waits
                    if not ready.done():
                        ready.set_exception(
                            error
                            if isinstance(error, Exception)
                            else TeamUnreachable("The MCP session was cancelled.")
                        )
                    elif not isinstance(error, asyncio.CancelledError):
                        logger.info(
                            "The MCP session of the team tools ended: %s", error
                        )

            self._holder = asyncio.get_running_loop().create_task(hold())
            self._closing = closing
            try:
                self._client = await ready
            except MCPConnectError as error:
                await self._dropped()
                raise TeamUnreachable(str(error)) from None
            except Exception as error:
                await self._dropped()
                raise TeamUnreachable(
                    f"The MCP server's team tools were not reached: {error}"
                ) from None
            self.opened += 1
            return self._client

    async def _dropped(self) -> None:
        """Let go of the session held, if any."""
        holder, closing = self._holder, self._closing
        self._client = self._holder = self._closing = None
        if closing is not None:
            closing.set()
        if holder is not None:
            try:
                await asyncio.wait_for(holder, 5)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                holder.cancel()

    async def call(self, tool: str, /, *, again: bool = False, **arguments: Any) -> Any:
        """
        Call one team tool on the session held.

        Parameters
        ----------
        tool : str
            The tool's name.
        again : bool
            Whether the call may be sent once more on a new session when the
            one held was closed under it: only for a call the server takes
            once whoever sends it twice.
        **arguments
            The tool's arguments.

        Returns
        -------
        Any
            What the tool answered: its first content, decoded.

        Raises
        ------
        TeamRefusal
            When the tool refused, in the server's sentence.
        TeamUnreachable
            When the server was not reached, or closed the session.
        """
        for attempt in (1, 2):
            client = await self._held()
            self.calls += 1
            try:
                answered = await client.call(tool, **arguments)
            except MCPToolError as refused:
                raise TeamRefusal(tool, str(refused).partition(": ")[2] or str(refused))
            except MCPHeldError as held:
                # Answered: the session stands, and the call is not sent again.
                raise TeamRefusal(tool, str(held), "waiting_for_approval") from None
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - the session is gone
                async with self._lock:  # type: ignore[union-attr]
                    if self._client is client:
                        await self._dropped()
                if again and attempt == 1:
                    continue
                raise TeamUnreachable(
                    f"The MCP server closed the session under {tool}: "
                    f"{type(error).__name__}"
                ) from None
            return answered[0] if answered else None
        raise TeamUnreachable(f"{tool} was not sent.")  # pragma: no cover

    async def close(self) -> None:
        """Close the session held; the next call opens another."""
        if self._lock is None:
            return
        async with self._lock:
            await self._dropped()
