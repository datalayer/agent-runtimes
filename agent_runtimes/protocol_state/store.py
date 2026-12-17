# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Where a runtime keeps what its protocols promised.

An A2A task a client was given the id of, and an ACP session a client can
load again, outlive the process that served them: they are records here, not
entries of a dictionary. A restarted runtime finds the task a client polls
and the session a client loads, and runs again the work left running.

Where the records live follows the rule the memory backends already follow
(``memory/registry.py``): on a Datalayer runtime, the runtimes service, which
keeps them as the runtime's owner's (``/api/runtimes/v1/protocol-state``) —
the runtime holds no database credential; on another Kubernetes, whose pod
filesystem goes with the pod, the agent-memories PostgreSQL it is configured
with; anywhere else, a SQLite file.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: The one table, in either database.
TABLE = "agent_runtime_protocol_state"

#: The SQLite file when ``AGENT_RUNTIMES_PROTOCOL_STATE_PATH`` names none.
DEFAULT_SQLITE_PATH = (
    Path.home() / ".datalayer" / "agent-runtimes" / "protocol-state.sqlite"
)


class ProtocolStateStore(ABC):
    """
    Records by kind and key: a JSON value, and when it last changed.

    Parameters are plain JSON documents, so an A2A task, an ACP session and a
    turn of its conversation are stored as they travel.
    """

    @abstractmethod
    async def put(self, kind: str, key: str, value: dict[str, Any]) -> None:
        """
        Write a record, replacing the one under the same kind and key.

        Parameters
        ----------
        kind : str
            What the record is, such as ``a2a.task``.
        key : str
            Its key within the kind.
        value : dict[str, Any]
            The record.
        """

    @abstractmethod
    async def get(self, kind: str, key: str) -> dict[str, Any] | None:
        """
        Read a record.

        Parameters
        ----------
        kind : str
            What the record is.
        key : str
            Its key within the kind.

        Returns
        -------
        dict[str, Any] | None
            The record, or ``None`` when there is none.
        """

    @abstractmethod
    async def list(self, kind: str, *, prefix: str = "") -> list[dict[str, Any]]:
        """
        Read every record of a kind whose key starts with ``prefix``.

        Parameters
        ----------
        kind : str
            What the records are.
        prefix : str
            The start of their keys; every record of the kind when empty.

        Returns
        -------
        list[dict[str, Any]]
            The records, the least recently changed first.
        """

    @abstractmethod
    async def delete(self, kind: str, key: str) -> None:
        """
        Remove a record; removing one that is not there does nothing.

        Parameters
        ----------
        kind : str
            What the record is.
        key : str
            Its key within the kind.
        """

    @abstractmethod
    async def increment(
        self,
        kind: str,
        key: str,
        amounts: dict[str, int],
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Add to whole-number counters of a record at once, making it when missing.

        Two runtimes counting under one key at the same moment both count: the
        sum is made by the database, never read back and written (the X budget
        guardrail's counters).

        Parameters
        ----------
        kind : str
            What the record is.
        key : str
            Its key within the kind.
        amounts : dict[str, int]
            What to add to each counter, a counter missing counting from 0.
        fields : dict[str, Any] | None
            Other fields to set on the record as they are.

        Returns
        -------
        dict[str, Any]
            The record as it is after the addition.
        """

    async def close(self) -> None:
        """Let go of what the store holds open."""
        return None


_COUNTER = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _checked_counters(amounts: dict[str, int]) -> dict[str, int]:
    """The counters, each a plain name and a whole number; raised otherwise."""
    checked: dict[str, int] = {}
    for name, amount in amounts.items():
        if (
            not _COUNTER.match(name)
            or isinstance(amount, bool)
            or not isinstance(amount, int)
        ):
            raise ValueError(
                f"A counter is a plain name and a whole number, not {name!r}: {amount!r}"
            )
        checked[name] = amount
    return checked


_SQLITE_TABLE = (
    f"CREATE TABLE IF NOT EXISTS {TABLE} ("
    "kind TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, "
    "updated_at REAL NOT NULL, PRIMARY KEY (kind, key))"
)


class SqliteProtocolStateStore(ProtocolStateStore):
    """
    The store in a SQLite file, for a runtime that is not on Kubernetes.

    A connection per call, off the event loop: two processes over one file —
    a runtime and the one that replaces it — see each other's writes, and a
    blocking write never stalls the protocols this runtime serves.

    Parameters
    ----------
    path : str | Path
        The database file; its directory is made when missing.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._made = False
        self._making = threading.Lock()

    def _make(self, connection: sqlite3.Connection) -> None:
        # Once per store, never two calls at once: SQLite refuses a second
        # connection's switch to WAL with "database is locked", busy timeout
        # or not, while the first one's is under way on a new file.
        with self._making:
            if self._made:
                return
            with connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute(_SQLITE_TABLE)
            self._made = True

    def _run(
        self, statement: str, parameters: tuple[Any, ...] = (), *, fetch: bool = False
    ) -> list[tuple[Any, ...]]:
        connection = sqlite3.connect(self._path, timeout=30)
        try:
            self._make(connection)
            with connection:
                cursor = connection.execute(statement, parameters)
                return cursor.fetchall() if fetch else []
        finally:
            connection.close()

    async def put(self, kind: str, key: str, value: dict[str, Any]) -> None:
        await asyncio.to_thread(
            self._run,
            f"INSERT INTO {TABLE} (kind, key, value, updated_at) VALUES (?, ?, ?, ?) "  # nosec B608 - TABLE is a module constant; values are bound parameters
            "ON CONFLICT(kind, key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (kind, key, json.dumps(value, default=str), time.time()),
        )

    async def get(self, kind: str, key: str) -> dict[str, Any] | None:
        rows = await asyncio.to_thread(
            self._run,
            f"SELECT value FROM {TABLE} WHERE kind = ? AND key = ?",  # nosec B608 - TABLE is a module constant; values are bound parameters
            (kind, key),
            fetch=True,
        )
        return json.loads(rows[0][0]) if rows else None

    async def list(self, kind: str, *, prefix: str = "") -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._run,
            f"SELECT value FROM {TABLE} WHERE kind = ? AND substr(key, 1, ?) = ? "  # nosec B608 - TABLE is a module constant; values are bound parameters
            "ORDER BY updated_at",
            (kind, len(prefix), prefix),
            fetch=True,
        )
        return [json.loads(row[0]) for row in rows]

    async def delete(self, kind: str, key: str) -> None:
        await asyncio.to_thread(
            self._run,
            f"DELETE FROM {TABLE} WHERE kind = ? AND key = ?",  # nosec B608 - TABLE is a module constant; values are bound parameters
            (kind, key),
        )

    def _increment(
        self, kind: str, key: str, amounts: dict[str, int], fields: dict[str, Any]
    ) -> dict[str, Any]:
        # One write transaction from the read to the write: a second process
        # waits for it (BEGIN IMMEDIATE), so neither loses the other's count.
        connection = sqlite3.connect(self._path, timeout=30, isolation_level=None)
        try:
            self._make(connection)
            connection.execute("BEGIN IMMEDIATE")
            try:
                rows = connection.execute(
                    f"SELECT value FROM {TABLE} WHERE kind = ? AND key = ?",  # nosec B608 - TABLE is a module constant; values are bound parameters
                    (kind, key),
                ).fetchall()
                record = json.loads(rows[0][0]) if rows else {}
                record.update(fields)
                for name, amount in amounts.items():
                    record[name] = int(record.get(name) or 0) + amount
                connection.execute(
                    f"INSERT INTO {TABLE} (kind, key, value, updated_at) VALUES (?, ?, ?, ?) "  # nosec B608 - TABLE is a module constant; values are bound parameters
                    "ON CONFLICT(kind, key) DO UPDATE SET value = excluded.value, "
                    "updated_at = excluded.updated_at",
                    (kind, key, json.dumps(record, default=str), time.time()),
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            return record
        finally:
            connection.close()

    async def increment(
        self,
        kind: str,
        key: str,
        amounts: dict[str, int],
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._increment, kind, key, _checked_counters(amounts), dict(fields or {})
        )


_POSTGRES_TABLE = (
    f"CREATE TABLE IF NOT EXISTS {TABLE} ("
    "kind TEXT NOT NULL, key TEXT NOT NULL, value JSONB NOT NULL, "
    "updated_at DOUBLE PRECISION NOT NULL, PRIMARY KEY (kind, key))"
)


class PostgresProtocolStateStore(ProtocolStateStore):
    """
    The store in the agent-memories PostgreSQL, for a runtime on Kubernetes.

    Parameters
    ----------
    conninfo : str
        The libpq connection string of the database.
    """

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo
        self._connection: Any = None
        self._lock = asyncio.Lock()

    async def _execute(
        self, statement: str, parameters: tuple[Any, ...] = (), *, fetch: bool = False
    ) -> list[tuple[Any, ...]]:
        import psycopg  # noqa: PLC0415 - only a runtime on Kubernetes connects

        async with self._lock:
            if self._connection is None or self._connection.closed:
                self._connection = await psycopg.AsyncConnection.connect(
                    self._conninfo, autocommit=True
                )
                await self._connection.execute(_POSTGRES_TABLE)
            cursor = await self._connection.execute(statement, parameters)
            return list(await cursor.fetchall()) if fetch else []

    async def put(self, kind: str, key: str, value: dict[str, Any]) -> None:
        await self._execute(
            f"INSERT INTO {TABLE} (kind, key, value, updated_at) "  # nosec B608 - TABLE is a module constant; values are bound parameters
            "VALUES (%s, %s, %s::jsonb, %s) ON CONFLICT (kind, key) DO UPDATE "
            "SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at",
            (kind, key, json.dumps(value, default=str), time.time()),
        )

    async def get(self, kind: str, key: str) -> dict[str, Any] | None:
        rows = await self._execute(
            f"SELECT value FROM {TABLE} WHERE kind = %s AND key = %s",  # nosec B608 - TABLE is a module constant; values are bound parameters
            (kind, key),
            fetch=True,
        )
        return dict(rows[0][0]) if rows else None

    async def list(self, kind: str, *, prefix: str = "") -> list[dict[str, Any]]:
        rows = await self._execute(
            f"SELECT value FROM {TABLE} WHERE kind = %s AND starts_with(key, %s) "  # nosec B608 - TABLE is a module constant; values are bound parameters
            "ORDER BY updated_at",
            (kind, prefix),
            fetch=True,
        )
        return [dict(row[0]) for row in rows]

    async def delete(self, kind: str, key: str) -> None:
        await self._execute(
            f"DELETE FROM {TABLE} WHERE kind = %s AND key = %s",  # nosec B608 - TABLE is a module constant; values are bound parameters
            (kind, key),
        )

    async def increment(
        self,
        kind: str,
        key: str,
        amounts: dict[str, int],
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        amounts = _checked_counters(amounts)
        fields = dict(fields or {})
        # The sum is the database's, in one statement: two runtimes counting
        # under one key both count. The names are checked plain identifiers,
        # bound as values anyway; the amounts are bound parameters.
        sums = ", ".join(
            "%s::text, to_jsonb(COALESCE((state.value->>%s::text)::bigint, 0) + %s::bigint)"
            for _ in amounts
        )
        parameters: list[Any] = [
            kind,
            key,
            json.dumps({**fields, **amounts}, default=str),
            time.time(),
        ]
        parameters.append(json.dumps(fields, default=str))
        for name, amount in amounts.items():
            parameters.extend([name, name, amount])
        rows = await self._execute(
            f"INSERT INTO {TABLE} AS state (kind, key, value, updated_at) "  # nosec B608 - TABLE is a module constant; values are bound parameters
            "VALUES (%s, %s, %s::jsonb, %s) ON CONFLICT (kind, key) DO UPDATE "
            f"SET value = state.value || %s::jsonb || jsonb_build_object({sums}), "
            "updated_at = EXCLUDED.updated_at RETURNING value",
            tuple(parameters),
            fetch=True,
        )
        return dict(rows[0][0])

    async def close(self) -> None:
        if self._connection is not None and not self._connection.closed:
            await self._connection.close()


#: The runtimes service's records of a runtime.
SERVICE_PATH = "/api/runtimes/v1/protocol-state"


class ServiceProtocolStateStore(ProtocolStateStore):
    """
    The store of a Datalayer runtime: the runtimes service, as the runtime's owner.

    Asked with the token the platform gave the runtime (its owner's, read at
    each call: given after a pooled runtime starts, and renewed), it keeps
    every record under that person, and the budget counters as the person's
    own or the platform's. The runtime holds no database credential.

    Parameters
    ----------
    base_url : str
        The runtimes service (``DATALAYER_RUNTIMES_URL``).
    token : Callable[[], str | None]
        The runtime's token, at each call.
    transport : httpx.AsyncBaseTransport | None
        A transport of the tests' own.
    """

    def __init__(
        self,
        base_url: str,
        token: Any,
        transport: Any = None,
    ) -> None:
        self._url = base_url.rstrip("/") + SERVICE_PATH
        self._token = token
        self._transport = transport

    async def _call(
        self,
        method: str,
        path: str = "",
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        import httpx  # noqa: PLC0415

        token = (self._token() or "").strip()
        if not token:
            raise RuntimeError(
                "This runtime keeps its records with the runtimes service, and "
                "it was given no token to ask with yet."
            )
        async with httpx.AsyncClient(transport=self._transport, timeout=30.0) as client:
            response = await client.request(
                method,
                self._url + path,
                params=params,
                json=json_body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                },
            )
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail")
            except Exception:  # noqa: BLE001 - an answer that is not JSON
                detail = None
            raise RuntimeError(
                f"The runtimes service refused this runtime's records ({response.status_code})"
                + (f": {detail}" if detail else ".")
            )
        answer = response.json()
        return answer if isinstance(answer, dict) else {}

    async def put(self, kind: str, key: str, value: dict[str, Any]) -> None:
        await self._call("PUT", json_body={"kind": kind, "key": key, "value": value})

    async def get(self, kind: str, key: str) -> dict[str, Any] | None:
        value = (await self._call("GET", params={"kind": kind, "key": key})).get(
            "value"
        )
        return dict(value) if isinstance(value, dict) else None

    async def list(self, kind: str, *, prefix: str = "") -> list[dict[str, Any]]:
        values = (
            await self._call("GET", "/list", params={"kind": kind, "prefix": prefix})
        ).get("values")
        return [dict(value) for value in values or [] if isinstance(value, dict)]

    async def delete(self, kind: str, key: str) -> None:
        await self._call("DELETE", params={"kind": kind, "key": key})

    async def increment(
        self,
        kind: str,
        key: str,
        amounts: dict[str, int],
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        amounts = _checked_counters(amounts)
        value = (
            await self._call(
                "POST",
                "/increment",
                json_body={
                    "kind": kind,
                    "key": key,
                    "amounts": amounts,
                    "fields": json.loads(json.dumps(fields or {}, default=str)),
                },
            )
        ).get("value")
        return dict(value) if isinstance(value, dict) else {}


def _agent_memories_conninfo() -> str | None:
    """
    The agent-memories PostgreSQL, as the memory backends resolve it.

    Returns
    -------
    str | None
        Its connection string, or ``None`` when it is not configured.
    """
    from psycopg.conninfo import make_conninfo  # noqa: PLC0415

    from ..memory.config import _postgres_config  # noqa: PLC0415

    config = _postgres_config()
    if config is None:
        return None
    database: dict[str, Any] = config["vector_store"]["config"]  # type: ignore[index]
    return make_conninfo(
        host=str(database["host"]),
        port=str(database["port"]),
        dbname=str(database["dbname"]),
        user=str(database["user"]),
        password=str(database["password"]),
    )


def create_protocol_state_store() -> ProtocolStateStore:
    """
    Return the store this process keeps its protocols' state in.

    Returns
    -------
    ProtocolStateStore
        The runtimes service on a Datalayer runtime, the agent-memories
        PostgreSQL on another Kubernetes when it is configured, and a SQLite
        file otherwise.
    """
    from ..memory.config import on_datalayer_runtime  # noqa: PLC0415
    from ..memory.registry import _running_on_kubernetes  # noqa: PLC0415

    if _running_on_kubernetes() and on_datalayer_runtime():
        from ..models import offered  # noqa: PLC0415

        base_url = (os.environ.get("DATALAYER_RUNTIMES_URL") or "").strip()
        if not base_url:
            raise RuntimeError(
                "A Datalayer runtime keeps its A2A tasks and ACP sessions with the "
                "runtimes service, and DATALAYER_RUNTIMES_URL does not say where it is."
            )
        logger.info(
            "Datalayer runtime: A2A tasks and ACP sessions are kept by the runtimes service"
        )
        return ServiceProtocolStateStore(
            base_url, lambda: offered.given_inference_token()
        )
    if _running_on_kubernetes():
        conninfo = _agent_memories_conninfo()
        if conninfo is not None:
            logger.info(
                "Kubernetes detected: A2A tasks and ACP sessions are kept in the "
                "agent-memories PostgreSQL"
            )
            return PostgresProtocolStateStore(conninfo)
        logger.warning(
            "Kubernetes detected but the agent-memories PostgreSQL is not "
            "configured: A2A tasks and ACP sessions are kept in a SQLite file, "
            "which does not survive the pod"
        )
    path = os.environ.get("AGENT_RUNTIMES_PROTOCOL_STATE_PATH", "").strip()
    return SqliteProtocolStateStore(path or DEFAULT_SQLITE_PATH)


_store: ProtocolStateStore | None = None


def protocol_state_store() -> ProtocolStateStore:
    """
    Return this process's store, made on first use.

    Returns
    -------
    ProtocolStateStore
        The store.
    """
    global _store
    if _store is None:
        _store = create_protocol_state_store()
    return _store


def use_protocol_state_store(store: ProtocolStateStore | None) -> None:
    """
    Install the store this process uses — for the tests.

    Parameters
    ----------
    store : ProtocolStateStore | None
        The store; ``None`` makes the configured one again on next use.
    """
    global _store
    _store = store
