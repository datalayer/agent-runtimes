# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What an agent remembers.

An agent remembers when its agent spec says so — ``memory: mem0``, the
memory of the catalogue enabled today; any other is not enabled, and its
setup notes say so. Its memory **belongs to the session** it was made in: a
session reads what was remembered in it, never another session's
(`agent_runtimes.memory.base.session_of`). It remembers **per person and agent**: its
memories are kept in mem0 under the person and the agent's key,
``app:<its uid>`` — the `app` item the platform keeps it as — or
``app:<its id>`` for an agent run from its file, which has no item.
Its Preview and every deployment of it remember together: a deployment has
no memories of its own.

**Each person apart**: a turn remembers under whoever opened its
session — its owner, or a visitor at its address under the visitor's own uid,
apart from its owner and from each other (`remember_for`). Whoever posts the
turn: one the agent's owner posts in another person's session, after joining
it, remembers in that person's memories, with their token. Nobody is never
the owner: a visitor who is not signed in, or one of an embed, which does not
know who its visitor is, has nothing remembered, and the agent is told so in
a sentence. A tick of its schedule runs in a session of its own, and
remembers in it; a run in no session remembers nothing.

**Shared with the agents a person allows**: besides its
own, the agent an agent extends reads what the other agents the person
allowed remember of them, in any of their sessions — and never any other's. The allowances are the
person's, kept by the runtimes service beside the memories
(``/api/runtimes/v1/memory-shares``), and read once per turn with the
caller's token (`read_shares`). What it learns it writes under its own key
only.

A person reads what an agent remembers of them, corrects one in place
and forgets them, one or all, here
(`agent_runtimes.routes.agentspecs`, ``/api/v1/agents/memories/{app}``) — their own,
the owner and a visitor alike — or through the runtimes service, whether or
not a runtime is running.
"""

from __future__ import annotations

import os
from collections import OrderedDict
from contextvars import ContextVar
from dataclasses import dataclass
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Tuple,
    Union,
)

import httpx

from agent_runtimes.memory.base import BaseMemoryBackend
from agent_runtimes.memory.capability import MemoryCapability
from agent_runtimes.memory.config import resolve_mem0_config
from agent_runtimes.memory.identity import resolve_memory_identity
from agent_runtimes.memory.mem0_backend import Mem0Backend
from agent_runtimes.types import AgentSpec

#: Where an agent's memories are kept, before its uid or id.
KEY_PREFIX = "app:"

#: The memory of the catalogue an agent can remember with today.
ENABLED = "mem0"

#: What the agent is told when its visitor is not signed in.
NOT_SIGNED_IN = (
    "Nothing is remembered in this conversation: its visitor is not signed in, "
    "and what an agent remembers is kept for each person under their own account."
)

#: What the agent is told in an embed's conversation.
EMBEDDED = (
    "Nothing is remembered in this conversation: an embedded agent does not "
    "know who its visitor is."
)

#: What the agent is told in a turn of a person's session it holds no token of theirs for.
NO_OPENER_TOKEN = (
    "Nothing is remembered in this turn: what is remembered in a session is "
    "kept in the memories of the person who opened it, and this runtime holds "
    "no token of theirs yet. Their own next message in the session gives it."
)

#: Where the runtimes service keeps a person's allowances.
SHARES_PATH = "/api/runtimes/v1/memory-shares"


class Withheld(str):
    """Why a turn remembers nothing, said where its token would be: what
    `LiveSession.memory_token` answers for a turn whose poster has no memory
    in the session, and `remember_for` reads.
    """


#: Said of a turn somebody the session is shared with posted.
SHARED_TURN = (
    "This turn was posted by somebody the session is shared with: nothing is "
    "remembered or recalled for it. The session's memory is its opener's."
)


@dataclass
class Rememberer:
    """Whose memories a turn reads and writes, or why none."""

    user_id: str = ""
    """The person: the runtime's owner, or a visitor under their own uid."""

    withheld: str = ""
    """Why nothing is remembered, in a sentence; '' when it is."""

    token: str = ""
    """The caller's token, with which their allowances are read."""

    shared: Optional[Tuple[str, ...]] = None
    """The keys of the other agents it may read, once read in the turn."""


#: Who the turn under way remembers for; None outside a session: its owner.
_TURN: ContextVar[Optional[Rememberer]] = ContextVar(
    "agent_app_rememberer", default=None
)


def remember_for(caller: Any, token: str) -> None:
    """Remember, in the turn under way, for whoever opened its session.

    ``caller`` is who opened it (`agent_runtimes.agents.callers.Caller`):
    the machine itself and the runtime's owner remember as the owner; another
    person who is signed in, under their own uid; an embed's visitor, or a
    visitor who is not signed in, has nothing remembered — never the owner's.

    ``token`` is the opener's own (`LiveSession.memory_token`), whoever posts
    the turn: the runtimes service keeps a memory under the person its token
    names, so a turn the agent's owner posts in another person's session
    remembers in that person's memories. On a Datalayer runtime, another
    person with no token held has nothing remembered (`NO_OPENER_TOKEN`).
    A `Withheld` in place of the token (a turn somebody the session is
    shared with posted) remembers nothing and recalls nothing, in its words.
    """
    from agent_runtimes.memory.config import on_datalayer_runtime

    if isinstance(token, Withheld):
        # The turn's poster has no memory here: nothing read, nothing written.
        _TURN.set(Rememberer(withheld=str(token)))
        return
    identity = resolve_memory_identity()
    kind, uid = getattr(caller, "kind", ""), str(getattr(caller, "uid", "") or "")
    if kind == "local" or (kind == "person" and uid and uid == identity.user_uid):
        who = Rememberer(user_id=identity.user_id, token=token)
    elif kind == "person" and uid and not token and on_datalayer_runtime():
        # On Datalayer their memories are kept with their own token: with
        # none, nothing is kept — never under the runtime's owner, whose
        # token is the runtime's own.
        who = Rememberer(withheld=NO_OPENER_TOKEN)
    elif kind in ("person", "host") and uid:
        # A host's person is that person, through a host.
        who = Rememberer(user_id=uid, token=token)
    elif kind == "embed":
        who = Rememberer(withheld=EMBEDDED)
    else:
        who = Rememberer(withheld=NOT_SIGNED_IN)
    _TURN.set(who)


def rememberer() -> Rememberer:
    """Who the turn under way remembers for: outside a session, the runtime's owner."""
    return _TURN.get() or Rememberer(user_id=resolve_memory_identity().user_id)


def withheld() -> str:
    """Why the turn under way remembers nothing, in a sentence; '' when it remembers."""
    return rememberer().withheld


class SharesUnread(RuntimeError):
    """What a person allowed could not be read, in a sentence."""


async def _ask_shares(url: str, token: str) -> List[Dict[str, Any]]:
    """Ask the runtimes service for the caller's allowances."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(url, headers={"Authorization": f"Bearer {token}"})
    if response.status_code != 200:
        raise SharesUnread(
            "What you allowed other agents to share with this one could not "
            f"be read: the runtimes service answered {response.status_code}."
        )
    shares = response.json().get("shares")
    if not isinstance(shares, list):
        raise SharesUnread(
            "The runtimes service answered allowances of the wrong shape."
        )
    return [share for share in shares if isinstance(share, dict)]


#: How the runtimes service is asked: (url, token) -> its shares.
_asker: Dict[str, Callable[[str, str], Awaitable[List[Dict[str, Any]]]]] = {
    "ask": _ask_shares
}


async def read_shares(reader: str, token: str) -> Tuple[str, ...]:
    """The keys of the agents a person allowed ``reader`` to read, with their token.

    With no token — the machine itself, a run outside a session — nothing
    is read and it reads its own only. A runtime that does not know where
    the runtimes service is, or a service that refuses, is said: `SharesUnread`.
    """
    if not token:
        return ()
    base = (os.environ.get("DATALAYER_RUNTIMES_URL") or "").strip().rstrip("/")
    if not base:
        raise SharesUnread(
            "This runtime does not know where the runtimes service is "
            "(DATALAYER_RUNTIMES_URL), so what you allowed other agents "
            "to share with this one could not be read."
        )
    try:
        shares = await _asker["ask"](
            str(httpx.URL(f"{base}{SHARES_PATH}", params={"reader": reader})), token
        )
    except httpx.HTTPError as error:
        raise SharesUnread(
            "What you allowed other agents to share with this one could not "
            f"be read: the runtimes service was not reached ({type(error).__name__})."
        ) from None
    return tuple(
        str(share["source"])
        for share in shares
        if str(share.get("reader")) == reader and str(share.get("source") or "")
    )


class MemoryNotKept(RuntimeError):
    """Why this runtime cannot reach what an agent remembers, in a sentence."""


def remembers_with(app: AgentSpec) -> str:
    """The memory an agent remembers with, or '' when it remembers nothing.

    Its ``memory`` as it runs, flat over the agent it extends: its own, else
    that agent's; ``memory: null`` resets it, and it remembers nothing.
    """
    reference = (app.memory or "").strip()
    base, _, version = reference.rpartition(":")
    memory = base if base and "." in version else reference
    return ENABLED if memory == ENABLED else ""


def memory_key(app: AgentSpec, instance: Optional[Mapping[str, Any]] = None) -> str:
    """Where an agent's memories are kept: its uid, else its id."""
    uid = str((instance or {}).get("agentspec_uid") or "").strip()
    return key_of(uid or app.id)


def key_of(app: str) -> str:
    """The key of an agent named by its uid (or, run from its file, its id)."""
    app = app.strip()
    if not app or any(ch.isspace() for ch in app):
        raise ValueError(f"{app!r} names no agent.")
    return f"{KEY_PREFIX}{app}"


def agent_memory(
    app: AgentSpec, instance: Optional[Mapping[str, Any]] = None
) -> Tuple[str, Optional[dict[str, Any]]]:
    """The memory the agent of an agent is made with, and its config.

    ``("mem0", config)`` remembering under its key, or ``("ephemeral",
    None)``: remembering nothing. ``app`` is the agent as it runs, flat.
    """
    if not remembers_with(app):
        return "ephemeral", None
    return ENABLED, {
        "datalayer": {"memory_agent_id": memory_key(app, instance), "app_memory": True}
    }


def app_memory(  # nosec B107 - an empty token says there is none
    key: str, user_id: str, token: Union[str, Callable[[], str]] = ""
) -> BaseMemoryBackend:
    """The memories kept under a key for a person.

    On a Datalayer runtime, the runtimes service's (`DatalayerMemory`), asked
    with ``token`` — the bearer of whoever opened the session, or what reads
    it at each call, for memories kept open from one turn to the next — else
    the runtime's own (its owner's): the service decides whose they are from
    the token, and the runtime holds no credential of the memory database.
    Anywhere else, mem0's; `MemoryNotKept` when mem0 is not installed.
    """
    from agent_runtimes.memory.config import on_datalayer_runtime

    if on_datalayer_runtime():
        from agent_runtimes.memory.datalayer_backend import DatalayerMemory
        from agent_runtimes.models import offered

        def bearer() -> str:
            said = token() if callable(token) else token
            return said or offered.inference_token() or ""

        return DatalayerMemory(agent_id=key, token=bearer)
    try:
        import mem0  # noqa: F401
    except ImportError:
        raise MemoryNotKept(
            "This runtime keeps no memories: mem0 is not installed on it."
        ) from None
    return Mem0Backend(
        user_id=user_id,
        agent_id=key,
        config=lambda: resolve_mem0_config(user_id=user_id, agent_id=key),
    )


#: The most (person, key) stores an agent keeps open at once.
KEPT_OPEN = 64


class AgentMemory(BaseMemoryBackend):
    """What the agent an agent extends remembers: for whoever the turn is of.

    It writes under its own key; it reads its own and what the agents
    the person allowed remember of them, each marked with the
    agent that remembered it (``remembered_by``).
    """

    def __init__(self, key: str):
        """Remember under ``key``, the agent's: ``app:<its uid>``."""
        self.key = key
        self._open: "OrderedDict[Tuple[str, str], BaseMemoryBackend]" = OrderedDict()

    def _store(self, user_id: str, key: str) -> BaseMemoryBackend:
        """The person's memories of one agent, kept open for the next turn."""
        held = self._open.get((user_id, key))
        if held is None:
            # The token is the turn's, read at each call: a token kept from
            # the first turn would expire, or have been signed out since.
            held = app_memory(key, user_id, lambda: rememberer().token)
            self._open[(user_id, key)] = held
            while len(self._open) > KEPT_OPEN:
                self._open.popitem(last=False)
        else:
            self._open.move_to_end((user_id, key))
        return held

    @staticmethod
    def _who() -> Rememberer:
        """Who the turn is of; `MemoryNotKept`, in its sentence, when nobody."""
        who = rememberer()
        if who.withheld:
            raise MemoryNotKept(who.withheld)
        return who

    async def readable(self) -> Tuple[str, ...]:
        """The other agents the person allowed it to read, once per turn."""
        who = self._who()
        if who.shared is None:
            who.shared = tuple(
                key for key in await read_shares(self.key, who.token) if key != self.key
            )
        return who.shared

    async def add(
        self,
        messages: list[dict],
        metadata: dict[str, Any] | None = None,
        *,
        session: str,
    ) -> None:
        """Keep what it learned under its own key, for the person of the turn, in its session."""
        await self._store(self._who().user_id, self.key).add(
            messages, metadata, session=session
        )

    async def search(
        self, query: str, limit: int = 10, *, session: str | None
    ) -> list[dict[str, Any]]:
        """Find its own of the session first, then what the agents allowed remember of the person."""
        who = self._who()
        found = await self._store(who.user_id, self.key).search(
            query, limit=limit, session=session
        )
        for source in await self.readable():
            # Another agent's memories are of its own sessions, never this one.
            for entry in await self._store(who.user_id, source).search(
                query, limit=limit, session=None
            ):
                found.append(
                    {
                        **entry,
                        "metadata": {**entry["metadata"], "remembered_by": source},
                    }
                )
        return found

    async def list_all(
        self, limit: int = 50, *, session: str | None = None
    ) -> list[dict[str, Any]]:
        """List what it remembers of the person of the turn (in a session), newest first."""
        return await self._store(self._who().user_id, self.key).list_all(
            limit=limit, session=session
        )

    async def forget(self, memory_id: str) -> bool:
        """Forget one memory it keeps of the person of the turn; False when it is not theirs."""
        store: Any = self._store(self._who().user_id, self.key)
        return bool(await store.forget(memory_id))

    async def forget_all(self, batch: int = 500, *, session: str | None = None) -> int:
        """Forget what it remembers of the person of the turn (in a session); answers how many."""
        store: Any = self._store(self._who().user_id, self.key)
        return int(await store.forget_all(batch, session=session))

    async def close(self) -> None:
        """Let go of the stores it kept open."""
        self._open.clear()


def app_memory_capability(key: str, register_as: str) -> MemoryCapability:
    """The memory of the agent an agent extends: per person, shared as they allow.

    ``register_as`` is the agent's name on this runtime: what the memory
    routes (the memory skills) and a session paused look its memory up by —
    never its key, which names where its memories are kept.
    """
    register_as = str(register_as or "").strip()
    if not register_as:
        raise ValueError(
            "An agent's memory is looked up by its name on this runtime: none was given."
        )
    return MemoryCapability(
        backend=AgentMemory(key), agent_id=register_as, withheld=withheld
    )
