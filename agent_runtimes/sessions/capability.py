# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Sessions as a Pydantic AI capability on one `Agent`.

``Agent(capabilities=[SessionsCapability(agent_uid=..., store=...)])`` gives
an agent its sessions: each is a Pydantic AI `Conversation` kept in the
capability's `ConversationStore` under the session's ULID, with the
session's details — its locality, scope (who it belongs to), name, state,
turns, when it opened and was last active — on the conversation's record.

Running a session is one call::

    sessions = SessionsCapability(agent_uid=agent_uid, store=FileConversationStore(folder))
    agent = Agent("openai:gpt-4o", capabilities=[sessions])
    opened = await sessions.open(scope="ada")
    result = await sessions.run(opened.address, "Hello")

or two: ``agent.run(prompt, conversation=await sessions.conversation(address))``,
and the capability saves the run's conversation as the run ends
(`after_run`). A caller that saves itself — `run` here, the AG-UI transport
whose adapter holds the history — says so (`saving_elsewhere`), and the hook
leaves it to them.

A turn that stops before its answer (a call refused, a model that fails) is
kept too: `keeping` wraps the run, and saves what was asked, what was done and
why it stopped (`agent_runtimes.sessions.stopped`).

A save that lost a race, or a session opened twice, is Pydantic AI's
`ConversationConflict`, surfaced as a `SessionsRefused` (409) in a sentence.

What a turn tells its agent of a team in one session (`tell_team`: the names
it is typed as) is an instruction of each of its model requests
(`before_model_request`), whatever runs the turn: nothing is read for it,
and no message of the conversation says it.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
from dataclasses import KW_ONLY, dataclass, field
from typing import Any, AsyncIterator, Dict, Iterator, List, Mapping, Optional, Sequence

from agent_teams.mentions.contract import MODES, mode_of
from pydantic import TypeAdapter
from pydantic_ai.agent import capture_run_conversation
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.conversation import Conversation
from pydantic_ai.conversation_store import (
    ConversationConflict,
    ConversationRecord,
    ConversationStore,
)
from pydantic_ai.exceptions import UserError
from pydantic_ai.messages import (
    InstructionPart,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    UserPromptPart,
)
from pydantic_ai.usage import RunUsage

from agent_runtimes.guardrails.common import imported
from agent_runtimes.sessions.addresses import (
    CLOUD,
    LOCAL,
    LOCALITIES,
    Address,
    NotAnAddress,
    address_of,
    new_session_uid,
    parse_address,
    ulid_of,
)
from agent_runtimes.sessions.refused import SessionsRefused
from agent_runtimes.sessions.stopped import (
    _KEEPING,
    Stopped,
    TurnKept,
    is_kept,
    what_is_kept,
)
from agent_runtimes.sessions.stores import MemoryConversationStore, now_iso

_USAGE = TypeAdapter(RunUsage)

#: A session's states: ``open`` (a turn may run) or ``paused`` (nothing runs
#: until it is resumed). An ended session is deleted: it has no state.
STATES = ("open", "paused")

#: A session's name is at most this long.
NAME_LIMIT = 200

#: What each mode is called, and what it is, in a line: said wherever a
#: session is shown, since the mode says what an invited agent reads.
MODE_WORDS: Dict[str, Dict[str, str]] = {
    "team": {
        "label": "Team mode",
        "description": "Each agent keeps its own session; agents work together by messages.",
    },
    "session": {
        "label": "Session mode",
        "description": "One shared session: every agent in it reads the whole of it.",
    },
}

#: What a change of a session's mode is answered.
MODE_IS_FIXED = (
    "A session's mode is said when it is created and fixed for its life: "
    "this one is in {mode} mode. Fork it into the other mode "
    "(`agent sessions fork {address} --mode {other}`)."
)


def said_mode(mode: Any) -> str:
    """The mode a creation says, checked: ``team`` when none is said.

    Parameters
    ----------
    mode : Any
        ``"team"``, ``"session"``, or nothing (``None``, ``""``).

    Returns
    -------
    str
        The mode of the session to create.

    Raises
    ------
    SessionsRefused
        422 for any other word.
    """
    try:
        return str(mode_of(mode or None))
    except ValueError as wrong:
        raise SessionsRefused(422, str(wrong)) from None


def kept_mode(mode: Any, where: str) -> str:
    """The mode a kept session says: every session says one.

    Parameters
    ----------
    mode : Any
        What the session's record, or its export, says.
    where : str
        The session, for the sentence.

    Returns
    -------
    str
        ``"team"`` or ``"session"``.

    Raises
    ------
    SessionsRefused
        422 when none is said, or a word that is no mode.
    """
    if mode not in MODES:
        raise SessionsRefused(
            422,
            f"Session {where} says no mode ({mode!r}): every session is in "
            f"{' or '.join(MODES)} mode, said when it is created.",
        )
    return str(mode)


#: Set by a caller that saves the run's conversation itself.
_SAVING_ELSEWHERE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "agent_runtimes_sessions_saving_elsewhere", default=False
)


@contextlib.contextmanager
def saving_elsewhere() -> Iterator[None]:
    """Inside, the capability's `after_run` saves nothing: the caller does."""
    token = _SAVING_ELSEWHERE.set(True)
    try:
        yield
    finally:
        _SAVING_ELSEWHERE.reset(token)


#: What the turn under way tells its agent of its session's team (`tell_team`).
_TEAM_TOLD: contextvars.ContextVar[str] = contextvars.ContextVar(
    "agent_runtimes_sessions_team_told", default=""
)


def tell_team(told: str) -> None:
    """Say what the turn under way tells its agent of its session's team.

    For the rest of the current task: each way a turn runs says it before
    its agent is run, and the capability adds it to the instructions of the
    turn's model requests (`SessionsCapability.before_model_request`).

    Parameters
    ----------
    told : str
        The instruction (`agent_teams.mentions.envelope.own_agent_told`);
        ``""`` for a session nobody was named in: nothing is added.
    """
    _TEAM_TOLD.set(told)


def turns_of(messages: Sequence[ModelMessage]) -> int:
    """How many turns a conversation holds: its requests with a user prompt."""
    return sum(
        1
        for message in messages
        if isinstance(message, ModelRequest)
        and any(isinstance(part, UserPromptPart) for part in message.parts)
    )


def usage_of(usage: RunUsage) -> Dict[str, Any]:
    """A run usage as JSON."""
    return dict(_USAGE.dump_python(usage, mode="json"))


#: The keys of a record's metadata the details are: the rest is the
#: session's own (its files, rules, settings, opener…), kept as given.
DETAIL_KEYS = (
    "locality",
    "state",
    "opened_at",
    "last_activity_at",
    "turns",
    "agent_spec_id",
    "mode",
)


@dataclass(frozen=True)
class SessionInfo:
    """A session as it is listed and answered."""

    agent_uid: str
    session_uid: str
    locality: str
    scope: str
    name: str
    mode: str
    """``team`` or ``session``: said at creation, fixed for the session's life."""
    state: str
    turns: int
    usage: Dict[str, Any]
    opened_at: str
    last_activity_at: str
    agent_spec_id: str = ""
    forked_from: Optional[str] = None
    revision: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    """The record's whole metadata: the details above, and what the session keeps besides."""

    @property
    def address(self) -> str:
        return address_of(self.agent_uid, self.session_uid)

    def as_dict(self) -> Dict[str, Any]:
        """The session as the routes answer it."""
        return {
            "address": self.address,
            "agent_uid": self.agent_uid,
            "session_uid": self.session_uid,
            "locality": self.locality,
            "scope": self.scope,
            "name": self.name,
            "mode": self.mode,
            "state": self.state,
            "turns": self.turns,
            "usage": dict(self.usage),
            "opened_at": self.opened_at,
            "last_activity_at": self.last_activity_at,
            "agent_spec_id": self.agent_spec_id,
            "forked_from": self.forked_from,
        }

    @classmethod
    def of(cls, agent_uid: str, record: ConversationRecord) -> "SessionInfo":
        metadata = dict(record.metadata or {})
        return cls(
            agent_uid=agent_uid,
            session_uid=record.conversation_id,
            locality=str(metadata.get("locality") or LOCAL),
            scope=str(record.scope or ""),
            name=str(record.title or ""),
            mode=kept_mode(
                metadata.get("mode"),
                address_of(agent_uid, record.conversation_id),
            ),
            state=str(metadata.get("state") or "open"),
            turns=int(metadata.get("turns") or 0),
            usage=usage_of(record.usage),
            opened_at=str(metadata.get("opened_at") or ""),
            last_activity_at=str(metadata.get("last_activity_at") or ""),
            agent_spec_id=str(metadata.get("agent_spec_id") or ""),
            forked_from=record.forked_from,
            revision=record.revision,
            metadata=metadata,
        )


def _conflict(error: ConversationConflict, what: str) -> SessionsRefused:
    return SessionsRefused(409, f"{what}: {error}")


@dataclass
class SessionsCapability(AbstractCapability[Any]):
    """An agent's sessions: one per agent, holding its ULID and its store."""

    agent_uid: str
    _: KW_ONLY
    store: ConversationStore = field(default_factory=MemoryConversationStore)
    locality: str = LOCAL
    """What a session opened here is unless said otherwise: ``local`` or ``cloud``."""
    agent_spec_id: str = ""
    """The agentspec the agent runs, said on each session; ``""`` for none."""
    _agent: Any = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.agent_uid = ulid_of(self.agent_uid, "An agent's uid")
        if self.locality not in LOCALITIES:
            raise ValueError(
                f"A session's locality is one of {', '.join(LOCALITIES)}, not {self.locality!r}."
            )

    # --- the capability on its agent -------------------------------------------

    def for_agent(self, agent: Any) -> "SessionsCapability":
        """Bound once: the agent `run` runs when none is given."""
        self._agent = agent
        return self

    async def before_model_request(self, ctx: Any, request_context: Any) -> Any:
        """Add what the turn tells its agent of its session's team to the
        request's instructions.

        Read from the turn, in memory: an instruction, never a message.

        Parameters
        ----------
        ctx : RunContext
            The run.
        request_context : ModelRequestContext
            The request about to be made.

        Returns
        -------
        ModelRequestContext
            The request, itself when the turn tells nothing.
        """
        turn = _KEEPING.get()
        if turn is not None:
            # It goes on: an answer it had was not its last.
            turn.whole = False
        told = _TEAM_TOLD.get()
        if not told:
            return request_context
        parameters = request_context.model_request_parameters
        return dataclasses.replace(
            request_context,
            model_request_parameters=dataclasses.replace(
                parameters,
                instruction_parts=[
                    *(parameters.instruction_parts or []),
                    InstructionPart(content=told, dynamic=True),
                ],
            ),
        )

    async def wrap_run(self, ctx: Any, *, handler: Any) -> Any:
        """Tell the turn being kept (`keeping`) what its run raised."""
        turn = _KEEPING.get()
        if turn is None or ctx.conversation_id != turn.session_uid:
            return await handler()
        try:
            return await handler()
        except BaseException as error:
            turn.error = error
            raise

    async def after_output_process(
        self, ctx: Any, *, output_context: Any, output: Any
    ) -> Any:
        """Tell the turn being kept that its run has its answer: a check of it
        that stops it stops what the conversation ends with, a tool's or words.
        """
        turn = _KEEPING.get()
        if (
            turn is not None
            and ctx.conversation_id == turn.session_uid
            and not ctx.partial_output
        ):
            turn.whole = True
            call = output_context.tool_call
            turn.given_by = (
                frozenset()
                if call is None
                else frozenset((*ctx.output_tools, call.tool_name, call.tool_call_id))
            )
        return output

    async def after_run(self, ctx: Any, *, result: Any) -> Any:
        """Save a run's conversation when it is a session of this agent that
        was loaded from the store, unless the caller saves it (`saving_elsewhere`).
        """
        if _SAVING_ELSEWHERE.get():
            return result
        conversation = result.conversation
        if conversation.revision is None:
            # Not loaded from a store: nothing to continue, nothing is saved.
            return result
        if await self.store.read_record(conversation.conversation_id) is None:
            return result
        await self.save(result)
        return result

    # --- addresses --------------------------------------------------------------

    def address_of(self, session_uid: str) -> str:
        return address_of(self.agent_uid, session_uid)

    def session_uid_of(self, address_or_uid: str) -> str:
        """The session uid an address names, when the address is this agent's;
        a bare uid is taken as one of this agent's sessions.

        Raises
        ------
        SessionsRefused
            For another agent's address (404), or something that is neither (422).
        """
        given = str(address_or_uid or "").strip()
        if ":" in given:
            try:
                address = parse_address(given)
            except NotAnAddress as wrong:
                raise SessionsRefused(422, str(wrong)) from None
            if address.agent_uid != self.agent_uid:
                raise SessionsRefused(
                    404,
                    f"Session {address} is not a session of agent {self.agent_uid}.",
                )
            return address.session_uid
        try:
            return ulid_of(given, "A session's uid")
        except NotAnAddress as wrong:
            raise SessionsRefused(422, str(wrong)) from None

    # --- what is kept -------------------------------------------------------------

    async def _record(
        self, session_uid: str, scope: Optional[str]
    ) -> ConversationRecord:
        record = await self.store.read_record(session_uid)
        if record is None or (scope is not None and record.scope != scope):
            raise SessionsRefused(
                404, f"No session {self.address_of(session_uid)} is kept here."
            )
        return record

    async def get(
        self, address_or_uid: str, *, scope: Optional[str] = None
    ) -> SessionInfo:
        """One session's details.

        Raises
        ------
        SessionsRefused
            404 for a session not kept here, or not ``scope``'s.
        """
        uid = self.session_uid_of(address_or_uid)
        return SessionInfo.of(self.agent_uid, await self._record(uid, scope))

    async def find(
        self, address_or_uid: str, *, scope: Optional[str] = None
    ) -> Optional[SessionInfo]:
        """One session's details, or ``None`` when it is not kept here."""
        try:
            return await self.get(address_or_uid, scope=scope)
        except SessionsRefused as refused:
            if refused.status == 404:
                return None
            raise

    async def list(
        self,
        *,
        scope: Optional[str] = None,
        locality: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[SessionInfo]:
        """The sessions kept here, most recently active first; ``scope``'s
        alone when one is named, of one ``locality`` when one is.
        """
        listed = [
            SessionInfo.of(self.agent_uid, record)
            for record in await self.store.read_records(scope=scope)
        ]
        if locality:
            listed = [one for one in listed if one.locality == locality]
        listed.sort(key=lambda one: one.last_activity_at or one.opened_at, reverse=True)
        return listed[:limit] if limit else listed

    async def open(
        self,
        *,
        scope: str,
        name: str = "",
        session_uid: str = "",
        locality: Optional[str] = None,
        details: Optional[Mapping[str, Any]] = None,
        mode: Optional[str] = None,
    ) -> SessionInfo:
        """Open a session: a new ULID unless one is given, nothing said yet,
        in ``mode`` (``team`` when none is said), fixed for its life.

        Raises
        ------
        SessionsRefused
            422 for a uid that is not a ULID, a name too long, a mode or a
            locality that is none; 409 for a uid kept already.
        """
        uid = ulid_or_refused(session_uid) if session_uid else new_session_uid()
        name = check_name(name)
        mode = said_mode(mode)
        locality = locality or self.locality
        if locality not in LOCALITIES:
            raise SessionsRefused(
                422,
                f"A session's locality is one of {', '.join(LOCALITIES)}, not {locality!r}.",
            )
        now = now_iso()
        metadata: Dict[str, Any] = {
            **dict(details or {}),
            "locality": locality,
            "state": "open",
            "opened_at": now,
            "last_activity_at": now,
            "turns": 0,
            "agent_spec_id": self.agent_spec_id,
            "mode": mode,
        }
        try:
            await self.store.save(Conversation(conversation_id=uid), scope=scope)
        except ConversationConflict:
            raise SessionsRefused(
                409,
                f"Session {self.address_of(uid)} is kept already: a new session is a new uid.",
            ) from None
        record = await self.store.update(uid, title=name or None, metadata=metadata)
        return SessionInfo.of(self.agent_uid, record)

    async def conversation(
        self, address_or_uid: str, *, scope: Optional[str] = None
    ) -> Conversation:
        """A session's conversation, loaded to be run and saved.

        Raises
        ------
        SessionsRefused
            404 for a session not kept here, or not ``scope``'s.
        """
        uid = self.session_uid_of(address_or_uid)
        await self._record(uid, scope)
        loaded = await self.store.load(uid, scope=scope)
        if loaded is None:
            raise SessionsRefused(
                404, f"No session {self.address_of(uid)} is kept here."
            )
        return loaded

    async def save(
        self, conversation: Any, *, scope: Optional[str] = None
    ) -> SessionInfo:
        """Save a conversation, or a run's result: the messages the store
        lacks are appended, the details' activity and turns brought up to date.

        Raises
        ------
        SessionsRefused
            409 when the session was saved by somebody else meanwhile, so this
            save would lose their turn: load it again before saving.
        """
        whole = (
            conversation.conversation
            if hasattr(conversation, "all_messages")
            else conversation
        )
        uid = whole.conversation_id
        try:
            await self.store.save(conversation, scope=scope)
        except ConversationConflict as conflict:
            raise _conflict(
                conflict, f"Session {self.address_of(uid)} was not saved"
            ) from None
        return await self.touch(uid, turns=turns_of(whole.messages))

    @contextlib.asynccontextmanager
    async def keeping(
        self,
        session_uid: str,
        *,
        scope: Optional[str] = None,
        asked: Any = "",
        asked_id: str = "",
    ) -> AsyncIterator[TurnKept]:
        """Around the run of a turn: one that stops is kept in its session.

        A run that raises is kept as the block ends. One whose transport says
        it failed in its stream is kept by `TurnKept.keep`, which the caller
        awaits before it passes that on: a client that reads the turn stopped
        finds it kept. A run that ends costs nothing here.

        Parameters
        ----------
        session_uid : str
            The session's uid.
        scope : str, optional
            Whose the session is.
        asked, asked_id : str
            What the turn is asked, and the id it is said under: kept also
            when the run stops before it reads it.

        Yields
        ------
        TurnKept
            The turn.
        """
        with capture_run_conversation() as captured:
            turn = TurnKept(self, session_uid, captured, scope, asked, asked_id)
            token = _KEEPING.set(turn)
            try:
                yield turn
            except BaseException as error:
                if not isinstance(error, GeneratorExit):
                    turn.error = turn.error or error
                    await turn.keep()
                raise
            finally:
                _KEEPING.reset(token)

    async def keep_stopped(
        self,
        session_uid: str,
        conversation: Optional[Conversation],
        stopped: Stopped,
        turn: Sequence[ModelMessage],
        *,
        scope: Optional[str] = None,
    ) -> None:
        """Save a turn that stopped, after what the session holds by now.

        Raises
        ------
        SessionsRefused
            404 for a session not kept here; 409 when it is saved by somebody
            else each time it is tried.
        """
        for last_try in (False, False, True):
            kept = await self.conversation(session_uid, scope=scope)
            if not turn or is_kept(turn, kept.messages):
                return
            kept.messages = what_is_kept(stopped, turn, kept.messages).messages
            if conversation is not None and conversation.revision == kept.revision:
                kept.usage = conversation.usage
            # A call it waited on is closed: the turn that answered it stopped.
            kept.deferred_tool_requests = None
            try:
                await self.save(kept, scope=scope)
                return
            except SessionsRefused as refused:
                if last_try or refused.status != 409:
                    raise

    def _mode_unchanged(
        self, record: ConversationRecord, changes: Mapping[str, Any]
    ) -> None:
        """Refuse (409) a change of the mode, in a sentence that names the fork."""
        if "mode" not in changes:
            return
        address = self.address_of(record.conversation_id)
        mode = kept_mode(dict(record.metadata or {}).get("mode"), address)
        if changes["mode"] != mode:
            other = next(word for word in MODES if word != mode)
            raise SessionsRefused(
                409, MODE_IS_FIXED.format(mode=mode, address=address, other=other)
            )

    async def touch(self, session_uid: str, **changes: Any) -> SessionInfo:
        """The details brought up to date: ``last_activity_at`` now, and ``changes``."""
        record = await self._record(session_uid, None)
        self._mode_unchanged(record, changes)
        metadata = {
            **dict(record.metadata or {}),
            **changes,
            "last_activity_at": now_iso(),
        }
        record = await self.store.update(session_uid, metadata=metadata)
        return SessionInfo.of(self.agent_uid, record)

    async def set_details(self, address_or_uid: str, **changes: Any) -> SessionInfo:
        """Change what the session keeps besides its messages: its ``state``
        (``open`` or ``paused``), its files, rules, settings — any key.
        """
        uid = self.session_uid_of(address_or_uid)
        state = changes.get("state")
        if state is not None and state not in STATES:
            raise SessionsRefused(
                422, f"A session is {' or '.join(STATES)}, not {state!r}."
            )
        record = await self._record(uid, None)
        self._mode_unchanged(record, changes)
        record = await self.store.update(
            uid, metadata={**dict(record.metadata or {}), **changes}
        )
        return SessionInfo.of(self.agent_uid, record)

    async def run(
        self,
        address_or_uid: str,
        prompt: Any,
        *,
        scope: Optional[str] = None,
        agent: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Run the agent on a session: its conversation loaded, the prompt
        answered, the result saved. The one call for a turn of a session.

        Raises
        ------
        SessionsRefused
            404 for a session not kept here; 409 for a save that lost a race;
            and whatever the run raises.
        """
        runner = agent if agent is not None else self._agent
        if runner is None:
            raise SessionsRefused(
                409,
                "The sessions capability is on no agent yet: give it to Agent(capabilities=[...]), or pass agent=.",
            )
        conversation = await self.conversation(address_or_uid, scope=scope)
        with saving_elsewhere():
            async with self.keeping(
                conversation.conversation_id, scope=scope, asked=prompt
            ):
                result = await runner.run(prompt, conversation=conversation, **kwargs)
        await self.save(result, scope=scope)
        return result

    async def rename(
        self, address_or_uid: str, name: str, *, scope: Optional[str] = None
    ) -> SessionInfo:
        """The session's name: at most `NAME_LIMIT` characters, ``""`` takes it back."""
        uid = self.session_uid_of(address_or_uid)
        name = check_name(name)
        await self._record(uid, scope)
        try:
            record = await self.store.update(uid, title=name or None, scope=scope)
        except UserError as refused:
            raise SessionsRefused(404, str(refused)) from None
        return SessionInfo.of(self.agent_uid, record)

    async def delete(
        self, address_or_uid: str, *, scope: Optional[str] = None
    ) -> Dict[str, Any]:
        """Delete a session for good, answering its export: whoever ends a
        session gets its conversation in the same call.
        """
        uid = self.session_uid_of(address_or_uid)
        exported = await self.export(uid, scope=scope)
        await self.store.delete(uid, scope=scope)
        return exported

    async def fork(
        self,
        address_or_uid: str,
        *,
        at: Optional[int] = None,
        name: str = "",
        scope: Optional[str] = None,
        session_uid: str = "",
        mode: Optional[str] = None,
    ) -> SessionInfo:
        """A new session from this one's history — all of it, or its first
        ``at`` messages — sharing the entries rather than copying them;
        ``session_uid`` names the fork's uid, a new one unsaid; ``mode`` the
        fork's mode, its source's unsaid.
        """
        uid = self.session_uid_of(address_or_uid)
        source = await self._record(uid, scope)
        forked_mode = (
            said_mode(mode)
            if mode
            else kept_mode(
                dict(source.metadata or {}).get("mode"), self.address_of(uid)
            )
        )
        forked_uid = ulid_or_refused(session_uid) if session_uid else new_session_uid()
        name = check_name(name)
        try:
            forked = await self.store.fork(
                uid, at=at, new_conversation_id=forked_uid, source_scope=scope
            )
        except ConversationConflict as conflict:
            raise _conflict(
                conflict, f"Session {self.address_of(uid)} was not forked"
            ) from None
        except UserError as wrong:
            raise SessionsRefused(422, str(wrong)) from None
        now = now_iso()
        metadata = {
            **{
                key: value
                for key, value in dict(source.metadata or {}).items()
                if key not in ("state", "opened_at", "last_activity_at", "turns")
            },
            "state": "open",
            "opened_at": now,
            "last_activity_at": now,
            "turns": turns_of(forked.messages),
            "mode": forked_mode,
        }
        record = await self.store.update(
            forked.conversation_id, title=name or source.title, metadata=metadata
        )
        return SessionInfo.of(self.agent_uid, record)

    async def export(
        self, address_or_uid: str, *, scope: Optional[str] = None
    ) -> Dict[str, Any]:
        """A session whole, as JSON: its address, details, revision, messages
        (`ModelMessagesTypeAdapter`'s shape) and usage. What a pause writes
        down, a transfer carries and an import reads.
        """
        uid = self.session_uid_of(address_or_uid)
        record = await self._record(uid, scope)
        conversation = await self.store.load(uid, scope=scope)
        messages = list(conversation.messages) if conversation is not None else []
        info = SessionInfo.of(self.agent_uid, record)
        return {
            "address": info.address,
            "agent_uid": self.agent_uid,
            "session_uid": uid,
            "details": {
                "scope": info.scope,
                "name": info.name,
                "forked_from": info.forked_from,
                **info.metadata,
            },
            "revision": record.revision,
            "messages": ModelMessagesTypeAdapter.dump_python(messages, mode="json"),
            "usage": usage_of(record.usage),
        }

    async def import_(
        self,
        exported: Mapping[str, Any],
        *,
        scope: Optional[str] = None,
        locality: Optional[str] = None,
        replace: bool = False,
        checked: bool = False,
    ) -> SessionInfo:
        """A session from its export, under its own uid, as a session of this
        agent: the Operator resuming a runtime, a transfer landing.

        ``scope`` names whose it is here when the export's is not kept;
        ``locality`` what it is here (a transferred cloud session stays
        ``cloud`` on a local agent unless said). One kept already is refused
        (409) unless ``replace`` says to write over it. What it was asked is
        read by the checks of this agent, with its next turn, unless
        ``checked``: the platform giving back a conversation as it was. Of
        what the session used of its limits, only what holds it to more is
        taken: never a person's yes.

        Raises
        ------
        SessionsRefused
            422 for an export that is not one; 409 for a session kept already.
        """
        try:
            uid = ulid_or_refused(str(exported.get("session_uid") or ""))
            messages = ModelMessagesTypeAdapter.validate_python(
                list(exported.get("messages") or [])
            )
            usage = _USAGE.validate_python(dict(exported.get("usage") or {}))
        except SessionsRefused:
            raise
        except Exception as wrong:  # noqa: BLE001 - said: the file is untrusted data
            raise SessionsRefused(
                422, f"The export is not a session's: {wrong}"
            ) from None
        details = dict(exported.get("details") or {})
        owner = scope if scope is not None else str(details.pop("scope", "") or "")
        if "title" in details:
            raise SessionsRefused(
                422, "An export names its session with `name`; `title` is refused."
            )
        name = check_name(str(details.pop("name", "") or ""))
        details.pop("forked_from", None)
        # The export's rules were its exporter's, on their session: an
        # imported session starts from its agent's own; the process that held
        # it there is nobody here.
        details.pop("rules", None)
        details.pop("held_by", None)
        from agent_shield.guardrails.session_use import counted_by

        # Whatever the file says of it, what the session did is not known up to now.
        details["used"] = counted_by(details.pop("used", None))
        kept_mode(details.get("mode"), self.address_of(uid))
        if await self.store.read_record(uid) is not None:
            if not replace:
                raise SessionsRefused(
                    409,
                    f"Session {self.address_of(uid)} is kept here already: delete it first, or import with replace.",
                )
            await self.store.delete(uid)
        conversation = Conversation(
            messages=messages if checked else imported(messages),
            usage=usage,
            conversation_id=uid,
        )
        try:
            await self.store.save(conversation, scope=owner)
        except ConversationConflict as conflict:
            raise _conflict(
                conflict, f"Session {self.address_of(uid)} was not imported"
            ) from None
        now = now_iso()
        metadata = {
            **details,
            "locality": locality or str(details.get("locality") or self.locality),
            "state": str(details.get("state") or "open"),
            "opened_at": str(details.get("opened_at") or now),
            "last_activity_at": str(details.get("last_activity_at") or now),
            "turns": turns_of(messages),
            "agent_spec_id": str(details.get("agent_spec_id") or self.agent_spec_id),
        }
        record = await self.store.update(uid, title=name or None, metadata=metadata)
        return SessionInfo.of(self.agent_uid, record)

    async def export_all(self, *, scope: Optional[str] = None) -> Dict[str, Any]:
        """Every session of the agent, exported: what a pause takes."""
        return {
            "agent_uid": self.agent_uid,
            "agent_spec_id": self.agent_spec_id,
            "conversations": [
                await self.export(one.session_uid, scope=scope)
                for one in await self.list(scope=scope)
            ],
        }

    async def import_all(
        self, exported: Mapping[str, Any], *, replace: bool = False
    ) -> List[SessionInfo]:
        """Every session of an export, imported: what a resume gives back."""
        imported = []
        for one in exported.get("conversations") or []:
            imported.append(await self.import_(one, replace=replace, checked=True))
        return imported


def check_name(name: str) -> str:
    """A name, stripped, within `NAME_LIMIT`; 422 over it."""
    name = str(name or "").strip()
    if len(name) > NAME_LIMIT:
        raise SessionsRefused(
            422,
            f"A session's name is at most {NAME_LIMIT} characters; this one has {len(name)}.",
        )
    return name


def ulid_or_refused(value: str) -> str:
    """A session uid as a ULID; 422 in a sentence otherwise."""
    try:
        return ulid_of(value, "A session's uid")
    except NotAnAddress as wrong:
        raise SessionsRefused(422, str(wrong)) from None


__all__ = [
    "CLOUD",
    "DETAIL_KEYS",
    "LOCAL",
    "NAME_LIMIT",
    "STATES",
    "Address",
    "SessionInfo",
    "SessionsCapability",
    "SessionsRefused",
    "check_name",
    "kept_mode",
    "said_mode",
    "MODE_IS_FIXED",
    "MODE_WORDS",
    "saving_elsewhere",
    "turns_of",
    "ulid_or_refused",
    "usage_of",
]
