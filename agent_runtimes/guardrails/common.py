# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Common guardrail primitives and helpers."""

from __future__ import annotations

from typing import Any, Sequence

from pydantic_ai.capabilities import AbstractCapability, CapabilityOrdering

#: The metadata key of the sentence a stopped turn ends with.
STOPPED_KEY = "stopped"
#: What was asked, when a check of the input is what stopped the turn: no
#: later turn gives the model what the check kept from it.
WITHHELD = "[A message not kept: a check of the input stopped it.]"


class GuardrailBlockedError(RuntimeError):
    """Raised when a capability guardrail blocks execution."""


class RefusedError(GuardrailBlockedError):
    """What the agent was about to do was refused, and not done: by a person,
    for nobody answered them in time, by a rule or a check. Its message is
    one plain sentence that says so, which the session's people read.
    """


class InputBlockedError(GuardrailBlockedError):
    """What was asked was stopped by a check, before any model read it.

    ``texts`` are the messages it stopped: none of them is kept. ``asked``
    says whether the turn's own question is one: it may be an earlier message
    the model was to read with it.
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
