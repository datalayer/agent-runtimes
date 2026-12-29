# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agents a poster may mention in a session: `mentionable_for`.

Anybody who may post in a session S may name, with ``@``, any other agent of
this runtime they may use themselves: one of their own, or one shared with
them to talk to (``execute``). Nothing else is offered: a mention never lends
an agent to somebody its owner did not let use it.

**One bounded read.** Everything but one thing is known in this process: the
agents of the runtime (`sessions.agents.every_sessions`), what each was made
with, whose deployment each serves (`principal.owner_of`) and who the
runtime is assigned to. What is not known is whether a deployment of another
account lets the caller in; it is asked of ai-agents once per *deployment*
(never per agent), all at once, and remembered a minute
(`agents.opening.ensure_may_open`). The agents a caller owns, and every agent
of a Preview runtime, cost no request. The answer holds at most
`MENTIONABLE_ROWS` agents.

**The account each runs as.** A deployment's agent runs as the account its
principal is of: its token says the account's uid and whether it is a team or
an organization. A Preview's agent runs as the person the runtime is assigned
to. ``same_account`` says an agent runs as the same account as S's own agent:
only then is it sent S's recent messages with a mention.
"""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Mapping, Optional, Set

from agent_runtimes.nexus.contract import MENTIONABLE_ROWS, Mentionable, RunsAs

__all__ = [
    "AgentHere",
    "agents_here",
    "mention_of",
    "mentionable_for",
    "runs_as_of",
]

#: What a mention may hold of a name: lowercase letters, digits and dashes.
_NOT_MENTIONABLE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class AgentHere:
    """An agent of this runtime, as a mention needs it.

    Attributes
    ----------
    agent_id : str
        Its id on this runtime.
    agent_uid : str
        Its ULID.
    name : str
        Its name, as people know it.
    emoji : str
        Its emoji, ``""`` for none.
    deployment : str
        The deployment it serves, ``""`` for a Preview's agent.
    account : str
        The uid of the account it runs as, ``""`` when nobody's.
    """

    agent_id: str
    agent_uid: str
    name: str
    emoji: str
    deployment: str
    account: str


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


def _account_of(deployment: str) -> str:
    """The account an agent runs as: its deployment's, else the runtime's person."""
    from agent_runtimes.agents.callers import runtime_owner_uid
    from agent_runtimes.agents.principal import owner_of

    return owner_of(deployment) if deployment else runtime_owner_uid()


def agents_here() -> List[AgentHere]:
    """
    The agents of this runtime, read in this process: no request.

    Returns
    -------
    list of AgentHere
        Each agent made with sessions, by name.
    """
    from agent_runtimes.agents.principal import deployment_of
    from agent_runtimes.routes.agents import get_stored_agent_spec
    from agent_runtimes.sessions.agents import every_sessions

    accounts: Dict[str, str] = {}
    here: List[AgentHere] = []
    for agent_id, sessions in every_sessions().items():
        stored = get_stored_agent_spec(agent_id)
        if not stored:
            continue
        spec = stored.get("agentspec")
        spec = spec if isinstance(spec, Mapping) else {}
        deployment = deployment_of(stored.get("agentspec_instance") or {})
        if deployment not in accounts:
            accounts[deployment] = _account_of(deployment)
        here.append(
            AgentHere(
                agent_id=agent_id,
                agent_uid=sessions.agent_uid,
                name=" ".join(
                    str(stored.get("name") or spec.get("name") or agent_id).split()
                ),
                emoji=str(spec.get("emoji") or stored.get("emoji") or "").strip(),
                deployment=deployment,
                account=accounts[deployment],
            )
        )
    return sorted(here, key=lambda agent: (agent.name.lower(), agent.agent_uid))


def _principal_claims(deployment: str) -> Dict[str, Any]:
    """What the token of a deployment's principal held here says, ``{}`` for none."""
    from agent_runtimes.agents import principal

    held = principal._HELD.get(deployment)  # noqa: SLF001 - the process's own record
    return principal._claims_of_held(held) if held else {}  # noqa: SLF001


def _owner_handle() -> str:
    """The handle of the person a Preview runtime is assigned to, as their token says."""
    from agent_runtimes.agents.callers import _unverified_claims, person_handle

    token = (os.environ.get("DATALAYER_USER_TOKEN") or "").strip()
    return person_handle(_unverified_claims(token)) if token else ""


def runs_as_of(agent: AgentHere, caller: Any = None) -> RunsAs:
    """
    The account an agent runs as: its policy and its bill.

    Parameters
    ----------
    agent : AgentHere
        The agent.
    caller : Caller, optional
        Who asks: their own handle names their own account.

    Returns
    -------
    RunsAs
        ``{kind, handle}``. The handle of a team or an organization this
        runtime was never told is its uid.
    """
    kind: Literal["user", "team", "organization"] = "user"
    handle = ""
    if agent.deployment:
        claims = _principal_claims(agent.deployment)
        if agent.account and claims.get("team_uid") == agent.account:
            kind = "team"
        elif agent.account and claims.get("org_uid") == agent.account:
            kind = "organization"
    else:
        handle = _owner_handle()
    if kind == "user" and caller is not None and caller.uid == agent.account:
        handle = str(getattr(caller, "handle", "") or "") or handle
    return {"kind": kind, "handle": handle or agent.account}


async def _usable(agents: List[AgentHere], caller: Any, bearer: str) -> Set[str]:
    """The ids of the agents a caller may talk to: one request per deployment
    of another account at most, all at once.
    """
    from agent_runtimes.agents.callers import runtime_owner_uid
    from agent_runtimes.agents.opening import NotLetIn, ensure_may_open

    kind = getattr(caller, "kind", "")
    if kind == "local":
        return {agent.agent_id for agent in agents}
    uid = str(getattr(caller, "uid", "") or "")
    if kind != "person" or not uid:
        # An embed, a visitor, a host or a channel's writer uses no agent of
        # its own: it mentions nobody.
        return set()
    usable = {
        agent.agent_id
        for agent in agents
        if agent.account == uid or (not agent.deployment and runtime_owner_uid() == uid)
    }
    asked = sorted(
        {
            agent.deployment
            for agent in agents
            if agent.deployment and agent.agent_id not in usable
        }
    )

    async def lets_in(deployment: str) -> Optional[str]:
        """Say the deployment when it lets the caller in, ``None`` when it refuses."""
        try:
            await ensure_may_open(deployment, caller, bearer)
        except NotLetIn as refused:
            if refused.status not in (401, 403, 404):
                raise
            return None
        return deployment

    let_in = {
        deployment
        for deployment in await asyncio.gather(*(lets_in(one) for one in asked))
        if deployment
    }
    return usable | {agent.agent_id for agent in agents if agent.deployment in let_in}


async def mentionable_for(live: Any, caller: Any) -> List[Mentionable]:
    """
    The agents a caller may mention in a held session (`MentionableFor`).

    Parameters
    ----------
    live : LiveSession
        The session S, which the caller may post in (the route checked it).
    caller : Caller
        Who asks.

    Returns
    -------
    list of Mentionable
        At most `MENTIONABLE_ROWS`, by name; never S's own agent.

    Raises
    ------
    NotLetIn
        When ai-agents could not say whether a deployment lets the caller in
        (503): no list is answered rather than a wrong one.
    """
    from agent_runtimes.context.identities import get_request_user_jwt

    here = agents_here()
    own = next((agent for agent in here if agent.agent_id == live.agent_id), None)
    others = [agent for agent in here if agent.agent_id != live.agent_id]
    usable = await _usable(others, caller, get_request_user_jwt() or "")
    taken: Set[str] = set()
    said: List[Mentionable] = []
    for agent in others:
        if agent.agent_id not in usable:
            continue
        said.append(
            {
                "agent_uid": agent.agent_uid,
                "name": agent.name,
                "mention": mention_of(agent.name, taken, agent.agent_uid),
                "emoji": agent.emoji,
                "runs_as": runs_as_of(agent, caller),
                "same_account": bool(
                    own is not None and agent.account and agent.account == own.account
                ),
                # Run in this runtime: the only reach of an agent made here.
                "reach": "runtime",
            }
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
