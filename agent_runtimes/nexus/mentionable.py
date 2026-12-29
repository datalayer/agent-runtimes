# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agents a poster may mention in a session: `mentionable_for`.

Who may be mentioned is decided by ai-agents, the one place that knows every
deployment, who may open it and the account it runs as
(``GET /api/ai-agents/v1/agents/sessions/{address}/mentionable``, asked with
the poster's own token): the agents they may open a session of now, never the
session's own. The coding agents attached to the session are added from its
ledger, in memory (`sessions.attached`), renamed when their mention collides
with one ai-agents gave.

**A machine's own agents.** ai-agents cannot reach a person's own machine:
on a runtime serving no deployment, the agents it holds that were never
deployed are added for the machine itself and the runtime's person, read in
this process (`nexus.here.agents_here`), and a mention of one runs here.

**One bounded read.** One request per poster and session at most every
`LISTED_SECONDS`; ai-agents answers it in three bounded reads of its own. The
answer holds at most `MENTIONABLE_ROWS` agents. ``same_account`` says an agent
runs as the same account as S's own agent: only then is it sent S's recent
messages with a mention.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple, cast

from agent_runtimes.nexus.contract import MENTIONABLE_ROWS, Mentionable

__all__ = [
    "LISTED_SECONDS",
    "bearer_of",
    "forget",
    "mention_of",
    "invited_for",
    "mentionable_for",
    "use_lister",
]

#: What a mention may hold of a name: lowercase letters, digits and dashes.
_NOT_MENTIONABLE = re.compile(r"[^a-z0-9]+")

#: How long the list ai-agents answered a poster in a session is used again.
LISTED_SECONDS = 30.0

#: The lists held, at most.
_HELD = 500

#: Who answers the list: `_ask_ai_agents`, or a test's (`use_lister`).
Lister = Callable[[str, str], Awaitable[List[Mentionable]]]
_LISTER: Dict[str, Lister] = {}

#: (poster, session address) -> (when, the list ai-agents answered).
_LISTED: Dict[Tuple[str, str], Tuple[float, List[Mentionable]]] = {}


def use_lister(lister: Optional[Lister]) -> None:
    """
    Say who answers the agents a poster may mention, in place of ai-agents.

    Parameters
    ----------
    lister : callable or None
        ``(session address, bearer) -> Awaitable[list of Mentionable]``;
        ``None`` asks ai-agents again.
    """
    if lister is None:
        _LISTER.pop("lister", None)
    else:
        _LISTER["lister"] = lister
    _LISTED.clear()


def forget() -> None:
    """Forget the lists held (a test)."""
    _LISTED.clear()


def mention_of(name: str, taken: Set[str], agent_uid: str) -> str:
    """
    What is typed to name an agent: ``@researcher`` for *Researcher*.

    Parameters
    ----------
    name : str
        The agent's name.
    taken : set of str
        The mentions already given in the same answer; the one returned is
        added to it.
    agent_uid : str
        The agent's ULID: an agent whose name gives a mention already taken
        is told apart by the end of it.

    Returns
    -------
    str
        The mention, ``@`` and lowercase letters, digits and dashes.
    """
    slug = _NOT_MENTIONABLE.sub("-", name.lower()).strip("-")[:40] or "agent"
    said = f"@{slug}"
    if said in taken:
        said = f"@{slug}-{agent_uid[-4:].lower()}"
    taken.add(said)
    return said


def bearer_of(caller: Any) -> str:
    """
    Say the token a poster is asked about at ai-agents with.

    Parameters
    ----------
    caller : Caller
        The poster.

    Returns
    -------
    str
        A person's own token of the request; for the machine itself, the
        token of the person the runtime is theirs (``DATALAYER_USER_TOKEN``);
        ``""`` for nobody's.
    """
    from agent_runtimes.context.identities import get_request_user_jwt

    if getattr(caller, "kind", "") == "local":
        return (
            get_request_user_jwt() or os.environ.get("DATALAYER_USER_TOKEN") or ""
        ).strip()
    return (get_request_user_jwt() or "").strip()


async def _ask_ai_agents(address: str, bearer: str) -> List[Mentionable]:
    """The list ai-agents answers; `NotLetIn` (503) when it does not answer one."""
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents.opening import NotLetIn

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        raise NotLetIn(
            503, "Who may be mentioned cannot be asked: no ai-agents is configured."
        )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            answered = await client.get(
                f"{url.rstrip('/')}/api/ai-agents/v1/agents/sessions/{address}/mentionable",
                headers={"Authorization": f"Bearer {bearer}"},
            )
    except httpx.HTTPError as error:
        raise NotLetIn(
            503, f"ai-agents could not be asked who may be mentioned: {error}."
        ) from None
    if answered.status_code >= 300:
        try:
            detail = str((answered.json() or {}).get("detail") or "")
        except ValueError:
            detail = ""
        raise NotLetIn(
            503,
            detail
            or f"ai-agents did not say who may be mentioned ({answered.status_code}).",
        )
    agents = (answered.json() or {}).get("agents")
    if not isinstance(agents, list):
        raise NotLetIn(503, "ai-agents did not say who may be mentioned.")
    return agents


async def _listed(live: Any, caller: Any) -> List[Mentionable]:
    """The agents ai-agents lets the poster mention in S, held `LISTED_SECONDS`."""
    bearer = bearer_of(caller)
    if not bearer:
        return []
    keyed = (str(getattr(caller, "uid", "") or ""), str(live.address))
    now = time.monotonic()
    held = _LISTED.get(keyed)
    if held is not None and now - held[0] < LISTED_SECONDS:
        return list(held[1])
    lister = _LISTER.get("lister") or _ask_ai_agents
    # Absent, a row's reach is the runtime's.
    rows = [
        cast(Mentionable, {"reach": "runtime", **row})
        for row in await lister(str(live.address), bearer)
    ]
    if len(_LISTED) >= _HELD:
        _LISTED.pop(next(iter(_LISTED)))
    _LISTED[keyed] = (now, rows)
    return list(rows)


#: How ai-agents marks a coding agent invited into the session (``reach``): never
#: run, only told not connected when it does not answer here (`invited_for`).
INVITED = "invited"


async def invited_for(live: Any, caller: Any) -> List[Mentionable]:
    """
    The coding agents invited into a session that are not connected to it now.

    Read from the answer `mentionable_for` read (ai-agents' rows marked
    ``reach: "invited"``, held `LISTED_SECONDS`): nothing more is asked. One
    whose agent the session's ledger holds reached is left out: it answers.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        Who posted.

    Returns
    -------
    list of Mentionable
        The rows of ai-agents, as it said them.
    """
    from agent_runtimes.sessions.attached import LEDGER

    if getattr(caller, "kind", "") not in ("person", "local"):
        return []
    reached = {
        uid.upper()
        for uid, entry in LEDGER.get(str(live.uid), {}).items()
        if entry.reached()
    }
    return [
        row
        for row in await _listed(live, caller)
        if row.get("reach") == INVITED
        and str(row.get("agent_uid") or "").upper() not in reached
    ]


async def mentionable_for(live: Any, caller: Any) -> List[Mentionable]:
    """
    The agents a caller may mention in a held session (`MentionableFor`).

    Parameters
    ----------
    live : LiveSession
        The session S, which the caller may post in (the route checked it).
    caller : Caller
        Who asks: a person, or the machine itself, mentions; anybody else
        (an embed, a visitor, a host, a channel's writer) mentions nobody.

    Returns
    -------
    list of Mentionable
        At most `MENTIONABLE_ROWS`, by name; never S's own agent.

    Raises
    ------
    NotLetIn
        When ai-agents did not answer (503): no list is answered rather than
        a wrong one.
    """
    if getattr(caller, "kind", "") not in ("person", "local"):
        return []
    from agent_runtimes.nexus.here import agents_here

    said = [
        row
        for row in await _listed(live, caller)
        if row["agent_uid"] != live.agent_uid and row.get("reach") != INVITED
    ]
    taken: Set[str] = {row["mention"] for row in said}
    listed = {str(row["agent_uid"]).upper() for row in said}
    for row in agents_here(live, caller, listed):
        said.append(
            {**row, "mention": mention_of(row["name"], taken, row["agent_uid"])}
        )
    said.extend(_attached(live, caller, taken))
    said.sort(key=lambda row: (row["name"].lower(), row["mention"]))
    return said[:MENTIONABLE_ROWS]


def _attached(live: Any, caller: Any, taken: Set[str]) -> List[Mentionable]:
    """
    The coding agents attached to the session, from its ledger in memory.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        Who asks: a person, or the machine itself, mentions them.
    taken : set of str
        The mentions of the runtime's agents: an attached agent's that
        collides takes its sponsor's handle, then the end of its uid.

    Returns
    -------
    list of Mentionable
        Each with ``reach: "attached"``.
    """
    from agent_runtimes.sessions.attached import mentionables

    if getattr(caller, "kind", "") not in ("person", "local"):
        return []
    rows: List[Mentionable] = []
    for row in mentionables(live):
        mention = row["mention"]
        if mention in taken:
            sponsor = _NOT_MENTIONABLE.sub("-", row["runs_as"]["handle"].lower())
            mention = f"{mention}-{sponsor.strip('-')}"
        if mention in taken:
            mention = f"{mention}-{row['agent_uid'][-4:].lower()}"
        taken.add(mention)
        rows.append({**row, "mention": mention})
    return rows
