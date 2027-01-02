# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Any ``BaseAgent`` served over AG-UI, from its ``stream``.

The AG-UI transport runs a pydantic-ai agent through pydantic-ai's own
adapter; an agent that is not one — a harness driven over ACP — has only
``BaseAgent.stream``. This module turns that stream into the AG-UI events the
web chat, the terminal (``agent``) and the embed read:

- ``text`` → ``TEXT_MESSAGE_START`` / ``CONTENT`` / ``END``, one message per
  run of text;
- ``thought`` → the thinking events, folded on the page;
- ``tool_call`` → ``TOOL_CALL_START`` / ``ARGS`` / ``END`` the first time a
  call is seen, and ``datalayer.harness.tool_call`` (a custom event, with
  ``status``, ``awaiting``, ``display``) for every update of it;
- ``tool_result`` → ``TOOL_CALL_RESULT``, its displays (a diff, a terminal)
  in the content;
- ``plan``, ``commands``, ``mode``, ``session_info`` → custom events named
  ``datalayer.harness.<type>``;
- ``done`` → ``RUN_FINISHED``; ``error`` → ``RUN_ERROR``.

Nothing is guessed into an event the protocol does not have.

A run that is a turn of a session (`transports.agui.run_conversation`: the
session's store holds the thread's conversation) is kept in it as a Pydantic
AI agent's is (`KeptConversation`): the earlier turns the agent is told are
the store's, never the client's copy, and as the turn ends — answered, or
stopped in a sentence — what was asked and what was said are saved to it,
before the run's last event. The words only: a harness's tool calls and
thoughts are its record's and its own session's, not the conversation's.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, AsyncIterator

from ag_ui.core import (
    BaseEvent,
    CustomEvent,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    TextMessageContentEvent,
    TextMessageEndEvent,
    TextMessageStartEvent,
    ThinkingEndEvent,
    ThinkingStartEvent,
    ThinkingTextMessageContentEvent,
    ThinkingTextMessageEndEvent,
    ThinkingTextMessageStartEvent,
    ToolCallArgsEvent,
    ToolCallEndEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)
from ag_ui.encoder import EventEncoder
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)

from ..adapters.base import AgentContext, BaseAgent, StreamEvent
from ..guardrails.common import GuardrailBlockedError
from ..guardrails.credentials import redact
from ..sessions.refused import REFUSED
from ..sessions.stopped import (
    STOPPED_KEY,
    Stopped,
    cut_answer,
    heard,
    stopped_of,
    what_is_kept,
)

logger = logging.getLogger(__name__)

#: The name a custom event carries for what AG-UI has no event for.
CUSTOM_PREFIX = "datalayer.harness."


def _text_of(content: Any) -> str:
    """The text of a message's content, a string or text blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(block.get("text", ""))
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return str(content or "")


def conversation_of(body: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """The prompt (the last user message) and the messages before it, as the adapter takes them."""
    messages = [m for m in body.get("messages") or [] if isinstance(m, dict)]
    last = max(
        (i for i, m in enumerate(messages) if m.get("role") == "user"), default=None
    )
    if last is None:
        prompt = str(body.get("prompt") or "")
        return prompt, [
            {"role": str(m.get("role") or ""), "content": _text_of(m.get("content"))}
            for m in messages
        ]
    prompt = _text_of(messages[last].get("content"))
    history = [
        {"role": str(m.get("role") or ""), "content": _text_of(m.get("content"))}
        for m in messages[:last]
    ]
    return prompt, history


class NoKeptConversation(LookupError):
    """A run said to be a session's turn whose store keeps no such session."""


class KeptConversation:
    """The conversation of the session a run is a turn of, in the session's
    store: what the agent is told was said before, and where the turn is
    saved as it ends.
    """

    def __init__(self, store: Any, scope: str | None, conversation: Any) -> None:
        self.store = store
        self.scope = scope
        self.conversation = conversation

    @classmethod
    async def of(
        cls, held: tuple[Any, str | None], thread_id: str
    ) -> "KeptConversation":
        """The conversation ``held`` (a store and the scope in it) keeps
        under the thread's id.

        Raises
        ------
        NoKeptConversation
            When the store keeps none: a session's turn runs on a session
            that was opened, or not at all.
        """
        store, scope = held
        conversation = await store.load(thread_id, scope=scope)
        if conversation is None:
            raise NoKeptConversation(
                f"No session {thread_id} is kept here: the run is a turn of none."
            )
        return cls(store, scope, conversation)

    def history(self) -> list[dict[str, Any]]:
        """The turns kept, as the adapter takes them: each of the person's
        tagged with the agent that had it, when the store says which.
        """
        turns: list[dict[str, Any]] = []
        for message in self.conversation.messages:
            metadata = getattr(message, "metadata", None) or {}
            if isinstance(message, ModelRequest):
                asked = "\n".join(
                    part.content
                    if isinstance(part.content, str)
                    else _text_of(part.content)
                    for part in message.parts
                    if isinstance(part, UserPromptPart)
                )
                if any(isinstance(part, UserPromptPart) for part in message.parts):
                    turn = {"role": "user", "content": asked}
                    if metadata.get("agent"):
                        turn["agent"] = str(metadata["agent"])
                    turns.append(turn)
            elif isinstance(message, ModelResponse) and not metadata.get("shows"):
                said = "".join(
                    part.content for part in message.parts if isinstance(part, TextPart)
                )
                if said:
                    turn = {"role": "assistant", "content": said}
                    if metadata.get(STOPPED_KEY):
                        turn[STOPPED_KEY] = metadata[STOPPED_KEY]
                    turns.append(turn)
        return turns

    async def keep(
        self,
        asked: str,
        asked_id: str,
        said: list[tuple[str, str]],
        *,
        agent: str = "",
        stopped: Stopped | None = None,
        cut: bool = False,
    ) -> None:
        """Save a turn: what was asked, then each message said, under the
        ids the stream gave them; ``agent`` is the agentspec that had the
        turn, tagged on what was asked. Of one that stopped, what may be kept
        (`what_is_kept`): ``cut`` says the last message is the answer it was
        giving.
        """
        metadata: dict[str, Any] = {"id": asked_id or str(uuid.uuid4())}
        if agent:
            metadata["agent"] = agent
        question = ModelRequest(parts=[UserPromptPart(asked)], metadata=metadata)
        if stopped is not None:
            answer = cut_answer([(text, one) for one, text in said], cut=cut)
            self.conversation.messages = what_is_kept(
                stopped, [question, *answer], self.conversation.messages
            ).messages
            await self.store.save(self.conversation, scope=self.scope)
            return
        self.conversation.messages.append(question)
        for message_id, text in said:
            self.conversation.messages.append(
                ModelResponse(parts=[TextPart(text)], metadata={"id": message_id})
            )
        if not said:
            # Asked and answered with no words: the turn is one all the same.
            self.conversation.messages.append(ModelResponse(parts=[]))
        await self.store.save(self.conversation, scope=self.scope)


def _asked_id(body: dict[str, Any]) -> str:
    """The id the client said the last user message under, or ``""``."""
    for message in reversed(body.get("messages") or []):
        if isinstance(message, dict) and message.get("role") == "user":
            return str(message.get("id") or "")
    return ""


async def agui_events(
    agent: BaseAgent,
    body: dict[str, Any],
    *,
    user_token: str | None = None,
    kept: KeptConversation | None = None,
) -> AsyncIterator[BaseEvent]:
    """The AG-UI events of one run of ``agent`` on ``body`` (a ``RunAgentInput``).

    ``kept`` is the conversation of the session the run is a turn of: its
    turns are the history the agent is given, and the turn is saved to it
    before the run's last event (``RUN_FINISHED``, or the ``RUN_ERROR`` of a
    turn the agent stopped in a sentence, which is then what it said).

    Yields
    ------
    BaseEvent
        The run's events, ``RUN_STARTED`` first and ``RUN_FINISHED`` or
        ``RUN_ERROR`` last.
    """
    thread_id = str(body.get("threadId") or body.get("thread_id") or uuid.uuid4())
    run_id = str(body.get("runId") or body.get("run_id") or uuid.uuid4())
    prompt, history = conversation_of(body)
    if kept is not None:
        # The store's conversation is the truth: a client's copy is not read.
        history = kept.history()
    #: Each text message said, in order: its id and its pieces.
    said: list[tuple[str, list[str]]] = []

    async def keep_turn(stopped: Stopped | None = None) -> None:
        """The turn, in its session's conversation; ``stopped`` is why it
        ended, kept after what it said.
        """
        if kept is None:
            return
        messages = [
            (message_id, "".join(pieces)) for message_id, pieces in said if pieces
        ]
        await kept.keep(
            prompt,
            _asked_id(body),
            messages,
            agent=str(getattr(agent, "spec_id", "") or ""),
            stopped=stopped,
            cut=answering,
        )

    async def stopped_on(error: Any) -> RunErrorEvent:
        """Keep the turn as what stopped it says, and the event that says it:
        one the agent raised, or one it streamed.
        """
        if isinstance(error, GuardrailBlockedError):
            heard(error)
            stopped = stopped_of(error)
        elif isinstance(error, BaseException):
            stopped = Stopped(redact(f"The agent failed: {error}"))
        else:
            stopped = Stopped(str(error))
        await keep_turn(stopped)
        return RunErrorEvent(
            message=stopped.sentence,
            code=REFUSED if stopped.kind == REFUSED else None,
        )

    context = AgentContext(
        session_id=thread_id,
        conversation_history=history,
        metadata={
            "run_id": run_id,
            **({"user_token": user_token} if user_token else {}),
        },
    )
    yield RunStartedEvent(thread_id=thread_id, run_id=run_id)
    message_id: str | None = None
    thinking = False
    started_calls: set[str] = set()
    finished = False
    #: Whether the last thing it did was to say something: its answer.
    answering = False

    def close_text() -> list[BaseEvent]:
        """End the open text message, if any."""
        nonlocal message_id
        if message_id is None:
            return []
        closing = [TextMessageEndEvent(message_id=message_id)]
        message_id = None
        return closing

    def close_thinking() -> list[BaseEvent]:
        """End the open thought, if any."""
        nonlocal thinking
        if not thinking:
            return []
        thinking = False
        return [ThinkingTextMessageEndEvent(), ThinkingEndEvent()]

    try:
        async for event in agent.stream(prompt, context):
            for item in _events_of(event, close_text, close_thinking):
                yield item
            if event.type in ("text", "tool_call", "tool_result"):
                answering = event.type == "text"
            if event.type == "text":
                if message_id is None:
                    message_id = str(uuid.uuid4())
                    said.append((message_id, []))
                    yield TextMessageStartEvent(message_id=message_id, role="assistant")
                said[-1][1].append(str(event.data))
                yield TextMessageContentEvent(
                    message_id=message_id, delta=str(event.data)
                )
            elif event.type == "thought":
                if not thinking:
                    thinking = True
                    yield ThinkingStartEvent()
                    yield ThinkingTextMessageStartEvent()
                yield ThinkingTextMessageContentEvent(delta=str(event.data))
            elif event.type == "tool_call":
                data = dict(event.data or {})
                call_id = str(data.get("id") or uuid.uuid4())
                if call_id not in started_calls:
                    started_calls.add(call_id)
                    yield ToolCallStartEvent(
                        tool_call_id=call_id,
                        tool_call_name=str(data.get("name") or call_id),
                    )
                    yield ToolCallArgsEvent(
                        tool_call_id=call_id,
                        delta=json.dumps(data.get("arguments") or {}),
                    )
                    yield ToolCallEndEvent(tool_call_id=call_id)
                yield CustomEvent(name=f"{CUSTOM_PREFIX}tool_call", value=data)
            elif event.type == "tool_result":
                data = dict(event.data or {})
                call_id = str(data.get("id") or "")
                yield ToolCallResultEvent(
                    message_id=str(uuid.uuid4()),
                    tool_call_id=call_id,
                    # `_meta["reactor.ui/display"]` beside the result, as the
                    # page reads every protocol display.
                    content=json.dumps(
                        {
                            key: data[key]
                            for key in ("result", "status", "display", "error", "_meta")
                            if key in data
                        },
                        default=str,
                    ),
                    role="tool",
                )
            elif event.type in ("plan", "commands", "mode", "session_info"):
                yield CustomEvent(name=f"{CUSTOM_PREFIX}{event.type}", value=event.data)
            elif event.type == "done":
                for item in close_text():
                    yield item
                # Saved before the run's last event: a client that has the
                # whole answer stops reading, and the turn is kept already.
                await keep_turn()
                finished = True
                yield RunFinishedEvent(
                    thread_id=thread_id, run_id=run_id, result=event.data
                )
            elif event.type == "error":
                for item in close_text():
                    yield item
                # A turn the agent stopped is a turn too: asked, and
                # answered with the sentence it stopped on.
                told = await stopped_on(event.data)
                finished = True
                yield told
            else:
                logger.debug("no AG-UI event for the stream event %r", event.type)
    except Exception as error:  # noqa: BLE001 - said to the client, never swallowed
        if not finished:
            finished = True
            for item in close_text():
                yield item
            yield await stopped_on(error)
        else:
            raise
    if not finished:
        for item in close_text():
            yield item
        await keep_turn()
        yield RunFinishedEvent(thread_id=thread_id, run_id=run_id)


def _events_of(
    event: StreamEvent, close_text: Any, close_thinking: Any
) -> list[BaseEvent]:
    """What a change of kind closes: the open text message, the open thought."""
    closing: list[BaseEvent] = []
    if event.type != "text":
        closing.extend(close_text())
    if event.type != "thought":
        closing.extend(close_thinking())
    return closing


def agui_app_of(agent: BaseAgent, agent_id: str) -> Any:
    """A Starlette application serving ``agent`` over AG-UI at its root."""
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse, Response, StreamingResponse
    from starlette.routing import Route

    from ..context.identities import set_request_user_jwt
    from ..otel.prompt_turn_metrics import extract_jwt_token
    from .agui import run_conversation_of

    async def run(request: Request) -> Response:
        """Run the agent on the request's ``RunAgentInput`` and stream the events."""
        body = await request.json()
        # A session's turn: its conversation is the store's, and kept there.
        held = run_conversation_of()
        kept: KeptConversation | None = None
        if held is not None:
            thread = str(body.get("threadId") or body.get("thread_id") or "")
            try:
                kept = await KeptConversation.of(held, thread)
            except NoKeptConversation as none:
                return JSONResponse({"detail": str(none)}, status_code=404)
        token = extract_jwt_token(
            request.headers.get("authorization"),
            request.headers.get("x-external-token"),
        )
        set_request_user_jwt(token)
        encoder = EventEncoder(accept=request.headers.get("accept"))

        async def body_iterator() -> AsyncIterator[str]:
            """Encode each event as the client accepts it."""
            async for event in agui_events(agent, body, user_token=token, kept=kept):
                yield encoder.encode(event)

        return StreamingResponse(body_iterator(), media_type=encoder.get_content_type())

    return Starlette(routes=[Route("/", run, methods=["POST"])])


__all__ = [
    "CUSTOM_PREFIX",
    "KeptConversation",
    "NoKeptConversation",
    "agui_app_of",
    "agui_events",
    "conversation_of",
]
