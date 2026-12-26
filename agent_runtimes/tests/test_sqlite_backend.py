# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Tests for the durable SQLite memory backend."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_runtimes.memory import SqliteMemory, create_memory_backend

#: Two sessions of an agent: their ULIDs.
S1 = "01KS0000000000000000000001"
S2 = "01KS0000000000000000000002"


def _db_path(tmp_path: Path) -> str:
    return str(tmp_path / "memory.db")


def test_create_memory_backend_returns_sqlite(tmp_path: Path) -> None:
    backend = create_memory_backend(
        "sqlite",
        user_id="u1",
        agent_id="a1",
        config={"path": _db_path(tmp_path)},
    )
    assert isinstance(backend, SqliteMemory)


@pytest.mark.asyncio
async def test_add_and_search(tmp_path: Path) -> None:
    backend = SqliteMemory(
        user_id="u1", agent_id="a1", config={"path": _db_path(tmp_path)}
    )
    await backend.add([{"role": "user", "content": "I love blue"}], session=S1)
    results = await backend.search("blue", session=S1)
    assert len(results) == 1
    assert results[0]["content"] == "I love blue"
    assert results[0]["score"] == 1.0
    await backend.close()


@pytest.mark.asyncio
async def test_search_is_case_insensitive(tmp_path: Path) -> None:
    backend = SqliteMemory(
        user_id="u1", agent_id="a1", config={"path": _db_path(tmp_path)}
    )
    await backend.add([{"role": "user", "content": "My name is Alice"}], session=S1)
    assert len(await backend.search("alice", session=S1)) == 1
    await backend.close()


@pytest.mark.asyncio
async def test_search_matches_any_query_word(tmp_path: Path) -> None:
    backend = SqliteMemory(
        user_id="u1", agent_id="a1", config={"path": _db_path(tmp_path)}
    )
    await backend.add(
        [{"role": "user", "content": "favourite colour is midnight blue"}], session=S1
    )
    # Multi-word query where only some words appear still matches.
    results = await backend.search("midnight blue", session=S1)
    assert len(results) == 1
    assert results[0]["score"] == 1.0
    partial = await backend.search("bright midnight", session=S1)
    assert len(partial) == 1
    assert partial[0]["score"] == 0.5
    await backend.close()


@pytest.mark.asyncio
async def test_search_ranks_by_word_overlap(tmp_path: Path) -> None:
    backend = SqliteMemory(
        user_id="u1", agent_id="a1", config={"path": _db_path(tmp_path)}
    )
    await backend.add(
        [{"role": "user", "content": "midnight blue is nice"}], session=S1
    )
    await backend.add([{"role": "user", "content": "midnight snack"}], session=S1)
    results = await backend.search("midnight blue", session=S1)
    assert results[0]["content"] == "midnight blue is nice"
    assert results[0]["score"] > results[1]["score"]
    await backend.close()


@pytest.mark.asyncio
async def test_persists_across_instances(tmp_path: Path) -> None:
    path = _db_path(tmp_path)
    first = SqliteMemory(user_id="u1", agent_id="a1", config={"path": path})
    await first.add([{"role": "user", "content": "durable fact"}], session=S1)
    await first.close()

    second = SqliteMemory(user_id="u1", agent_id="a1", config={"path": path})
    memories = await second.list_all()
    assert any(m["content"] == "durable fact" for m in memories)
    await second.close()


@pytest.mark.asyncio
async def test_scope_isolation_by_user_and_agent(tmp_path: Path) -> None:
    path = _db_path(tmp_path)
    a1 = SqliteMemory(user_id="u1", agent_id="a1", config={"path": path})
    a2 = SqliteMemory(user_id="u1", agent_id="a2", config={"path": path})
    other_user = SqliteMemory(user_id="u2", agent_id="a1", config={"path": path})

    await a1.add([{"role": "user", "content": "agent one fact"}], session=S1)
    assert len(await a1.list_all()) == 1
    assert len(await a2.list_all()) == 0
    assert len(await other_user.list_all()) == 0

    for backend in (a1, a2, other_user):
        await backend.close()


@pytest.mark.asyncio
async def test_a_session_reads_its_own_memories_only(tmp_path: Path) -> None:
    backend = SqliteMemory(
        user_id="u1", agent_id="a1", config={"path": _db_path(tmp_path)}
    )
    await backend.add([{"role": "user", "content": "tea in one"}], session=S1)
    await backend.add([{"role": "user", "content": "tea in two"}], session=S2)
    assert [m["content"] for m in await backend.search("tea", session=S1)] == [
        "tea in one"
    ]
    assert [m["content"] for m in await backend.list_all(session=S2)] == ["tea in two"]
    assert {m["session_id"] for m in await backend.list_all()} == {S1, S2}
    await backend.close()


def test_a_database_without_sessions_is_refused(tmp_path: Path) -> None:
    import sqlite3

    path = _db_path(tmp_path)
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE memories (id INTEGER PRIMARY KEY, user_id TEXT NOT NULL, "
        "agent_id TEXT, role TEXT, content TEXT NOT NULL, metadata TEXT, "
        "created_at REAL NOT NULL)"
    )
    old.close()
    with pytest.raises(RuntimeError, match="keeps no session"):
        SqliteMemory(user_id="u1", agent_id="a1", config={"path": path})


@pytest.mark.asyncio
async def test_empty_content_is_skipped(tmp_path: Path) -> None:
    backend = SqliteMemory(
        user_id="u1", agent_id="a1", config={"path": _db_path(tmp_path)}
    )
    await backend.add([{"role": "user", "content": "   "}], session=S1)
    assert await backend.list_all() == []
    await backend.close()


@pytest.mark.asyncio
async def test_list_all_is_recent_first(tmp_path: Path) -> None:
    backend = SqliteMemory(
        user_id="u1", agent_id="a1", config={"path": _db_path(tmp_path)}
    )
    await backend.add([{"role": "user", "content": "first"}], session=S1)
    await backend.add([{"role": "user", "content": "second"}], session=S1)
    memories = await backend.list_all()
    assert memories[0]["content"] == "second"
    await backend.close()


def test_sqlite_stays_local_off_kubernetes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    backend = create_memory_backend(
        "sqlite",
        user_id="u1",
        agent_id="a1",
        config={"path": _db_path(tmp_path)},
    )
    assert isinstance(backend, SqliteMemory)


def test_sqlite_routes_to_pgvector_on_kubernetes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("DATALAYER_POSTGRESQL_AGENT_MEMORIES_PASSWORD", "secret")
    from agent_runtimes.memory.mem0_backend import Mem0Backend

    backend = create_memory_backend(
        "sqlite",
        user_id="u1",
        agent_id="a1",
        config={"path": _db_path(tmp_path)},
    )
    assert isinstance(backend, Mem0Backend)


def test_sqlite_falls_back_local_when_pgvector_unconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.delenv("DATALAYER_POSTGRESQL_AGENT_MEMORIES_PASSWORD", raising=False)
    monkeypatch.delenv("DATALAYER_POSTGRESQL_AGENT_MEMORIES_URI", raising=False)
    monkeypatch.setenv("AGENT_RUNTIMES_MEM0_BACKEND", "auto")
    backend = create_memory_backend(
        "sqlite",
        user_id="u1",
        agent_id="a1",
        config={"path": _db_path(tmp_path)},
    )
    assert isinstance(backend, SqliteMemory)
