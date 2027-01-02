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
import logging
import uuid
from typing import Any, Dict, List, Mapping, Optional, Sequence

from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from agent_runtimes.guardrails.common import (
    GuardrailBlockedError,
    InputBlockedError,
    RefusedError,
)
from agent_runtimes.sessions.refused import REFUSED

logger = logging.getLogger(__name__)

__all__ = [
    "CANCELLED",
    "FAILED",
    "REFUSED",
    "STOPPED_KEY",
    "Stopped",
    "TurnKept",
    "closed",
    "stopped_message",
    "stopped_of",
]

#: The metadata key of the sentence a stopped turn ends with, and its values.
STOPPED_KEY = "stopped"
FAILED, CANCELLED = "failed", "cancelled"

#: The result of a call the turn stopped before.
NO_RESULT = "No result: the turn stopped before this call gave one."
#: What was asked, when a check of the input is what stopped the turn: no
#: later turn gives the model what the check kept from it.
WITHHELD = "[A message not kept: a check of the input stopped it.]"
#: The sentence of a turn that was stopped, interrupted or left.
WAS_CANCELLED = "The turn was stopped before it was answered."

#: How long an argument of a call with no result is kept, as an approval shows it.
ARGUMENT_LIMIT = 500
SENTENCE_LIMIT = 1000


@dataclasses.dataclass(frozen=True)
class Stopped:
    """Why a turn stopped, in one sentence, and which kind of stop it is."""

    sentence: str
    kind: str = FAILED
    withheld: bool = False
    """Whether what was asked is not to be given to a model again."""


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
    from agent_runtimes.guardrails.credentials import redact

    if isinstance(error, asyncio.CancelledError):
        return Stopped(WAS_CANCELLED, CANCELLED)
    said = redact(str(error) or type(error).__name__)[:SENTENCE_LIMIT]
    if isinstance(error, RefusedError):
        return Stopped(said, REFUSED)
    if isinstance(error, GuardrailBlockedError):
        return Stopped(said, withheld=isinstance(error, InputBlockedError))
    return Stopped(f"The turn failed: {said}")


def stopped_message(stopped: Stopped) -> ModelResponse:
    """The agent's side of a stopped turn: its sentence, marked with its kind."""
    return ModelResponse(
        parts=[TextPart(stopped.sentence)],
        metadata={"id": str(uuid.uuid4()), STOPPED_KEY: stopped.kind},
    )


def _shown(args: Any) -> Any:
    """A call's arguments, each cut, without a credential."""
    from agent_runtimes.guardrails.credentials import redact, redacted

    if isinstance(args, Mapping):
        return {
            key: value
            if value is None or isinstance(value, (bool, int, float))
            else redact(str(redacted(value)))[:ARGUMENT_LIMIT]
            for key, value in args.items()
        }
    return {}


def closed(added: Sequence[ModelMessage], stopped: Stopped) -> List[ModelMessage]:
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
        elif not any(isinstance(part, ToolCallPart) for part in last.parts):
            if stopped.kind == CANCELLED:
                return messages
            # Its answer, stopped by what reads an answer: it is not said.
            messages.pop()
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
        try:
            await self.sessions.keep_stopped(
                self.session_uid,
                self.captured.conversation,
                stopped,
                scope=self.scope,
                asked=self.asked,
                asked_id=self.asked_id,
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


def turn_of(
    conversation: Optional[Conversation],
    kept: Sequence[ModelMessage],
    stopped: Stopped,
    *,
    asked: Any = "",
    asked_id: str = "",
) -> List[ModelMessage]:
    """What a session keeps of a stopped turn: nothing when it is kept already.

    Parameters
    ----------
    conversation : Conversation or None
        The run's, as far as it got; None when none started.
    kept : sequence of ModelMessage
        What the session holds.
    stopped : Stopped
        Why the turn stopped.
    asked, asked_id : str
        What the turn was asked, and the id it was said under, for a run
        that stopped before it read it.

    Returns
    -------
    list of ModelMessage
        The messages to add.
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
    question = _asked_in(added)
    if question is None and asked:
        question = ModelRequest(
            parts=[UserPromptPart(asked)],
            metadata={"id": asked_id or str(uuid.uuid4())},
        )
        added = [question, *added]
    if not added:
        return []
    runs = {message.run_id for message in added if message.run_id}
    said = str(((question.metadata if question else None) or {}).get("id") or asked_id)
    for message in kept:
        if message.run_id in runs or (
            said and str((message.metadata or {}).get("id") or "") == said
        ):
            # Saved as it ended, or asked again after it was kept.
            return []
    if stopped.withheld and question is not None:
        metadata: Dict[str, Any] = dict(question.metadata or {})
        return [
            ModelRequest(parts=[UserPromptPart(WITHHELD)], metadata=metadata or None),
            stopped_message(stopped),
        ]
    return closed(added, stopped)
