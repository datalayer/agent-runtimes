# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Common guardrail primitives and helpers."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, List, Sequence

from pydantic_ai.capabilities import AbstractCapability, CapabilityOrdering
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    UserPromptPart,
)

#: The metadata key of the sentence a stopped turn ends with.
STOPPED_KEY = "stopped"
#: The metadata key of an answer this runtime did not see given: a client's
#: copy of a conversation, a file's.
IMPORTED_KEY = "imported"
#: What was asked, when a check of the input is what stopped the turn: no
#: later turn gives the model what the check kept from it.
WITHHELD = "[A message not kept: a check of the input stopped it.]"
#: The metadata key of a message kept as `WITHHELD`: set here as it is kept,
#: and never taken from a client.
WITHHELD_KEY = "withheld"


def imported(messages: Sequence[ModelMessage]) -> List[ModelMessage]:
    """A conversation somebody gives: none of its answers says that what it
    follows was checked, so each check reads what it asks
    (`guardrails.new_input`).

    Parameters
    ----------
    messages : sequence of ModelMessage
        The conversation, as a client or a file says it.

    Returns
    -------
    list of ModelMessage
        The messages, each answer marked, and no question taken as withheld.
    """
    given: List[ModelMessage] = []
    for message in messages:
        metadata = dict(message.metadata or {})
        if isinstance(message, ModelResponse):
            message = replace(message, metadata={**metadata, IMPORTED_KEY: True})
        elif metadata.pop(WITHHELD_KEY, None) is not None:
            message = replace(message, metadata=metadata or None)
        given.append(message)
    return given


def is_withheld(message: Any) -> bool:
    """Say whether a message is one a check stopped, kept as `WITHHELD`: as it
    was marked here, and not by what it says, which a person may type.
    """
    return (
        isinstance(message, ModelRequest)
        and bool((message.metadata or {}).get(WITHHELD_KEY))
        and [p.content for p in message.parts if isinstance(p, UserPromptPart)]
        == [WITHHELD]
    )


def is_answer(message: Any) -> bool:
    """Say whether a message is an answer given here: what it follows was checked."""
    metadata = getattr(message, "metadata", None) or {}
    return isinstance(message, ModelResponse) and not (
        metadata.get(STOPPED_KEY) or metadata.get(IMPORTED_KEY)
    )


class GuardrailBlockedError(RuntimeError):
    """Raised when a capability guardrail blocks execution."""


class RefusedError(GuardrailBlockedError):
    """What the agent was about to do was refused, and not done: by a person,
    for nobody answered them in time, by a rule or a check. Its message is
    one plain sentence that says so, which the session's people read.
    """


class InputBlockedError(GuardrailBlockedError):
    """What was asked was stopped by a check, before any model read it.

    ``texts`` are the messages it stopped, and those that repeat one: none of
    them is kept. ``asked`` says whether the turn's own question is one: it
    may be an earlier message the model was to read with it.
    """

    def __init__(
        self, sentence: str = "", texts: Sequence[str] = (), *, asked: bool = True
    ) -> None:
        super().__init__(sentence)
        self.texts = tuple(texts)
        self.asked = asked


class OutputBlockedError(GuardrailBlockedError):
    """What the agent answered was stopped by a check: it is not said."""


class OutputCheckCapability(AbstractCapability[Any]):
    """A check of what an agent answers, as its run ends: the innermost of its
    capabilities, so that it reads the answer before any of them saves it.
    """

    def get_ordering(self) -> CapabilityOrdering:
        """Say it is run before the ones that save, record or remember."""
        return CapabilityOrdering(position="innermost")


def _parse_token_limit(value: Any, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        raw = value.strip().upper()
        if not raw:
            return default
        multiplier = 1
        if raw.endswith("K"):
            multiplier = 1_000
            raw = raw[:-1]
        elif raw.endswith("M"):
            multiplier = 1_000_000
            raw = raw[:-1]
        elif raw.endswith("B"):
            multiplier = 1_000_000_000
            raw = raw[:-1]
        try:
            return int(float(raw) * multiplier)
        except ValueError:
            return default
    return default


def _contains_any(value: str, patterns: list[str]) -> bool:
    lowered = value.lower()
    for pattern in patterns:
        if pattern and pattern.lower() in lowered:
            return True
    return False
