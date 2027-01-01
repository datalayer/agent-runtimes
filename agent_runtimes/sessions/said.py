# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the other people in a session say, read live in a terminal.

Several people write in one session: its opener, and the agent's owner who
joined it. The run stream of a turn reaches only who posted it; as the turn
ends, the runtime tells everybody connected to the session each message it
added — on the session's ui socket (``/api/v1/agents/ui``, Reactor's RU-W),
a ``meta`` op per message whose body is ``{said: <the message>, by: <the
uid of the turn's poster>}`` (`agents.sessions.LiveSession.tell_said`).

`listen` reads those from the moment it connects — what was said before is
the conversation the terminal printed already — and `said_line` writes each
one that is not the reader's own turn as a line: the person's message led by
their emoji (else their handle, else their name), the agent's answer to them
as ``agent:``, and what another agent mentioned in the session posted as
``🔬 Researcher (agent) › …`` (`agent_teams.mentions.contract.agent_said_by`). While a
mentioned agent works, the socket says so (``{agent_working}``, then
``{agent_working: null, uid}``): `listen` yields those too, and
`working_line` says the first. Used by ``agent sessions join`` and by the
``agent`` prompt on a session.
"""

from __future__ import annotations

import json
import logging
from typing import (
    Any,
    AsyncIterator,
    Awaitable,
    Callable,
    Dict,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from agent_teams.mentions.contract import (
    AGENT,
    MENTION_OP,
    ONLY_FOR,
    WORKING_OP,
    agent_said_by,
)

logger = logging.getLogger(__name__)

#: The route of a runtime's ui socket.
UI_SOCKET_PATH = "/api/v1/agents/ui"

#: The WebSocket subprotocol the socket speaks.
UI_WS_PROTOCOL = "reactor.ui.v1"

#: The key of a ``meta`` op's body that carries a message
#: (`agents.sessions.SAID_KEY`, said again here so a terminal imports no
#: runtime).
SAID_KEY = "said"

#: What a poster is told of an agent that was run and has not answered yet
#: (`sessions.team_sends`): the one sentence told to them alone that is no
#: refusal.
NOT_YET = "has not answered yet"

#: The key of a ``meta`` op's body that carries who is in the session
#: (`sessions.presence.PRESENCE_KEY`).
PRESENCE_KEY = "presence"

#: The key of a ``meta`` op's body that carries a task of an MCP tool call
#: as it changes (`mcp.displays.TASK_OP`): a message sent to an agent is one.
TASK_KEY = "mcp_task"

#: What leads the words of an agent's message, after who it is.
AGENT_MARK = "›"

#: The close code of a reader too slow: it resumes from its last op.
CLOSE_SLOW = 4429


class SaidRefused(RuntimeError):
    """The socket refused or closed, in a sentence.

    Parameters
    ----------
    said : str
        The sentence.
    code : int or None
        The close code the runtime sent (4401, 4403 for a refused token).
    """

    def __init__(self, said: str, code: Optional[int] = None) -> None:
        super().__init__(said)
        self.code = code


def ui_socket_url(base: str, channel: str = "") -> str:
    """The ui socket of the runtime at ``base`` (``http`` becomes ``ws``).

    Parameters
    ----------
    base : str
        The runtime's address, ``https://…`` or ``http://127.0.0.1:…``.
    channel : str
        The channel the reader says it is (``?channel=``, `sessions.presence`):
        what the others see it connected from; ``""`` says none.

    Returns
    -------
    str
        Its ``ws://`` or ``wss://`` socket.
    """
    trimmed = base.rstrip("/")
    if trimmed.startswith("https://"):
        trimmed = "wss://" + trimmed[len("https://") :]
    elif trimmed.startswith("http://"):
        trimmed = "ws://" + trimmed[len("http://") :]
    said = f"?channel={channel}" if channel else ""
    return f"{trimmed}{UI_SOCKET_PATH}{said}"


def uid_of_token(token: str) -> str:
    """Whose a token is, as it says (``sub``), unverified: the reader's own
    turns are left out of what is printed, nothing is decided with it.

    Parameters
    ----------
    token : str
        The bearer the terminal signs with; ``""`` for none.

    Returns
    -------
    str
        Its ``sub`` (else ``uid``), ``""`` for none or a token that is no JWT.
    """
    if not token:
        return ""
    try:
        import jwt

        claims = jwt.decode(token, options={"verify_signature": False})
    except Exception:  # noqa: BLE001 - an API key is no JWT: nobody named
        return ""
    if not isinstance(claims, dict):
        return ""
    return str(claims.get("sub") or claims.get("uid") or "")


def lead_of(author: Any) -> str:
    """What leads a person's message: their emoji, else ``@handle``, else
    their name, else their uid; ``someone`` for a message with no author.

    Parameters
    ----------
    author : dict or None
        The message's author (`sessions.authors`).

    Returns
    -------
    str
        The lead.
    """
    if not isinstance(author, dict):
        return "someone"
    if author.get("kind") == AGENT:
        return agent_lead(author)
    from agent_runtimes.sessions.channels import said_by

    # Written in a place the session declared: who, and where.
    channel = said_by(author)
    if channel:
        return channel
    emoji = str(author.get("emoji") or "").strip()
    handle = str(author.get("handle") or "").strip()
    name = str(author.get("name") or "").strip()
    if emoji:
        lead = f"{emoji} {handle or name or author.get('uid') or ''}".rstrip()
    elif handle:
        lead = f"@{handle}"
    else:
        lead = name or str(author.get("uid") or "someone")
    return f"{lead}{through_said(author)}"


def through_said(author: Mapping[str, Any]) -> str:
    """The client a person's question came through, as it follows their name.

    Parameters
    ----------
    author : Mapping
        The message's author.

    Returns
    -------
    str
        ``, through Claude Code``; ``""`` for a message of their own.
    """
    through = str(author.get("through") or "").strip()
    return f", through {through}" if through else ""


def agent_lead(author: Mapping[str, Any]) -> str:
    """Who an agent's message is from: its emoji and ``Name (agent)``.

    Parameters
    ----------
    author : Mapping
        An author of kind ``agent`` (`agent_teams.mentions.contract.AgentAuthor`).

    Returns
    -------
    str
        ``🔬 Researcher (agent)``; ``""`` for an author that is no agent.
    """
    said = agent_said_by(author)
    emoji = str(author.get("emoji") or "").strip() if said else ""
    return f"{emoji} {said}" if emoji else said


def said_line(body: Any, me: str) -> Optional[str]:
    """A message another person's turn added, as a line; ``None`` for one
    of the reader's own turns (``by`` them: they have it from their run) or
    for a message that says nothing. A refusal told to the reader alone
    (its ``only_for``) is always said.

    Parameters
    ----------
    body : dict
        A said op's body: ``{said: {role, content, author?}, by}``.
    me : str
        The reader's uid (`uid_of_token`).

    Returns
    -------
    str or None
        ``<lead>: <words>`` for a person's message, ``agent: <words>`` for
        the agent's answer.
    """
    if not isinstance(body, dict):
        return None
    # A refusal told to the reader alone (`agent_teams.mentions.contract.ONLY_FOR`) is said
    # ``by`` them, yet is no turn of theirs: why their mention failed.
    if not body.get(ONLY_FOR) and str(body.get("by") or "") == me:
        return None
    said = body.get(SAID_KEY)
    if not isinstance(said, dict):
        return None
    words = said.get("content")
    text = words if isinstance(words, str) else ""
    if not text.strip():
        return None
    first, *rest = text.splitlines() or [""]
    author = said.get("author")
    # Another agent, mentioned in the session: whatever role it posted under.
    agent = agent_lead(author) if isinstance(author, Mapping) else ""
    if agent:
        head = f"{agent} {AGENT_MARK} {first}"
    else:
        who = lead_of(author) if said.get("role") == "user" else "agent"
        head = f"{who}: {first}"
    return "\n".join([head, *(f"    {line}" for line in rest)])


def working_line(body: Any) -> Optional[str]:
    """An agent at work on a mention in the session, as a quiet line;
    ``None`` when the op says one is done (the answer follows it).

    Parameters
    ----------
    body : dict
        A working op's body: ``{agent_working: AgentWorking}``, or
        ``{agent_working: None, uid}`` once it is done.

    Returns
    -------
    str or None
        ``… 🔬 Researcher (agent) is working``.
    """
    working = body.get(WORKING_OP) if isinstance(body, Mapping) else None
    if not isinstance(working, Mapping):
        return None
    said = agent_lead({**working, "kind": AGENT})
    return f"… {said} is working"


class MentionsFollowed:
    """What becomes of the agents one posted message names, as the session's
    socket tells it: each is at work, then answers, or the poster is told
    why it was not run (a frame for them alone, `ONLY_FOR`).

    Parameters
    ----------
    mentioned : sequence of Mentionable
        The agents the message names (`agent_teams.mentions.names.mentions_of`).
    me : str
        The poster's uid (`uid_of_token`).
    """

    def __init__(self, mentioned: Sequence[Mapping[str, Any]], me: str) -> None:
        from agent_teams.mentions.names import mention_key

        self.me = me
        #: Each agent no word came of yet: its uid, and its name as mentioned.
        self.waited: Dict[str, str] = {
            str(agent["agent_uid"]).upper(): mention_key(str(agent["mention"]))
            for agent in mentioned
        }
        self._mentioned = frozenset(self.waited)
        #: The mentioned agents at work now.
        self.working: Set[str] = set()

    @property
    def settled(self) -> bool:
        """Whether every agent named answered or was refused, none at work."""
        return not self.waited and not self.working

    def heard(self, body: Any) -> Tuple[Optional[str], bool]:
        """Take one body the socket yields (`listen`).

        Returns
        -------
        tuple
            The line to print (``None`` for nothing), and whether it is a
            quiet one (an agent at work).
        """
        from agent_teams.mentions.names import named_in

        if not isinstance(body, Mapping):
            return None, False
        if WORKING_OP in body:
            working = body[WORKING_OP]
            if isinstance(working, Mapping):
                uid = str(working.get("uid") or "").upper()
                if uid in self._mentioned:
                    self.working.add(uid)
                return (None if body.get("replayed") else working_line(body)), True
            self.working.discard(str(body.get("uid") or "").upper())
            return None, True
        said = body.get(SAID_KEY)
        if not isinstance(said, Mapping):
            return None, False
        if body.get(ONLY_FOR):
            # Why a mention was not run, told to the poster alone: each agent
            # it names has its outcome; one that names none speaks of them all.
            named = named_in(str(said.get("content") or ""))
            refused = [uid for uid, key in self.waited.items() if key in named]
            for uid in refused or list(self.waited):
                self.waited.pop(uid, None)
        else:
            author = said.get("author")
            if isinstance(author, Mapping) and author.get("kind") == AGENT:
                self.waited.pop(str(author.get("uid") or "").upper(), None)
        return said_line(body, self.me), False


def not_run(body: Any) -> bool:
    """Whether a body the socket yields tells its reader alone that an agent
    they named was not run: a sentence for them alone (`ONLY_FOR`) that does
    not say the agent is still to answer (`NOT_YET`).

    Parameters
    ----------
    body : Any
        What `listen` yields.

    Returns
    -------
    bool
        True for a refusal.
    """
    if not (isinstance(body, Mapping) and body.get(ONLY_FOR)):
        return False
    said = body.get(SAID_KEY)
    return isinstance(said, Mapping) and NOT_YET not in str(said.get("content") or "")


def said_record(body: Mapping[str, Any]) -> Dict[str, Any]:
    """A said op as the ``json`` and ``yaml`` outputs print it: the message
    and who posted the turn, its author as the runtime stamped it.

    Parameters
    ----------
    body : Mapping
        A said op's body: ``{said, by}``.

    Returns
    -------
    dict
        ``{said, by}``, the message unchanged; ``only_for`` too for one told
        to the reader alone (a refusal).
    """
    record = {SAID_KEY: body.get(SAID_KEY), "by": str(body.get("by") or "")}
    if body.get(ONLY_FOR):
        record[ONLY_FOR] = str(body[ONLY_FOR])
    return record


#: What ai-agents tells whoever reads a session, on its own WebSocket, when a
#: member of its agent team posts in it (an answer, a progress post): the
#: event, and the prefix of the session's channel there.
POST_EVENT = "team_post"
POST_CHANNEL = "session:"
#: The key of a said body that came as such a post: its ids and marks.
POST_KEY = "post"
#: The waits before a session's channel is asked for again once ai-agents
#: said it is not heard (who reads the session changed, or could not be
#: read): after the last, the posts are followed no more.
POST_AGAIN_SECONDS = (1.0, 2.0, 4.0)
#: The first and the longest wait before ai-agents' socket is opened again.
POST_BACKOFF_SECONDS = (1.0, 30.0)
#: How many posts are remembered, to say each once.
POSTS_REMEMBERED = 256


def said_of_post(data: Any) -> Optional[Dict[str, Any]]:
    """A member's post, as ai-agents tells it (``team_post``), as a said body.

    Parameters
    ----------
    data : Any
        The event's data: ``{session, author, text, message_id, reply_to,
        late, progress}``, as the MCP server stamped it.

    Returns
    -------
    dict or None
        ``{said: {role, content, author}, by: "", post: {message_id,
        reply_to, late, progress}}``: what `said_line` writes as any agent's
        message. ``None`` for what is no post of an agent's, or says nothing.
    """
    if not isinstance(data, Mapping):
        return None
    author, text = data.get("author"), data.get("text")
    if not isinstance(author, Mapping) or not isinstance(text, str):
        return None
    if not agent_said_by(author) or not text.strip():
        return None
    return {
        SAID_KEY: {"role": "assistant", "content": text, "author": dict(author)},
        "by": "",
        POST_KEY: {
            "message_id": str(data.get("message_id") or ""),
            "reply_to": str(data.get("reply_to") or ""),
            "late": bool(data.get("late")),
            "progress": bool(data.get("progress")),
        },
    }


def _post_key(body: Mapping[str, Any]) -> Optional[Tuple[str, str]]:
    """What tells an agent's message from another: its agent and its words.
    ``None`` for a body that is no agent's message.
    """
    said = body.get(SAID_KEY)
    if not isinstance(said, Mapping):
        return None
    author, words = said.get("author"), said.get("content")
    if not isinstance(author, Mapping) or not isinstance(words, str):
        return None
    if not agent_said_by(author):
        return None
    return str(author.get("uid") or "").upper(), " ".join(words.split())


async def listen_posts(
    ai_agents: str,
    token: str,
    address: str,
    *,
    opener: Optional[Callable[[str, str], Any]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    """Each post a member of a session's agent team makes, from now on, as a
    said body (`said_of_post`): pushed by ai-agents on its WebSocket, on the
    session's channel, to whoever reads the session. Nothing is polled, and
    nothing is read: the post comes whole.

    One socket, one subscription. A socket that ends is opened again (1 s,
    doubled up to 30 s). A channel ai-agents says is not heard is asked for
    again (`POST_AGAIN_SECONDS`): who reads a session changes, and whoever
    still may subscribes again. After the last, it ends: the reader does not
    read this session there.

    Parameters
    ----------
    ai_agents : str
        The address of ai-agents.
    token : str
        The reader's own sign-in.
    address : str
        The session's address, ``<AGENT>:<SESSION>``.
    opener : callable, optional
        How the socket is opened, from its address and the token (a test).

    Yields
    ------
    dict
        ``{said, by, post}``.
    """
    import asyncio

    from agent_runtimes.commands.approvals_feed import _open, ws_url

    open_socket = opener or _open
    channel = f"{POST_CHANNEL}{address.strip().upper()}"
    subscribe = json.dumps({"subscribe": {"channels": [channel]}})
    backoff, refused = POST_BACKOFF_SECONDS[0], 0
    while True:
        try:
            async with open_socket(ws_url(ai_agents), token) as socket:
                await socket.send(subscribe)
                backoff = POST_BACKOFF_SECONDS[0]
                while True:
                    try:
                        message = json.loads(await socket.recv())
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(message, dict):
                        continue
                    if message.get("channel") != channel:
                        continue
                    if message.get("type") == "subscribe_refused":
                        if refused >= len(POST_AGAIN_SECONDS):
                            logger.info(
                                "The posts of %s are not followed: %s",
                                address,
                                message.get("error"),
                            )
                            return
                        await asyncio.sleep(POST_AGAIN_SECONDS[refused])
                        refused += 1
                        await socket.send(subscribe)
                        continue
                    if message.get("event") != POST_EVENT:
                        continue
                    body = said_of_post(message.get("data"))
                    if body is not None:
                        refused = 0
                        yield body
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - opened again, quietly
            logger.debug("ai-agents' socket ended (%s).", type(error).__name__)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2.0, POST_BACKOFF_SECONDS[1])


def posts_of(
    base: str, token: str, agent_uid: str, session_uid: str
) -> Optional[AsyncIterator[Dict[str, Any]]]:
    """The posts of a session held on a runtime of the platform's
    (`listen_posts`), for `listen`; ``None`` for a session of this machine
    (the platform knows none of it), for one whose agent is unsaid, and
    when no ai-agents is configured.
    """
    if not agent_uid or not session_uid or not token:
        return None
    if not base or "127.0.0.1" in base or "localhost" in base:
        return None
    from datalayer_core.utils.urls import DatalayerURLs

    ai_agents = str(
        getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    )
    if not ai_agents:
        return None
    return listen_posts(ai_agents, token, f"{agent_uid}:{session_uid}")


async def listen(
    base: str,
    token: str,
    session_uid: str,
    *,
    channel: str = "cli",
    connect: Optional[Callable[..., Any]] = None,
    opened: Optional[
        Callable[[Callable[[str], Awaitable[None]]], Awaitable[None]]
    ] = None,
    prove: Optional[Callable[[str], str]] = None,
    posts: Optional[AsyncIterator[Dict[str, Any]]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    """What a session's ui socket tells (`listen_socket`), and with ``posts``
    what the members of its agent team post in it (`listen_posts`), as one
    stream.

    An agent's message is yielded once: the runtime that holds the session
    tells the answer to a message it followed itself, and ai-agents tells
    the same answer as a post; the second to come, same agent and same
    words, is passed over. A progress post, an answer to another agent and
    a post nobody asked for come by ai-agents alone.

    Parameters
    ----------
    posts : AsyncIterator, optional
        The session's posts (`listen_posts`); without it, the socket alone.

    Raises
    ------
    SaidRefused
        As `listen_socket` raises it. The posts ending ends nothing.
    """
    socket = listen_socket(
        base,
        token,
        session_uid,
        channel=channel,
        connect=connect,
        opened=opened,
        prove=prove,
    )
    if posts is None:
        async for body in socket:
            yield body
        return

    import asyncio
    from collections import OrderedDict

    heard: "asyncio.Queue[Tuple[str, Any]]" = asyncio.Queue()

    async def read(source: AsyncIterator[Dict[str, Any]], ends: bool) -> None:
        try:
            async for body in source:
                heard.put_nowait(("socket" if ends else "post", body))
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - given to the reader, or logged
            if ends:
                heard.put_nowait(("error", error))
                return
            logger.debug("The posts ended (%s).", type(error).__name__)
        if ends:
            heard.put_nowait(("end", None))

    readers = [
        asyncio.ensure_future(read(socket, True)),
        asyncio.ensure_future(read(posts, False)),
    ]
    # An agent's message heard by one way, until its other way brings it.
    said_once: "OrderedDict[Tuple[str, str], str]" = OrderedDict()
    try:
        while True:
            kind, body = await heard.get()
            if kind == "error":
                raise body
            if kind == "end":
                return
            key = _post_key(body) if not body.get(ONLY_FOR) else None
            if key is not None:
                if said_once.get(key, kind) != kind:
                    # The same message by its other way: said already.
                    del said_once[key]
                    continue
                said_once[key] = kind
                said_once.move_to_end(key)
                while len(said_once) > POSTS_REMEMBERED:
                    said_once.popitem(last=False)
            yield body
    finally:
        for reader in readers:
            reader.cancel()
        await asyncio.gather(*readers, return_exceptions=True)


async def listen_socket(
    base: str,
    token: str,
    session_uid: str,
    *,
    channel: str = "cli",
    connect: Optional[Callable[..., Any]] = None,
    opened: Optional[
        Callable[[Callable[[str], Awaitable[None]]], Awaitable[None]]
    ] = None,
    prove: Optional[Callable[[str], str]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    """Each said op's body of a session, from now on, as the runtime tells
    everybody connected to it; who is in it (`sessions.presence`), as
    ``{presence: [...], replayed: bool}``; and an agent at work on a
    mention, as ``{agent_working: AgentWorking | None, uid, replayed}``;
    and a mention handed to an attached agent (`agent_teams.mentions.contract.MENTION_OP`),
    as ``{team_mention: AttachedMention, replayed}``: whom it is for is
    the reader's to check; and a task of an MCP tool call as it changes
    (`mcp.displays.task_told`), as ``{mcp_task: {...}, replayed}``: a
    message sent to an agent is one, and says who it waits for.

    The socket's hello replays what it keeps: those, numbered up to its
    welcome's ``seq``, are what was said before and are passed over — but
    the presence, the working ops, the mentions and the tasks among them are
    yielded, ``replayed``, so the reader knows who is there, which agent
    works and which message waits for somebody, when it comes
    (the last one replayed is the truth). A
    reader too slow is closed (4429) and goes on from its last op.

    Parameters
    ----------
    base : str
        The runtime's address.
    token : str
        The bearer the session's other routes take.
    session_uid : str
        The session's ULID: the socket's scope.
    channel : str
        The channel the reader is connected from, as the others see it.
    connect : callable, optional
        ``websockets``' ``connect``, or a stand-in (a test).
    opened : callable, optional
        Awaited once per connection, as soon as it is welcomed, with
        ``send(text)``, which writes one frame on that connection: how an
        attached agent's bridge says the waits it holds open.
    prove : callable, optional
        For an attached agent's bridge, in place of ``token``: the socket is
        asked its nonce first (``{"t": "nonce"}``), and the hello's
        credential is ``prove(nonce)``, the attached token with a proof by
        its machine key over that nonce
        (`agent_teams.mentions.presented.joined`).

    Yields
    ------
    dict
        ``{said, by}``, ``{presence, replayed}``,
        ``{agent_working, uid, replayed}``, ``{team_mention, replayed}``,
        or ``{mcp_task, replayed}``.

    Raises
    ------
    SaidRefused
        The socket refused the hello (4401, 4403) or closed for good.
    """
    if connect is None:
        from websockets.asyncio.client import connect as websockets_connect

        connect = websockets_connect

    since: Optional[int] = None
    while True:
        try:
            async with connect(
                ui_socket_url(base, channel), subprotocols=[UI_WS_PROTOCOL]
            ) as socket:
                credential = token
                if prove is not None:
                    await socket.send(json.dumps({"t": "nonce"}))
                    asked = json.loads(await socket.recv())
                    nonce = asked.get("nonce") if asked.get("t") == "nonce" else ""
                    if not nonce or not isinstance(nonce, str):
                        raise SaidRefused(
                            "The session's socket sent no nonce to sign: its "
                            "runtime is older than this agent."
                        )
                    credential = prove(nonce)
                await socket.send(
                    json.dumps(
                        {
                            "t": "hello",
                            "token": credential,
                            "scope": session_uid,
                            "since": since,
                        }
                    )
                )
                welcome = json.loads(await socket.recv())
                if welcome.get("t") != "welcome":
                    raise SaidRefused(f"The session's socket answered {welcome}.")
                if since is None:
                    since = int(welcome.get("seq") or 0)
                welcomed = int(welcome.get("seq") or 0)
                if opened is not None:
                    await opened(socket.send)
                async for raw in socket:
                    frame = json.loads(raw)
                    kind = frame.get("t")
                    if kind == "ping":
                        await socket.send(json.dumps({"t": "pong"}))
                        continue
                    if kind != "op":
                        continue
                    seq = int(frame.get("seq") or 0)
                    op = frame.get("op") or {}
                    body = op.get("body")
                    if op.get("op") != "meta" or not isinstance(body, dict):
                        since = max(since, seq)
                        continue
                    if PRESENCE_KEY in body and isinstance(body[PRESENCE_KEY], list):
                        since = max(since, seq)
                        yield {
                            PRESENCE_KEY: body[PRESENCE_KEY],
                            "replayed": seq <= welcomed,
                        }
                        continue
                    if isinstance(body.get(MENTION_OP), dict):
                        since = max(since, seq)
                        yield {
                            MENTION_OP: body[MENTION_OP],
                            "replayed": seq <= welcomed,
                        }
                        continue
                    if WORKING_OP in body:
                        since = max(since, seq)
                        yield {
                            WORKING_OP: body[WORKING_OP],
                            "uid": str(body.get("uid") or ""),
                            "replayed": seq <= welcomed,
                        }
                        continue
                    if isinstance(body.get(TASK_KEY), dict):
                        since = max(since, seq)
                        yield {
                            TASK_KEY: body[TASK_KEY],
                            "replayed": seq <= welcomed,
                        }
                        continue
                    if seq <= since:
                        continue
                    since = seq
                    if SAID_KEY in body:
                        yield body
                code = getattr(socket, "close_code", None)
        except SaidRefused:
            raise
        except Exception as error:  # noqa: BLE001 - said as the reason it stopped
            code = getattr(getattr(error, "rcvd", None), "code", None)
            if code != CLOSE_SLOW:
                raise SaidRefused(
                    f"The session's live messages stopped: {error}", code
                ) from None
        if code != CLOSE_SLOW:
            return


__all__ = [
    "AGENT_MARK",
    "NOT_YET",
    "POST_EVENT",
    "POST_KEY",
    "PRESENCE_KEY",
    "SAID_KEY",
    "SaidRefused",
    "TASK_KEY",
    "UI_SOCKET_PATH",
    "agent_lead",
    "lead_of",
    "listen",
    "listen_posts",
    "listen_socket",
    "posts_of",
    "said_line",
    "said_of_post",
    "said_record",
    "uid_of_token",
    "ui_socket_url",
    "working_line",
]
