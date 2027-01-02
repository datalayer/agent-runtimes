# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Custom guard and async wrapper capabilities."""

from __future__ import annotations

import asyncio
import inspect
import logging
from copy import copy
from dataclasses import dataclass, field, replace
from typing import (
    Any,
    AsyncIterable,
    AsyncIterator,
    Awaitable,
    Callable,
    Literal,
    Optional,
)

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability, CapabilityOrdering
from pydantic_ai.messages import AgentStreamEvent, ModelResponse

from .common import GuardrailBlockedError, OutputBlockedError, OutputCheckCapability
from .new_input import InputCheckCapability

logger = logging.getLogger(__name__)


@dataclass
class InputGuardCapability(InputCheckCapability):
    """Custom input guard function."""

    guard: Any = None

    async def why_blocked(self, text: str) -> Optional[str]:
        """Ask the function whether a text is safe."""
        if self.guard is None:
            return None
        safe = self.guard(text)
        if inspect.isawaitable(safe):
            safe = await safe
        return None if safe else "Input blocked by guard function"


@dataclass
class OutputGuardCapability(OutputCheckCapability):
    """Custom output guard function."""

    guard: Any = None

    async def after_run(self, ctx: RunContext[Any], *, result: Any) -> Any:
        if self.guard is None:
            return result
        output = str(result.output) if hasattr(result, "output") else str(result)
        safe = self.guard(output)
        if inspect.isawaitable(safe):
            safe = await safe
        if not safe:
            raise OutputBlockedError("Output blocked by guard function")
        return result


@dataclass
class AsyncGuardrailCapability(AbstractCapability[Any]):
    """Run an input check before the model, beside it, or after it.

    Beside it (``concurrent``), the model starts at once and nothing of its
    answer is shown, and none of its calls runs, before the check is over: a
    message it blocks is answered with the check's sentence alone.
    ``monitoring`` checks once the turn ended, and stops nothing.
    """

    guard: AbstractCapability[Any] | None = None
    timing: Literal["concurrent", "blocking", "monitoring"] = "concurrent"
    cancel_on_failure: bool = True
    timeout: float | None = None
    _task: asyncio.Task[Any] | None = field(default=None, init=False, repr=False)
    _error: Exception | None = field(default=None, init=False, repr=False)
    _waiting: list[Callable[[], Awaitable[None]]] = field(
        default_factory=list, init=False, repr=False
    )
    """What is done once the run goes on past the check (`once_checked`)."""

    async def for_run(self, ctx: RunContext[Any]) -> AsyncGuardrailCapability:
        """Say the one of this run: two runs at once do not share a check's outcome."""
        return replace(self)

    @property
    def may_stop(self) -> bool:
        """Whether the check runs beside the model, and may stop the run still."""
        return (
            self._task is not None
            and self.cancel_on_failure
            and not (self._task.done() and self._error is None)
        )

    def input_checks(self) -> list[InputCheckCapability]:
        """Say the checks a text given during the run is put to."""
        stops = self.timing == "blocking" or (
            self.timing == "concurrent" and self.cancel_on_failure
        )
        return (
            [self.guard]
            if stops and isinstance(self.guard, InputCheckCapability)
            else []
        )

    async def before_run(self, ctx: RunContext[Any]) -> None:
        """Check before the model, inside the run: what stops it is heard by
        what keeps the turn, in whatever order the two are given.
        """
        if self.guard is not None and self.timing == "blocking":
            await self.guard.before_run(ctx)

    async def wrap_run(self, ctx: RunContext[Any], *, handler: Any) -> Any:
        if self.guard is None:
            return await handler()
        if self.timing == "blocking":
            return await handler()

        # As the turn starts: its messages grow while the check runs.
        started = copy(ctx)
        started.messages = list(ctx.messages)
        if self.timing == "monitoring":
            result = await handler()
            _watch(
                asyncio.create_task(
                    self._run_guard(started), name="async_guardrail_monitor"
                )
            )
            return result

        self._task = asyncio.create_task(
            self._run_guard(started), name="async_guardrail"
        )
        try:
            result = await handler()
            await self._passed()
            return result
        finally:
            if self.cancel_on_failure:
                self._task.cancel()
            else:
                # It stops nothing: it ends on its own, and says what it found.
                _watch(self._task)

    async def wrap_run_event_stream(
        self, ctx: RunContext[Any], *, stream: AsyncIterable[AgentStreamEvent]
    ) -> AsyncIterator[AgentStreamEvent]:
        """Hold what the model says until the check is over."""
        try:
            async for event in stream:
                await self._passed()
                yield event
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()

    async def after_model_request(
        self, ctx: RunContext[Any], *, request_context: Any, response: ModelResponse
    ) -> ModelResponse:
        """Hold the calls the model asks for until the check is over."""
        await self._passed()
        return response

    async def on_run_error(self, ctx: RunContext[Any], *, error: BaseException) -> Any:
        """Say what the check blocked, when the model failed before it was over:
        the turn is kept without it.
        """
        if isinstance(error, Exception):
            await self._passed()
        raise error

    async def _passed(self) -> None:
        """Wait for the check, and stop the run when it blocked the input."""
        if self._task is None or not self.cancel_on_failure:
            return
        if not self._task.done():
            await asyncio.wait({self._task}, timeout=self.timeout)
            if not self._task.done():
                # Too slow for the time it is given: the turn goes on without it.
                self._task.cancel()
                self.cancel_on_failure = False
                await self._goes_on()
                return
        if self._error is None:
            return
        if isinstance(self._error, GuardrailBlockedError):
            # As what it found: an input it stopped is kept from later turns.
            raise self._error
        raise GuardrailBlockedError(f"Concurrent guard failed: {self._error}")

    async def _run_guard(self, ctx: RunContext[Any]) -> None:
        try:
            if self.guard is not None:
                await self.guard.before_run(ctx)
        except Exception as exc:
            self._error = exc
            if self.timing == "monitoring" or not self.cancel_on_failure:
                logger.warning("An input check found: %s", exc)
            return
        await self._goes_on()

    async def _goes_on(self) -> None:
        """Do what waited for the check, once."""
        waiting, self._waiting = self._waiting, []
        for do in waiting:
            await do()


async def once_checked(ctx: RunContext[Any], do: Callable[[], Awaitable[None]]) -> None:
    """Do something with what a run was asked once no check can stop it: what
    a check stops is not kept.

    Called in ``before_run``, by a capability that the checks run before
    (`CHECKS_FIRST`). Done at once when none runs beside the model; else as
    the last of them lets the message through, which the model's answer waits
    for; and not at all when one stops it.

    Parameters
    ----------
    ctx : RunContext
        The run's context.
    do : callable
        What to do.
    """
    beside: list[AsyncGuardrailCapability] = []

    def look(one: AbstractCapability[Any]) -> None:
        if isinstance(one, AsyncGuardrailCapability) and one.may_stop:
            beside.append(one)

    root = getattr(ctx, "root_capability", None)
    if root is not None:
        root.apply(look)
    left = len(beside)

    async def over() -> None:
        nonlocal left
        left -= 1
        if left == 0:
            await do()

    if not beside:
        await do()
    for one in beside:
        one._waiting.append(over)


#: The order of a capability that keeps what a run was asked: after the checks.
CHECKS_FIRST = CapabilityOrdering(
    wrapped_by=(InputCheckCapability, AsyncGuardrailCapability)
)


#: The checks that stop nothing, held until they are over.
_WATCHED: set[asyncio.Task[Any]] = set()


def _watch(task: asyncio.Task[Any]) -> None:
    """Hold a check until it is over."""
    _WATCHED.add(task)
    task.add_done_callback(_WATCHED.discard)
