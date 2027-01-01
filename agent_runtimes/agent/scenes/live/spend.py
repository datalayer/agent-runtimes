# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a live stage spends in a day, against its always-on spend limit.

An always-on runtime pays for its computer by the hour, whether it plays or
not, and for its model calls by what they cost (the catalogue's price, as
ai-inference meters them). The stage counts both for the day (UTC). The
limit is a ceiling, not a pace: the stage plays back to back while it is
watched, starts an episode only when the day affords one more like the
last, and says ``waiting`` (spend limit) until the next day once it does not.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

#: An always-on runtime's computer, in credits an hour.
COMPUTE_CREDITS_PER_HOUR = 2.9

DAY_S = 86400.0


def catalogue_credits(model: Any, usage: Any) -> float:
    """A model call's credits at the catalogue's price; `LookupError` for a model nobody priced."""
    from agent_shield.guardrails.budget import CREDITS_PER_USD

    from agent_runtimes.guardrails.shield_budget import catalogue_usd

    usd = catalogue_usd(model, usage)
    if usd is None:
        raise LookupError(
            f"{getattr(model, 'model_name', model)} has no price in the catalogue."
        )
    return usd * CREDITS_PER_USD


@dataclass
class SpendMeter:
    """The day's spend of one stage, in credits."""

    limit_per_day: float
    compute_per_hour: float = COMPUTE_CREDITS_PER_HOUR
    now: Callable[[], float] = time.time
    model_credits: float = 0.0
    _day: int = field(default=-1, init=False)
    _since: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        if self.limit_per_day <= 0:
            raise ValueError("A stage's spend limit is above zero credits a day.")
        self._since = self.now()
        self._day = int(self._since // DAY_S)

    def _roll(self) -> float:
        at = self.now()
        day = int(at // DAY_S)
        if day != self._day:
            self._day = day
            self._since = day * DAY_S
            self.model_credits = 0.0
        return at

    def add(self, credits: float) -> None:
        self._roll()
        self.model_credits += credits

    def spent(self) -> float:
        at = self._roll()
        return self.compute_per_hour * (at - self._since) / 3600.0 + self.model_credits

    def seconds_to_reset(self) -> float:
        at = self._roll()
        return (self._day + 1) * DAY_S - at

    def affords(self, credits: float) -> bool:
        """Whether the day has ``credits`` more to spend under the limit."""
        return self.spent() + credits < self.limit_per_day
