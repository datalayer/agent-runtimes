# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Where a machine keeps its agents' sessions, and the lock of that folder.

A module that imports nothing of Pydantic AI: `agent sessions …` reads the
folder's path and the local agents' ULIDs before its first request, and the
stores (`agent_runtimes.sessions.stores`, which says these names again) load
Pydantic AI's conversation store with them.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Iterator

__all__ = [
    "DEFAULT_SESSIONS_PATH",
    "SESSIONS_PATH_VARIABLE",
    "locked",
    "sessions_root",
]

#: The variable that names where a machine keeps its agents' sessions.
SESSIONS_PATH_VARIABLE = "AGENT_RUNTIMES_SESSIONS_PATH"

#: Where they are kept when the variable names nothing.
DEFAULT_SESSIONS_PATH = Path.home() / ".datalayer" / "agent-runtimes" / "sessions"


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
