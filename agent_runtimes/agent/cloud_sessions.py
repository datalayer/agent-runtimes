# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your sessions on Datalayer, as the Operator says them.

A cloud session is an ``AgentSession`` object the Operator alone writes, read
by its owner through Runtimes (``GET /api/runtimes/v1/sessions[?state=open|paused]``,
``GET /api/runtimes/v1/sessions/{uid}``) with their Datalayer token: which
sessions exist, each with its agent's ULID (its address), its state, its
name and turns as its runtime reported them, where it runs (``placement``,
``runtime_uid``) and its last activity. A session's conversation is its
runtime's while it runs, and the platform's while it is paused.

What no runtime holds — a session paused with its runtime, or ended — is
read from ai-agents, which keeps its conversation
(``GET /api/ai-agents/v1/agents/sessions/{address}/conversation``, each of
the person's messages with its ``metadata.author``), and so are the ended
ones listed (``GET /api/ai-agents/v1/agents/sessions?state=ended``) and every
person's sessions of an agent its owner asks for
(``…/sessions?agentspec_uid=…&everyone=true``).

An Operator, or ai-agents, that does not answer is a refusal, in one
sentence (`CloudSessionsRefused`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from agent_runtimes.agents.session_kinds import (
    agentspec_uid_of_runtime_agent,
    session_kind,
)

#: Where Runtimes serves the Operator's sessions API.
SESSIONS_PATH = "/api/runtimes/v1/sessions"

#: Where ai-agents lists the sessions it keeps, and their conversations.
KEPT_PATH = "/api/ai-agents/v1/agents/sessions"

#: The states the Operator holds; an ended session is nobody's.
LIVE_STATES = ("open", "paused")

#: A transport standing in for Runtimes in a test; ``None`` for the network.
_TRANSPORT: Optional[Any] = None


class CloudSessionsRefused(Exception):
    """Your sessions on Datalayer could not be read: said in one sentence."""


def use_operator_transport(transport: Optional[Any]) -> None:
    """What the reads of the Operator's sessions go through: an ``httpx``
    transport standing in for Runtimes in a test; ``None`` puts the network back.
    """
    global _TRANSPORT
    _TRANSPORT = transport


def _runtimes_url() -> str:
    from datalayer_core.utils.urls import DatalayerURLs

    url = str(getattr(DatalayerURLs.from_environment(), "runtimes_url", "") or "")
    if not url:
        raise CloudSessionsRefused(
            "Your sessions on Datalayer cannot be read: no runtimes service is configured (DATALAYER_RUNTIMES_URL)."
        )
    return url.rstrip("/")


async def _ask(token: str, path: str, params: Optional[Dict[str, str]] = None) -> Any:
    import httpx

    if not token:
        raise CloudSessionsRefused(
            "Your sessions on Datalayer are read with your token: sign in with `datalayer sign in`."
        )
    url = f"{_runtimes_url()}{SESSIONS_PATH}{path}"
    try:
        async with httpx.AsyncClient(timeout=10.0, transport=_TRANSPORT) as client:
            return await client.get(
                url, params=params or None, headers={"Authorization": f"Bearer {token}"}
            )
    except httpx.HTTPError as error:
        raise CloudSessionsRefused(
            f"Your sessions on Datalayer could not be read from {url}: {error}"
        ) from None


def _refused(response: Any) -> CloudSessionsRefused:
    try:
        detail = (response.json() or {}).get("detail")
    except ValueError:
        detail = None
    return CloudSessionsRefused(
        f"Datalayer refused to list your sessions ({response.status_code}): "
        f"{str(detail or response.text)[:200]}"
    )


async def operator_sessions(token: str, state: str = "") -> List[Dict[str, Any]]:
    """The person's open and paused sessions as the Operator answers them,
    only the ``state`` named when one is (``open`` or ``paused``).
    """
    response = await _ask(token, "", {"state": state} if state else None)
    if response.status_code >= 300:
        raise _refused(response)
    return [dict(one) for one in (response.json() or {}).get("sessions") or []]


async def operator_session(token: str, uid: str) -> Optional[Dict[str, Any]]:
    """One session as the Operator answers it, or ``None`` when it holds none
    of the caller's by that uid (not theirs, or ended: the record's then).
    """
    response = await _ask(token, f"/{uid}")
    if response.status_code == 404:
        return None
    if response.status_code >= 300:
        raise _refused(response)
    return dict((response.json() or {}).get("session") or {})


def _ai_agents_url() -> str:
    from datalayer_core.utils.urls import DatalayerURLs

    url = str(getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or "")
    if not url:
        raise CloudSessionsRefused(
            "Your kept sessions cannot be read: no ai-agents service is configured (DATALAYER_AI_AGENTS_URL)."
        )
    return url.rstrip("/")


async def _ask_kept(
    token: str, path: str, params: Optional[Dict[str, str]] = None
) -> Any:
    """A GET of ai-agents' sessions API (``path`` after `KEPT_PATH`), with the person's token."""
    import httpx

    if not token:
        raise CloudSessionsRefused(
            "Your sessions on Datalayer are read with your token: sign in with `datalayer sign in`."
        )
    url = f"{_ai_agents_url()}{KEPT_PATH}{path}"
    try:
        async with httpx.AsyncClient(timeout=20.0, transport=_TRANSPORT) as client:
            return await client.get(
                url, params=params or None, headers={"Authorization": f"Bearer {token}"}
            )
    except httpx.HTTPError as error:
        raise CloudSessionsRefused(
            f"Your kept sessions could not be read from {url}: {error}"
        ) from None


def _detail_of(response: Any) -> str:
    try:
        detail = (response.json() or {}).get("detail")
    except ValueError:
        detail = None
    return str(detail or response.text or response.status_code)[:300]


async def everyones_sessions(
    token: str, agentspec_uid: str, *, state: str = "", agent_uid: str = ""
) -> List[Dict[str, Any]]:
    """Every person's sessions of one agent the caller owns, as ai-agents
    lists them (``?agentspec_uid=…&everyone=true``): the open and paused ones
    the Operator holds, then the ended ones kept, each with whose it is
    (``owner_uid``), ``yours`` and ``joinable``. ``state`` narrows them
    (open, paused or ended), ``agent_uid`` to one agent ULID's.

    Raises
    ------
    CloudSessionsRefused
        Not the agent's owner (ai-agents' 403, its sentence said), or no answer.
    """
    params = {"agentspec_uid": agentspec_uid, "everyone": "true", "limit": "200"}
    if state:
        params["state"] = state
    if agent_uid:
        params["agent_uid"] = agent_uid
    response = await _ask_kept(token, "", params)
    if response.status_code == 403:
        # The server's own sentence: only the agent's owner reads them.
        raise CloudSessionsRefused(_detail_of(response))
    if response.status_code >= 300:
        raise CloudSessionsRefused(
            f"Everyone's sessions of {agentspec_uid} could not be read ({response.status_code}): {_detail_of(response)}"
        )
    return [dict(one) for one in (response.json() or {}).get("sessions") or []]


async def session_sharing(
    token: str, address: str, said: Optional[Mapping[str, Any]] = None
) -> Dict[str, Any]:
    """Who a session is shared with, as ai-agents keeps it
    (``GET|PUT …/sessions/{address}/sharing``): read, or with ``said`` — a
    sharing document, whole — said anew. Its person and the agent's owner
    alone read and say it.

    Parameters
    ----------
    token : str
        The person's token.
    address : str
        The session's address (``<AGENT_ULID>:<SESSION_ULID>``).
    said : Mapping or None
        The sharing to keep (``{access: {view, execute}}``); ``None`` reads.

    Returns
    -------
    dict
        ``sharing`` (who reads it at ``view``, who posts in it too at
        ``execute``), ``audience``, ``shared_by_uid``, and who it may name:
        ``collaborators`` (the agent's own, each ``{kind, uid, level}`` with
        the most a session gives them) and ``everyone`` (the agent is public).

    Raises
    ------
    CloudSessionsRefused
        The sentence of ai-agents when it refuses (not yours to share, no
        such session, somebody who is no collaborator of the agent), or no
        answer.
    """
    import httpx

    if not token:
        raise CloudSessionsRefused(
            "A session on Datalayer is shared with your token: sign in with `datalayer sign in`."
        )
    url = f"{_ai_agents_url()}{KEPT_PATH}/{address.upper()}/sharing"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=20.0, transport=_TRANSPORT) as client:
            response = (
                await client.get(url, headers=headers)
                if said is None
                else await client.put(url, headers=headers, json=dict(said))
            )
    except httpx.HTTPError as error:
        raise CloudSessionsRefused(
            f"The sharing of {address} could not be reached at {url}: {error}"
        ) from None
    if response.status_code >= 300:
        raise CloudSessionsRefused(_detail_of(response))
    return dict(response.json() or {})


async def session_info(token: str, address: str) -> Dict[str, Any]:
    """A session's information, in one answer of ai-agents
    (``GET …/sessions/{address}/info``): its name, state, agent and who it
    runs as, its person, what the caller is to it (``you``), its times,
    turns, tokens (``usage``) and credits, the runtime it runs on, who it is
    shared with and, for whoever says its sharing, the agent's collaborators,
    each person named.

    Raises
    ------
    CloudSessionsRefused
        The sentence of ai-agents (no such session for the caller), or no answer.
    """
    response = await _ask_kept(token, f"/{address.upper()}/info")
    if response.status_code >= 300:
        raise CloudSessionsRefused(_detail_of(response))
    return dict(response.json() or {})


async def rename_ended_session(token: str, address: str, name: str) -> Dict[str, Any]:
    """Rename a session no runtime holds (ended), as its person
    (``PATCH …/sessions/{address}``): ``{address, name, state}``. A live one
    is renamed on the runtime that holds it.

    Raises
    ------
    CloudSessionsRefused
        The sentence of ai-agents (not its person, a live one, too long), or no answer.
    """
    import httpx

    if not token:
        raise CloudSessionsRefused(
            "A session on Datalayer is renamed with your token: sign in with `datalayer sign in`."
        )
    url = f"{_ai_agents_url()}{KEPT_PATH}/{address.upper()}"
    try:
        async with httpx.AsyncClient(timeout=20.0, transport=_TRANSPORT) as client:
            response = await client.patch(
                url, headers={"Authorization": f"Bearer {token}"}, json={"name": name}
            )
    except httpx.HTTPError as error:
        raise CloudSessionsRefused(
            f"Session {address} could not be renamed at {url}: {error}"
        ) from None
    if response.status_code >= 300:
        raise CloudSessionsRefused(_detail_of(response))
    return dict(response.json() or {})


async def delete_session(token: str, address: str) -> Dict[str, Any]:
    """Delete one of the person's sessions for good, by its address, whether
    or not a runtime holds it (``DELETE …/sessions/{address}``): ai-agents has
    the Operator end it, on its runtime when one holds it, and deletes what
    the platform keeps of it. One request; no runtime is started. Answers
    ``{uid, address, ended, conversation_deleted}``.

    Raises
    ------
    CloudSessionsRefused
        The sentence of ai-agents (no such session of theirs, its runtime
        being paused or resumed), or no answer.
    """
    import httpx

    if not token:
        raise CloudSessionsRefused(
            "A session on Datalayer is deleted with your token: sign in with `datalayer sign in`."
        )
    url = f"{_ai_agents_url()}{KEPT_PATH}/{address.upper()}"
    try:
        async with httpx.AsyncClient(timeout=30.0, transport=_TRANSPORT) as client:
            response = await client.delete(
                url, headers={"Authorization": f"Bearer {token}"}
            )
    except httpx.HTTPError as error:
        raise CloudSessionsRefused(
            f"Session {address} could not be deleted at {url}: {type(error).__name__}. "
            "`agent sessions ls --cloud` says whether it is still there."
        ) from None
    if response.status_code >= 300:
        raise CloudSessionsRefused(_detail_of(response))
    return dict(response.json() or {})


async def shared_sessions(token: str, agent_uid: str = "") -> List[Dict[str, Any]]:
    """The sessions other people shared with the caller, as ai-agents lists
    them (``?shared=only``): the open and paused ones, then the ended ones
    kept, each with whose it is (``owner_uid``, named in ``owner``), who shared it
    (``shared_by_uid``, named in ``shared_by``), what it gives them (``shared_level``: ``view`` to
    read it, ``execute`` to post in it too) and ``joinable``; one agent
    ULID's with ``agent_uid``.

    Raises
    ------
    CloudSessionsRefused
        When ai-agents does not answer them.
    """
    params = {"shared": "only", "limit": "200"}
    if agent_uid:
        params["agent_uid"] = agent_uid
    response = await _ask_kept(token, "", params)
    if response.status_code >= 300:
        raise CloudSessionsRefused(
            f"The sessions shared with you could not be read ({response.status_code}): {_detail_of(response)}"
        )
    answered = response.json() or {}
    # Whose each is and who shared it, as ai-agents named them for the whole page.
    names = answered.get("names") or {}
    return [
        {
            **dict(one),
            "owner": names.get(str(one.get("owner_uid") or "")),
            "shared_by": names.get(str(one.get("shared_by_uid") or "")),
        }
        for one in answered.get("sessions") or []
    ]


async def ended_sessions(token: str, agent_uid: str = "") -> List[Dict[str, Any]]:
    """The person's ended sessions, whose conversations ai-agents keeps
    (``?state=ended``), most recently ended first; one agent ULID's with ``agent_uid``.

    Raises
    ------
    CloudSessionsRefused
        When ai-agents does not answer them.
    """
    params = {"state": "ended", "limit": "200"}
    if agent_uid:
        params["agent_uid"] = agent_uid
    response = await _ask_kept(token, "", params)
    if response.status_code >= 300:
        raise CloudSessionsRefused(
            f"Your ended sessions could not be read ({response.status_code}): {_detail_of(response)}"
        )
    return [dict(one) for one in (response.json() or {}).get("sessions") or []]


async def kept_conversation(token: str, address: str) -> Optional[Dict[str, Any]]:
    """The conversation ai-agents keeps of a session no runtime holds (paused
    with its runtime, or ended), by its address: the runtime's export
    (``messages`` with each request's ``metadata.author``, ``usage``…) plus
    ``kind`` (paused or ended), ``name``, ``turns``, ``at``, ``why``,
    ``owner_uid`` and ``joinable`` (another person's, read by the agent's
    owner). ``None`` when none of the caller's is kept there.

    Raises
    ------
    CloudSessionsRefused
        When ai-agents refuses otherwise, or does not answer.
    """
    response = await _ask_kept(token, f"/{address}/conversation")
    if response.status_code == 404:
        return None
    if response.status_code >= 300:
        raise CloudSessionsRefused(
            f"The conversation of {address} could not be read ({response.status_code}): {_detail_of(response)}"
        )
    return dict(response.json() or {})


def runs_on_of(answer: Mapping[str, Any]) -> Dict[str, Any]:
    """Where a session runs, in the record's words (``runs_on``), from the
    Operator's placement: AgentCore's ARN, a team run's execution, or a runtime.
    """
    placement = answer.get("placement") or {}
    if placement.get("engine") == "agentcore":
        return {
            "kind": "agentcore",
            "arn": (placement.get("agentcore") or {}).get("arn"),
        }
    if placement.get("engine") == "team_run":
        run = placement.get("teamRun") or {}
        return {"kind": "team_run", "execution_id": run.get("executionId")}
    runtime = answer.get("runtime_uid") or placement.get("runtimeUid")
    if runtime:
        return {"kind": "runtime", "uid": runtime}
    return {}


def _moment(epoch: Any) -> str:
    """An epoch in seconds as the record says a moment (ISO 8601, UTC), or ``""``."""
    if epoch in (None, ""):
        return ""
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()


def _scope_of(opened_by: str, owner_uid: str) -> str:
    """Whose a session is in its runtime's store, from who opened it as the
    Operator says it (``openedBy``): a person's uid as it is, a host's
    person's uid (``host:<uid>``), a principal's kind and uid
    (``principal:<uid>``); the owner's uid when nobody is said.
    """
    kind, _, uid = opened_by.partition(":")
    if kind == "host" and uid:
        return uid
    return opened_by or owner_uid


def as_listed(answer: Mapping[str, Any]) -> Dict[str, Any]:
    """An Operator's session in the shape the listings read (`describe`'s):
    its existence, address, state, place, name, turns and last activity,
    all the Operator's.
    """
    runs = answer.get("runs") or {}
    # Every session runs an agent (`runs.kind` agent): one naming its saved
    # agent spec (`agentspecUid`) is that spec's, the others the agent's own.
    spec = str(runs.get("agentSpecId") or "")
    agentspec_uid = str(
        runs.get("agentspecUid") or ""
    ) or agentspec_uid_of_runtime_agent(spec)
    kind = session_kind(agentspec_uid)
    last_activity = _moment(answer.get("last_activity_at"))
    agent_uid = str(answer.get("agent_uid") or answer.get("agentUid") or "")
    owner_uid = str((answer.get("owner") or {}).get("userUid") or "")
    opened_by = str(answer.get("opened_by") or "")
    opened_at = str(answer.get("opened_at") or answer.get("started_at") or "")
    return {
        "uid": str(answer.get("session_uid") or ""),
        "agent_uid": agent_uid,
        "address": str(answer.get("address") or "")
        or (f"{agent_uid}:{answer.get('session_uid')}" if agent_uid else ""),
        "state": str(answer.get("state") or ""),
        "kind": kind,
        "agentspec_uid": agentspec_uid,
        "deployment_uid": str(runs.get("deploymentUid") or ""),
        "agent": spec,
        "harness": str(runs.get("harness") or ""),
        "runs_on": runs_on_of(answer),
        "last_activity_at": last_activity,
        "paused_at": _moment(answer.get("paused_at")),
        "name": str(answer.get("name") or ""),
        "mode": _mode_of(answer),
        "turns": int(answer.get("turns") or 0),
        # What the runtime counted of it, as it reported it to the Operator.
        "usage": dict(answer.get("usage") or {}),
        "opened_at": opened_at,
        "started_at": opened_at or last_activity,
        "locality": "cloud",
        # Whose it is in its runtime's store (`agents.sessions.scope_of`): a
        # person's (a host's person's) by their uid, a principal's said with
        # its kind; the account's when the Operator names nobody else.
        "scope": _scope_of(opened_by, owner_uid),
        # Whose it is: the account it is held under, and the person who
        # opened it (a visitor on one of your agents is not you).
        "owner_uid": owner_uid,
        "opened_by": opened_by,
        # ``test`` for a session a test opened: the web lists real use only.
        "purpose": str(answer.get("purpose") or ""),
    }


def _mode_of(answer: Mapping[str, Any]) -> str:
    """The mode the Operator says a session is in: every session says one.

    Raises
    ------
    CloudSessionsRefused
        When the answer says none, or a word that is no mode.
    """
    from agent_teams.mentions.contract import MODES

    mode = answer.get("mode")
    if mode not in MODES:
        raise CloudSessionsRefused(
            f"Session {answer.get('address') or answer.get('session_uid')} says no "
            f"mode ({mode!r}): every session is in {' or '.join(MODES)} mode, "
            "said when it is created."
        )
    return str(mode)


async def live_sessions(token: str, state: str = "") -> List[Dict[str, Any]]:
    """The person's open and paused sessions on Datalayer (or those of one
    ``state``), newest activity first.
    """
    answers = await operator_sessions(token, state)
    listed = [as_listed(answer) for answer in answers]
    return sorted(listed, key=lambda one: one["last_activity_at"], reverse=True)


async def live_session(token: str, uid: str) -> Optional[Dict[str, Any]]:
    """One open or paused session on Datalayer, or ``None`` when the
    Operator holds none of the person's by that uid.
    """
    answer = await operator_session(token, uid)
    if answer is None:
        return None
    return as_listed(answer)


__all__ = [
    "CloudSessionsRefused",
    "KEPT_PATH",
    "LIVE_STATES",
    "SESSIONS_PATH",
    "as_listed",
    "delete_session",
    "ended_sessions",
    "everyones_sessions",
    "kept_conversation",
    "live_session",
    "live_sessions",
    "operator_session",
    "operator_sessions",
    "runs_on_of",
    "shared_sessions",
    "use_operator_transport",
]
