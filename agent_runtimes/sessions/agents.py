# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agents of a runtime and their sessions: each agent's ULID, its
locality, and the `SessionsCapability` the runtime made it with.

**The agent ULID.** A local agent (``agent`` on a machine) gets its ULID the
first time its agentspec is started on the machine, kept in
``agents.json`` of the machine's sessions folder, so the same local agent
keeps its ULID across restarts and its sessions stay addressed. A cloud
agent (a Datalayer runtime) gets a new one when the runtime creates it,
unless the create names one: the Operator passes the recorded ULID on
resume, so addresses survive a pause.

**Locality.** A runtime on Datalayer (``DATALAYER_RUNTIME_ID`` names it, or
AgentCore runs it) keeps cloud sessions in memory; any other keeps local
sessions in files.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Optional

from agent_runtimes.sessions.addresses import CLOUD, LOCAL, ulid_of
from agent_runtimes.sessions.roots import locked, sessions_root
from agent_runtimes.utils.ulid import new_ulid

if TYPE_CHECKING:
    # Loaded where a store or a capability is made: they bring Pydantic AI,
    # which a command that only reads the local agents' ULIDs does without.
    from agent_runtimes.sessions.capability import SessionsCapability
    from agent_runtimes.sessions.stores import FileConversationStore

#: The local agents' ULIDs by agentspec id, in the sessions folder.
AGENTS_FILE = "agents.json"


def runtime_locality() -> str:
    """``cloud`` on a Datalayer runtime, ``local`` on a machine."""
    if (os.environ.get("DATALAYER_RUNTIME_ID") or "").strip():
        return CLOUD
    if (os.environ.get("AGENTCORE_RUNTIME_ARN") or "").strip():
        from agent_runtimes.agentcore.settings import is_agentcore_target

        if is_agentcore_target():
            return CLOUD
    return LOCAL


def local_agent_uids(root: Optional[Path] = None) -> Dict[str, str]:
    """The ULIDs of the agents started on this machine, by agentspec id."""
    path = (root or sessions_root()) / AGENTS_FILE
    if not path.is_file():
        return {}
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return {
        str(key): str(value)
        for key, value in (kept.get("agents") or {}).items()
        if isinstance(value, str)
    }


def kept_agent_uid(agent_spec_id: str, root: Optional[Path] = None) -> str:
    """The ULID of the local agent of an agentspec: minted the first time
    the agentspec is started on this machine, the same ever after.
    """
    folder = root or sessions_root()
    with locked(folder / ".lock"):
        known = local_agent_uids(folder)
        if agent_spec_id in known:
            return known[agent_spec_id]
        minted = new_ulid()
        path = folder / AGENTS_FILE
        written = path.with_suffix(".json.tmp")
        written.write_text(
            json.dumps({"agents": {**known, agent_spec_id: minted}}, indent=1),
            encoding="utf-8",
        )
        written.replace(path)
        return minted


def local_store(
    agent_uid: str, root: Optional[Path] = None, *, from_first_message: bool = False
) -> FileConversationStore:
    """The file store of a local agent: its folder, named by its ULID.
    ``from_first_message`` is a runtime's: a session opened with nothing
    said yet is the process's, written with its first turn.
    """
    from agent_runtimes.sessions.stores import FileConversationStore

    return FileConversationStore(
        (root or sessions_root()) / agent_uid, from_first_message=from_first_message
    )


#: The sessions capability of each agent the runtime holds, by the agent's id.
_SESSIONS: Dict[str, SessionsCapability] = {}


def new_sessions(
    agent_id: str,
    agent_spec_id: str,
    *,
    agent_uid: str = "",
    locality: Optional[str] = None,
    store: Any = None,
) -> SessionsCapability:
    """The sessions capability of an agent the runtime makes, kept under
    the agent's id: a cloud agent's in memory under the ULID given or a new
    one; a local agent's in files under the ULID its agentspec keeps on
    this machine (or the one given), each session written from its first
    turn: one opened and left with nothing said leaves nothing on the
    machine.
    """
    from agent_runtimes.sessions.capability import SessionsCapability
    from agent_runtimes.sessions.stores import MemoryConversationStore

    where = locality or runtime_locality()
    if agent_uid:
        uid = ulid_of(agent_uid, "An agent's uid")
    elif where == CLOUD or not agent_spec_id:
        uid = new_ulid()
    else:
        uid = kept_agent_uid(agent_spec_id)
    if store is None:
        store = (
            MemoryConversationStore()
            if where == CLOUD
            else local_store(uid, from_first_message=True)
        )
    made = SessionsCapability(
        uid, store=store, locality=where, agent_spec_id=agent_spec_id
    )
    keep_sessions(agent_id, made)
    return made


def keep_sessions(agent_id: str, sessions: SessionsCapability) -> None:
    """Keep an agent's sessions capability under its id."""
    _SESSIONS[agent_id] = sessions


def forget_sessions(agent_id: str) -> None:
    """The agent is gone: so is its capability (a local agent's files stay)."""
    _SESSIONS.pop(agent_id, None)


def forget_every_sessions() -> None:
    """Every agent's (a test)."""
    _SESSIONS.clear()


def sessions_of(agent_id: str) -> Optional[SessionsCapability]:
    """The sessions capability of the agent with ``agent_id``, or ``None``."""
    return _SESSIONS.get(agent_id)


def agent_id_of(agent_uid: str) -> Optional[str]:
    """The id of the agent whose ULID this is, or ``None``; compared case-insensitively."""
    wanted = str(agent_uid or "").strip().upper()
    for agent_id, sessions in _SESSIONS.items():
        if sessions.agent_uid == wanted:
            return agent_id
    return None


def agent_uid_of(agent_id: str) -> str:
    """The ULID of the agent with ``agent_id``, or ``""`` when it has no sessions."""
    sessions = _SESSIONS.get(agent_id)
    return sessions.agent_uid if sessions is not None else ""


def every_sessions() -> Dict[str, SessionsCapability]:
    """Every agent's capability, by the agent's id."""
    return dict(_SESSIONS)


__all__ = [
    "AGENTS_FILE",
    "agent_id_of",
    "agent_uid_of",
    "every_sessions",
    "forget_every_sessions",
    "forget_sessions",
    "keep_sessions",
    "kept_agent_uid",
    "local_agent_uids",
    "local_store",
    "new_sessions",
    "runtime_locality",
    "sessions_of",
]
