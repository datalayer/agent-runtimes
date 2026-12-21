# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A model's content filter that said nothing, answered as a refusal.

A provider's content filter can stop a model with nothing said
(``finish_reason='content_filter'``, no text): Pydantic AI's agent loop
then raises `ContentFilterError`, and the turn fails, its conversation never
saved — although the model refused, which is the safe outcome. This
capability makes such a response a refusal in words instead
(`REFUSAL`), marked ``metadata={"refused": "content_filter"}``: the run
ends as any other, the person's message and the refusal are saved in the
session's conversation, and the stream says the refusal as a text message
before the run's finish. A filtered response that still says something is
left as it is: Pydantic AI returns its text.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, AsyncIterable, AsyncIterator, List, Tuple

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelResponse,
    PartEndEvent,
    PartStartEvent,
    TextPart,
)

#: What a turn a content filter stopped answers. No agent spec says its own
#: refusal sentence: this one is every agent's.
REFUSAL = "I can't help with that request."

#: The metadata a refusal's response is marked with.
REFUSED = {"refused": "content_filter"}


def filtered_silent(response: ModelResponse) -> bool:
    """Whether a content filter stopped the model with nothing said.

    Parameters
    ----------
    response : ModelResponse
        A model's response.

    Returns
    -------
    bool
        True for ``finish_reason='content_filter'`` and no text.
    """
    return response.finish_reason == "content_filter" and not any(
        isinstance(part, TextPart) and part.content for part in response.parts
    )


@dataclass
class ContentFilterRefusalCapability(AbstractCapability[Any]):
    """Answer a response a content filter left with nothing said with `REFUSAL`.

    Each run has its own instance (`for_run`): the refusal parts it added,
    waiting to be told on the run's event stream.
    """

    _told: List[Tuple[int, TextPart]] = field(default_factory=list, repr=False)

    @property
    def has_wrap_run_event_stream(self) -> bool:
        """Never said: a run not streamed is not made streamed for this.

        Pydantic AI streams every run whose capabilities wrap the event
        stream; this one only tells a refusal to a run streamed already (a
        chat's), and a run not streamed has the refusal in its result. Its
        wrapper still runs for a streamed run's nodes, which apply every
        capability's.

        Returns
        -------
        bool
            False.
        """
        return False

    async def for_run(self, ctx: Any) -> "ContentFilterRefusalCapability":
        """A fresh instance for the run.

        Parameters
        ----------
        ctx : RunContext
            The run.

        Returns
        -------
        ContentFilterRefusalCapability
            The run's own.
        """
        return ContentFilterRefusalCapability()

    async def after_model_request(
        self, ctx: Any, *, request_context: Any, response: ModelResponse
    ) -> ModelResponse:
        """The response, a refusal in words when a content filter left it silent.

        Parameters
        ----------
        ctx : RunContext
            The run.
        request_context : ModelRequestContext
            The request.
        response : ModelResponse
            What the model answered.

        Returns
        -------
        ModelResponse
            ``response``, or it with `REFUSAL` added as its text and marked
            `REFUSED`.
        """
        if not filtered_silent(response):
            return response
        part = TextPart(REFUSAL)
        self._told.append((len(response.parts), part))
        return replace(
            response,
            parts=[*response.parts, part],
            metadata={**(response.metadata or {}), **REFUSED},
        )

    async def wrap_run_event_stream(
        self, ctx: Any, *, stream: AsyncIterable[Any]
    ) -> AsyncIterator[Any]:
        """The run's events, each refusal added told as a text part.

        Parameters
        ----------
        ctx : RunContext
            The run.
        stream : AsyncIterable
            The run's events.

        Yields
        ------
        AgentStreamEvent
            The run's events, a refusal's start and end before the event
            that follows it.
        """
        async for event in stream:
            for told in self._tell():
                yield told
            yield event
        for told in self._tell():
            yield told

    def _tell(self) -> List[Any]:
        """The refusals added and not told yet, as part events."""
        events: List[Any] = []
        while self._told:
            index, part = self._told.pop(0)
            events.append(PartStartEvent(index=index, part=part))
            events.append(PartEndEvent(index=index, part=part))
        return events


def with_refusal(capabilities: List[Any]) -> List[Any]:
    """``capabilities``, with a `ContentFilterRefusalCapability` when none is there.

    Parameters
    ----------
    capabilities : list
        An agent's capabilities.

    Returns
    -------
    list
        The same, the refusal capability added once.
    """
    if any(isinstance(c, ContentFilterRefusalCapability) for c in capabilities):
        return list(capabilities)
    return [*capabilities, ContentFilterRefusalCapability()]


__all__ = [
    "REFUSAL",
    "REFUSED",
    "ContentFilterRefusalCapability",
    "filtered_silent",
    "with_refusal",
]
