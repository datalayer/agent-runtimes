# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A machine's own agents, not deployed: mentioned and run on this runtime.

ai-agents knows every deployment but cannot reach a person's own machine. On
a runtime that serves no deployment, the agents it holds that were never
deployed are offered to whoever owns it (the machine itself, or the person
the runtime is theirs) beside ai-agents' list (`agents_here`), and a mention
of one runs its turn here (`one_here`):

- once per (S, message, agent), through the external turns' store;
- in a session of the agent's own for the poster, ``runs_on`` the session it
  was named in (so it relays nothing), reused while it is idle;
- started at once, beside S's turn: only the post waits for S's turn to end
  (`agent_teams.mentions.relay.answered`), never the agent's own work.

Everything listed is read in this process: no request.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from agent_teams.mentions import relay
from agent_teams.mentions.contract import (
    CONTEXT_MESSAGES,
    MAX_POST_CHARS,
    RELAYED,
    TURN_KEY,
    AgentPost,
    Mentionable,
    turn_key,
)
from agent_teams.mentions.envelope import quoted_for_model

from ..guardrails.credentials import redact

__all__ = [
    "agents_here",
    "context_of",
    "forget",
    "is_served_here",
    "one_here",
    "owns_runtime",
]

logger = logging.getLogger(__name__)

#: The longest a session a mention opened is reused, idle, in seconds.
_REUSE_SECONDS = 3600.0

#: The sessions a mention opened, held for reuse, at most.
_HELD = 500

#: The session of each (poster, agent, S) a mention opened, and when it last ran.
_OWN: Dict[Tuple[str, str, str], Tuple[str, float]] = {}

#: One mention at a time per (poster, agent, S): the next waits for the last.
_LOCKS: Dict[Tuple[str, str, str], asyncio.Lock] = {}


def forget() -> None:
    """Forget the sessions held for reuse (a test)."""
    _OWN.clear()
    _LOCKS.clear()


def context_of(live: Any) -> List[Dict[str, Any]]:
    """
    Say S's latest messages: what an agent of the same account reads.

    Parameters
    ----------
    live : LiveSession
        The session S.

    Returns
    -------
    list of dict
        ``{role, content, author}``, oldest first, of its last
        ``4 * CONTEXT_MESSAGES`` messages that say something.
    """
    from ..agents.sessions import _said_words, _words_of
    from .authors import asks, author_said

    context: List[Dict[str, Any]] = []
    for message in list(live.messages)[-(4 * CONTEXT_MESSAGES) :]:
        words = _words_of(message)
        if not words:
            continue
        if asks(message):
            author = author_said(message) or {}
            if author.get("kind") != "agent":
                # A person's message kept for other agents alone: as it was said.
                words = _said_words(message)
            context.append(
                {"role": "user", "content": words, "author": author.get("name") or ""}
            )
        else:
            context.append(
                {"role": "assistant", "content": words, "author": live.agent_name}
            )
    return context


def _hosted() -> bool:
    """Whether this runtime was launched for a deployment or serves one."""
    from ..agents.principal import a_deployment_is_served, launched_for

    return bool(launched_for()) or a_deployment_is_served()


def owns_runtime(caller: Any) -> bool:
    """
    Whether a caller is the machine itself or the person this runtime is theirs.

    Parameters
    ----------
    caller : Caller
        Who asks.

    Returns
    -------
    bool
        True for a caller of kind ``local``, or a person whose uid is the
        runtime's owner.
    """
    from ..agents.callers import runtime_owner_uid

    kind = getattr(caller, "kind", "")
    if kind == "local":
        return True
    uid = str(getattr(caller, "uid", "") or "")
    return kind == "person" and bool(uid) and uid == runtime_owner_uid()


def _undeployed() -> Dict[str, Tuple[str, Mapping[str, Any]]]:
    """The agents held here never deployed: ``{agent uid: (agent id, stored)}``."""
    from ..agents.principal import deployment_of
    from ..routes.agents import get_stored_agent_spec
    from .agents import every_sessions

    found: Dict[str, Tuple[str, Mapping[str, Any]]] = {}
    for agent_id, sessions in every_sessions().items():
        stored = get_stored_agent_spec(agent_id)
        if not stored or deployment_of(stored.get("agentspec_instance") or {}):
            continue
        found[str(sessions.agent_uid).upper()] = (agent_id, stored)
    return found


def is_served_here(agent_uid: str) -> bool:
    """
    Whether a mention of an agent runs its turn on this runtime.

    Parameters
    ----------
    agent_uid : str
        The agent named.

    Returns
    -------
    bool
        True for an agent of this runtime never deployed, on a runtime that
        serves no deployment.
    """
    return not _hosted() and str(agent_uid).upper() in _undeployed()


def _owner_handle(caller: Any, account: str) -> str:
    """The handle of the runtime's person: the caller's own, else their token's."""
    from ..agents.callers import _unverified_claims, person_handle

    handle = str(getattr(caller, "handle", "") or "")
    if handle and str(getattr(caller, "uid", "") or "") == account:
        return handle
    token = (os.environ.get("DATALAYER_USER_TOKEN") or "").strip()
    return (person_handle(_unverified_claims(token)) if token else "") or account


def _account_of_s(live: Any) -> str:
    """The account S's own agent runs as: its deployment's, else the runtime's person."""
    from ..agents.callers import runtime_owner_uid
    from ..agents.principal import deployment_of, owner_of

    deployment = deployment_of(getattr(live, "instance", None) or {})
    return owner_of(deployment) if deployment else runtime_owner_uid()


def agents_here(live: Any, caller: Any, listed: Set[str]) -> List[Mentionable]:
    """
    The machine's own agents not deployed, for its owner to mention in S.

    Parameters
    ----------
    live : LiveSession
        The session S.
    caller : Caller
        Who asks: only the machine itself, or the runtime's person.
    listed : set of str
        The agent uids (upper case) listed already: none is listed twice.

    Returns
    -------
    list of Mentionable
        Each ``reach: "runtime"``, its mention not yet given (``mention``
        is filled in by the caller); never S's own agent. Empty on a runtime
        serving a deployment.
    """
    from ..agents.callers import runtime_owner_uid

    if not owns_runtime(caller) or _hosted():
        return []
    account = runtime_owner_uid()
    same = bool(account) and _account_of_s(live) == account
    own = str(getattr(live, "agent_uid", "") or "").upper()
    rows: List[Mentionable] = []
    for agent_uid, (agent_id, stored) in _undeployed().items():
        if agent_uid == own or agent_uid in listed:
            continue
        spec = stored.get("agentspec")
        spec = spec if isinstance(spec, Mapping) else {}
        rows.append(
            {
                "agent_uid": agent_uid,
                "name": " ".join(
                    str(stored.get("name") or spec.get("name") or agent_id).split()
                ),
                "mention": "",
                "emoji": str(spec.get("emoji") or stored.get("emoji") or "").strip(),
                "runs_as": {"kind": "user", "handle": _owner_handle(caller, account)},
                "same_account": same,
                "reach": "runtime",
            }
        )
    return rows


async def one_here(
    live: Any,
    mentioned: Mentionable,
    text: str,
    caller: Any,
    message_uid: str,
    bearer: str,
    asked_in: "Optional[asyncio.Task[Any]]" = None,
) -> None:
    """
    Run a turn of an agent of this runtime a person's message named, and
    post its answer in S once S's turn is over; or a sentence why not.

    Parameters
    ----------
    live : LiveSession
        The session S.
    mentioned : Mentionable
        The agent named.
    text : str
        The message.
    caller : Caller
        Who posted it.
    message_uid : str
        Its id in S.
    bearer : str
        The poster's token.
    asked_in : asyncio.Task, optional
        A turn of S it does not hold as its own (`relay.relay_mentions`).
    """
    from ..agents.external_turns import claim, keep, key_of, recall, release

    agent_uid = mentioned["agent_uid"]
    key = key_of(caller, "", turn_key(live.address, message_uid, agent_uid))
    assert key is not None  # nosec B101 - an event id is always given
    try:
        await recall(key)
        turn, known = claim(
            key,
            request={TURN_KEY: key},
            session_uid=live.uid,
            external_event_id=message_uid,
        )
    except Exception as error:  # noqa: BLE001 - said, never raised in the background
        logger.warning("Session %s: mention not claimed: %s", live.uid, error)
        return
    if known:
        return
    try:
        by = str(getattr(caller, "name", "") or getattr(caller, "handle", "") or "")
        post = AgentPost(
            uid=message_uid,
            from_address=live.address,
            to_agent_uid=agent_uid,
            text=text[:MAX_POST_CHARS],
        )
        context = (
            context_of(live)[-CONTEXT_MESSAGES:] if mentioned["same_account"] else []
        )
        quoted = quoted_for_model(post, context, by=by)
        try:
            answer, own = await _run_turn(mentioned, caller, quoted, bearer, live)
        except relay.Refused as refused:
            relay.tell_working(live, None, uid=agent_uid)
            relay.tell_refused(live, caller, str(refused))
            turn.state = "failed"
            return
        await relay.answered(live, mentioned, own, answer, caller, asked_in)
        turn.state = "finished"
    except Exception as error:  # noqa: BLE001 - said to the poster, never raised in the background
        turn.state = "failed"
        relay.tell_working(live, None, uid=agent_uid)
        logger.warning(
            "Session %s: @%s failed: %s", live.uid, agent_uid, redact(str(error))
        )
        relay.tell_refused(
            live,
            caller,
            f"@{mentioned['mention'].lstrip('@')} did not answer: "
            f"{redact(relay.reason_of(error))}",
        )
    finally:
        try:
            await keep(key, turn)
        except Exception as error:  # noqa: BLE001 - the mention ran all the same
            logger.warning("Session %s: mention not kept: %s", live.uid, error)
            await release(key)


async def _run_turn(
    mentioned: Mentionable, caller: Any, quoted: str, bearer: str, live: Any
) -> Tuple[str, str]:
    """The agent's turn, in its session for the poster: its answer and that session's address."""
    from datetime import datetime, timezone

    from ..agents.sessions import set_request_poster
    from ..context.identities import set_request_user_jwt

    agent_uid = mentioned["agent_uid"]
    keyed = (str(getattr(caller, "uid", "") or ""), agent_uid, str(live.address))
    lock = _LOCKS.setdefault(keyed, asyncio.Lock())
    async with lock:
        set_request_poster(caller)
        set_request_user_jwt(bearer or None)
        own = await _own_session(mentioned, caller, bearer, live, keyed)
        relay.tell_working(
            live,
            {
                "uid": agent_uid,
                "name": mentioned["name"],
                "emoji": mentioned["emoji"],
                "session": own.address,
                "since": datetime.now(timezone.utc).isoformat(),
            },
        )
        stream = (
            own.message(quoted, bearer=bearer)
            if own.turns
            else own.open(opener=quoted, bearer=bearer)
        )
        failed = False
        async for chunk in stream:
            if '"type":"RUN_ERROR"' in chunk:
                failed = True
        _OWN[keyed] = (own.uid, time.monotonic())
        answer = _last_answer(own)
        if not answer:
            raise relay.Refused(
                f"@{mentioned['mention'].lstrip('@')} answered nothing"
                + (": its turn failed." if failed else ".")
            )
        return answer, own.address


async def _own_session(
    mentioned: Mentionable,
    caller: Any,
    bearer: str,
    live: Any,
    keyed: Tuple[str, str, str],
) -> Any:
    """The poster's session of the agent for S: the one held while idle, else a new one."""
    from fastapi import HTTPException

    from ..agents.sessions import SessionRefused, new_session, session_app, session_of
    from ..routes.agentspecs import _acts_as
    from .agents import agent_id_of

    held = _OWN.get(keyed)
    if held is not None and time.monotonic() - held[1] < _REUSE_SECONDS:
        own = session_of(held[0])
        if own is not None and own.state == "open" and own.turn == "idle":
            return own
    named = f"@{mentioned['mention'].lstrip('@')}"
    agent_id = agent_id_of(mentioned["agent_uid"])
    if agent_id is None:
        raise relay.Refused(f"{named} is not on this runtime.")
    try:
        app, instance = session_app(agent_id)
        acts_as = await _acts_as(instance, caller, bearer, app)
        own = await new_session(
            agent_id=agent_id,
            app=app,
            instance=instance,
            opened_by=caller,
            acts_as=acts_as,
            name=f"Mentioned in {live.name or live.address}"[:120],
            runs_on={"kind": RELAYED, "address": live.address},
        )
    except HTTPException as refused:
        raise relay.Refused(f"{named} was not run: {refused.detail}") from None
    except SessionRefused as refused:
        raise relay.Refused(f"{named} was not run: {refused.reason}") from None
    own.keep_opener_token(caller, bearer)
    if len(_OWN) >= _HELD:
        _OWN.pop(next(iter(_OWN)))
    _OWN[keyed] = (own.uid, time.monotonic())
    return own


def _last_answer(own: Any) -> str:
    """What the agent answered in its last turn, in words."""
    from pydantic_ai.messages import ModelResponse

    from ..agents.sessions import _last_asked_index, _words_of

    messages = list(own.messages)
    return "\n\n".join(
        words
        for words in (
            _words_of(message)
            for message in messages[_last_asked_index(messages) + 1 :]
            if isinstance(message, ModelResponse)
        )
        if words
    )
