# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Memories kept under a renamed agent id, moved to its new id."""

from __future__ import annotations

import copy
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List

import pytest

from agent_runtimes.migrations import memories
from agent_runtimes.migrations.memories import (
    RENAMED_MEMORY_AGENTS,
    MemoryMigrationError,
    Move,
    migrate,
    plan,
    report,
)

TABLE = "agent_memories"
ENTITIES = "agent_memories_entities"


class FakeStore:
    """The pgvector tables of mem0, in memory: rows of id, vector and payload."""

    def __init__(self, rows: Dict[str, List[Dict[str, Any]]]):
        self.rows = rows
        self.committed = copy.deepcopy(rows)
        self.short_by = 0

    def tables(self) -> List[str]:
        return [name for name in (TABLE, ENTITIES) if name in self.rows]

    def counts(self, table: str, agent_id: str) -> Dict[str, int]:
        counted: Dict[str, int] = {}
        for row in self.rows[table]:
            if row["payload"].get("agent_id") == agent_id:
                user_id = str(row["payload"].get("user_id"))
                counted[user_id] = counted.get(user_id, 0) + 1
        return counted

    def rename_agent(self, table: str, old: str, new: str) -> int:
        moved = 0
        for row in self.rows[table]:
            if row["payload"].get("agent_id") == old:
                if moved == 0 and self.short_by:
                    moved += 1
                    continue
                row["payload"] = {**row["payload"], "agent_id": new}
                moved += 1
        return moved - self.short_by

    @contextmanager
    def transaction(self) -> Iterator[None]:
        try:
            yield
        except BaseException:
            self.rows = copy.deepcopy(self.committed)
            raise
        self.committed = copy.deepcopy(self.rows)


def memory(
    id: str, user_id: str, agent_id: str, text: str = "Prefers metric units."
) -> Dict[str, Any]:
    return {
        "id": id,
        "vector": [0.1, 0.2],
        "payload": {
            "data": text,
            "hash": f"hash-{id}",
            "user_id": user_id,
            "agent_id": agent_id,
            "scope": "agent",
            "created_at": "2026-11-30T10:00:00+00:00",
            "updated_at": "2026-12-01T09:00:00+00:00",
        },
    }


def store() -> FakeStore:
    return FakeStore(
        {
            TABLE: [
                memory("m1", "alice", "memory-agent"),
                memory("m2", "alice", "memory-agent", "Lives in Brussels."),
                memory("m3", "bob", "memory-agent"),
                memory("m4", "alice", "memory-keeper", "Writes in French."),
                memory("m5", "alice", "app:01KX"),
                memory("m6", "carol", "crawler"),
            ],
            ENTITIES: [
                {
                    "id": "e1",
                    "vector": [0.3],
                    "payload": {
                        "data": "Brussels",
                        "entity_type": "place",
                        "linked_memory_ids": ["m2"],
                        "user_id": "alice",
                        "agent_id": "memory-agent",
                    },
                }
            ],
        }
    )


def test_the_renamed_agent_is_the_memory_keeper() -> None:
    assert RENAMED_MEMORY_AGENTS == {"memory-agent": "memory-keeper"}


def test_a_dry_run_counts_per_person_and_changes_nothing() -> None:
    kept = store()
    before = copy.deepcopy(kept.rows)
    moves = migrate(kept)
    assert moves == [
        Move(TABLE, "memory-agent", "memory-keeper", "alice", 2),
        Move(TABLE, "memory-agent", "memory-keeper", "bob", 1),
        Move(ENTITIES, "memory-agent", "memory-keeper", "alice", 1),
    ]
    assert kept.rows == before


def test_applied_every_memory_moves_with_what_it_was_kept_with() -> None:
    kept = store()
    before = {row["id"]: row for row in copy.deepcopy(kept.rows[TABLE])}
    migrate(kept, apply=True)
    assert kept.counts(TABLE, "memory-agent") == {}
    assert kept.counts(TABLE, "memory-keeper") == {"alice": 3, "bob": 1}
    for row in kept.committed[TABLE]:
        was = before[row["id"]]
        assert row["vector"] == was["vector"]
        if was["payload"]["agent_id"] == "memory-agent":
            assert row["payload"] == {**was["payload"], "agent_id": "memory-keeper"}
        else:
            assert row["payload"] == was["payload"]
    (entity,) = kept.committed[ENTITIES]
    assert entity["payload"]["agent_id"] == "memory-keeper"
    assert entity["payload"]["linked_memory_ids"] == ["m2"]


def test_a_second_run_finds_nothing_to_move() -> None:
    kept = store()
    migrate(kept, apply=True)
    after = copy.deepcopy(kept.committed)
    assert migrate(kept, apply=True) == []
    assert kept.committed == after


def test_a_store_without_entities_moves_its_memories() -> None:
    kept = store()
    del kept.rows[ENTITIES]
    kept.committed = copy.deepcopy(kept.rows)
    moves = migrate(kept, apply=True)
    assert {move.table for move in moves} == {TABLE}
    assert kept.counts(TABLE, "memory-keeper") == {"alice": 3, "bob": 1}


def test_a_move_that_does_not_hold_moves_nothing() -> None:
    kept = store()
    kept.short_by = 1
    before = copy.deepcopy(kept.rows)
    with pytest.raises(MemoryMigrationError, match="nothing is moved"):
        migrate(kept, apply=True)
    assert kept.rows == before
    assert kept.committed == before


def test_a_rename_to_itself_is_refused() -> None:
    with pytest.raises(MemoryMigrationError, match="renames no agent"):
        migrate(store(), {"memory-agent": "memory-agent"})


def test_plan_reads_other_renames_given() -> None:
    assert plan(store(), {"crawler": "crawler-2"}) == [
        Move(TABLE, "crawler", "crawler-2", "carol", 1)
    ]


def test_the_report_says_per_person_and_in_total() -> None:
    moves = plan(store())
    dry = report(moves, applied=False)
    assert "agent_memories: memory-agent -> memory-keeper, user alice: 2 to move" in dry
    assert "3 memories of 2 people to move." in dry
    assert "Dry run" in dry
    assert "3 memories of 2 people moved." in report(moves, applied=True)
    assert report([], applied=False).startswith("Nothing to move")


def test_the_command_dry_runs_unless_applied(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = store()

    class Connection:
        closed = False

        def close(self) -> None:
            self.closed = True

    connection = Connection()
    monkeypatch.setattr(kept, "connection", connection, raising=False)
    monkeypatch.setattr(memories, "connect", lambda: kept)
    assert memories.main([]) == 0
    assert kept.counts(TABLE, "memory-agent") == {"alice": 2, "bob": 1}
    assert "Dry run" in capsys.readouterr().out
    assert memories.main(["--apply"]) == 0
    assert kept.counts(TABLE, "memory-agent") == {}
    assert "3 memories of 2 people moved." in capsys.readouterr().out
    assert connection.closed


def test_the_command_says_why_it_cannot_reach_the_store(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in (
        "URI",
        "PASSWORD",
        "USER",
        "HOST",
        "DATABASE",
    ):
        monkeypatch.delenv(f"DATALAYER_POSTGRESQL_AGENT_MEMORIES_{name}", raising=False)
    assert memories.main([]) == 1
    assert "No agent-memories PostgreSQL is configured" in capsys.readouterr().err
