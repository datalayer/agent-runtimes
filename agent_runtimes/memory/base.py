# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Base class for memory backends.

Every memory belongs to the **session** it was made in: a session's ULID
(the second half of its address, ``<AGENT_ULID>:<SESSION_ULID>``). A memory
is added in a session (``session=``, required), and a session searches its
own memories only. Listing and forgetting take ``session=None`` for every
session's.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..utils.ulid import is_ulid
from .config import MemoryNotConfigured

#: What a run outside a session is told: there is no memory to read or keep.
NO_SESSION = (
    "Nothing is remembered outside a session: memory belongs to the session "
    "it was made in, and this run is in none."
)


def session_of(session: str | None) -> str:
    """The session a memory is read or kept in: its ULID, uppercased.

    A session's address (``<AGENT_ULID>:<SESSION_ULID>``) names it too.
    Raises `MemoryNotConfigured` when no session is named.
    """
    uid = str(session or "").strip().rpartition(":")[2].strip()
    if not uid:
        raise MemoryNotConfigured(NO_SESSION)
    return uid.upper() if is_ulid(uid.upper()) else uid


def sessions_of(session: str | None) -> str | None:
    """``session_of`` for a listing: ``None`` reads every session's."""
    return None if session is None else session_of(session)


class BaseMemoryBackend(ABC):
    """Abstract memory backend.

    Memory backends provide persistent context for agents within a
    session. They support adding memories, searching them, and
    auto-capturing conversation context.
    """

    @abstractmethod
    async def add(
        self,
        messages: list[dict],
        metadata: dict[str, Any] | None = None,
        *,
        session: str,
    ) -> None:
        """Add messages to memory, in a session.

        Parameters
        ----------
        messages : list[dict]
            Conversation messages (``{"role": ..., "content": ...}``).
        metadata : dict | None
            Optional metadata (topic, tools used, outcome, etc.).
        session : str
            The session the memories are made in (its ULID or address).
        """
        ...

    @abstractmethod
    async def search(
        self,
        query: str,
        limit: int = 10,
        *,
        session: str | None,
    ) -> list[dict[str, Any]]:
        """Search memory for relevant entries.

        Parameters
        ----------
        query : str
            Search query text.
        limit : int
            Maximum number of results to return.
        session : str | None
            The session whose memories are searched; ``None`` searches every
            session's (named on purpose, never a default).

        Returns
        -------
        list[dict]
            Matching memory entries with ``content`` and ``score`` keys.
        """
        ...

    async def list_all(
        self, limit: int = 50, *, session: str | None = None
    ) -> list[dict[str, Any]]:
        """List stored memory entries (most recent first).

        Parameters
        ----------
        limit : int
            Maximum number of entries to return.
        session : str | None
            The session whose memories are listed; ``None`` lists every
            session's, each with its ``session_id``.

        Returns
        -------
        list[dict]
            Stored entries with ``content`` keys. Backends that cannot
            enumerate their contents return an empty list.
        """
        return []

    async def get_relevant_context(
        self, query: str, max_tokens: int = 2000, *, session: str
    ) -> str:
        """Get relevant memory context of a session for system prompt injection.

        Parameters
        ----------
        query : str
            The current user message or task description.
        max_tokens : int
            Approximate maximum tokens for the returned context.
        session : str
            The session the run is in.

        Returns
        -------
        str
            Formatted memory context for injection into the system prompt.
        """
        results = await self.search(query, limit=5, session=session_of(session))
        if not results:
            return ""

        lines = ["## Relevant memories from this session:"]
        for entry in results:
            content = entry.get("content", entry.get("memory", ""))
            if content:
                lines.append(f"- {content}")

        return "\n".join(lines)

    async def close(self) -> None:
        """Close the memory backend and release resources."""
        pass
