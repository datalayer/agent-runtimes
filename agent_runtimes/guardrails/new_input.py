# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What is new to the model in a turn: the one place it is read from.

A transport puts a person's message in one of two places. A run called with a
prompt (A2A, an agent's own code) has it in ``ctx.prompt``. A run of a session
(AG-UI, the chat, `ask_agent`, a channel, a team's turn, a wake-up) has no
prompt: the message ends the history. `new_messages` reads both, so a check of
the input never misses one for the way it came.

Only what no answer follows yet is new, so each message is checked once and
the history is never read again. A turn that goes on after an approval, or
with what the page's tools answered, brings nothing new. What the platform
writes itself in a message (`written_by_platform`) is not a person's, and is
left out.

Two kinds of text may have been checked, or not: the question of a turn that
stopped (something else may have stopped it first), and what was said in
another session and is copied in this turn (`copied_here`). Each check knows
what it let through (`InputCheckCapability`), and reads the others.
"""

from __future__ import annotations

import contextvars
import hashlib
from dataclasses import dataclass, field
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    NamedTuple,
    Optional,
    Sequence,
    Tuple,
)

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    AudioUrl,
    BinaryContent,
    DocumentUrl,
    ImageUrl,
    ModelRequest,
    ModelResponse,
    TextContent,
    UserPromptPart,
    VideoUrl,
)

from .common import STOPPED_KEY, WITHHELD, InputBlockedError, RefusedError

__all__ = [
    "CONTINUE_APPROVED",
    "InputCheckCapability",
    "PlatformPrompt",
    "check_steered",
    "copied_here",
    "new_messages",
    "new_text",
    "text_of_message",
    "written_by_platform",
]


class PlatformPrompt(str):
    """A prompt the platform writes, no person's words: known by its type,
    which nothing a client sends can have, and never by what it says.
    """


#: What a run is asked when it goes on after an approval and its transport
#: needs a prompt.
CONTINUE_APPROVED = PlatformPrompt("Continue with the approved tool results.")

#: How many of the messages it let through a check remembers.
PASSED_KEPT = 4096

#: Said when it is not the question that was blocked.
EARLIER = (
    "An earlier message was left out of the session, and this one was not answered: "
    "ask again. {why}"
)

#: The media types, besides ``text/*``, of an attachment that is text.
_TEXT_TYPES = ("json", "xml", "yaml", "csv", "javascript", "toml", "sql")

_PLATFORM: contextvars.ContextVar[Tuple[str, ...]] = contextvars.ContextVar(
    "agent_runtimes_written_by_platform", default=()
)


def written_by_platform(*texts: str) -> None:
    """Say what the platform wrote in the message of the turn about to run.

    Parameters
    ----------
    *texts : str
        Each text as it is in the message: its first occurrence is not
        checked. Kept for the rest of the current task and those it starts.
    """
    _PLATFORM.set(tuple(text for text in texts if text))


class _Copied(NamedTuple):
    """What was said in another session and is copied in this turn."""

    texts: Tuple[str, ...]
    leave_out: Callable[[Sequence[str]], Awaitable[None]]


_COPIED: contextvars.ContextVar[Optional[_Copied]] = contextvars.ContextVar(
    "agent_runtimes_copied_here", default=None
)


def copied_here(
    texts: Sequence[str], leave_out: Callable[[Sequence[str]], Awaitable[None]]
) -> None:
    """Say what people wrote in another session that this turn's message repeats.

    Parameters
    ----------
    texts : sequence of str
        Each message, as its session has it: one a check let through already
        is not read again.
    leave_out : callable
        Given the ones a check blocks, to leave them out of their session:
        they stop this turn, and no later one.
    """
    _COPIED.set(_Copied(tuple(texts), leave_out))


def _text_of_item(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, TextContent):
        return item.content
    if isinstance(item, BinaryContent):
        kind = item.media_type.partition(";")[0].lower()
        if kind.startswith("text/") or kind.endswith(_TEXT_TYPES):
            return item.data.decode("utf-8", errors="replace")
        return ""
    if isinstance(item, (ImageUrl, AudioUrl, DocumentUrl, VideoUrl)):
        return "" if item.url.startswith("data:") else item.url
    return ""


def _text_of(content: Any) -> str:
    """The text of a prompt: its parts, its attachments that are text, and the addresses of the others."""
    if isinstance(content, str):
        return content
    return " ".join(filter(None, map(_text_of_item, content or ())))


def text_of_message(message: Any) -> str:
    """Say what a message asks, as the checks read it.

    Parameters
    ----------
    message : ModelMessage
        The message.

    Returns
    -------
    str
        The text of its prompts; ``""`` for one that asks nothing.
    """
    if not isinstance(message, ModelRequest):
        return ""
    return " ".join(
        filter(
            None,
            (
                _text_of(part.content)
                for part in message.parts
                if isinstance(part, UserPromptPart)
            ),
        )
    )


class _Given(NamedTuple):
    """A message given to the model: as it is, and what a check reads of it."""

    message: str
    text: str


def _given(messages: Sequence[str]) -> List[_Given]:
    """What a check reads of each message: not what the platform wrote in it."""
    platform = _PLATFORM.get()
    given = []
    for message in messages:
        text = message
        for written in platform:
            text = text.replace(written, "\n", 1)
        if text.strip() and text != WITHHELD:
            given.append(_Given(message, text))
    return given


def _unanswered(ctx: RunContext[Any]) -> Tuple[List[_Given], List[_Given]]:
    """What no answer follows, oldest first: the messages of this turn, and
    the questions of the turns that stopped right before it.
    """
    new: List[str] = []
    stopped: List[str] = []
    found = new
    # In a turn that stopped: what it did is between its question and its end.
    within = False
    for message in reversed(getattr(ctx, "messages", None) or []):
        if isinstance(message, ModelResponse):
            if (message.metadata or {}).get(STOPPED_KEY):
                within, found = True, stopped
            elif not within:
                break
            continue
        text = text_of_message(message)
        if text:
            within = False
            found.append(text)
    new.reverse()
    stopped.reverse()
    if not isinstance(ctx.prompt, PlatformPrompt):
        new.append(_text_of(ctx.prompt))
    return _given(new), _given(stopped)


def new_messages(ctx: RunContext[Any]) -> List[str]:
    """Say what the model is given for the first time in a run, before it starts.

    Parameters
    ----------
    ctx : RunContext
        The run's context, as ``before_run`` is given it.

    Returns
    -------
    list of str
        The text of each message no answer follows yet, oldest first: empty
        for a turn that only goes on.
    """
    return [given.text for given in _unanswered(ctx)[0]]


def new_text(ctx: RunContext[Any]) -> str:
    """Say what was asked in this turn: the last of its new messages, ``""`` for none."""
    messages = new_messages(ctx)
    return messages[-1] if messages else ""


def _digest(message: str) -> bytes:
    return hashlib.blake2b(
        message.encode("utf-8", errors="replace"), digest_size=16
    ).digest()


@dataclass
class InputCheckCapability(AbstractCapability[Any]):
    """A check of what a person asks, before any model reads it.

    A subclass says in `why_blocked` what it stops. Each new message is given
    to it once, however it reached the agent.
    """

    _let_through: Dict[bytes, None] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    """The digests of the last messages it let through, never their words."""

    async def why_blocked(self, text: str) -> Optional[str]:
        """Say in one sentence why a text is stopped, or ``None``."""
        raise NotImplementedError

    async def before_run(self, ctx: RunContext[Any]) -> None:
        """Check what is new in this turn, and what it repeats that this check
        did not let through yet.

        Raises
        ------
        InputBlockedError
            With why, and every message blocked.
        """
        new, stopped = _unanswered(ctx)
        copied = _COPIED.get()
        repeated = [
            given
            for given in (*_given(copied.texts if copied else ()), *stopped)
            if _digest(given.message) not in self._let_through
        ]
        blocked: Dict[int, str] = {}
        for at, given in enumerate((*repeated, *new)):
            why = await self.why_blocked(given.text)
            if why:
                blocked[at] = why
            else:
                self._passed(given.message)
        if not blocked:
            return
        messages = [given.message for given in (*repeated, *new)]
        found = [messages[at] for at in blocked]
        if copied is not None and any(text in copied.texts for text in found):
            await copied.leave_out([text for text in found if text in copied.texts])
        asked = bool(new) and len(messages) - 1 in blocked
        why = blocked[max(blocked)]
        raise InputBlockedError(
            why if asked else EARLIER.format(why=why), found, asked=asked
        )

    def _passed(self, message: str) -> None:
        """Remember a message it let through, the oldest forgotten."""
        self._let_through[_digest(message)] = None
        while len(self._let_through) > PASSED_KEPT:
            self._let_through.pop(next(iter(self._let_through)))

    def input_checks(self) -> List["InputCheckCapability"]:
        """Say the checks a text given during the run is put to."""
        return [self]


async def check_steered(ctx: RunContext[Any], texts: Sequence[str]) -> None:
    """Put what is steered into a run under way to the agent's input checks.

    Parameters
    ----------
    ctx : RunContext
        The run's context.
    texts : sequence of str
        What was steered.

    Raises
    ------
    RefusedError
        When one is blocked: the run stops, and what it was asked is kept.
    """
    checks: List[InputCheckCapability] = []
    root = getattr(ctx, "root_capability", None)
    if root is not None:
        root.apply(
            lambda one: checks.extend(getattr(one, "input_checks", lambda: [])())
        )
    for check in checks:
        for text in texts:
            why = await check.why_blocked(text)
            if why:
                raise RefusedError(
                    f"What was steered into this turn was not given to the model: {why}"
                )
