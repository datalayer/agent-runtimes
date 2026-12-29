# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Where an agent's conversations are kept: Pydantic AI's `ConversationStore`,
in files for a local agent and in memory for a cloud one.

Both keep what the store API wants: each message once, as a
`ConversationEntry` pointing at the entry before it, and a
`ConversationRecord` per conversation — its head, usage, scope, name,
metadata and revision — so a fork shares the history it was cut from rather
than copying it, and a save that lost a race raises `ConversationConflict`.

`FileConversationStore` is one folder per agent ULID under the machine's
sessions folder (``AGENT_RUNTIMES_SESSIONS_PATH``, else
``~/.datalayer/agent-runtimes/sessions``): ``records.json`` holds every
record of the agent, ``entries.jsonl`` every entry, appended as it is
stored and rewritten without the entries no record reaches when one is
deleted; a lock file beside them serializes the writers of two processes.
In a **runtime's** store (``from_first_message``, what `new_sessions` makes
for a local agent) a conversation is written from its first message: one
opened with nothing said yet is held by the runtime process (its record,
name and details, in memory) and reaches the files with its first turn, so
a session opened and left — a prompt started and closed — leaves nothing
on the machine and nothing in its listing. What the files hold is the truth:
a conversation another store over the same folder wrote first, under an id
this one still holds with nothing said, is that store's — this one's copy
is dropped wherever it is met, and a save from it is a conflict. A store made without it (the
CLI's own: ``agent sessions new``, an import) writes a conversation as it
is opened: there the person asked for it.

`MemoryConversationStore` is the runtime process's, on Datalayer: nothing
of a cloud session is written to a disk; the Operator exports an agent's
conversations whole when it pauses the runtime, and imports them again when
it resumes it.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from pydantic import TypeAdapter
from pydantic_ai.conversation_store import (
    ConversationConflict,
    ConversationDetails,
    ConversationEntry,
    ConversationRecord,
    ConversationStore,
    InMemoryConversationStore,
)

from agent_runtimes.sessions.authors import stamp_asked

#: The variable that names where a machine keeps its agents' sessions.
SESSIONS_PATH_VARIABLE = "AGENT_RUNTIMES_SESSIONS_PATH"

#: Where they are kept when the variable names nothing.
DEFAULT_SESSIONS_PATH = Path.home() / ".datalayer" / "agent-runtimes" / "sessions"

#: The files of an agent's folder.
RECORDS_FILE = "records.json"
ENTRIES_FILE = "entries.jsonl"
LOCK_FILE = ".lock"

_RECORD = TypeAdapter(ConversationRecord)
_ENTRY = TypeAdapter(ConversationEntry)


def sessions_root() -> Path:
    """The machine's sessions folder."""
    named = (os.environ.get(SESSIONS_PATH_VARIABLE) or "").strip()
    return Path(named) if named else DEFAULT_SESSIONS_PATH


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on ``path`` (made when missing) while inside:
    ``fcntl`` on POSIX, ``msvcrt`` on Windows — one process at a time.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as held:
        if os.name == "nt":  # pragma: no cover - not run on Windows here
            import msvcrt

            held.seek(0)
            msvcrt.locking(held.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                held.seek(0)
                msvcrt.locking(held.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(held.fileno(), fcntl.LOCK_UN)


def _file_of_record(record: ConversationRecord) -> Dict[str, Any]:
    """A record as ``records.json`` keeps it: the session's name under ``name``
    (Pydantic AI's record calls it ``title``).
    """
    kept = _RECORD.dump_python(record, mode="json")
    kept["name"] = kept.pop("title", None)
    return kept


def _record_of_file(path: Path, kept: Mapping[str, Any]) -> Dict[str, Any]:
    """A record of ``records.json`` as Pydantic AI reads it; one that still
    says ``title`` is refused.
    """
    if "title" in kept:
        raise OSError(
            f"{path} names a session with `title`, which is now `name`: migrate the file."
        )
    given = dict(kept)
    given["title"] = given.pop("name", None)
    return given


def _write_atomically(path: Path, text: str) -> None:
    written = path.with_suffix(path.suffix + ".tmp")
    written.write_text(text, encoding="utf-8")
    written.replace(path)


class FileConversationStore(ConversationStore):
    """An agent's conversations in its folder: ``records.json`` and
    ``entries.jsonl``, each entry stored once, the writers locked.

    With ``from_first_message`` (a runtime's store), a conversation with no
    message yet is this process's alone (`_unsaid`): read, renamed, given
    details and deleted as any other here, written to the files with its
    first message. One the files hold meanwhile — written by another store
    over the same folder — is no longer held here (`_held_unsaid`).
    """

    def __init__(self, folder: Path, *, from_first_message: bool = False) -> None:
        self.folder = Path(folder)
        #: Whether a conversation reaches the files with its first message only.
        self.from_first_message = from_first_message
        #: The conversations opened here with nothing said yet, by their id.
        self._unsaid: Dict[str, ConversationRecord] = {}
        self._entries_stamp: Optional[Tuple[int, int]] = None
        self._entries: Dict[str, ConversationEntry] = {}

    # --- the files -----------------------------------------------------------

    @property
    def _records_file(self) -> Path:
        return self.folder / RECORDS_FILE

    @property
    def _entries_file(self) -> Path:
        return self.folder / ENTRIES_FILE

    def _lock(self) -> Any:
        return locked(self.folder / LOCK_FILE)

    def _load_records(self) -> Dict[str, ConversationRecord]:
        path = self._records_file
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as wrong:
            raise OSError(f"{path} is not readable: {wrong}") from None
        return {
            key: _RECORD.validate_python(_record_of_file(path, value))
            for key, value in (raw.get("records") or {}).items()
        }

    def _save_records(self, records: Dict[str, ConversationRecord]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        _write_atomically(
            self._records_file,
            json.dumps(
                {
                    "records": {
                        key: _file_of_record(record) for key, record in records.items()
                    }
                },
                indent=1,
            ),
        )

    def _load_entries(self) -> Dict[str, ConversationEntry]:
        """Every entry of the agent, by id: read again only when the file changed."""
        path = self._entries_file
        if not path.is_file():
            self._entries_stamp, self._entries = None, {}
            return self._entries
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns)
        if stamp == self._entries_stamp:
            return self._entries
        entries: Dict[str, ConversationEntry] = {}
        with path.open("r", encoding="utf-8") as lines:
            for line in lines:
                if line.strip():
                    entry = _ENTRY.validate_json(line)
                    entries[entry.id] = entry
        self._entries_stamp, self._entries = stamp, entries
        return entries

    def _append_entries(self, new_entries: Sequence[ConversationEntry]) -> None:
        if not new_entries:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._entries_file.open("a", encoding="utf-8") as out:
            for entry in new_entries:
                out.write(_ENTRY.dump_json(entry).decode("utf-8") + "\n")
            out.flush()
            os.fsync(out.fileno())
        # What was appended is known without a read.
        self._entries_stamp = None

    def _rewrite_entries(self, kept: Dict[str, ConversationEntry]) -> None:
        if not kept:
            with contextlib.suppress(FileNotFoundError):
                self._entries_file.unlink()
        else:
            _write_atomically(
                self._entries_file,
                "".join(
                    _ENTRY.dump_json(entry).decode("utf-8") + "\n"
                    for entry in kept.values()
                ),
            )
        self._entries_stamp = None

    def _held_unsaid(
        self, conversation_id: str, records: Dict[str, ConversationRecord]
    ) -> ConversationRecord | None:
        """The conversation held here with nothing said yet — unless the
        files hold one under its id, written by another store over the same
        folder since: what is written is the truth, and this store's copy is
        dropped, so every read answers the written one and a save, a rename
        or a delete made from the copy (its revision) is a conflict.
        """
        if conversation_id in records:
            self._unsaid.pop(conversation_id, None)
            return None
        return self._unsaid.get(conversation_id)

    # --- the store primitives --------------------------------------------------

    async def read_record(self, conversation_id: str) -> ConversationRecord | None:
        records = self._load_records()
        unsaid = self._held_unsaid(conversation_id, records)
        if unsaid is not None:
            return unsaid
        return records.get(conversation_id)

    async def read_records(
        self, *, scope: str | None = None, limit: int | None = None
    ) -> Sequence[ConversationRecord]:
        written = self._load_records()
        unsaid = [
            held
            for held in (self._held_unsaid(key, written) for key in list(self._unsaid))
            if held is not None
        ]
        records = [
            record
            for record in [*written.values(), *unsaid]
            if scope is None or record.scope == scope
        ]
        records.sort(key=lambda record: record.updated_at, reverse=True)
        return records[:limit]

    async def write_record(
        self,
        record: ConversationRecord,
        *,
        new_entries: Sequence[ConversationEntry] = (),
        expected_revision: str | None,
    ) -> None:
        """Write a record and the entries it adds, the person's messages
        among them stamped with the turn's author (`authors.stamp_asked`).
        """
        stamp_asked([entry.message for entry in new_entries])
        with self._lock():
            records = self._load_records()
            unsaid = self._held_unsaid(record.conversation_id, records)
            stored = (
                unsaid if unsaid is not None else records.get(record.conversation_id)
            )
            if (stored.revision if stored is not None else None) != expected_revision:
                raise ConversationConflict(record.conversation_id)
            if (
                self.from_first_message
                and record.head_id is None
                and not new_entries
                and not record.branches
                and record.conversation_id not in records
            ):
                # Nothing said yet: held here, written with its first message.
                if stored is not None:
                    record = dataclasses.replace(
                        record, title=stored.title, metadata=stored.metadata
                    )
                self._unsaid[record.conversation_id] = record
                return
            new_ids = {entry.id for entry in new_entries}
            if (
                record.head_id is not None
                and record.head_id not in new_ids
                and record.head_id not in self._load_entries()
            ):
                raise ConversationConflict(record.conversation_id)
            if stored is not None:
                # A save never changes a name or metadata set since it read the record.
                record = dataclasses.replace(
                    record, title=stored.title, metadata=stored.metadata
                )
            self._append_entries(new_entries)
            records[record.conversation_id] = record
            self._save_records(records)
            self._unsaid.pop(record.conversation_id, None)

    async def write_details(
        self,
        conversation_id: str,
        details: ConversationDetails,
        *,
        expected_revision: str,
        expected: ConversationDetails | None = None,
    ) -> ConversationRecord:
        with self._lock():
            records = self._load_records()
            unsaid = self._held_unsaid(conversation_id, records)
            stored = unsaid if unsaid is not None else records.get(conversation_id)
            if stored is None or stored.revision != expected_revision:
                raise ConversationConflict(conversation_id)
            if expected and any(
                getattr(stored, key) != value for key, value in expected.items()
            ):
                raise ConversationConflict(conversation_id)
            changed = dataclasses.replace(
                stored,
                **{
                    key: details[key] for key in ("title", "metadata") if key in details
                },
            )
            if unsaid is not None:
                # Nothing said yet: its details are held with it.
                self._unsaid[conversation_id] = changed
                return changed
            records[conversation_id] = changed
            self._save_records(records)
            return changed

    async def delete_record(
        self, conversation_id: str, *, expected_revision: str
    ) -> None:
        with self._lock():
            records = self._load_records()
            unsaid = self._held_unsaid(conversation_id, records)
            if unsaid is not None:
                if unsaid.revision != expected_revision:
                    raise ConversationConflict(conversation_id)
                del self._unsaid[conversation_id]
                return
            stored = records.get(conversation_id)
            if stored is None or stored.revision != expected_revision:
                raise ConversationConflict(conversation_id)
            del records[conversation_id]
            self._save_records(records)
            # The entries no record's history reaches go with it.
            entries = self._load_entries()
            reachable: set[str] = set()
            for record in records.values():
                for entry_id in [record.head_id, *record.branches]:
                    while entry_id is not None and entry_id not in reachable:
                        reachable.add(entry_id)
                        parent = entries.get(entry_id)
                        entry_id = parent.parent_id if parent is not None else None
            self._rewrite_entries(
                {key: entry for key, entry in entries.items() if key in reachable}
            )

    async def read_entry(self, entry_id: str) -> ConversationEntry:
        entries = self._load_entries()
        try:
            return entries[entry_id]
        except KeyError:
            raise LookupError(
                f"No entry {entry_id!r} is kept in {self.folder}."
            ) from None

    async def read_history(
        self, head_id: str | None, *, limit: int | None = None
    ) -> list[ConversationEntry]:
        """The history up to ``head_id`` in one read of the entries file."""
        entries = self._load_entries()
        history: List[ConversationEntry] = []
        entry_id = head_id
        while entry_id is not None and (limit is None or len(history) < limit):
            try:
                entry = entries[entry_id]
            except KeyError:
                raise LookupError(
                    f"No entry {entry_id!r} is kept in {self.folder}."
                ) from None
            history.append(entry)
            entry_id = entry.parent_id
        history.reverse()
        return history


class MemoryConversationStore(InMemoryConversationStore):
    """A cloud agent's conversations, in its runtime process.

    Nothing is written anywhere: the Operator exports them whole when it
    pauses the runtime (``GET /api/v1/agents/{agent_uid}/conversations``)
    and imports them when it resumes it.
    """

    async def write_record(
        self,
        record: ConversationRecord,
        *,
        new_entries: Sequence[ConversationEntry] = (),
        expected_revision: str | None,
    ) -> None:
        """Write a record and the entries it adds, the person's messages
        among them stamped with the turn's author (`authors.stamp_asked`).
        """
        stamp_asked([entry.message for entry in new_entries])
        await super().write_record(
            record, new_entries=new_entries, expected_revision=expected_revision
        )


def now_iso() -> str:
    """Now, as the details say a moment (ISO 8601, UTC, ``Z``)."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


__all__ = [
    "DEFAULT_SESSIONS_PATH",
    "ENTRIES_FILE",
    "FileConversationStore",
    "LOCK_FILE",
    "MemoryConversationStore",
    "RECORDS_FILE",
    "SESSIONS_PATH_VARIABLE",
    "locked",
    "now_iso",
    "sessions_root",
]
