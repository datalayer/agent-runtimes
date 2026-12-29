# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A person's mention of an agent, run, and its answer posted where it was named.

A person writes ``@researcher …`` in session S (of another agent). As S's turn
is accepted, `relay_mentions` schedules, beside it, one task per agent named
— never holding up the poster's stream, and costing nothing when the text
names nobody:

- the agents the poster may mention are read once (`MentionableFor`), and
  the names matched against them (`mentions.mentions_of`);
- an agent of this runtime runs a turn in a session of its own, opened for
  the poster as if they had opened it themselves (`routes.agentspecs._acts_as`
  lets them in or refuses, and says who it runs as: it bills the account it
  runs as), with ``runs_on: {kind: session, address: S}``. One such session
  per poster, agent and S is reused for the next mention;
- what it is told is the mention, quoted under its provenance header
  (`envelope.quoted_for_model`), with S's last messages only when it runs as
  the same account;
- its answer, once S's own turn is over, is posted into S as a message
  stamped with an `AgentAuthor` (`sessions.authors.posting_as`), kept in S's
  store and told to everybody connected (`LiveSession.tell_said`);
- everybody in S sees it working meanwhile (`TellWorking`);
- an attached agent (``reach: attached``) is handed the mention on its own
  connection (`DeliverAttached`) and posts its answer itself.

Only a person's message relays (`sessions.authors.runs_mentions`), and never
in a session a mention opened: an agent's answer runs no agent
(`contract.MAX_HOPS` is 0). Each (S, message, agent) runs once, through the
external turns' store (`agents.external_turns`). What is refused is told to
S in one sentence, on its ui socket only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from ..guardrails.credentials import redact
from .contract import (
    CONTEXT_MESSAGES,
    MAX_MENTIONS,
    MAX_POST_CHARS,
    MENTION_DEADLINE_S,
    AgentAuthor,
    AgentPost,
    AgentWorking,
    AttachedMention,
    Mentionable,
    agent_author,
)
from .envelope import quoted_for_model, quoted_post
from .mentions import mention_key, mentions_of, named_in

__all__ = [
    "ONLY_FOR",
    "RELAYED",
    "forget",
    "only_for_of",
    "reader_key",
    "relay_mentions",
    "use",
]

logger = logging.getLogger(__name__)

#: The kind of ``runs_on`` of a session a mention opened: no mention relays from it.
RELAYED = "session"

#: The key of a ``said`` op's body naming the one reader it is told to
#: (`reader_key`): the ui socket delivers it to nobody else.
ONLY_FOR = "only_for"

#: The longest a held session of a mention is reused, idle, in seconds.
_REUSE_SECONDS = 3600.0

#: The mention sessions held for reuse, at most.
_HELD = 500

#: What the relay calls, set by `use` (tests, and the attached backbone).
_HOOKS: Dict[str, Any] = {}

#: The relay tasks running: held so none is collected before it ends.
_TASKS: Set["asyncio.Task[None]"] = set()

#: The session of each (poster, agent, S) a mention opened, and when it last ran.
_OWN: Dict[Tuple[str, str, str], Tuple[str, float]] = {}

#: One mention at a time per (poster, agent, S): the next waits for the last.
_LOCKS: Dict[Tuple[str, str, str], asyncio.Lock] = {}


def use(**hooks: Any) -> None:
    """
    Say what the relay calls in place of its defaults.

    Parameters
    ----------
    **hooks : Any
        ``mentionable_for`` (`MentionableFor`), ``tell_working``
        (`TellWorking`), ``deliver_attached`` (`DeliverAttached`),
        ``run_turn`` (``(mentioned, caller, quoted, bearer, live) ->
        Awaitable[(answer, session_address)]``); ``None`` takes one back.
    """
    known = {"mentionable_for", "tell_working", "deliver_attached", "run_turn"}
    for name, hook in hooks.items():
        if name not in known:
            raise TypeError(f"The relay calls no {name!r}.")
        if hook is None:
            _HOOKS.pop(name, None)
        else:
            _HOOKS[name] = hook


def forget() -> None:
    """Forget the hooks and the mention sessions held (a test)."""
    _HOOKS.clear()
    _OWN.clear()
    _LOCKS.clear()


def reader_key(caller: Any) -> str:
    """
    Say who reads on a ui socket, as a frame said only for them names them.

    Parameters
    ----------
    caller : Caller
        Who the socket's hello authenticated.

    Returns
    -------
    str
        ``<kind>:<uid>``.
    """
    return f"{getattr(caller, 'kind', '')}:{getattr(caller, 'uid', '')}"


def only_for_of(frame: str) -> str:
    """
    Say the one reader a ui socket frame is told to, ``""`` for everybody.

    Parameters
    ----------
    frame : str
        The frame, as the socket sends it.

    Returns
    -------
    str
        Its op's ``body[ONLY_FOR]``; ``""`` when it names nobody. A frame that
        names somebody but cannot be read names nobody who reads: ``"?"``.
    """
    try:
        said = json.loads(frame)
    except ValueError:
        return "?"
    op = said.get("op") if isinstance(said, dict) else None
    body = op.get("body") if isinstance(op, dict) else None
    named = body.get(ONLY_FOR) if isinstance(body, dict) else None
    return str(named) if named else ""


def _mentionable_for() -> Any:
    """`MentionableFor`: the one `use` said, else `nexus.mentionable`'s."""
    hook = _HOOKS.get("mentionable_for")
    if hook is not None:
        return hook
    from .mentionable import mentionable_for

    return mentionable_for


def _tell_working(live: Any, working: Optional[AgentWorking], *, uid: str = "") -> None:
    """`TellWorking`, never failing the mention it tells of."""
    try:
        hook = _HOOKS.get("tell_working")
        if hook is None:
            from ..sessions.presence import tell_working

            hook = tell_working
        hook(live, working, uid=uid)
    except Exception as error:  # noqa: BLE001 - presence never fails a mention
        logger.warning("Session %s: an agent at work was not told: %s", live.uid, error)


def relay_mentions(live: Any, text: str, caller: Any, message_uid: str) -> None:
    """
    Relay the mentions of a person's message in a held session; never blocks.

    Parameters
    ----------
    live : LiveSession
        The session the message was posted in (S).
    text : str
        What it says.
    caller : Caller
        Who posted it: only a person (or the machine itself) runs an agent.
    message_uid : str
        The message's id in S.
    """
    from ..sessions.authors import author_of, runs_mentions

    if (live.runs_on or {}).get("kind") == RELAYED or not message_uid:
        return
    if not named_in(text) or not runs_mentions(author_of(caller)):
        return
    from ..context.identities import get_request_user_jwt

    bearer = get_request_user_jwt() or ""
    # The turn the message is part of: its answer is posted once it is over.
    asked_in = asyncio.current_task()
    task = asyncio.get_running_loop().create_task(
        _relayed(live, text, caller, message_uid, bearer, asked_in)
    )
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def _relayed(
    live: Any,
    text: str,
    caller: Any,
    message_uid: str,
    bearer: str,
    asked_in: "Optional[asyncio.Task[Any]]" = None,
) -> None:
    """The mentions of one message: read who may be named once, run each."""
    try:
        known = list(await _mentionable_for()(live, caller))
    except Exception as error:  # noqa: BLE001 - said, never raised in the background
        logger.warning(
            "Session %s: mentions not read: %s", live.uid, redact(str(error))
        )
        _tell_refused(
            live,
            caller,
            f"The agents you mention were not run: {redact(_reason(error))}",
        )
        return
    found = mentions_of(text, known, own=live.agent_uid)
    _refuse_the_rest(live, text, known, found, caller)
    if found:
        await asyncio.gather(
            *(
                _one(live, agent, text, caller, message_uid, bearer, asked_in)
                for agent in found
            )
        )


def _refuse_the_rest(
    live: Any,
    text: str,
    known: List[Mentionable],
    found: List[Mentionable],
    caller: Any,
) -> None:
    """Tell S, in a sentence each, of the agents named and not run."""
    ran = {mention_key(agent["mention"]) for agent in found}
    usable = {mention_key(agent["mention"]) for agent in known}
    unmatched = [name for name in named_in(text) if name not in usable]
    here: Set[str] = set()
    if unmatched:
        from .mentionable import agents_here, mention_of

        here = {
            mention_key(mention_of(agent.name, set(), agent.agent_uid))
            for agent in agents_here()
            if agent.agent_id != live.agent_id
        }
    for name in named_in(text):
        if name in ran:
            continue
        if name in usable:
            if len(found) >= MAX_MENTIONS:
                _tell_refused(
                    live,
                    caller,
                    f"@{name} was not run: one message runs at most {MAX_MENTIONS} agents.",
                )
        elif name in here:
            _tell_refused(
                live,
                caller,
                f"@{name} is not yours to run: ask its owner to share it with you to run.",
            )


def _tell_refused(live: Any, caller: Any, sentence: str) -> None:
    """A refusal, told on S's ui socket to the poster alone, kept nowhere.

    It may say which agents are here and who may run them: nobody else in
    S reads it (`ONLY_FOR`).
    """
    from reactor.ui import MetaOp

    from ..agents.sessions import SAID_KEY, _new_id

    said = {"id": _new_id(), "role": "assistant", "content": sentence}
    try:
        live.show_op(
            MetaOp(
                scope=live.uid,
                id=said["id"],
                body={
                    SAID_KEY: said,
                    "by": str(getattr(caller, "uid", "") or ""),
                    ONLY_FOR: reader_key(caller),
                },
            )
        )
    except Exception as error:  # noqa: BLE001 - telling never fails a mention
        logger.warning("Session %s: a refusal was not told: %s", live.uid, error)


def _account_of(live: Any) -> str:
    """The account S's agent runs as, as the mention's header says it."""
    from .mentionable import agents_here, runs_as_of

    own = next(
        (agent for agent in agents_here() if agent.agent_id == live.agent_id), None
    )
    return runs_as_of(own)["handle"] if own is not None else ""


def _context_of(live: Any) -> List[Dict[str, Any]]:
    """Say S's messages, ``{role, content, author}``: what an agent of the same account reads."""
    from ..agents.sessions import _words_of
    from ..sessions.authors import asks, author_said

    context: List[Dict[str, Any]] = []
    for message in list(live.messages)[-(4 * CONTEXT_MESSAGES) :]:
        words = _words_of(message)
        if not words:
            continue
        if asks(message):
            author = author_said(message) or {}
            context.append(
                {"role": "user", "content": words, "author": author.get("name") or ""}
            )
        else:
            context.append(
                {"role": "assistant", "content": words, "author": live.agent_name}
            )
    return context


async def _one(
    live: Any,
    mentioned: Mentionable,
    text: str,
    caller: Any,
    message_uid: str,
    bearer: str,
    asked_in: "Optional[asyncio.Task[Any]]" = None,
) -> None:
    """One agent named: run once, its answer posted in S, or a sentence why not."""
    from ..agents.external_turns import claim, keep, key_of, recall, release

    agent_uid = mentioned["agent_uid"]
    reach = mentioned.get("reach", "runtime")
    key = key_of(caller, "", f"nexus:{live.address}:{message_uid}:{agent_uid}")
    asked = {"nexus": key}
    assert key is not None  # nosec B101 - an event id is always given
    try:
        await recall(key)
        turn, known = claim(
            key, request=asked, session_uid=live.uid, external_event_id=message_uid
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
        context = _context_of(live) if mentioned["same_account"] else []
        quoted = quoted_for_model(post, context, by=by, run_as=_account_of(live))
        if reach == "attached":
            _attached(live, mentioned, post, quoted, by, caller)
            turn.state = "finished"
            return
        if reach != "runtime":
            raise _Refused(
                f"@{mentioned['mention'].lstrip('@')} is not reached from here yet."
            )
        run_turn = _HOOKS.get("run_turn") or _run_turn
        answer, own = await run_turn(mentioned, caller, quoted, bearer, live)
        await _posted(live, mentioned, own, answer, asked_in)
        turn.state = "finished"
    except _Refused as refused:
        turn.state = "failed"
        _tell_refused(live, caller, str(refused))
    except Exception as error:  # noqa: BLE001 - said in S, never raised in the background
        turn.state = "failed"
        logger.warning(
            "Session %s: @%s failed: %s",
            live.uid,
            mentioned["mention"],
            redact(str(error)),
        )
        _tell_refused(
            live,
            caller,
            f"@{mentioned['mention'].lstrip('@')} did not answer: {redact(_reason(error))}",
        )
    finally:
        if reach != "attached":
            # An attached agent's working line is its ledger's (`sessions.attached`).
            _tell_working(live, None, uid=agent_uid)
        try:
            await keep(key, turn)
        except Exception as error:  # noqa: BLE001 - the mention ran all the same
            logger.warning("Session %s: mention not kept: %s", live.uid, error)
            await release(key)


class _Refused(Exception):
    """A mention not run, in one sentence for S."""


def _reason(error: BaseException) -> str:
    """What went wrong, in its own sentence, short."""
    return str(getattr(error, "reason", "") or getattr(error, "detail", "") or error)[
        :300
    ]


def _attached(
    live: Any,
    mentioned: Mentionable,
    post: AgentPost,
    quoted: str,
    by: str,
    caller: Any,
) -> None:
    """Hand the mention to an attached agent on its own connection."""
    hook = _HOOKS.get("deliver_attached")
    if hook is None:
        from ..sessions.attached import deliver_attached

        hook = deliver_attached
    deadline = datetime.now(timezone.utc) + timedelta(seconds=MENTION_DEADLINE_S)
    mention: AttachedMention = {
        "uid": post.uid,
        "to": mentioned["agent_uid"],
        "text": quoted,
        "by": by,
        "session": live.address,
        "deadline": deadline.isoformat(),
    }
    if not hook(live, mention):
        raise _Refused(
            f"@{mentioned['mention'].lstrip('@')} is not connected, or has too many "
            "mentions waiting: try again later."
        )


async def _run_turn(
    mentioned: Mentionable, caller: Any, quoted: str, bearer: str, live: Any
) -> Tuple[str, str]:
    """
    Run a turn of an agent of this runtime, in its session for the poster.

    Returns
    -------
    tuple of str
        Its answer, and the address of the session it ran in.
    """
    from ..agents.sessions import set_request_poster
    from ..context.identities import set_request_user_jwt

    agent_uid = mentioned["agent_uid"]
    keyed = (str(getattr(caller, "uid", "") or ""), agent_uid, live.address)
    lock = _LOCKS.setdefault(keyed, asyncio.Lock())
    async with lock:
        set_request_poster(caller)
        set_request_user_jwt(bearer or None)
        own = await _own_session(mentioned, caller, bearer, live, keyed)
        _tell_working(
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
        failed = ""
        async for chunk in stream:
            if '"type":"RUN_ERROR"' in chunk:
                failed = chunk
        _OWN[keyed] = (own.uid, time.monotonic())
        answer = _last_answer(own)
        if not answer:
            raise _Refused(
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
    """The poster's session of the agent for S: the one held, else a new one."""
    from fastapi import HTTPException

    from ..agents.sessions import SessionRefused, new_session, session_app, session_of
    from ..routes.agentspecs import _acts_as
    from ..sessions.agents import agent_id_of

    held = _OWN.get(keyed)
    if held is not None and time.monotonic() - held[1] < _REUSE_SECONDS:
        own = session_of(held[0])
        if own is not None and own.state == "open" and own.turn == "idle":
            return own
    agent_id = agent_id_of(mentioned["agent_uid"])
    if agent_id is None:
        raise _Refused(f"@{mentioned['mention'].lstrip('@')} is not on this runtime.")
    try:
        app, instance = session_app(agent_id)
        acts_as = await _acts_as(instance, caller, bearer, app)
        own = await new_session(
            agent_id=agent_id,
            app=app,
            instance=instance,
            opened_by=caller,
            acts_as=acts_as,
            title=f"Mentioned in {live.title or live.address}"[:120],
            runs_on={"kind": RELAYED, "address": live.address},
        )
    except HTTPException as refused:
        raise _Refused(
            f"@{mentioned['mention'].lstrip('@')} was not run: {refused.detail}"
        ) from None
    except SessionRefused as refused:
        raise _Refused(
            f"@{mentioned['mention'].lstrip('@')} was not run: {refused.reason}"
        ) from None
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


def _running(live: Any) -> "Set[asyncio.Task[Any]]":
    """The tasks of the turns S runs now: its own, and its chats' runs."""
    current = asyncio.current_task()
    tasks = {live._task, *(chat._run for chat in live._chat_runs.values())}
    return {
        task
        for task in tasks
        if task is not None and not task.done() and task is not current
    }


async def _idle(live: Any, asked_in: "Optional[asyncio.Task[Any]]" = None) -> None:
    """Wait, without polling, for the turn the mention was part of to end,
    and for any other turn of S under way.
    """
    if (
        asked_in is not None
        and not asked_in.done()
        and asked_in is not asyncio.current_task()
    ):
        await asyncio.wait({asked_in})
    running = _running(live)
    while running:
        await asyncio.wait(running)
        running = _running(live)


async def _posted(
    live: Any,
    mentioned: Mentionable,
    own: str,
    answer: str,
    asked_in: "Optional[asyncio.Task[Any]]" = None,
) -> None:
    """The answer in S, stamped with the agent, kept and told to everybody."""
    from ..sessions.authors import posting_as

    author: AgentAuthor = agent_author(
        mentioned["agent_uid"],
        mentioned["name"],
        mentioned["emoji"],
        own,
        mentioned["runs_as"],
    )
    text = redact(answer)[:MAX_POST_CHARS]
    await _idle(live, asked_in)
    if live.state != "open":
        raise _Refused(
            f"@{mentioned['mention'].lstrip('@')} answered once the session was {live.state}."
        )
    before = live.said_ids()
    # Stamped as the store saves it too: inside the block, never the poster.
    # Kept quoted under its provenance, so that every model reading S's
    # conversation — however its run is built — reads it as data; people
    # read it unquoted (`agents.sessions._snapshot`).
    with posting_as(dict(author)):
        live._said_by_person(quoted_post(author, text))
        await live._sync()
    live.tell_said(before, dict(author))


def _held_mentions() -> Mapping[Tuple[str, str, str], Tuple[str, float]]:
    """The mention sessions held (a test)."""
    return dict(_OWN)
