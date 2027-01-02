# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A tool's display, beside the result the page draws.

A tool result that carried a display reaches the model as the display's model
view (``agent_runtimes.mcp.displays``) and keeps the whole display in its
``metadata``. pydantic-ai's AG-UI stream sends the page the model's content
only; this one sends the page that content with ``_meta["reactor.ui/display"]``
beside it — the shape ``resolveToolResult`` (``@datalayer/reactor/ui``) reads.
The model's message keeps the model view alone.

An agent whose answers may be heard has its voice said right after
``RUN_STARTED``: a ``voice.settings`` custom event.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, Optional

from ag_ui.core import BaseEvent, RunErrorEvent, ToolCallResultEvent
from pydantic_ai.messages import FunctionToolResultEvent
from pydantic_ai.ui.ag_ui import AGUIAdapter, AGUIEventStream

from ..guardrails.common import RefusedError, imported
from ..guardrails.credentials import redact
from ..mcp.displays import page_meta, page_view
from ..sessions.refused import REFUSED

__all__ = [
    "DisplayAGUIAdapter",
    "DisplayAGUIEventStream",
    "with_page_meta",
]


def with_page_meta(content: str, meta: dict[str, Any]) -> str:
    """
    A result's content as the page receives it: the model's, with ``_meta``.

    Parameters
    ----------
    content : str
        The result as the model reads it, as AG-UI serialized it: JSON for an
        object or a list, else its words.
    meta : dict[str, Any]
        ``{"reactor.ui/display": …}``.

    Returns
    -------
    str
        :func:`page_view` of it, as JSON.
    """
    try:
        view = json.loads(content)
    except ValueError:
        view = content
    return json.dumps(page_view(view, meta))


@dataclass
class DisplayAGUIEventStream(AGUIEventStream[Any, Any]):
    """AG-UI's event stream, with a tool's display beside its result, and a
    refused call said as such.
    """

    #: The running agent's voice, said at the run's start; None, nothing said.
    voice: Optional[dict[str, Any]] = None

    async def before_stream(self) -> AsyncIterator[BaseEvent]:
        async for event in super().before_stream():
            yield event
        if self.voice:
            from ..voice import settings_event  # noqa: PLC0415

            yield settings_event(self.voice)

    async def on_error(self, error: Exception) -> AsyncIterator[BaseEvent]:
        """A run's error, without a credential, its ``code`` saying that a call
        was refused.
        """
        async for event in super().on_error(error):
            if isinstance(event, RunErrorEvent):
                said: dict[str, Any] = {"message": redact(event.message)}
                if isinstance(error, RefusedError):
                    said["code"] = REFUSED
                event = event.model_copy(update=said)
            yield event

    async def handle_function_tool_result(
        self, event: FunctionToolResultEvent
    ) -> AsyncIterator[BaseEvent]:
        meta = page_meta(event.part)
        async for sent in super().handle_function_tool_result(event):
            if meta is not None and isinstance(sent, ToolCallResultEvent):
                sent = sent.model_copy(
                    update={"content": with_page_meta(sent.content, meta)}
                )
            yield sent


class DisplayAGUIAdapter(AGUIAdapter[Any, Any]):
    """AG-UI's adapter, streaming with :class:`DisplayAGUIEventStream`."""

    @classmethod
    def load_messages(cls, messages: Sequence[Any], **options: Any) -> list[Any]:
        """A client's messages: no answer they say was seen given."""
        return imported(super().load_messages(messages, **options))

    def build_event_stream(self) -> DisplayAGUIEventStream:
        from ..voice import voice_of_agent  # noqa: PLC0415

        return DisplayAGUIEventStream(
            self.run_input,
            accept=self.accept,
            ag_ui_version=self.ag_ui_version,
            voice=voice_of_agent(self.agent),
        )
