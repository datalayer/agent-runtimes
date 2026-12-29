# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A person's mention of an agent, relayed by ai-agents, its answer posted where it was named.

A person writes ``@researcher …`` in session S (of another agent). As S's turn
is accepted, `relay_mentions` schedules one task beside it — never holding up
the poster's stream, and costing nothing when the text names nobody:

- the agents the poster may mention are read once (`MentionableFor`: ai-agents'
  list, and the coding agents attached to S), and the names matched against
  them (`mentions.mentions_of`);
- every agent of a runtime named is handed to ai-agents in **one** call for the
  message, as the poster (``POST /api/ai-agents/v1/agents/sessions/{address}/mentions``):
  ai-agents is the one place that knows every deployment, who may open it and
  the account it runs as. It checks the poster may open each, runs each once
  per (S, message, agent) in a session of its own for the poster (billed to
  the account the agent runs as), tells it the mention quoted under its
  provenance header with S's messages only for an agent of the same account,
  and streams back what happens (`working`, `answered`, `refused`, `known`);
- each answer, once S's own turn is over, is posted into S as a message
  stamped with an `AgentAuthor` (`sessions.authors.posting_as`), kept quoted in
  S's store and told to everybody connected (`LiveSession.tell_said`). Each is
  posted in a task of its own while the stream is read on: one agent's answer
  waiting for S's turn never holds back another's working line or answer;
  the posts of a session go one at a time (`posting_lock`);
- everybody in S sees it working meanwhile (`TellWorking`);
- an attached agent (``reach: attached``) stays on this runtime: it is told
  the mention on S's ui socket, on its own connections alone
  (`DeliverAttached`, `ONLY_FOR`), never with S's messages
  (it reads the session itself), and posts its answer itself.

Only a person's message relays (`sessions.authors.runs_mentions`), and never
in a session a mention opened (its ``runs_on`` is ``{kind: session}``): an
agent's answer runs no agent (`contract.MAX_HOPS` is 0). What is refused is
told in one sentence to the poster alone, on S's ui socket (`ONLY_FOR`).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Dict, List, Optional, Set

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
    "posting_lock",
    "reader_key",
    "relay_mentions",
    "turns_over",
    "use",
]

logger = logging.getLogger(__name__)

#: The kind of ``runs_on`` of a session a mention opened: no mention relays from it.
RELAYED = "session"

#: The key of a ``said`` op's body naming the one reader it is told to
#: (`reader_key`): the ui socket delivers it to nobody else.
ONLY_FOR = "only_for"

#: The longest the answers wait for the turn their mention was part of, in seconds.
_TURN_WAIT_S = 600.0

#: What the relay calls, set by `use` (tests, and the attached backbone).
_HOOKS: Dict[str, Any] = {}

#: The relay tasks running: held so none is collected before it ends.
_TASKS: Set["asyncio.Task[None]"] = set()

#: ``(session address, body, bearer) -> AsyncIterator[event]``: ai-agents' relay.
HandOff = Any

#: The attribute of a held session holding its posting lock (`posting_lock`).
_POSTING = "_nexus_posting"


def posting_lock(live: Any) -> asyncio.Lock:
    """
    Say the lock a post into a session holds while it is kept and told.

    A post reads the ids said before it, keeps the message, saves, then tells
    what is new: two posts at once would each tell the other's message as
    theirs. Relayed answers and attached agents' posts hold it.

    Parameters
    ----------
    live : LiveSession
        The session.

    Returns
    -------
    asyncio.Lock
        Its lock, made at its first post and gone with the session.
    """
    lock = getattr(live, _POSTING, None)
    if lock is None:
        lock = asyncio.Lock()
        setattr(live, _POSTING, lock)
    return lock


def use(**hooks: Any) -> None:
    """
    Say what the relay calls in place of its defaults.

    Parameters
    ----------
    **hooks : Any
        ``mentionable_for`` (`MentionableFor`), ``tell_working``
        (`TellWorking`), ``deliver_attached`` (`DeliverAttached`),
        ``hand_off`` (``(address, body, bearer) -> AsyncIterator[dict]``:
        ai-agents' events); ``None`` takes one back.
    """
    known = {
        "mentionable_for",
        "invited_for",
        "tell_working",
        "deliver_attached",
        "hand_off",
    }
    for name, hook in hooks.items():
        if name not in known:
            raise TypeError(f"The relay calls no {name!r}.")
        if hook is None:
            _HOOKS.pop(name, None)
        else:
            _HOOKS[name] = hook


def forget() -> None:
    """Forget the hooks (a test)."""
    _HOOKS.clear()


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


def _invited_for() -> Any:
    """Who is invited into S and not connected (`mentionable.invited_for`), or the test's stand-in."""
    hook = _HOOKS.get("invited_for")
    if hook is not None:
        return hook
    if "mentionable_for" in _HOOKS:
        # Who may be named stands in: ai-agents' answer was not read, nobody is invited.
        async def nobody(live: Any, caller: Any) -> List[Mentionable]:
            return []

        return nobody
    from .mentionable import invited_for

    return invited_for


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


def relay_mentions(
    live: Any,
    text: str,
    caller: Any,
    message_uid: str,
    *,
    turn: "Optional[asyncio.Task[Any]]" = None,
) -> None:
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
    turn : asyncio.Task, optional
        The task of a turn S does not hold as its own (an AG-UI run, in its
        request's task): the answers are posted once it is over too. S's own
        turns (`LiveSession._task`, its chats' runs) are waited for anyway.
    """
    from ..sessions.authors import author_of, runs_mentions
    from .mentionable import bearer_of

    if (live.runs_on or {}).get("kind") == RELAYED or not message_uid:
        return
    if not named_in(text) or not runs_mentions(author_of(caller)):
        return
    # The poster's token, read in their request: what ai-agents is asked with.
    bearer = bearer_of(caller)
    task = asyncio.get_running_loop().create_task(
        _relayed(live, text, caller, message_uid, bearer, turn)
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
    """The mentions of one message: read who may be named once, hand them off."""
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
    from .here import is_served_here, one_here

    found = mentions_of(text, known, own=live.agent_uid)
    _refuse_over_the_cap(live, text, known, found, caller)
    try:
        # The rows of the same answer, held: nothing more is asked.
        invited = list(await _invited_for()(live, caller))
    except Exception:  # noqa: BLE001 - only a sentence rides on it
        invited = []
    _refuse_unknown(live, text, known, caller, invited)
    attached = [agent for agent in found if agent.get("reach") == "attached"]
    # A machine's own agent not deployed: ai-agents cannot reach it, it runs here.
    here = [
        agent
        for agent in found
        if agent.get("reach") != "attached" and is_served_here(agent["agent_uid"])
    ]
    handed = [
        agent
        for agent in found
        if agent.get("reach") != "attached" and agent not in here
    ]
    await asyncio.gather(
        *(_one_attached(live, agent, text, caller, message_uid) for agent in attached),
        *(
            one_here(live, agent, text, caller, message_uid, bearer, asked_in)
            for agent in here
        ),
        *(
            [_handed(live, handed, text, caller, message_uid, bearer, asked_in)]
            if handed
            else []
        ),
    )


def _refuse_over_the_cap(
    live: Any,
    text: str,
    known: List[Mentionable],
    found: List[Mentionable],
    caller: Any,
) -> None:
    """Tell the poster, in a sentence each, of the agents named past the cap."""
    ran = {mention_key(agent["mention"]) for agent in found}
    usable = {mention_key(agent["mention"]) for agent in known}
    for name in named_in(text):
        if name in usable and name not in ran and len(found) >= MAX_MENTIONS:
            _tell_refused(
                live,
                caller,
                f"@{name} was not run: one message runs at most {MAX_MENTIONS} agents.",
            )


#: Said of an attached agent a poster names that does not answer now.
NOT_CONNECTED = (
    "@{name} is not connected to this session now (its bridge is offline or was "
    "refused): it was not run."
)


def _own_mentions(live: Any) -> Set[str]:
    """What S's own agent is typed as: it answers every message anyway."""
    from .mentionable import mention_of

    names = {str(getattr(live, "agent_id", "") or "")}
    try:
        names.add(str(live.agent_name or ""))
    except Exception:  # noqa: BLE001 - a name not read is no name
        pass
    return {
        mention_key(mention_of(name, set(), "")) for name in names if name.strip()
    } | {mention_key(name) for name in names if name.strip()}


def _refuse_unknown(
    live: Any,
    text: str,
    known: List[Mentionable],
    caller: Any,
    invited: Optional[List[Mentionable]] = None,
) -> None:
    """Tell the poster of the attached agents they name that do not answer now.

    Only a name an attached agent is known by (`attached.offline_mentions`:
    one of S's that left or was refused, or a coding client's name), or that
    ai-agents lists as invited into S and not connected here (``invited``,
    renamed by its sponsor, its bridge refused before it ever connected), is
    said not run; S's own agent and a plain ``@word`` are left alone. Read
    from memory and from the one read of who may be named.
    """
    from ..sessions.attached import offline_mentions

    usable = {mention_key(agent["mention"]) for agent in known}
    unknown = [name for name in named_in(text) if name not in usable]
    if not unknown:
        return
    meant = (
        offline_mentions(live)
        | {mention_key(agent["mention"]) for agent in invited or []}
    ) - _own_mentions(live)
    for name in unknown:
        if name in meant:
            _tell_refused(live, caller, NOT_CONNECTED.format(name=name))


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


async def _hand_off(
    address: str, body: Dict[str, Any], bearer: str
) -> AsyncIterator[Dict[str, Any]]:
    """Relay one message's mentions through ai-agents: its events, one per line, as they come."""
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        raise _Refused(
            "The agents you mention were not run: no ai-agents is configured."
        )
    if not bearer:
        raise _Refused(
            "The agents you mention were not run: sign in to Datalayer to mention them."
        )
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, read=float(MENTION_DEADLINE_S))
    ) as client:
        async with client.stream(
            "POST",
            f"{url.rstrip('/')}/api/ai-agents/v1/agents/sessions/{address}/mentions",
            json=body,
            headers={"Authorization": f"Bearer {bearer}"},
        ) as answered:
            if answered.status_code >= 300:
                await answered.aread()
                try:
                    detail = str((answered.json() or {}).get("detail") or "")
                except ValueError:
                    detail = ""
                raise _Refused(
                    "The agents you mention were not run: "
                    + (detail or f"ai-agents answered {answered.status_code}.")
                )
            async for line in answered.aiter_lines():
                if line.strip():
                    event = json.loads(line)
                    if isinstance(event, dict):
                        yield event


async def _handed(
    live: Any,
    mentioned: List[Mentionable],
    text: str,
    caller: Any,
    message_uid: str,
    bearer: str,
    asked_in: "Optional[asyncio.Task[Any]]" = None,
) -> None:
    """Hand every agent of a runtime one message names to ai-agents in one call,
    and render what it streams back: at work, answered (posted in S as the
    agent), refused (to the poster alone), or relayed already.
    """
    rows = {agent["agent_uid"].upper(): agent for agent in mentioned}
    body: Dict[str, Any] = {
        "message_id": message_uid,
        "text": text[:MAX_POST_CHARS],
        "mentions": [agent["agent_uid"] for agent in mentioned],
    }
    if any(agent["same_account"] for agent in mentioned):
        # Read by ai-agents only for an agent of the same account as S's.
        body["context"] = _context_of(live)[-CONTEXT_MESSAGES:]
    pending = set(rows)
    hand_off = _HOOKS.get("hand_off") or _hand_off
    # Each answer is posted in a task of its own, the stream read on meanwhile:
    # an answer waiting for S's turn holds back no other agent's working line.
    answering: List["asyncio.Task[None]"] = []
    try:
        async for event in hand_off(live.address, body, bearer):
            uid = str(event.get("agent_uid") or "").upper()
            agent = rows.get(uid)
            if agent is None:
                continue
            said = event.get("event")
            if said == "working":
                # ai-agents says no session of the agent's own here: that
                # comes with its answer.
                _tell_working(
                    live,
                    {
                        "uid": agent["agent_uid"],
                        "name": agent["name"],
                        "emoji": agent["emoji"],
                        "session": "",
                        "since": str(
                            event.get("since") or datetime.now(timezone.utc).isoformat()
                        ),
                    },
                )
                continue
            pending.discard(uid)
            if said == "answered":
                task = asyncio.get_running_loop().create_task(
                    _answered(
                        live,
                        agent,
                        str(event.get("session") or ""),
                        str(event.get("text") or ""),
                        caller,
                        asked_in,
                    )
                )
                _TASKS.add(task)
                task.add_done_callback(_TASKS.discard)
                answering.append(task)
            elif said == "refused":
                _tell_working(live, None, uid=agent["agent_uid"])
                _tell_refused(
                    live, caller, redact(str(event.get("sentence") or ""))[:300]
                )
    except Exception as error:  # noqa: BLE001 - said to the poster, never raised in the background
        logger.warning(
            "Session %s: mentions not handed off: %s", live.uid, redact(str(error))
        )
        _tell_refused(
            live,
            caller,
            str(error)
            if isinstance(error, _Refused)
            else f"The agents you mention were not run: {redact(_reason(error))}",
        )
    for uid in pending:
        _tell_working(live, None, uid=rows[uid]["agent_uid"])
    if answering:
        await asyncio.gather(*answering)


async def _answered(
    live: Any,
    mentioned: Mentionable,
    own: str,
    answer: str,
    caller: Any,
    asked_in: "Optional[asyncio.Task[Any]]" = None,
) -> None:
    """One answer posted in S once its turn is over, or a sentence to the
    poster alone why not; the agent's working line ends either way.
    """
    try:
        await _posted(live, mentioned, own, answer, asked_in)
    except _Refused as refused:
        _tell_refused(live, caller, str(refused))
    except Exception as error:  # noqa: BLE001 - said to the poster, never raised in the background
        logger.warning(
            "Session %s: an answer was not posted: %s", live.uid, redact(str(error))
        )
        _tell_refused(
            live,
            caller,
            f"@{mentioned['mention'].lstrip('@')} answered, but its answer was not "
            f"posted: {redact(_reason(error))}",
        )
    finally:
        _tell_working(live, None, uid=mentioned["agent_uid"])


async def _one_attached(
    live: Any, mentioned: Mentionable, text: str, caller: Any, message_uid: str
) -> None:
    """An attached agent named: handed the mention once, or a sentence why not."""
    from ..agents.external_turns import claim, keep, key_of, recall, release

    agent_uid = mentioned["agent_uid"]
    key = key_of(caller, "", f"nexus:{live.address}:{message_uid}:{agent_uid}")
    assert key is not None  # nosec B101 - an event id is always given
    try:
        await recall(key)
        turn, known = claim(
            key,
            request={"nexus": key},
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
        # Never S's messages: the attached agent reads the session itself.
        _attached(live, mentioned, post, quoted_for_model(post, [], by=by), by, caller)
        turn.state = "finished"
    except _Refused as refused:
        turn.state = "failed"
        _tell_refused(live, caller, str(refused))
    except Exception as error:  # noqa: BLE001 - said to the poster, never raised in the background
        turn.state = "failed"
        _tell_refused(
            live,
            caller,
            f"@{mentioned['mention'].lstrip('@')} was not handed the mention: "
            f"{redact(_reason(error))}",
        )
    finally:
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
    """Hand the mention to an attached agent: told on S's ui socket, its ``to`` the agent."""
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


def _running(live: Any) -> "Set[asyncio.Task[Any]]":
    """The tasks of the turns S runs now: its own, and its chats' runs."""
    current = asyncio.current_task()
    tasks = {live._task, *(chat._run for chat in live._chat_runs.values())}
    return {
        task
        for task in tasks
        if task is not None and not task.done() and task is not current
    }


async def turns_over(live: Any, asked_in: "Optional[asyncio.Task[Any]]" = None) -> None:
    """Wait, without polling, for the turn the mention was part of to end, and
    for any other turn of S under way: each at most `_TURN_WAIT_S`.

    Only S's turns are waited for (its own, its chats' runs, an AG-UI run
    said by `relay_mentions`), never whatever task posted the message: one
    that awaits the relay would otherwise wait for itself. A relayed answer
    and an attached agent's post wait on it (`sessions.attached.post`).
    """
    if (
        asked_in is not None
        and not asked_in.done()
        and asked_in is not asyncio.current_task()
    ):
        await asyncio.wait({asked_in}, timeout=_TURN_WAIT_S)
    running = _running(live)
    while running:
        await asyncio.wait(running, timeout=_TURN_WAIT_S)
        running = {task for task in _running(live) if task not in running}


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
    async with posting_lock(live):
        await turns_over(live, asked_in)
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
