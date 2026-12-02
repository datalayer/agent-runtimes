# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Vercel AI SDK routes for agent-runtimes server.
"""

import asyncio
import logging
from typing import Any, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.responses import JSONResponse, Response

from ..transports import VercelAITransport

logger = logging.getLogger(__name__)

# Router for Vercel AI endpoints
router = APIRouter(
    prefix="/vercel-ai",
    tags=["vercel-ai"],
)

# Global registry of Vercel AI adapters by agent ID
_vercel_adapters: dict[str, VercelAITransport] = {}

# Track running requests per request ID for termination
# Maps request_id to a cancellation event
_running_requests: dict[str, asyncio.Event] = {}


class TerminateRequest(BaseModel):
    """
    Request to terminate a running Vercel AI request.
    """

    request_id: Optional[str] = None


class TerminateResponse(BaseModel):
    """
    Response from terminate request.
    """

    success: bool
    message: str
    request_id: Optional[str] = None


def register_request(request_id: str) -> asyncio.Event:
    """
    Register a running request and return its cancellation event.

    Args:
        request_id: The unique request identifier.

    Returns:
        An asyncio.Event that can be set to signal cancellation.
    """
    cancel_event = asyncio.Event()
    _running_requests[request_id] = cancel_event
    logger.debug(f"Registered Vercel AI request: {request_id}")
    return cancel_event


def unregister_request(request_id: str) -> None:
    """
    Unregister a request when it completes.

    Args:
        request_id: The request identifier to remove.
    """
    if request_id in _running_requests:
        del _running_requests[request_id]
        logger.debug(f"Unregistered Vercel AI request: {request_id}")


def cancel_request(request_id: str) -> bool:
    """
    Cancel a running request.

    Args:
        request_id: The request identifier to cancel.

    Returns:
        True if the request was found and cancelled, False otherwise.
    """
    if request_id in _running_requests:
        _running_requests[request_id].set()
        logger.info(f"Cancelled Vercel AI request: {request_id}")
        return True
    return False


def cancel_all_requests() -> int:
    """
    Cancel all running requests.

    Returns:
        Number of requests cancelled.
    """
    count = 0
    for request_id, cancel_event in _running_requests.items():
        cancel_event.set()
        count += 1
        logger.info(f"Cancelled Vercel AI request: {request_id}")
    return count


def register_vercel_agent(
    agent_id: str,
    adapter: VercelAITransport,
) -> None:
    """
    Register a Vercel AI adapter.

    Args:
        agent_id: Unique identifier for the agent.
        adapter: The VercelAITransport instance.
    """
    _vercel_adapters[agent_id] = adapter
    logger.info(f"Registered Vercel AI agent: {agent_id}")


def unregister_vercel_agent(agent_id: str, *, keep_state: bool = False) -> None:
    """
    Unregister a Vercel AI adapter.

    Args:
        agent_id: The agent identifier.
        keep_state: Keep the agent's skills, MCP tool selection and approvals:
            a transport switch keeps the agent, so it keeps what it was given
            (its spec's skills read "available" after one, and every skill
            call was refused as "disabled by user selection").
    """
    if agent_id in _vercel_adapters:
        del _vercel_adapters[agent_id]
    try:
        from ..streams.pubsub import purge_agent_stream_state

        if not keep_state:
            purge_agent_stream_state(agent_id)
    except Exception as e:
        logger.debug("Could not purge stream state for %s: %s", agent_id, e)
    logger.info(f"Unregistered Vercel AI agent: {agent_id}")


def get_vercel_adapter(agent_id: str) -> VercelAITransport | None:
    """
    Get a Vercel AI adapter by ID.

    Args:
        agent_id: The agent identifier.

    Returns:
        The VercelAITransport if found, None otherwise.
    """
    return _vercel_adapters.get(agent_id)


@router.get("/agents")
async def list_agents() -> dict[str, Any]:
    """
    List available Vercel AI agents.

    Returns:
        Dictionary with list of agent IDs.
    """
    return {
        "agents": list(_vercel_adapters.keys()),
        "count": len(_vercel_adapters),
    }


@router.post("/terminate", response_model=TerminateResponse)
async def terminate_agent(request: TerminateRequest) -> TerminateResponse:
    """
    Terminate a running Vercel AI request or all requests.

    This endpoint allows clients to stop running agent executions.
    If request_id is provided, only that request is cancelled.
    If request_id is None, all running requests are cancelled.

    Args:
        request: Terminate request with optional request_id.

    Returns:
        Result of the termination request.
    """
    if request.request_id:
        # Cancel specific request
        if cancel_request(request.request_id):
            return TerminateResponse(
                success=True,
                message=f"Request {request.request_id} has been terminated",
                request_id=request.request_id,
            )
        else:
            return TerminateResponse(
                success=False,
                message=f"Request {request.request_id} not found or already completed",
                request_id=request.request_id,
            )
    else:
        # Cancel all requests
        count = cancel_all_requests()
        return TerminateResponse(
            success=True,
            message=f"Terminated {count} running request(s)",
        )


@router.get("/requests")
async def list_requests() -> dict[str, Any]:
    """
    List all running Vercel AI requests.

    Returns:
        Dictionary with list of running request IDs.
    """
    return {
        "requests": list(_running_requests.keys()),
        "count": len(_running_requests),
    }


@router.post("/{agent_id:path}")
async def chat(
    request: Request,
    agent_id: str,
) -> Response:
    """
    Handle Vercel AI SDK chat requests.

    This endpoint implements the Vercel AI SDK streaming protocol, providing:
    - Streaming chat responses
    - Tool call support
    - Token usage tracking
    - Standard message format

    The model can be specified in the request body to override the agent's default.

    Args:
        request: The FastAPI/Starlette request.
        agent_id: The agent to use (defaults to "demo-agent").

    Returns:
        Streaming response compatible with Vercel AI SDK.

    Example:
        ```javascript
        // Client-side with Vercel AI SDK
        import { useChat } from 'ai/react';

        const { messages, input, handleInputChange, handleSubmit } = useChat({
          api: '/api/v1/vercel-ai/chat',
        });
        ```
    """
    # Get the adapter for this agent
    adapter = get_vercel_adapter(agent_id)

    if not adapter:
        return JSONResponse(
            status_code=404,
            content={
                "error": f"Agent '{agent_id}' not found",
                "message": "No agent registered for this ID",
            },
        )

    from ..sessions import sessions_of

    if sessions_of(agent_id) is None:
        # An agent registered by hand, without the sessions capability: it
        # has no ULID and keeps no session; its run is the adapter's alone.
        # The model override is extracted from the request body inside handle_vercel_request
        return await adapter.handle_vercel_request(request)
    return await _chat_in_its_session(request, agent_id, adapter)


async def _chat_in_its_session(
    request: Request, agent_id: str, adapter: VercelAITransport
) -> Response:
    """A Vercel AI chat as turns of a session: the chat's id (the request's
    top-level ``id``) names one session of the agent
    (`sessions.chats.session_uid_of_chat`), opened by its first message and
    gone on with after (`routes.agentspecs.chat_session`). The adapter holds
    the history in the session's conversation — it takes the client's new
    turn and saves what the run added — and the session keeps the turn as
    it keeps one of the session API: listed, titled, counted, told to the
    platform.
    """
    import json

    from starlette.responses import StreamingResponse

    from ..agents.sessions import SessionRefused
    from ..context.prompt_history import last_user_prompt
    from .agentspecs import chat_session

    raw = await request.body()
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JSONResponse(
            {"detail": "A Vercel AI chat request is a JSON object."}, status_code=422
        )
    live, bearer = await chat_session(agent_id, str(body.get("id") or ""), request)
    try:
        if not live.turns:
            await live.begin_with(*_past_of(raw))
        turn = live.chat_turn(last_user_prompt(body) or "", bearer)
    except SessionRefused as refused:
        return JSONResponse({"detail": refused.reason}, status_code=refused.status)
    try:
        response = await adapter.handle_vercel_request(
            request, conversation=turn.conversation
        )
    except Exception as error:
        await turn.ended(f"The turn failed: {error}")
        raise
    except BaseException:
        # The request was cancelled before anything streamed.
        turn.left()
        raise
    if isinstance(response, StreamingResponse):
        response.body_iterator = turn.stream(response.body_iterator)
    else:
        # Refused before anything ran: no turn was taken.
        await turn.ended("" if response.status_code < 400 else "The run was refused.")
    return response


def _past_of(raw: bytes) -> tuple[list[Any], str]:
    """What a chat request carries before its new turn — the messages up to
    its last answer, as Pydantic AI's — and the first thing the person said:
    what a session opened by a chat that already has a past starts with
    (`LiveSession.begin_with`). Nothing for a request with no answer in it,
    one the adapter cannot read (it refuses it itself), or a past that ends
    on a tool call still waiting for its result.
    """
    from pydantic_ai.messages import (
        ModelRequest,
        ModelResponse,
        ToolCallPart,
        ToolReturnPart,
        UserPromptPart,
    )
    from pydantic_ai.ui.vercel_ai import VercelAIAdapter

    try:
        messages = VercelAIAdapter.load_messages(
            VercelAIAdapter.build_run_input(raw).messages
        )
    except Exception:  # noqa: BLE001 - the adapter says what is wrong with the request
        return [], ""
    last = max(
        (i for i, m in enumerate(messages) if isinstance(m, ModelResponse)), default=-1
    )
    past = list(messages[: last + 1])
    called = {
        part.tool_call_id
        for message in past
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    }
    returned = {
        part.tool_call_id
        for message in past
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    }
    if called - returned:
        return [], ""
    first = next(
        (
            part.content
            for message in past
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        ),
        "",
    )
    return past, first
