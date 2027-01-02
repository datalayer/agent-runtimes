# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A turn that stopped before its answer, as its session keeps it.

A person refuses a call, nobody answers its approval, a rule leaves it to
them, the model fails: the run raises, and nothing of it is a result to save.
The session keeps the turn all the same, whichever way it was run:
`SessionsCapability.keeping` wraps the run, and as it stops saves what was
asked, what the run did until then, and one sentence that says why it
stopped, the agent's side of the turn.

What is kept is a history a model accepts: each call has its result, one that
gave none is said so, and a response cut while it was written keeps its words
alone. A call that gave no result keeps its arguments as an approval shows
them: cut, and without a credential.
"""

from __future__ import annotations

import asyncio
import contextvars
import dataclasses
import json
import logging
import uuid
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextContent,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from agent_runtimes.guardrails.common import (
    STOPPED_KEY,
    WITHHELD,
    WITHHELD_KEY,
    GuardrailBlockedError,
    InputBlockedError,
    OutputBlockedError,
    RefusedError,
    is_answer,
    is_withheld,
)
from agent_runtimes.sessions.refused import REFUSED

logger = logging.getLogger(__name__)

__all__ = [
    "CANCELLED",
    "FAILED",
    "Progress",
    "REFUSED",
    "STOPPED_KEY",
    "Stopped",
    "TurnKept",
    "KeptTurn",
    "cut_answer",
    "question_to_name",
    "stopped_message",
    "stopped_of",
    "what_is_kept",
    "words_of",
]

#: How a turn stopped, under `STOPPED_KEY` in its sentence's metadata.
FAILED, CANCELLED = "failed", "cancelled"

#: The result of a call the turn stopped before.
NO_RESULT = (
    "No result: the turn stopped before this call gave one. "
    "Whether it did its work is not known."
)
#: The sentence of a turn that was stopped, interrupted or left.
WAS_CANCELLED = "The turn was stopped before it was answered."

#: How long an argument of a call with no result is kept, as an approval shows it.
ARGUMENT_LIMIT = 500
SENTENCE_LIMIT = 1000
#: How long the result of a call is kept, in words.
RESULT_LIMIT = 2000


@dataclasses.dataclass(frozen=True)
class Stopped:
    """Why a turn stopped, in one sentence, and which kind of stop it is."""

    sentence: str
    kind: str = FAILED
    withheld: bool = False
    """Whether what was asked is not to be given to a model again."""
    texts: tuple[str, ...] = dataclasses.field(default=(), repr=False)
    """The messages a check stopped, as it read them."""
    unsaid: bool = False
    """Whether what it was answering is not to be said."""
    given_by: frozenset[str] = dataclasses.field(default=frozenset(), repr=False)
    """The tools an answer is given by, and the call that gave it, when a
    call did: its response may hold finished calls besides."""

    def __post_init__(self) -> None:
        """Every sentence saved or said of a stopped turn is one of these:
        whatever said it, it holds no credential.
        """
        from agent_runtimes.guardrails.credentials import cut

        object.__setattr__(self, "sentence", cut(self.sentence, SENTENCE_LIMIT))


def stopped_of(error: BaseException) -> Stopped:
    """Say why a turn stopped, from what its run raised.

    Parameters
    ----------
    error : BaseException
        What the run raised.

    Returns
    -------
    Stopped
        Its sentence, every credential withheld from it.
    """
    if isinstance(error, asyncio.CancelledError):
        return Stopped(WAS_CANCELLED, CANCELLED)
    said = str(error) or type(error).__name__
    if isinstance(error, GuardrailBlockedError):
        return Stopped(
            said,
            REFUSED if isinstance(error, RefusedError) else FAILED,
            withheld=isinstance(error, InputBlockedError) and error.asked,
            texts=getattr(error, "texts", ()),
            unsaid=isinstance(error, OutputBlockedError),
        )
    return Stopped(f"The turn failed: {said}")


def stopped_message(stopped: Stopped) -> ModelResponse:
    """The agent's side of a stopped turn: its sentence, marked with its kind."""
    return ModelResponse(
        parts=[TextPart(stopped.sentence)],
        metadata={"id": str(uuid.uuid4()), STOPPED_KEY: stopped.kind},
    )


class Progress:
    """What a run streams of its work, in words, for a transport that keeps a
    conversation as its words: the next turn reads what was said and done.
    """

    def __init__(self) -> None:
        # Each thing said or done: whether it was said, the id of its
        # message, and its pieces.
        self._parts: List[Tuple[bool, str, List[str]]] = []
        self._calls: Dict[str, Dict[str, Any]] = {}
        # Those of them that are whole: one the model still writes did nothing.
        self._started: set[str] = set()
        self._ended: set[str] = set()
        # Whether the last thing it did is to say something: its answer.
        self._saying = False

    def text(self, delta: str, message_id: str = "") -> None:
        """Keep a piece of what it says, and the id of its message, if any."""
        if not self._parts or self._parts[-1][:2] != (True, message_id):
            self._parts.append((True, message_id, []))
        self._parts[-1][2].append(delta)
        self._saying = True

    def called(self, call: Mapping[str, Any], *, started: bool = True) -> None:
        """Keep a call that started, its name and arguments, or what is new of
        it; ``started`` is false for one the model is still writing.
        """
        call_id = str(call.get("id") or "")
        if call_id and call_id in self._ended:
            # Told again once it ended.
            return
        known = self._calls.get(call_id)
        if known is None:
            self._saying = False
        told = {key: value for key, value in call.items() if value}
        self._calls[call_id] = {**(known or {}), **told}
        if started:
            self._started.add(call_id)

    def answered(self, result: Mapping[str, Any]) -> None:
        """Keep a call that ended, with its result."""
        self._saying = False
        call_id = str(result.get("id") or "")
        call = self._calls.pop(call_id, {})
        self._ended.add(call_id)
        error, given_back = result.get("error"), result.get("result")
        name = call.get("name") or result.get("name")
        ended = (
            f"failed: {error}"
            if error is not None
            else "answered: nothing"
            if given_back is None or given_back == ""
            else f"answered: {given_back}"
        )
        from agent_runtimes.guardrails.credentials import cut

        ended = cut(ended, RESULT_LIMIT, "…")
        self._parts.append(
            (False, "", [_call_said({"arguments": {}, **call, "name": name}, ended)])
        )

    def said(self) -> List[Tuple[str, Optional[str]]]:
        """Each message it said so far, whole, and its id: not what it did."""
        return [
            (text, message_id or None)
            for is_text, message_id, pieces in self._parts
            if is_text and (text := "".join(pieces))
        ]

    def messages(self) -> List[ModelMessage]:
        """What it said and did so far, without a credential, as the agent's
        side of a turn that stopped (`what_is_kept`): a call that started and
        gave no result is said so, before the answer that was being given.
        """
        from agent_runtimes.guardrails.credentials import redact

        said: List[Tuple[str, Optional[str]]] = [
            (redact(text), message_id or None)
            for _, message_id, pieces in self._parts
            if (text := "".join(pieces)).strip()
        ]
        cut = self._saying and bool("".join(self._parts[-1][2]).strip())
        at = len(said) - cut
        said[at:at] = [
            (_call_said(call, f"was started. {NO_RESULT}"), None)
            for call_id, call in self._calls.items()
            if call_id in self._started
        ]
        return cut_answer(said, cut=cut)


def cut_answer(
    said: Sequence[Tuple[str, Optional[str]]], *, cut: bool
) -> List[ModelMessage]:
    """The agent's side of a turn that stopped, from the words of it.

    Parameters
    ----------
    said : sequence of (str, str or None)
        Each thing said or done, in order, and its message's id.
    cut : bool
        Whether the last is the answer, stopped as it was given: an answer
        that had not started is none of what was said.

    Returns
    -------
    list of ModelMessage
        One response each, the last one cut.
    """
    messages: List[ModelMessage] = [
        ModelResponse(
            parts=[TextPart(text)], metadata={"id": message_id or str(uuid.uuid4())}
        )
        for text, message_id in said
    ]
    if cut and messages:
        messages[-1] = dataclasses.replace(messages[-1], state="interrupted")
    else:
        messages.append(ModelResponse(parts=[], state="interrupted"))
    return messages


@dataclasses.dataclass(frozen=True)
class KeptTurn:
    """What may be kept of a turn that stopped: all a store, a record or a
    name is given of it (`what_is_kept`).
    """

    earlier: List[ModelMessage]
    """What was said before the turn."""
    turn: List[ModelMessage]
    """What was asked, what was said and done, and why it stopped."""

    @property
    def messages(self) -> List[ModelMessage]:
        """The whole conversation."""
        return [*self.earlier, *self.turn]

    @property
    def asked(self) -> str:
        """What was asked, in words."""
        question = _asked_in(self.turn)
        return words_of(question) if question is not None else ""

    @property
    def said(self) -> List[str]:
        """What the agent said, in words, why it stopped last."""
        return [
            words
            for message in self.turn
            if isinstance(message, ModelResponse) and (words := words_of(message))
        ]

    @property
    def answered(self) -> str:
        """What the agent said, as one text."""
        return "\n\n".join(self.said)


def what_is_kept(
    stopped: Stopped,
    turn: Sequence[ModelMessage] = (),
    earlier: Sequence[ModelMessage] = (),
) -> KeptTurn:
    """Say what may be kept of a turn that stopped.

    The one place it is decided: whoever saves, records or names takes its
    result, and nothing else of the turn. A message a check of the input
    stopped is replaced, and no other; what was said after the question, when
    it is that one, goes with it; an answer a check stopped is left out; why
    the turn stopped ends it, marked with its kind, so that the checks of the
    next turn read what this one may not have (`guardrails.new_input`).

    Parameters
    ----------
    stopped : Stopped
        Why it stopped.
    turn : sequence of ModelMessage
        What was asked and what the run did, as far as it got. An answer cut
        as it was given is in the state ``interrupted``.
    earlier : sequence of ModelMessage
        What was said before it.

    Returns
    -------
    KeptTurn
        What is kept. Neither sequence is changed.
    """
    question = _asked_in(turn)
    if stopped.withheld:
        # What comes before the question is the results it goes on from.
        before = turn[: turn.index(question)] if question is not None else ()
        added = [
            *_without(before, stopped.texts),
            *([_withheld(question)] if question is not None else []),
            stopped_message(stopped),
        ]
    else:
        added = _closed(_without(turn, stopped.texts), stopped)
    return KeptTurn(_without(earlier, stopped.texts), added)


def words_of(message: ModelMessage) -> str:
    """What a message says, in words: a person's prompts, an agent's text."""
    if isinstance(message, ModelResponse):
        return "".join(p.content for p in message.parts if isinstance(p, TextPart))
    return "\n".join(
        part.content
        if isinstance(part.content, str)
        else "".join(
            item if isinstance(item, str) else str(getattr(item, "content", "") or "")
            for item in part.content
            if isinstance(item, (str, TextContent))
        )
        for part in message.parts
        if isinstance(part, UserPromptPart)
    )


def question_to_name(messages: Sequence[ModelMessage]) -> Optional[ModelRequest]:
    """The question a session is named from: the first one kept, once the
    agent answered it or one after it, which its checks read first.

    Parameters
    ----------
    messages : sequence of ModelMessage
        The conversation, as it is kept.

    Returns
    -------
    ModelRequest or None
        The question; None while nothing was answered.
    """
    first = None
    for message in messages:
        if first is None:
            if _asked_in([message]) and words_of(message) and not is_withheld(message):
                first = message
        elif is_answer(message):
            return first
    return None


def _withheld(message: ModelRequest) -> ModelRequest:
    """A person's message a check of the input stopped, its words left out:
    the results of calls it carries, and the rest, stay.
    """
    at = next(i for i, p in enumerate(message.parts) if isinstance(p, UserPromptPart))
    others = [p for p in message.parts[at:] if not isinstance(p, UserPromptPart)]
    return dataclasses.replace(
        message,
        parts=[*message.parts[:at], UserPromptPart(WITHHELD), *others],
        metadata={**(message.metadata or {}), WITHHELD_KEY: True},
    )


def _without(
    messages: Sequence[ModelMessage], texts: Sequence[str]
) -> List[ModelMessage]:
    """The messages, those a check stopped replaced (`Stopped.texts`)."""
    if not texts:
        return list(messages)
    from agent_runtimes.guardrails.new_input import text_of_message

    return [
        _withheld(message)
        if isinstance(message, ModelRequest) and text_of_message(message) in texts
        else message
        for message in messages
    ]


def _call_said(call: Mapping[str, Any], ended: str) -> str:
    """A call in words: its name, its arguments and how it ended."""
    args = _shown(call.get("arguments"))
    given = f" with {json.dumps(args, default=str)}" if args else ""
    return f"`{call.get('name') or 'a tool'}`{given} {ended}"


def _shown(args: Any) -> Any:
    """A call's arguments, each cut, without a credential."""
    from agent_runtimes.guardrails.credentials import cut, redacted

    if isinstance(args, Mapping):
        return {
            key: value
            if value is None or isinstance(value, (bool, int, float))
            else cut(str(redacted(value)), ARGUMENT_LIMIT)
            for key, value in args.items()
        }
    return {}


def _closed(added: Sequence[ModelMessage], stopped: Stopped) -> List[ModelMessage]:
    """What a stopped run added, as a history a model accepts, and its sentence.

    Parameters
    ----------
    added : sequence of ModelMessage
        What was asked and what the run did, as far as it got.
    stopped : Stopped
        Why it stopped.

    Returns
    -------
    list of ModelMessage
        The turn as it is kept. One cancelled once it was answered is that
        answer, and no sentence.
    """
    messages = list(added)
    if stopped.unsaid:
        # Its answer, stopped by what reads an answer, is not said: its last
        # response, whole or cut, and what an answer given by a tool is told.
        at = next(
            (i for i, m in enumerate(messages[::-1]) if isinstance(m, ModelResponse)),
            None,
        )
        if at is not None:
            last_said = len(messages) - 1 - at
            messages[last_said:] = _without_answer(messages[last_said:], stopped)
    last = messages[-1] if messages else None
    if isinstance(last, ModelResponse):
        if last.state == "interrupted":
            # Cut while it was written: a call in it may be half of one.
            words = [p for p in last.parts if isinstance(p, TextPart) and p.content]
            messages[-1:] = (
                [dataclasses.replace(last, parts=words, state="complete")]
                if words
                else []
            )
        elif stopped.kind == CANCELLED and not any(
            isinstance(part, ToolCallPart) for part in last.parts
        ):
            return messages
    answered = {
        part.tool_call_id
        for message in messages
        for part in message.parts
        if isinstance(part, (ToolReturnPart, RetryPromptPart))
    }
    # Only the last response can hold a call with no result.
    at = next(
        (i for i in reversed(range(len(messages))) if _calls(messages[i], answered)),
        None,
    )
    if at is not None:
        called = messages[at]
        unanswered = _calls(called, answered)
        messages[at] = dataclasses.replace(
            called,
            parts=[
                dataclasses.replace(part, args=_shown(_arguments(part)))
                if part in unanswered
                else part
                for part in called.parts
            ],
        )
        results = [
            ToolReturnPart(
                tool_name=part.tool_name,
                content=NO_RESULT,
                tool_call_id=part.tool_call_id,
                outcome="interrupted",
            )
            for part in unanswered
        ]
        beside = messages[at + 1] if at + 1 < len(messages) else None
        if isinstance(beside, ModelRequest):
            messages[at + 1] = dataclasses.replace(
                beside, parts=[*results, *beside.parts], state="complete"
            )
        else:
            messages.insert(at + 1, ModelRequest(parts=results))
    return [*messages, stopped_message(stopped)]


def _without_answer(
    messages: Sequence[ModelMessage], stopped: Stopped
) -> List[ModelMessage]:
    """What is left of a response that gave an answer a check stopped, and of
    what follows it: the calls it finished besides, with their results.
    """
    if not stopped.given_by:
        return []
    response, *after = messages
    answered = {
        part.tool_call_id
        for message in after
        for part in message.parts
        if isinstance(part, (ToolReturnPart, RetryPromptPart))
    }
    calls = {
        part.tool_call_id: part
        for part in response.parts
        if isinstance(part, ToolCallPart)
        and part.tool_call_id in answered
        and stopped.given_by.isdisjoint((part.tool_name, part.tool_call_id))
    }
    if not calls:
        return []
    left = [dataclasses.replace(response, parts=list(calls.values()))]
    for message in after:
        results = [
            part
            for part in message.parts
            if isinstance(part, (ToolReturnPart, RetryPromptPart))
            and part.tool_call_id in calls
        ]
        if results:
            left.append(dataclasses.replace(message, parts=results))
    return left


def _arguments(part: ToolCallPart) -> Any:
    try:
        return part.args_as_dict()
    except Exception:  # noqa: BLE001 - arguments that are no object are not kept
        return None


def _calls(message: ModelMessage, answered: Any) -> List[ToolCallPart]:
    if not isinstance(message, ModelResponse):
        return []
    return [
        part
        for part in message.parts
        if isinstance(part, ToolCallPart) and part.tool_call_id not in answered
    ]


def _asked_in(messages: Sequence[ModelMessage]) -> Optional[ModelRequest]:
    """The person's message of a turn, or None."""
    for message in messages:
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) for part in message.parts
        ):
            return message
    return None


#: The turn being kept (`SessionsCapability.keeping`): what its run raised is
#: told to it where the run raises it, before a transport makes it an event.
_KEEPING: contextvars.ContextVar[Optional["TurnKept"]] = contextvars.ContextVar(
    "agent_runtimes_sessions_keeping", default=None
)


@dataclasses.dataclass
class TurnKept:
    """A turn of a session under way, kept if it stops (`SessionsCapability.keeping`)."""

    sessions: Any
    session_uid: str
    captured: Any
    """Pydantic AI's `CapturedConversation`: the run's, as far as it got."""
    scope: Optional[str] = None
    asked: Any = ""
    asked_id: str = ""
    error: Optional[BaseException] = None
    """What the run raised, when it was heard raising it."""
    settled: bool = False
    streamed: Callable[[], Sequence[ModelMessage]] = tuple
    """What its stream said so far (`cut_answer`), for a caller that reads it."""
    whole: bool = False
    """Whether its run has its answer whole, the last of its conversation."""
    given_by: frozenset[str] = frozenset()
    """What gave that answer, when a tool did (`Stopped.given_by`)."""
    kept: Optional[KeptTurn] = None
    """What may be kept of it, once it stopped: what its record is given."""

    def answered(self) -> None:
        """The run ended and saved itself: there is nothing to keep."""
        self.settled = True

    async def keep(self, said: str = "") -> None:
        """Keep the turn, once: it stopped. Never raises: why it stopped is
        what its caller hears.

        Parameters
        ----------
        said : str
            What a stream said it stopped on, when the run was not heard.
        """
        if self.settled:
            return
        self.settled = True
        stopped = (
            stopped_of(self.error) if self.error is not None else stopped_of_words(said)
        )
        if self.whole and stopped.unsaid and self.given_by:
            stopped = dataclasses.replace(stopped, given_by=self.given_by)
        turn = turn_of(
            self.captured.conversation, asked=self.asked, asked_id=self.asked_id
        )
        streamed = list(self.streamed())
        if not any(isinstance(message, ModelResponse) for message in turn):
            # A run with no conversation of its own, or not yet in it.
            turn += streamed
        elif isinstance(turn[-1], ModelRequest) and not self.whole:
            # Stopped before the answer it was giving is in it: what its
            # stream said of it, else an answer that had said nothing.
            turn += streamed[-1:] or cut_answer([], cut=False)
        self.kept = what_is_kept(stopped, turn)
        try:
            await self.sessions.keep_stopped(
                self.session_uid,
                self.captured.conversation,
                stopped,
                turn,
                scope=self.scope,
            )
        except Exception as error:  # noqa: BLE001 - see above
            from agent_runtimes.guardrails.credentials import redact

            logger.error(
                "Session %s: its stopped turn was not kept: %s",
                self.session_uid,
                redact(str(error)),
            )


def stopped_of_words(said: str) -> Stopped:
    """Why a turn stopped, when only the words of it are known."""
    return stopped_of(RuntimeError(said or "its run ended without saying why"))


def heard(error: BaseException) -> None:
    """Tell the turn being kept, if any, what stopped it: for a transport
    whose agent's run does not tell it (`SessionsCapability.wrap_run`).
    """
    turn = _KEEPING.get()
    if turn is not None:
        turn.error = error


def turn_of(
    conversation: Optional[Conversation], *, asked: Any = "", asked_id: str = ""
) -> List[ModelMessage]:
    """What a run added to its conversation, as far as it got.

    Parameters
    ----------
    conversation : Conversation or None
        The run's; None when none started.
    asked, asked_id : str
        What the turn was asked, and the id it was said under, for a run
        that stopped before it read it.

    Returns
    -------
    list of ModelMessage
        The messages of the turn.
    """
    added: List[ModelMessage] = []
    if conversation is not None and conversation.messages:
        index = conversation.new_message_index
        run = conversation.messages[-1].run_id
        added = (
            conversation.messages[index:]
            if index is not None
            else [m for m in conversation.messages if run and m.run_id == run]
        )
    if asked and _asked_in(added) is None:
        question = ModelRequest(
            parts=[UserPromptPart(asked)],
            metadata={"id": asked_id or str(uuid.uuid4())},
        )
        added = [question, *added]
    return added


def is_kept(turn: Sequence[ModelMessage], kept: Sequence[ModelMessage]) -> bool:
    """Whether a session holds a turn already: saved as it ended, or asked
    again after it was kept.
    """
    runs = {message.run_id for message in turn if message.run_id}
    question = _asked_in(turn)
    said = str(((question.metadata if question else None) or {}).get("id") or "")
    return any(
        message.run_id in runs
        or (said and str((message.metadata or {}).get("id") or "") == said)
        for message in kept
    )
