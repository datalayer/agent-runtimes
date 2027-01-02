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
"""

from __future__ import annotations

import contextvars
from typing import Any, List, Optional, Sequence, Tuple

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

from .common import InputBlockedError, RefusedError

__all__ = [
    "CONTINUE_APPROVED",
    "InputCheckCapability",
    "check_steered",
    "new_messages",
    "new_text",
    "text_of_message",
    "written_by_platform",
]

#: What a run is asked when it goes on after an approval and its transport
#: needs a prompt: nobody's words.
CONTINUE_APPROVED = "Continue with the approved tool results."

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
    texts: List[str] = []
    for message in reversed(getattr(ctx, "messages", None) or []):
        if isinstance(message, ModelResponse):
            break
        texts.append(text_of_message(message))
    texts.reverse()
    texts.append(_text_of(ctx.prompt))
    platform = _PLATFORM.get()
    found = []
    for text in texts:
        for written in platform:
            text = text.replace(written, "\n", 1)
        if text.strip() and text != CONTINUE_APPROVED:
            found.append(text)
    return found


def new_text(ctx: RunContext[Any]) -> str:
    """Say what was asked in this turn: the last of its new messages, ``""`` for none."""
    messages = new_messages(ctx)
    return messages[-1] if messages else ""


class InputCheckCapability(AbstractCapability[Any]):
    """A check of what a person asks, before any model reads it.

    A subclass says in `why_blocked` what it stops. Each new message is given
    to it once, however it reached the agent.
    """

    async def why_blocked(self, text: str) -> Optional[str]:
        """Say in one sentence why a text is stopped, or ``None``."""
        raise NotImplementedError

    async def check(self, texts: Sequence[str]) -> None:
        """Stop the run when one of the texts is blocked.

        Parameters
        ----------
        texts : sequence of str
            What to check.

        Raises
        ------
        InputBlockedError
            With the sentence of the last one blocked, and every one of them.
        """
        blocked = [
            (text, why) for text in texts if (why := await self.why_blocked(text))
        ]
        if blocked:
            raise InputBlockedError(blocked[-1][1], [text for text, _ in blocked])

    async def before_run(self, ctx: RunContext[Any]) -> None:
        """Check what is new in this turn."""
        await self.check(new_messages(ctx))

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
        try:
            await check.check(texts)
        except InputBlockedError as blocked:
            raise RefusedError(
                f"What was steered into this turn was not given to the model: {blocked}"
            ) from None
