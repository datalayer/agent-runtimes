# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The routes an agent's durable memory is kept, read, listed and forgotten through.

What the memory skills of datalayer-skills call from the sandbox: they keep
and forget in the backend's own scope (the runtime owner, the agent), never
in one the caller names, and in the session the caller names: memory belongs
to the session it was made in.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_runtimes.memory import (
    BaseMemoryBackend,
    register_memory_backend,
    unregister_memory_backend,
)
from agent_runtimes.memory.base import session_of, sessions_of
from agent_runtimes.memory.config import MemoryNotConfigured
from agent_runtimes.routes.agents import router

#: Two sessions of the crawler: their ULIDs.
S1 = "01KS0000000000000000000001"
S2 = "01KS0000000000000000000002"


class FakeMemory(BaseMemoryBackend):
    """An in-memory backend with mem0's forget and forget_all."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.refusal: str = ""

    async def add(
        self,
        messages: list[dict],
        metadata: dict[str, Any] | None = None,
        *,
        session: str,
    ) -> None:
        if self.refusal:
            raise MemoryNotConfigured(self.refusal)
        for message in messages:
            self.entries.append(
                {
                    "id": f"m{len(self.entries) + 1}",
                    "content": message["content"],
                    "session_id": session_of(session),
                    "metadata": metadata or {},
                }
            )

    def _of(self, session: str | None) -> list[dict[str, Any]]:
        wanted = sessions_of(session)
        return [e for e in self.entries if wanted in (None, e["session_id"])]

    async def search(
        self, query: str, limit: int = 10, *, session: str | None
    ) -> list[dict[str, Any]]:
        return [e for e in self._of(session) if query.lower() in e["content"].lower()][
            :limit
        ]

    async def list_all(
        self, limit: int = 50, *, session: str | None = None
    ) -> list[dict[str, Any]]:
        return list(reversed(self._of(session)))[:limit]

    async def forget(self, memory_id: str) -> bool:
        kept = [e for e in self.entries if e["id"] != memory_id]
        found = len(kept) != len(self.entries)
        self.entries = kept
        return found

    async def forget_all(self, *, session: str | None = None) -> int:
        gone = self._of(session)
        self.entries = [e for e in self.entries if e not in gone]
        return len(gone)


@pytest.fixture
def memory() -> Any:
    backend = FakeMemory()
    register_memory_backend("crawler", backend)
    yield backend
    unregister_memory_backend("crawler")


@pytest.fixture
def client() -> TestClient:
    """The machine itself, on a person's own: its owner (`routes.agents._memory_call`)."""
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return TestClient(app, client=("127.0.0.1", 40000))


def test_a_memory_is_kept_in_its_words_and_listed_and_searched(memory, client) -> None:
    kept = client.post(
        "/api/v1/runtime-agents/crawler/memory",
        json={
            "session": f"01KA0000000000000000000001:{S1}",
            "content": "  prefers   answers in French ",
            "metadata": {"source": "skill"},
        },
    )
    assert kept.status_code == 200, kept.text
    assert kept.json() == {"added": 1, "content": "prefers answers in French"}
    assert memory.entries[0]["metadata"] == {"source": "skill"}
    listed = client.get("/api/v1/runtime-agents/crawler/memory").json()["memories"]
    assert [e["content"] for e in listed] == ["prefers answers in French"]
    found = client.post(
        "/api/v1/runtime-agents/crawler/memory/search", json={"query": "french"}
    )
    assert [e["id"] for e in found.json()["results"]] == ["m1"]


def test_an_empty_or_too_long_memory_is_refused(memory, client) -> None:
    assert (
        client.post(
            "/api/v1/runtime-agents/crawler/memory",
            json={"session": S1, "content": "  "},
        ).status_code
        == 422
    )
    too_long = client.post(
        "/api/v1/runtime-agents/crawler/memory",
        json={"session": S1, "content": "x" * 2001},
    )
    assert too_long.status_code == 422
    assert memory.entries == []


def test_an_agent_without_durable_memory_is_not_found(client) -> None:
    refused = client.post(
        "/api/v1/runtime-agents/nobody/memory",
        json={"session": S1, "content": "a fact"},
    )
    assert refused.status_code == 404
    assert "no durable memory" in refused.json()["detail"]


def test_a_memory_that_cannot_be_kept_here_says_why(memory, client) -> None:
    memory.refusal = "Memories cannot be kept on this runtime: no PostgreSQL."
    refused = client.post(
        "/api/v1/runtime-agents/crawler/memory",
        json={"session": S1, "content": "a fact"},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == memory.refusal


def test_one_memory_is_forgotten_and_an_unknown_one_is_not_found(
    memory, client
) -> None:
    client.post(
        "/api/v1/runtime-agents/crawler/memory",
        json={"session": S1, "content": "first"},
    )
    client.post(
        "/api/v1/runtime-agents/crawler/memory",
        json={"session": S1, "content": "second"},
    )
    assert client.delete("/api/v1/runtime-agents/crawler/memory/m1").json() == {
        "forgotten": 1
    }
    assert [e["content"] for e in memory.entries] == ["second"]
    assert client.delete("/api/v1/runtime-agents/crawler/memory/m1").status_code == 404


def test_everything_is_forgotten_only_up_to_the_confirmed_count(memory, client) -> None:
    for words in ("one", "two", "three"):
        client.post(
            "/api/v1/runtime-agents/crawler/memory",
            json={"session": S1, "content": words},
        )
    # The memory route, never the deletion of the agent (DELETE /{agent_id:path}).
    assert client.delete("/api/v1/runtime-agents/crawler/memory").status_code == 422
    refused = client.delete(
        "/api/v1/runtime-agents/crawler/memory", params={"count": 2}
    )
    assert refused.status_code == 409
    assert len(memory.entries) == 3
    done = client.delete("/api/v1/runtime-agents/crawler/memory", params={"count": 3})
    assert done.json() == {"forgotten": 3}
    assert memory.entries == []


def test_memory_belongs_to_the_session_it_was_made_in(memory, client) -> None:
    for session, words in ((S1, "tea in one"), (S2, "tea in two")):
        client.post(
            "/api/v1/runtime-agents/crawler/memory",
            json={"session": session, "content": words},
        )
    listed = client.get(
        "/api/v1/runtime-agents/crawler/memory", params={"session": S2}
    ).json()["memories"]
    assert [e["content"] for e in listed] == ["tea in two"]
    found = client.post(
        "/api/v1/runtime-agents/crawler/memory/search",
        json={"query": "tea", "session": S1},
    ).json()["results"]
    assert [e["content"] for e in found] == ["tea in one"]
    # Kept in no session: refused.
    assert (
        client.post(
            "/api/v1/runtime-agents/crawler/memory", json={"content": "a fact"}
        ).status_code
        == 422
    )
    done = client.delete(
        "/api/v1/runtime-agents/crawler/memory", params={"count": 1, "session": S1}
    )
    assert done.json() == {"forgotten": 1}
    assert [e["content"] for e in memory.entries] == ["tea in two"]
