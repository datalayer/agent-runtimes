# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The sessions shared with a person, as the platform says them.

A session is its opener's, and the agent's owner joins it. Beyond them, its
person or the agent's owner shares it with people, teams and organizations
among the agent's collaborators, each at a level: `READ` (``view``) reads it
and follows it while it runs; `WRITE` (``execute``) posts in it too, as the
owner does when they join — each message stamped with who wrote it
(`sessions.authors`). Nobody it is shared with renames, forks or deletes it.
Who a session is shared with, and what the agent's own sharing leaves of it,
is kept and decided by the platform (ai-agents), never by the runtime; a
runtime asks, with the caller's own token:

- **whether one session is shared with the caller** (`share_of`):
  ``GET {ai-agents}/api/ai-agents/v1/agents/sessions/{address}/sharing/mine``,
  whose ``standing`` is ``shared`` for somebody it is shared with — by name,
  through a team or an organization they are in — ``shared_by_uid`` who
  shared it and ``level`` what it gives them;
- **which sessions of an agent are shared with the caller** (`shared_rows`):
  ``GET …/agents/sessions?shared=only&agent_uid=<AGENT_ULID>``, each row
  with ``owner_uid``, ``shared_by_uid`` and ``shared_level``.

An answer is remembered for a minute, per session and caller, so a
conversation costs one call and a session unshared is closed within a
minute. It fails closed: a machine of one's own (only a runtime on Datalayer
asks), no ai-agents configured, no token, a refusal, an answer that cannot
be read or a level that is none share nothing.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, NamedTuple, Optional, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "LEVELS",
    "MAX_REMEMBERED",
    "READ",
    "REMEMBERED_SECONDS",
    "SHARED_TO_READ",
    "WRITE",
    "Share",
    "forget_shared",
    "remembered_share",
    "share_of",
    "shared_rows",
    "use_shared_asker",
]

#: Read a session shared with one: list it, read it, follow it, export it.
READ = "view"

#: Read it and post in it.
WRITE = "execute"

#: Said by a runtime to somebody a session is shared with to read, who posts in it.
SHARED_TO_READ = (
    "This session is shared with you to read: you post nothing in it. "
    "Ask its person or the agent's owner to share it with you to write in."
)

#: The levels a session is shared at, as the platform says them.
LEVELS = (READ, WRITE)


class Share(NamedTuple):
    """What a session shared with somebody gives them."""

    by: str
    """The uid of who shared it (``""`` when the platform does not say)."""
    level: str
    """`READ` or `WRITE`."""

    @property
    def writes(self) -> bool:
        """Whether they post in it."""
        return self.level == WRITE


#: How long an answer is trusted.
REMEMBERED_SECONDS = 60.0

#: ai-agents' sessions API.
SESSIONS_PATH = "/api/ai-agents/v1/agents/sessions"

#: (address, caller uid) -> (what it gives them or None, until).
_STANDINGS: Dict[Tuple[str, str], Tuple[Optional[Share], float]] = {}

#: The most answers remembered at once: beyond it the ones that expire first
#: are forgotten, so addresses nobody holds cannot fill the runtime's memory.
MAX_REMEMBERED = 4096


def _share(sharer: Any, level: Any) -> Optional[Share]:
    """A share as the platform said it, or ``None`` for a level that is none."""
    return Share(str(sharer or ""), str(level)) if level in LEVELS else None


def _remember(key: Tuple[str, str], sharer: Optional[Share]) -> None:
    """Remember an answer for a minute, forgetting the expired ones first
    and, past `MAX_REMEMBERED`, the ones that expire soonest.
    """
    now = time.monotonic()
    for stale in [one for one, (_, until) in _STANDINGS.items() if until <= now]:
        del _STANDINGS[stale]
    _STANDINGS.pop(key, None)
    excess = len(_STANDINGS) + 1 - MAX_REMEMBERED
    if excess > 0:
        # Insertion order is expiry order: every answer lives as long.
        for oldest in list(_STANDINGS)[:excess]:
            del _STANDINGS[oldest]
    _STANDINGS[key] = (sharer, now + REMEMBERED_SECONDS)


def _ai_agents_url() -> str:
    from datalayer_core.utils.urls import DatalayerURLs

    return str(
        getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    ).rstrip("/")


async def _ask(path: str, bearer: str, params: Optional[Dict[str, str]] = None) -> Any:
    """What ai-agents answers a GET of its sessions API as the caller: the
    JSON of a 200, ``None`` for anything else (a refusal, no service, an
    answer that is not JSON).
    """
    import httpx

    from agent_runtimes.sessions.addresses import CLOUD
    from agent_runtimes.sessions.agents import runtime_locality

    url = _ai_agents_url()
    # A machine of one's own shares nothing: only a runtime on Datalayer asks.
    if not url or not bearer or runtime_locality() != CLOUD:
        return None
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{url}{SESSIONS_PATH}{path}",
                params=params or None,
                headers={"Authorization": f"Bearer {bearer}"},
            )
    except httpx.HTTPError as error:
        logger.warning(
            "ai-agents could not be asked what is shared: %s.", type(error).__name__
        )
        return None
    if response.status_code != 200:
        return None
    try:
        return response.json()
    except ValueError:
        return None


#: Who answers: ai-agents, or a test.
_asker: Dict[str, Callable[..., Awaitable[Any]]] = {"ask": _ask}


def use_shared_asker(asker: Optional[Callable[..., Awaitable[Any]]]) -> None:
    """Who answers what is shared: ai-agents, or a test; ``None`` for ai-agents.

    Parameters
    ----------
    asker : callable or None
        ``async (path, bearer, params) -> JSON or None``, as `_ask` answers.
    """
    _asker["ask"] = asker or _ask
    forget_shared()


def forget_shared() -> None:
    """Forget every answer (a test)."""
    _STANDINGS.clear()


def remembered_share(address: str, caller_uid: str) -> Optional[Share]:
    """What a session shared with a caller gives them, as the last answer
    still trusted said it; ``None`` when it is not shared with them, or was
    not asked.

    Parameters
    ----------
    address : str
        The session's address.
    caller_uid : str
        The caller's uid.

    Returns
    -------
    Share or None
        Who shared it, and the level they have in it.
    """
    remembered = _STANDINGS.get((address.upper(), caller_uid))
    if remembered and remembered[1] > time.monotonic():
        return remembered[0]
    return None


async def share_of(address: str, caller_uid: str, bearer: str) -> Optional[Share]:
    """What a session shared with a person gives them, or ``None`` when it
    is not shared with them.

    Parameters
    ----------
    address : str
        The session's address (``<AGENT_ULID>:<SESSION_ULID>``).
    caller_uid : str
        The person's uid.
    bearer : str
        Their own token: ai-agents is asked as them.

    Returns
    -------
    Share or None
        Who shared it with them and the level they have in it (`READ` or
        `WRITE`); ``None`` for a session that is not shared with them, for
        nobody, when the platform does not answer, and for an answer whose
        level is none.
    """
    if not caller_uid or not bearer or not address:
        return None
    key = (address.upper(), caller_uid)
    remembered = _STANDINGS.get(key)
    if remembered and remembered[1] > time.monotonic():
        return remembered[0]
    answer = await _asker["ask"](f"/{address.upper()}/sharing/mine", bearer, None)
    share: Optional[Share] = None
    if isinstance(answer, dict) and answer.get("standing") == "shared":
        share = _share(answer.get("shared_by_uid"), answer.get("level"))
    _remember(key, share)
    return share


async def shared_rows(
    agent_uid: str, caller_uid: str, bearer: str
) -> List[Dict[str, Any]]:
    """The open and paused sessions of an agent shared with a person, as
    ai-agents lists them; each is remembered as shared with them.

    Parameters
    ----------
    agent_uid : str
        The agent's ULID.
    caller_uid : str
        The person's uid.
    bearer : str
        Their own token.

    Returns
    -------
    list of dict
        The rows of ai-agents (``uid``, ``address``, ``owner_uid``,
        ``shared_by_uid``, ``shared_level``, …); none when nothing is
        shared with them or the platform does not answer. A row whose level
        is none is left out.
    """
    if not caller_uid or not bearer or not agent_uid:
        return []
    answer = await _asker["ask"](
        "", bearer, {"shared": "only", "agent_uid": agent_uid.upper(), "limit": "200"}
    )
    listed = answer.get("sessions") if isinstance(answer, dict) else None
    rows = [
        row
        for row in listed or []
        if isinstance(row, dict)
        and row.get("uid")
        and row.get("shared_level") in LEVELS
    ]
    for row in rows:
        address = str(row.get("address") or "").upper()
        if address:
            _remember(
                (address, caller_uid),
                _share(row.get("shared_by_uid"), row.get("shared_level")),
            )
    return rows
