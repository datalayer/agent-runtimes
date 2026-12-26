# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's memory kept on Datalayer: on a Datalayer runtime, and on a person's own machine.

On a Datalayer runtime every agent's memory is this one: the runtime holds no
credential of the memory database, and asks the runtimes service with the
token of the person it remembers for (the bearer of whoever opened the
session, else its owner's inference token), which decides whose memories
they are.

An agent that remembers with mem0 keeps, on a Datalayer runtime, what it
learns of its person in the platform's memory store. Run on their own
machine — ``agent`` with a local server — with their Datalayer API key
(``DATALAYER_API_KEY``), it remembers in that same store, through the
runtimes service (``/api/runtimes/v1/memories``): what it learned on the
platform it reads here, and what it learns here a runtime there reads back.

Whose memories they are is the key's: the service takes the person from the
token, never from anything sent. Which agent's is the agentspec's id, as on
a Datalayer runtime. The words are embedded through ai-inference with the
same key, metered on the person.

Each memory is kept in the session it was made in (``session_id``, the
session's ULID): a session searches its own only.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable

import httpx

from .base import BaseMemoryBackend, session_of, sessions_of
from .config import MemoryNotConfigured

logger = logging.getLogger(__name__)

#: The runtimes service's memories.
MEMORIES_PATH = "/api/runtimes/v1/memories"

#: Where the runtimes service is when ``DATALAYER_RUNTIMES_URL`` does not say.
DEFAULT_RUNTIMES_URL = "https://run1.datalayer.run"


def datalayer_api_key() -> str:
    """The person's Datalayer API key, or ''."""
    return (os.environ.get("DATALAYER_API_KEY") or "").strip()


def runtimes_url() -> str:
    """The runtimes service: ``DATALAYER_RUNTIMES_URL``, else Datalayer's."""
    return (
        (os.environ.get("DATALAYER_RUNTIMES_URL") or "").strip() or DEFAULT_RUNTIMES_URL
    ).rstrip("/")


class DatalayerMemory(BaseMemoryBackend):
    """The person's memories of one agent, on Datalayer, through the runtimes service."""

    def __init__(
        self,
        agent_id: str,
        api_key: str | None = None,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        token: Callable[[], str | None] | None = None,
    ) -> None:
        agent_id = str(agent_id or "").strip()
        if not agent_id:
            raise ValueError(
                "An agent's memories are kept under its agentspec's id: none was given."
            )
        self.agent_id = agent_id
        # On a Datalayer runtime the token is read at each call (`token`): it
        # is given after a pooled runtime starts, renewed, and a turn's own.
        self.token = token
        self.api_key = (
            ""
            if token is not None
            else (api_key if api_key is not None else datalayer_api_key())
        ).strip()
        self.base_url = (base_url or runtimes_url()).rstrip("/")
        self.transport = transport
        # The person, as the service says: the key's, read from its answers.
        self.user_id = ""

    async def _call(
        self,
        method: str,
        path: str = "",
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        bearer = (
            (self.token() or "").strip() if self.token is not None else self.api_key
        )
        if not bearer:
            raise MemoryNotConfigured(
                "Memories cannot be kept yet: this runtime has no token to ask "
                "the runtimes service with."
                if self.token is not None
                else "Memories cannot be kept here: this agent remembers on Datalayer, "
                "and DATALAYER_API_KEY is not set."
            )
        url = f"{self.base_url}{MEMORIES_PATH}{path}"
        try:
            async with httpx.AsyncClient(
                transport=self.transport, timeout=60.0
            ) as client:
                response = await client.request(
                    method,
                    url,
                    json=json,
                    params=params,
                    headers={
                        "Authorization": f"Bearer {bearer}",
                        "Accept": "application/json",
                    },
                )
        except httpx.HTTPError as error:
            raise MemoryNotConfigured(
                f"Datalayer's memories at {self.base_url} could not be reached "
                f"({type(error).__name__})."
            ) from None
        if response.status_code == 404 and method in {"DELETE", "PATCH"}:
            return {}
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail")
            except Exception:  # noqa: BLE001 - an answer that is not JSON
                detail = None
            if response.status_code in (401, 403) and self.token is None:
                detail = (
                    "Datalayer refused your API key for your memories: check DATALAYER_API_KEY"
                    + (f" ({detail})." if detail else ".")
                )
            raise MemoryNotConfigured(
                str(detail or f"Datalayer's memories answered {response.status_code}.")
            )
        answer = response.json()
        return answer if isinstance(answer, dict) else {}

    async def add(
        self,
        messages: list[dict],
        metadata: dict[str, Any] | None = None,
        *,
        session: str,
    ) -> None:
        """Keep each message's words as one memory of the agent, the person's own, in a session."""
        session_id = session_of(session)
        for message in messages:
            words = " ".join(str(message.get("content") or "").split())
            if not words:
                continue
            answer = await self._call(
                "POST",
                json={
                    "agent_id": self.agent_id,
                    "session_id": session_id,
                    "content": words,
                    "metadata": metadata,
                },
            )
            self.user_id = str(
                (answer.get("memory") or {}).get("user_id") or self.user_id
            )

    async def search(
        self, query: str, limit: int = 10, *, session: str | None
    ) -> list[dict[str, Any]]:
        """The person's memories of the agent in a session nearest ``query``, nearest first."""
        session_id = sessions_of(session)
        if not " ".join(str(query or "").split()):
            return []
        answer = await self._call(
            "POST",
            "/search",
            json={
                "agent_id": self.agent_id,
                "session_id": session_id,
                "query": query,
                "limit": limit,
            },
        )
        return [_normalized(item) for item in answer.get("results") or []]

    async def list_all(
        self, limit: int = 50, *, session: str | None = None
    ) -> list[dict[str, Any]]:
        """Every memory of the person and agent (of a session), newest first, up to ``limit``."""
        params: dict[str, Any] = {
            "agent_id": self.agent_id,
            "limit": max(1, min(limit, 1000)),
        }
        session_id = sessions_of(session)
        if session_id is not None:
            params["session_id"] = session_id
        answer = await self._call("GET", params=params)
        return [_normalized(item) for item in answer.get("memories") or []]

    async def forget(self, memory_id: str) -> bool:
        """Forget one memory of the person and agent; False when it is not theirs.

        The service forgets the person's own only; one of another agent of
        theirs is not this agent's, so it is looked up first.
        """
        if not any(m["id"] == memory_id for m in await self.list_all(limit=1000)):
            return False
        answer = await self._call("DELETE", f"/{memory_id}")
        return bool(answer.get("forgotten"))

    async def correct(
        self, memory_id: str, text: str, corrected_by: str
    ) -> dict[str, Any] | None:
        """Correct one memory of the person and agent; None when it is not theirs."""
        if not any(m["id"] == memory_id for m in await self.list_all(limit=1000)):
            return None
        answer = await self._call("PATCH", f"/{memory_id}", json={"memory": text})
        corrected = answer.get("memory")
        return _normalized(corrected) if isinstance(corrected, dict) else None

    async def forget_all(self, batch: int = 500, *, session: str | None = None) -> int:
        """Forget every memory of the person and agent (of a session); answers how many."""
        count = len(await self.list_all(limit=1000, session=session))
        if not count:
            return 0
        params: dict[str, Any] = {"agent_id": self.agent_id, "count": count}
        session_id = sessions_of(session)
        if session_id is not None:
            params["session_id"] = session_id
        answer = await self._call("DELETE", params=params)
        return int(answer.get("forgotten") or 0)


def _normalized(item: dict[str, Any]) -> dict[str, Any]:
    """One memory as every backend answers it."""
    return {
        "id": str(item.get("id") or ""),
        "content": item.get("memory", item.get("content", "")) or "",
        "score": item.get("score") or 0.0,
        "metadata": item.get("metadata") or {},
        "session_id": item.get("session_id"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
    }
