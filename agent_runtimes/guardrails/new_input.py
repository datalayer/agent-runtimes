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

Three kinds of text may have been checked, or not: the question of a turn
that stopped (something else may have stopped it first), what a conversation
given by a client or a file asks (`common.imported`: its answers may be made
up), and what was said in another session and is copied in this turn
(`copied_here`). Each check knows what it let through
(`InputCheckCapability`), and reads the others, `AT_ONCE` at a time. Once this
agent answered after them, they are not looked at again.
"""

from __future__ import annotations

import asyncio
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

from .common import (
    IMPORTED_KEY,
    STOPPED_KEY,
    InputBlockedError,
    RefusedError,
    is_withheld,
)

__all__ = [
    "CONTINUE_APPROVED",
    "InputCheckCapability",
    "PlatformPrompt",
    "as_given",
    "check_asked",
    "check_steered",
    "copied_here",
    "input_checks_in",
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

#: How many messages a check reads at once: one that asks a model is not sent
#: the whole of a long conversation in one go.
AT_ONCE = 8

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


def is_text(item: BinaryContent) -> bool:
    """Say whether an attachment is text, known from its media type."""
    kind = item.media_type.partition(";")[0].lower()
    return kind.startswith("text/") or kind.endswith(_TEXT_TYPES)


def text_of_item(item: Any) -> str:
    """Say what a check reads of one item of a prompt."""
    if isinstance(item, str):
        return item
    if isinstance(item, TextContent):
        return item.content
    if isinstance(item, BinaryContent):
        return item.data.decode("utf-8", errors="replace") if is_text(item) else ""
    if isinstance(item, (ImageUrl, AudioUrl, DocumentUrl, VideoUrl)):
        return "" if item.url.startswith("data:") else item.url
    return ""


def _text_of(content: Any) -> str:
    """The text of a prompt: its parts, its attachments that are text, and the addresses of the others."""
    if isinstance(content, str):
        return content
    return " ".join(filter(None, map(text_of_item, content or ())))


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
        if text.strip():
            given.append(_Given(message, text))
    return given


def _unanswered(ctx: RunContext[Any]) -> Tuple[List[_Given], List[_Given]]:
    """What no answer given here follows, oldest first: the messages of this
    turn, and those before it that no check may have read, of the turns that
    stopped and of a conversation that was imported.
    """
    new: List[str] = []
    unread: List[str] = []
    found = new
    # In a turn that stopped: what it did is between its question and its end.
    within = False
    for message in reversed(getattr(ctx, "messages", None) or []):
        if isinstance(message, ModelResponse):
            metadata = message.metadata or {}
            if metadata.get(STOPPED_KEY):
                within, found = True, unread
            elif metadata.get(IMPORTED_KEY):
                found = unread
            elif not within:
                break
            continue
        text = text_of_message(message)
        if text:
            within = False
            if not is_withheld(message):
                found.append(text)
    new.reverse()
    unread.reverse()
    if not isinstance(ctx.prompt, PlatformPrompt):
        new.append(_text_of(ctx.prompt))
    return _given(new), _given(unread)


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


def digest_of(message: str) -> bytes:
    """Say what a message is known by, without its words."""
    return hashlib.blake2b(
        message.encode("utf-8", errors="replace"), digest_size=16
    ).digest()


def remember(digests: Dict[bytes, None], digest: bytes) -> None:
    """Add a digest to those remembered, `PASSED_KEPT` at most."""
    digests[digest] = None
    while len(digests) > PASSED_KEPT:
        digests.pop(next(iter(digests)))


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

    def as_given(self, text: str) -> str:
        """Say what the model is given of a text let through: all of it, for
        most checks; without its personal data, for the one that takes it out.
        """
        return text

    async def before_run(self, ctx: RunContext[Any]) -> None:
        """Check what is new in this turn, and what it repeats that this check
        did not let through yet.

        Raises
        ------
        InputBlockedError
            With why, and every message blocked.
        """
        new, unread = _unanswered(ctx)
        copied = _COPIED.get()
        repeated = {
            given.message: given
            for given in (*_given(copied.texts if copied else ()), *unread)
            if digest_of(given.message) not in self._let_through
        }
        read = [*repeated.values(), *new]
        whys = await self._read(read)
        blocked = {given.message: why for given, why in zip(read, whys) if why}
        left_out = [text for text in blocked if copied and text in copied.texts]
        # What this turn's message repeats of it is the platform's, and was
        # not read: a message with a blocked text in it is not kept either.
        repeats = [
            given.message for given in new if left_out and given.text != given.message
        ]
        for given in read:
            if given.message not in blocked and given.message not in repeats:
                self._passed(given.message)
        if not blocked:
            return
        if copied is not None and left_out:
            await copied.leave_out(left_out)
        question = new[-1].message if new else None
        why = list(blocked.values())[-1]
        raise InputBlockedError(
            why if question in blocked else EARLIER.format(why=why),
            [*blocked, *(text for text in repeats if text not in blocked)],
            asked=question in blocked or question in repeats,
        )

    async def _read(self, given: Sequence[_Given]) -> List[Optional[str]]:
        """Say why each message is stopped, or None: `AT_ONCE` at a time. One
        that could not be read stops the others.
        """
        free = asyncio.Semaphore(AT_ONCE)

        async def read(text: str) -> Optional[str]:
            async with free:
                return await self.why_blocked(text)

        reading = [asyncio.ensure_future(read(one.text)) for one in given]
        try:
            return await asyncio.gather(*reading)
        finally:
            for one in reading:
                one.cancel()

    def _passed(self, message: str) -> None:
        """Remember a message it let through, the oldest forgotten."""
        remember(self._let_through, digest_of(message))

    def input_checks(self) -> List["InputCheckCapability"]:
        """Say the checks a text given during the run is put to."""
        return [self]


@dataclass(frozen=True)
class _Asked:
    """What a check reads of a run, for an agent no pydantic-ai run drives."""

    prompt: Any
    messages: Sequence[Any] = ()


async def check_asked(
    checks: Sequence[InputCheckCapability],
    prompt: str,
    messages: Sequence[Any] = (),
) -> str:
    """Put what a person asks to an agent's checks before it is handed to a
    harness or a framework, which run their model themselves.

    Parameters
    ----------
    checks : sequence of InputCheckCapability
        The checks.
    prompt : str
        What is asked.
    messages : sequence of ModelMessage
        The conversation before it: a question of it that no check read yet
        is read with this one.

    Returns
    -------
    str
        What to give it: the prompt, as each check gives it.

    Raises
    ------
    InputBlockedError
        When one stops it.
    """
    asked: Any = _Asked(prompt, messages)
    for check in checks:
        await check.before_run(asked)
    return as_given(checks, prompt)


def as_given(checks: Sequence[InputCheckCapability], text: str) -> str:
    """Say what a model is given of a text these checks let through.

    Parameters
    ----------
    checks : sequence of InputCheckCapability
        The checks.
    text : str
        The text.

    Returns
    -------
    str
        The same one, when none changes it.
    """
    for check in checks:
        text = check.as_given(text)
    return text


def input_checks_in(ctx: RunContext[Any]) -> List[InputCheckCapability]:
    """Say the checks of the agent of a run, in their order."""
    checks: List[InputCheckCapability] = []
    root = getattr(ctx, "root_capability", None)
    if root is not None:
        root.apply(
            lambda one: checks.extend(getattr(one, "input_checks", lambda: [])())
        )
    return checks


async def check_steered(ctx: RunContext[Any], texts: Sequence[str]) -> List[str]:
    """Put what is steered into a run under way to the agent's input checks.

    Parameters
    ----------
    ctx : RunContext
        The run's context.
    texts : sequence of str
        What was steered.

    Returns
    -------
    list of str
        Each, as the model is given it.

    Raises
    ------
    RefusedError
        When one is blocked: the run stops, and what it was asked is kept.
    """
    checks = input_checks_in(ctx)
    for check in checks:
        for text in texts:
            why = await check.why_blocked(text)
            if why:
                raise RefusedError(
                    f"What was steered into this turn was not given to the model: {why}"
                )
    return [as_given(checks, text) for text in texts]
