# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Ephemeral (in-memory) memory backend.
"""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseMemoryBackend, session_of, sessions_of

logger = logging.getLogger(__name__)


class EphemeralMemory(BaseMemoryBackend):
    """In-memory dict-based memory (non-persistent).

    Suitable for development and testing. Data is lost when the
    process restarts. For persistent memory, use ``Mem0Backend``.

    Entries are tagged with the owning ``user_id``/``agent_id`` and the
    session they were made in, so the non-persistent store mirrors the
    isolation scope of the durable backends.
    """

    def __init__(
        self,
        user_id: str | None = None,
        agent_id: str | None = None,
    ) -> None:
        self.user_id = user_id
        self.agent_id = agent_id
        self._entries: list[dict[str, Any]] = []

    async def add(
        self,
        messages: list[dict],
        metadata: dict[str, Any] | None = None,
        *,
        session: str,
    ) -> None:
        """Store messages in memory, in a session."""
        session_id = session_of(session)
        for msg in messages:
            entry = {
                "content": msg.get("content", ""),
                "role": msg.get("role", "user"),
                "user_id": self.user_id,
                "agent_id": self.agent_id,
                "session_id": session_id,
                "metadata": metadata or {},
            }
            self._entries.append(entry)
        logger.debug("Added %d messages to ephemeral memory", len(messages))

    async def search(
        self,
        query: str,
        limit: int = 10,
        *,
        session: str | None,
    ) -> list[dict[str, Any]]:
        """Simple substring search over stored entries of a session."""
        query_lower = query.lower()
        scored = []
        for entry in self._of(sessions_of(session)):
            content = entry.get("content", "")
            if query_lower in content.lower():
                scored.append({"content": content, "score": 1.0, **entry})
        # Return most recent matches first, capped at limit
        return scored[-limit:]

    def _of(self, session_id: str | None) -> list[dict[str, Any]]:
        """The entries of a session; every session's for ``None``."""
        return [
            entry
            for entry in self._entries
            if session_id is None or entry["session_id"] == session_id
        ]

    async def list_all(
        self, limit: int = 50, *, session: str | None = None
    ) -> list[dict[str, Any]]:
        """Return the most recent stored entries (of a session)."""
        entries = [
            {"content": entry.get("content", ""), "score": 1.0, **entry}
            for entry in self._of(sessions_of(session))
            if entry.get("content")
        ]
        return entries[-limit:][::-1]

    async def close(self) -> None:
        """Clear memory."""
        self._entries.clear()
