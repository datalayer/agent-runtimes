# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
A2A (Agent-to-Agent) protocol routes.

Implements the A2A protocol with fasta2a. Every registered agent gets a FastA2A
agent mounted under ``{api_prefix}/a2a/agents/{agent_id}``, run by the
`A2AWorker` of ``transports/a2a.py`` — the agent adapter with everything it has
(MCP servers, skills, codemode, guardrails), streamed over ``message/stream``.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.routing import Mount

try:
    from fasta2a import FastA2A, Skill
    from fasta2a.schema import AgentProvider

    FASTA2A_AVAILABLE = True
except ImportError:
    FASTA2A_AVAILABLE = False
    FastA2A = None
    Skill = None

from ..adapters.base import BaseAgent
from ..protocols.a2a.plugin import FACE_URI

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/a2a", tags=["A2A"])


@dataclass
class A2AAgentCard:
    """Agent card configuration for A2A discovery."""

    id: str
    name: str
    description: str
    url: str
    version: str = "1.0.0"
    skills: list[dict[str, Any]] | None = None
    provider: dict[str, str] | None = None
    #: How a caller authenticates, as the card says it (fasta2a's
    #: `SecurityScheme` and `SecurityRequirement`); checked by the mount's gate.
    security_schemes: dict[str, Any] | None = None
    security_requirements: list[dict[str, Any]] | None = None
    #: The media types it is asked in and answers in, unless a skill says
    #: otherwise; fasta2a's `application/json` when unsaid. A caller that
    #: accepts an output mode besides words gets it as an artifact.
    default_input_modes: list[str] | None = None
    default_output_modes: list[str] | None = None
    #: Its face, for the clients that draw one: ``emoji`` and, when it has
    #: one, ``avatar`` (a drawing's name). Carried by the face extension
    #: (`FACE_EXTENSION_URI`); its name stays plain text.
    face: dict[str, str] | None = None
    #: Extensions it advertises besides the runtime's own (orchestration,
    #: face): each ``{uri, description?, required?, params?}``, as A2A's
    #: ``capabilities.extensions`` writes it. A URI
    #: the runtime already publishes is refused.
    extensions: list[dict[str, Any]] | None = None


#: The extension an agent card carries its face in. Not required: a client
#: that draws no face ignores it. Contributed by the A2A plugin to
#: `a2a.extension.face`.
FACE_EXTENSION_URI = FACE_URI


@dataclass
class A2AAgentRegistration:
    """Registration info for an A2A agent."""

    agent: BaseAgent
    card: A2AAgentCard
    app: Any | None = None  # FastA2A instance
    broker: Any | None = None
    storage: Any | None = None


# In-memory store for registered A2A agents
_a2a_agents: dict[str, A2AAgentRegistration] = {}
_a2a_mounts: list[Mount] = []

# Store app reference for dynamic mounting
_app: Any | None = None
_api_prefix: str = "/api/v1"

# Track running tasks per task ID for termination
# Maps task_id to a cancellation event
_running_tasks: dict[str, asyncio.Event] = {}


class TerminateRequest(BaseModel):
    """Request to terminate a running A2A task."""

    task_id: str | None = None


class TerminateResponse(BaseModel):
    """Response from terminate request."""

    success: bool
    message: str
    task_id: str | None = None


def register_task(task_id: str) -> asyncio.Event:
    """
    Register a running task and return its cancellation event.

    Args:
        task_id: The unique task identifier.

    Returns:
        An asyncio.Event that can be set to signal cancellation.
    """
    cancel_event = asyncio.Event()
    _running_tasks[task_id] = cancel_event
    logger.debug(f"Registered A2A task: {task_id}")
    return cancel_event


def unregister_task(task_id: str) -> None:
    """
    Unregister a task when it completes.

    Args:
        task_id: The task identifier to remove.
    """
    if task_id in _running_tasks:
        del _running_tasks[task_id]
        logger.debug(f"Unregistered A2A task: {task_id}")


def cancel_task(task_id: str) -> bool:
    """
    Cancel a running task.

    Args:
        task_id: The task identifier to cancel.

    Returns:
        True if the task was found and cancelled, False otherwise.
    """
    if task_id in _running_tasks:
        _running_tasks[task_id].set()
        logger.info(f"Cancelled A2A task: {task_id}")
        return True
    return False


def cancel_all_tasks() -> int:
    """
    Cancel all running tasks.

    Returns:
        Number of tasks cancelled.
    """
    count = 0
    for task_id, cancel_event in _running_tasks.items():
        cancel_event.set()
        count += 1
        logger.info(f"Cancelled A2A task: {task_id}")
    return count


def set_a2a_app(app: Any, api_prefix: str = "/api/v1") -> None:
    """
    Set the FastAPI app reference for dynamic route mounting.
    """
    global _app, _api_prefix
    _app = app
    _api_prefix = api_prefix


#: JSON-RPC 2.0's codes for a request that does not hold.
_PARSE_ERROR, _INVALID_REQUEST, _METHOD_NOT_FOUND, _INVALID_PARAMS = (
    -32700,
    -32600,
    -32601,
    -32602,
)


def malformed_a2a_request(body: bytes) -> tuple[Any, int, str, list[Any]] | None:
    """Why an A2A JSON-RPC request does not hold, or ``None`` when it does.

    Read as the agent's A2A server reads it — an A2A 1.0 method name as the
    method it names — against its schema: ``(id, code, sentence, errors)``,
    the JSON-RPC code and the reason in a sentence naming each field.
    """
    import json

    from fasta2a.jsonrpc_v1 import from_v1_request
    from fasta2a.schema import a2a_request_ta
    from pydantic import ValidationError

    try:
        request = json.loads(body)
    except ValueError:
        return None, _PARSE_ERROR, "The A2A request is not JSON.", []
    if not isinstance(request, dict):
        return (
            None,
            _INVALID_REQUEST,
            "The A2A request is a JSON-RPC 2.0 object.",
            [],
        )
    request_id = request.get("id")
    if request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return (
            request_id,
            _INVALID_REQUEST,
            'The A2A request is a JSON-RPC 2.0 object: "jsonrpc": "2.0", an id and a method.',
            [],
        )
    v1 = from_v1_request(request)
    try:
        a2a_request_ta.validate_json(json.dumps(v1).encode() if v1 else body)
    except ValidationError as invalid:
        errors = invalid.errors(include_url=False, include_context=False)
        if any(error.get("type") == "union_tag_invalid" for error in errors):
            return (
                request_id,
                _METHOD_NOT_FOUND,
                f"An A2A agent answers no method {request['method']!r}.",
                [],
            )
        said = "; ".join(
            f"{'.'.join(str(part) for part in error.get('loc', ())[1:]) or 'the request'}: "
            f"{error.get('msg')}"
            for error in errors
        )
        return (
            request_id,
            _INVALID_PARAMS,
            f"The A2A request {request['method']} does not hold: {said}.",
            [
                {"loc": list(error.get("loc", ())[1:]), "msg": error.get("msg")}
                for error in errors
            ],
        )
    return None


class MalformedA2ARefused:
    """ASGI middleware: an A2A JSON-RPC request that does not hold is a 400
    with the reason, before the agent's A2A server reads it.

    Its body is a JSON-RPC error naming each field that is wrong or missing
    (``params.configuration.acceptedOutputModes: Field required``): never a
    500. Every other request — a card read, a request that holds — passes
    untouched, its body replayed.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        import json

        chunks: list[bytes] = []
        more = True
        while more:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            chunks.append(event.get("body", b""))
            more = event.get("more_body", False)
        body = b"".join(chunks)
        wrong = malformed_a2a_request(body)
        if wrong is not None:
            request_id, code, sentence, errors = wrong
            answer = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {
                        "code": code,
                        "message": sentence,
                        **({"data": errors} if errors else {}),
                    },
                }
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 400,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(answer)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": answer})
            return
        sent = False

        async def replayed() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replayed, send)


def register_a2a_agent(
    agent: BaseAgent,
    card: A2AAgentCard,
    broker: Any | None = None,
    storage: Any | None = None,
    gate: Any | None = None,
) -> None:
    """
    Register an agent with the A2A server.

    Builds a FastA2A agent for the agent — its own storage and broker,
    and an `A2AWorker` running the agent adapter — and mounts it under
    ``{api_prefix}/a2a/agents/{agent_id}``. Any `BaseAgent` will do: the worker
    speaks to the adapter, not to the framework agent underneath it, so the
    agent answers over A2A with the same tools and guardrails it has over the
    other transports.

    Args:
        agent: The agent to register.
        card: Agent card configuration.
        broker: Optional custom broker (defaults to one kept in the runtime's
            protocol state store, which runs again the work left unfinished).
        storage: Optional custom storage (defaults to one kept in that store).
        gate: Optional ASGI wrapper the mount is served through, which may
            refuse a request before the agent sees it: an agent's
            route admits only the callers it was granted to
            (`agent_runtimes.agents.a2a`).

    fasta2a answers A2A 1.0 JSON-RPC (`SendStreamingMessage`, `TASK_STATE_*`)
    as well as its own method names, as its card says it does.
    """
    if not FASTA2A_AVAILABLE:
        logger.warning("fasta2a not installed, A2A agent registration skipped")
        return

    agent_id = card.id
    if agent_id in _a2a_agents:
        # Made again under the same id: the new agent replaces the old one,
        # rather than being mounted after a route that still answers first.
        unregister_a2a_agent(agent_id)

    from ..transports.a2a import (
        DIFF_MEDIA_TYPE,
        A2AWorker,
        TaskCancellation,
        harness_card_skills,
    )

    # A harness's card: its skills from the harness spec, and what it answers
    # in besides words — diffs and the plan.
    harness = getattr(agent, "harness", None)
    if harness is not None:
        if not card.skills:
            card.skills = harness_card_skills(harness)
        modes = list(card.default_output_modes or ["text/plain"])
        for extra in (DIFF_MEDIA_TYPE, "application/json"):
            if extra not in modes:
                modes.append(extra)
        card.default_output_modes = modes

    # It is asked in audio too — what the speech service hears, heard before
    # the task is made and given to the agent as its transcript
    # — unless its card names what it is asked in (an agent's
    # does: text).
    from ..voice.protocol_audio import HEARD_TYPES

    hears_audio = card.default_input_modes is None
    if hears_audio:
        card.default_input_modes = ["application/json", *HEARD_TYPES]

    try:
        # Convert skills to fasta2a Skill format if provided
        skills = None
        if card.skills:
            skills = [
                Skill(
                    id=s.get("id", s.get("name", "").lower().replace(" ", "-")),
                    name=s.get("name", ""),
                    description=s.get("description"),
                    tags=list(s.get("tags") or []),
                    input_modes=list(s.get("input_modes") or ["text/plain"]),
                    output_modes=list(s.get("output_modes") or ["text/plain"]),
                    **({"examples": list(s["examples"])} if s.get("examples") else {}),
                )
                for s in card.skills
            ]

        # Convert provider to fasta2a AgentProvider if provided
        provider = None
        if card.provider:
            provider = AgentProvider(
                organization=card.provider.get("organization", ""),
                url=card.provider.get("url", ""),
            )

        # Kept in the runtime's protocol state store, so a task a client was
        # given the id of outlives this process, and the work it was owed is
        # run again when the runtime starts.
        from ..protocol_state.a2a import DurableBroker, DurableStorage
        from ..protocol_state.store import protocol_state_store

        a2a_broker = broker or DurableBroker(protocol_state_store(), agent_id)
        a2a_storage = storage or DurableStorage(protocol_state_store(), agent_id)
        worker = A2AWorker(
            broker=a2a_broker,
            storage=a2a_storage,
            agent=agent,
            # What a task spent is counted under the id the agent is served under.
            agent_id=agent_id,
            output_modes=tuple(card.default_output_modes or ()),
            # So `/a2a/terminate` interrupts a running task, not the next one.
            cancellation=TaskCancellation(
                register=register_task, unregister=unregister_task, cancel=cancel_task
            ),
        )

        @asynccontextmanager
        async def lifespan(app: Any) -> AsyncIterator[None]:
            # The task manager and the worker start and stop together. A
            # mounted app's lifespan does not run on its own; it is driven
            # from here, at registration or at server startup.
            async with app.task_manager, worker.run():
                yield

        # What the card publishes is what the A2A plugin's extension points
        # hold: Datalayer's orchestration and
        # face by default, then what the card itself declares.
        from ..protocols import protocols_platform
        from ..protocols.a2a import CardContext, card_extensions
        from ..protocols.web_bot_auth import WebBotAuthMiddleware
        from ..protocols.web_bot_auth.plugin import nonce_store_of, resolver_of

        a2a_app = FastA2A(
            storage=a2a_storage,
            broker=a2a_broker,
            name=card.name,
            url=card.url,
            version=card.version,
            description=card.description,
            provider=provider,
            skills=skills,
            # The Datalayer orchestration extension: a delegation names
            # its execution and may resume from a checkpoint; a running task can
            # be paused at one and steered, at these routes. Contributed by the
            # A2A plugin to `a2a.extension.orchestration`.
            extensions=[
                extension.to_fasta2a()
                for extension in card_extensions(
                    protocols_platform(),
                    CardContext(
                        agent_id=agent_id, api_prefix=_api_prefix, face=card.face
                    ),
                    card.extensions or [],
                )
            ],
            security_schemes=card.security_schemes,
            security_requirements=card.security_requirements,
            default_input_modes=card.default_input_modes,
            default_output_modes=card.default_output_modes,
            lifespan=lifespan,
        )

        registration = A2AAgentRegistration(
            agent=agent,
            card=card,
            app=a2a_app,
            broker=a2a_broker,
            storage=a2a_storage,
        )
        _a2a_agents[agent_id] = registration

        # Audio a caller sends is heard once the gate admits it, before the
        # task is made: the agent sees its transcript.
        from ..voice.protocol_audio import HearA2AAudio

        # A request that does not hold is a 400 with the reason, never a 500.
        checked_app = MalformedA2ARefused(a2a_app)
        heard_app = HearA2AAudio(checked_app) if hears_audio else checked_app
        served = gate(heard_app) if gate is not None else heard_app
        # An agent that signs its requests (Web Bot Auth)
        # is verified before anything else: a signature that does not
        # hold is refused; a verified one is in `scope["state"]["web_bot_auth"]`;
        # an unsigned request passes as `unverified`, for the gate to judge.
        served = WebBotAuthMiddleware(
            served,
            resolver=resolver_of(protocols_platform()),
            nonce_store=nonce_store_of(protocols_platform()),
        )

        # Create mount for this agent
        mount = Mount(f"/{agent_id}", app=served)
        _a2a_mounts.append(mount)

        # If app is available, also add route dynamically to running app
        if _app is not None:
            full_mount = Mount(f"{_api_prefix}/a2a/agents/{agent_id}", app=served)
            _app.routes.append(full_mount)
            logger.info(
                f"Dynamically mounted A2A route: {_api_prefix}/a2a/agents/{agent_id}/"
            )
            try:
                lifespan_context = a2a_app.router.lifespan_context(a2a_app)
                a2a_app._lifespan_task = asyncio.create_task(
                    _start_a2a_lifespan(agent_id, a2a_app, lifespan_context)
                )
            except Exception as e:
                logger.warning(f"Could not start lifespan for {agent_id}: {e}")

        logger.info(f"Registered A2A agent: {agent_id} ({card.name})")

    except Exception as e:
        logger.error(f"Failed to create A2A app for {agent_id}: {e}")
        raise


def unregister_a2a_agent(agent_id: str) -> None:
    """
    Unregister an agent from the A2A server.
    """
    if agent_id in _a2a_agents:
        # Stop lifespan if running
        registration = _a2a_agents[agent_id]
        if registration.app is not None:
            try:
                _request_lifespan_stop(agent_id, registration.app)
            except Exception as e:
                logger.warning(f"Could not stop lifespan for {agent_id}: {e}")

        del _a2a_agents[agent_id]
        # Remove mount from internal list
        global _a2a_mounts
        _a2a_mounts = [m for m in _a2a_mounts if m.path != f"/{agent_id}"]

        # Remove mount from running app
        if _app is not None:
            mount_path = f"{_api_prefix}/a2a/agents/{agent_id}"
            # `FastAPI.routes` is a read-only property over the router's list:
            # filter that list in place.
            _app.router.routes[:] = [
                r
                for r in _app.router.routes
                if not (hasattr(r, "path") and r.path == mount_path)
            ]
            logger.info(f"Dynamically removed A2A route: {mount_path}/")

        try:
            from ..streams.pubsub import purge_agent_stream_state

            purge_agent_stream_state(agent_id)
        except Exception as e:
            logger.debug("Could not purge stream state for %s: %s", agent_id, e)

        logger.info(f"Unregistered A2A agent: {agent_id}")


def get_a2a_agents() -> dict[str, A2AAgentRegistration]:
    """
    Get all registered A2A agents.
    """
    return _a2a_agents


def get_a2a_mounts() -> list[Mount]:
    """
    Get all A2A mounts for the FastAPI application.
    """
    return _a2a_mounts


async def _start_a2a_lifespan(agent_id: str, app: Any, lifespan: Any) -> None:
    """
    Run a dynamically registered agent's lifespan, in a task of its own, until asked to stop.

    Entered and exited in the same task on purpose: the lifespan runs the
    worker's anyio task group, and anyio refuses to exit a cancel scope from a
    task other than the one that entered it — which is what shutdown did when
    it exited a context this task had entered, and logged an error for.
    """
    stop = asyncio.Event()
    app._lifespan_stop = stop
    try:
        await lifespan.__aenter__()
    except Exception as e:
        logger.error(f"Failed to start lifespan for {agent_id}: {e}")
        return
    app._lifespan_context = lifespan
    logger.info(f"Started lifespan for dynamically registered A2A agent: {agent_id}")
    try:
        await stop.wait()
    finally:
        try:
            await lifespan.__aexit__(None, None, None)
            logger.info(f"Stopped lifespan for A2A agent: {agent_id}")
        except Exception as e:
            logger.warning(f"Could not stop lifespan for {agent_id}: {e}")


def _request_lifespan_stop(agent_id: str, app: Any) -> "asyncio.Task[None] | None":
    """
    Ask a dynamically registered agent's lifespan task to stop; returns it, to await.

    An app whose lifespan was entered at server startup has no task of its own
    and is stopped where it was started, in `stop_a2a_task_managers`.
    """
    stop = getattr(app, "_lifespan_stop", None)
    task = getattr(app, "_lifespan_task", None)
    if stop is None:
        return None
    stop.set()
    return task


async def start_a2a_task_managers() -> None:
    """
    Start all A2A TaskManagers.

    When FastA2A apps are mounted as sub-applications, their lifespan context
    managers don't run automatically. We need to manually trigger them.
    """
    for agent_id, registration in _a2a_agents.items():
        if registration.app:
            if getattr(registration.app, "_lifespan_task", None) is not None:
                # Registered while the server was starting (the agent of
                # ``serve --agent-id``): its lifespan already runs in a task of
                # its own, and a second start breaks both.
                continue
            try:
                # Trigger the FastA2A app's lifespan startup
                if hasattr(registration.app, "router") and hasattr(
                    registration.app.router, "lifespan_context"
                ):
                    # Store the lifespan context for cleanup later
                    lifespan = registration.app.router.lifespan_context(
                        registration.app
                    )
                    await lifespan.__aenter__()
                    # Store it for shutdown
                    registration.app._lifespan_context = lifespan
                    logger.info(f"Started lifespan for A2A agent: {agent_id}")
            except Exception as e:
                logger.error(f"Failed to start lifespan for {agent_id}: {e}")
                raise


async def stop_a2a_task_managers() -> None:
    """
    Stop all A2A TaskManagers.

    Clean up the FastA2A app lifespan contexts.
    """
    for agent_id, registration in _a2a_agents.items():
        app = registration.app
        if app is None:
            continue
        try:
            task = _request_lifespan_stop(agent_id, app)
            if task is not None:
                # Dynamically registered: its own task exits the context.
                await asyncio.wait_for(task, timeout=10)
            elif hasattr(app, "_lifespan_context"):
                await app._lifespan_context.__aexit__(None, None, None)
                logger.info(f"Stopped lifespan for A2A agent: {agent_id}")
        except Exception as e:
            logger.error(f"Failed to stop lifespan for {agent_id}: {e}")


# REST endpoint to list available A2A agents
@router.get("/agents")
async def list_a2a_agents() -> dict[str, Any]:
    """
    List all available A2A agents.

    Returns agent metadata for discovery. Each agent's full A2A endpoints
    are available at `/api/v1/a2a/agents/{agent_id}/`.
    """
    agents = []
    for agent_id, registration in _a2a_agents.items():
        card = registration.card
        agents.append(
            {
                "id": agent_id,
                "name": card.name,
                "description": card.description,
                "url": card.url,
                "version": card.version,
                "endpoints": {
                    "agent_card": f"/api/v1/a2a/agents/{agent_id}/.well-known/agent-card.json",
                    "rpc": f"/api/v1/a2a/agents/{agent_id}/",
                },
            }
        )
    return {"agents": agents}


@router.post("/terminate", response_model=TerminateResponse)
async def terminate_task(request: TerminateRequest) -> TerminateResponse:
    """
    Terminate a running A2A task or all tasks.

    This endpoint allows clients to stop running agent executions.
    If task_id is provided, only that task is cancelled.
    If task_id is None, all running tasks are cancelled.

    Args:
        request: Terminate request with optional task_id.

    Returns:
        Result of the termination request.
    """
    if request.task_id:
        # Cancel specific task
        if cancel_task(request.task_id):
            return TerminateResponse(
                success=True,
                message=f"Task {request.task_id} has been terminated",
                task_id=request.task_id,
            )
        else:
            return TerminateResponse(
                success=False,
                message=f"Task {request.task_id} not found or already completed",
                task_id=request.task_id,
            )
    else:
        # Cancel all tasks
        count = cancel_all_tasks()
        return TerminateResponse(
            success=True,
            message=f"Terminated {count} running task(s)",
        )


class PauseRequest(BaseModel):
    """Request to pause a running A2A task at a checkpoint."""

    task_id: str


class SteerRequest(BaseModel):
    """Instructions for a running A2A task, for its model's next request."""

    task_id: str
    instructions: str


@router.post("/pause", response_model=TerminateResponse)
async def pause_task(request: PauseRequest) -> TerminateResponse:
    """
    Pause a running A2A task: it keeps a checkpoint of its conversation and stops.

    Part of the Datalayer orchestration extension. The task ends
    `canceled`, its final status message naming the checkpoint under
    `datalayer.paused`, and a delegation naming that checkpoint resumes it. A
    task that names no execution has nowhere to keep a checkpoint, and is
    stopped instead.
    """
    from ..context.delegation import forget_pause, request_pause

    request_pause(request.task_id)
    if cancel_task(request.task_id):
        return TerminateResponse(
            success=True,
            message=f"Task {request.task_id} is pausing",
            task_id=request.task_id,
        )
    forget_pause(request.task_id)
    return TerminateResponse(
        success=False,
        message=f"Task {request.task_id} not found or already completed",
        task_id=request.task_id,
    )


@router.post("/steer", response_model=TerminateResponse)
async def steer_task(request: SteerRequest) -> TerminateResponse:
    """
    Steer a running A2A task: its model reads the instructions before its next request.

    Part of the Datalayer orchestration extension. A task that is not
    working receives nothing, and the answer says so.
    """
    from ..context.delegation import deliver_steer

    if deliver_steer(request.task_id, request.instructions):
        return TerminateResponse(
            success=True,
            message=f"Task {request.task_id} was steered",
            task_id=request.task_id,
        )
    return TerminateResponse(
        success=False,
        message=f"Task {request.task_id} is not working",
        task_id=request.task_id,
    )


@router.get("/tasks")
async def list_tasks() -> dict[str, Any]:
    """
    List all running A2A tasks.

    Returns:
        Dictionary with list of running task IDs.
    """
    return {
        "tasks": list(_running_tasks.keys()),
        "count": len(_running_tasks),
    }
