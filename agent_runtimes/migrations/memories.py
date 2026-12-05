# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Memories kept under an agent id the catalogue renamed, moved to its new id.

An agent's memories are kept in mem0's pgvector store (the
``agent_memories`` table of the agent-memories PostgreSQL), one row per
memory: its id, its vector and a JSONB ``payload`` naming whose it is
(``user_id``, the person) and of which agent (``agent_id``, its agentspec's
id). mem0 keeps the entities it linked to a memory beside it, in
``<table>_entities``, scoped the same way. A renamed agent reads under its
new id, so what it remembered under the old one is moved there: the
``agent_id`` of each row is rewritten in place, its id, vector, person,
metadata and timestamps kept as they are. Nothing is copied or deleted.

It is idempotent: a second run finds nothing under the old id. The move is
one transaction, checked before it commits (no row left under the old id,
every row counted under the new one), or nothing is moved::

    python -m agent_runtimes.migrations.memories           # dry run: what would move, per person
    python -m agent_runtimes.migrations.memories --apply   # moved

The store is the one a runtime reaches (``DATALAYER_POSTGRESQL_AGENT_MEMORIES_*``,
read by `agent_runtimes.memory.config`).
"""

from __future__ import annotations

import argparse
import sys
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Mapping, Optional, Protocol, Sequence

#: Each agent id whose memories are kept under another now (old -> new).
RENAMED_MEMORY_AGENTS: Dict[str, str] = {"memory-agent": "memory-keeper"}


class MemoryMigrationError(RuntimeError):
    """A move that cannot be made or did not hold, in a sentence."""


class MemoryStore(Protocol):
    """Where memories are kept, as the migration reads and moves them."""

    def tables(self) -> List[str]:
        """The tables of memories (and of their entities) that exist."""
        ...

    def counts(self, table: str, agent_id: str) -> Dict[str, int]:
        """How many rows of ``table`` each person has under ``agent_id``."""
        ...

    def rename_agent(self, table: str, old: str, new: str) -> int:
        """Rewrite the agent id of every row under ``old`` as ``new``; how many."""
        ...

    def transaction(self) -> AbstractContextManager[None]:
        """One transaction: committed when it ends, rolled back on an error."""
        ...


@dataclass(frozen=True)
class Move:
    """The rows of one person moved from one agent id to another, in one table."""

    table: str
    old: str
    new: str
    user_id: str
    count: int


def plan(
    store: MemoryStore, renames: Mapping[str, str] = RENAMED_MEMORY_AGENTS
) -> List[Move]:
    """What would move: per table, renamed agent and person, how many rows."""
    moves: List[Move] = []
    for table in store.tables():
        for old, new in renames.items():
            for user_id, count in sorted(store.counts(table, old).items()):
                if count:
                    moves.append(Move(table, old, new, user_id, count))
    return moves


def migrate(
    store: MemoryStore,
    renames: Mapping[str, str] = RENAMED_MEMORY_AGENTS,
    *,
    apply: bool = False,
) -> List[Move]:
    """Move the memories of each renamed agent to its new id (with ``apply``).

    Answers the moves, made or (dry run) to make. Applied, they are made in
    one transaction, checked before it commits.
    """
    for old, new in renames.items():
        if not old or not new or old == new:
            raise MemoryMigrationError(f"{old!r} -> {new!r} renames no agent.")
    moves = plan(store, renames)
    if not apply or not moves:
        return moves
    with store.transaction():
        for table in store.tables():
            for old, new in renames.items():
                expected = {
                    move.user_id: move.count
                    for move in moves
                    if move.table == table and move.old == old
                }
                if not expected:
                    continue
                before = store.counts(table, new)
                moved = store.rename_agent(table, old, new)
                if moved != sum(expected.values()):
                    raise MemoryMigrationError(
                        f"{table}: {moved} rows of {old} were moved where "
                        f"{sum(expected.values())} were found; nothing is moved."
                    )
                left = store.counts(table, old)
                if any(left.values()):
                    raise MemoryMigrationError(
                        f"{table}: rows are still kept under {old} after the move; "
                        "nothing is moved."
                    )
                after = store.counts(table, new)
                for user_id, count in expected.items():
                    if after.get(user_id, 0) != before.get(user_id, 0) + count:
                        raise MemoryMigrationError(
                            f"{table}: the rows of {user_id} under {new} do not "
                            f"count the {count} moved; nothing is moved."
                        )
    return moves


class PostgresMemoryStore:
    """The pgvector store of mem0: ``table`` and, when mem0 made it, ``table_entities``."""

    def __init__(self, connection: Any, table: str):
        self.connection = connection
        self.table = table

    def tables(self) -> List[str]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_name = ANY(%s)",
                ([self.table, f"{self.table}_entities"],),
            )
            found = {row[0] for row in cursor.fetchall()}
        if self.table not in found:
            raise MemoryMigrationError(
                f"No table {self.table} in this database: it keeps no memories."
            )
        return [
            name for name in (self.table, f"{self.table}_entities") if name in found
        ]

    def counts(self, table: str, agent_id: str) -> Dict[str, int]:
        from psycopg import sql

        with self.connection.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    "SELECT payload->>'user_id', count(*) FROM {} "
                    "WHERE payload->>'agent_id' = %s GROUP BY 1"
                ).format(sql.Identifier(table)),
                (agent_id,),
            )
            return {str(user_id): int(count) for user_id, count in cursor.fetchall()}

    def rename_agent(self, table: str, old: str, new: str) -> int:
        from psycopg import sql

        with self.connection.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    "UPDATE {} SET payload = payload || jsonb_build_object('agent_id', %s::text) "
                    "WHERE payload->>'agent_id' = %s"
                ).format(sql.Identifier(table)),
                (new, old),
            )
            return int(cursor.rowcount)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.connection.transaction():
            yield


def connect() -> PostgresMemoryStore:
    """The agent-memories store a runtime reaches, from its environment."""
    from agent_runtimes.memory.config import _postgres_config

    resolved = _postgres_config()
    if resolved is None:
        raise MemoryMigrationError(
            "No agent-memories PostgreSQL is configured: set "
            "DATALAYER_POSTGRESQL_AGENT_MEMORIES_URI, or its _HOST, _PORT and _PASSWORD."
        )
    store: Any = resolved["vector_store"]
    config: Mapping[str, Any] = store["config"]
    try:
        import psycopg
    except ImportError:
        raise MemoryMigrationError(
            "psycopg is not installed: pip install 'agent-runtimes[memory]'."
        ) from None
    connection = psycopg.connect(
        host=config["host"],
        port=config["port"],
        dbname=config["dbname"],
        user=config["user"],
        password=config["password"],
        autocommit=True,
    )
    return PostgresMemoryStore(connection, str(config["collection_name"]))


def report(moves: Sequence[Move], *, applied: bool) -> str:
    """The moves in lines: one per table, renamed agent and person, then the total."""
    verb = "moved" if applied else "to move"
    if not moves:
        return f"Nothing {verb}: no memory is kept under a renamed agent id.\n"
    lines = [
        f"{move.table}: {move.old} -> {move.new}, user {move.user_id}: {move.count} {verb}"
        for move in moves
    ]
    total = sum(move.count for move in moves if not move.table.endswith("_entities"))
    people = len({move.user_id for move in moves})
    lines.append(f"{total} memories of {people} people {verb}.")
    if not applied:
        lines.append("Dry run: nothing was changed (--apply moves them).")
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Move the memories of renamed agents: a dry run, or ``--apply``."""
    parser = argparse.ArgumentParser(
        prog="python -m agent_runtimes.migrations.memories",
        description="Move memories kept under a renamed agent id to its new id ("
        + ", ".join(f"{old} -> {new}" for old, new in RENAMED_MEMORY_AGENTS.items())
        + ").",
    )
    parser.add_argument(
        "--apply", action="store_true", help="move them (a dry run without it)"
    )
    args = parser.parse_args(argv)
    try:
        store = connect()
        try:
            moves = migrate(store, apply=args.apply)
        finally:
            store.connection.close()
    except MemoryMigrationError as error:
        print(str(error), file=sys.stderr)
        return 1
    sys.stdout.write(report(moves, applied=args.apply))
    return 0


__all__ = [
    "RENAMED_MEMORY_AGENTS",
    "MemoryMigrationError",
    "MemoryStore",
    "Move",
    "PostgresMemoryStore",
    "connect",
    "main",
    "migrate",
    "plan",
    "report",
]


if __name__ == "__main__":
    raise SystemExit(main())
