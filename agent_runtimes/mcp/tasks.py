# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Asking for work that outlives the request, and following it.

The server side of this is `jupyter_mcp_server.tasks`. This is the half an
agent needs: ask for a `tools/call` to become a task, get an id back at once,
and pick the answer up later — after a reconnect, from another process, or
from a workflow step that resumed on a different worker.

Three positions worth stating, because each is a place where the obvious
implementation is wrong.

**A server that ignores the ask still works.** Asking for a task is a hint,
not a demand: a server that does not do tasks answers the tool normally, and
this returns that answer rather than inventing a task around it. Anything
else would make task support a hard dependency of calling a tool at all.

**Polling is the ground truth; the notification is an optimisation.** The
server sends `notifications/tasks/status` when it can and says so is best
effort. So the wait polls at the interval the *server* asked for, and a
notification only wakes it early. A client that treated the notification as
the mechanism would hang forever the first time one was dropped.

**Two shapes, read as one.** Specification 2025-11-25 and the extension
(revision 2026-07-28) write a task differently, and a server speaks the one
the connection negotiated:

| | 2025-11-25 | The extension |
|---|---|---|
| A call that became a task | `{"task": {...}}`, asked by the client (`task` in the request) | `{"resultType": "task", ...}`, decided by the server |
| Lifetime, interval | `ttl`, `pollInterval` | `ttlMs`, `pollIntervalMs` |
| The outcome | `tasks/result` | in `tasks/get`: `result`, or `error` |
| A cancel answers | the task | `{}` |
| Input asked of somebody | through `tasks/result` | `inputRequests` in `tasks/get`, answered with `tasks/update` |
| Told of a change | `notifications/tasks/status`, to the connection that created it | `notifications/tasks`, the whole task, on a `subscriptions/listen` stream that names it |

Every answer is read through one function (`_handle_of`), which takes either,
and every request that exists in one shape only is made in that one.

**A task that waits says for whom.** `input_required` is not a kind of
working: somebody has to answer, and a caller that only waits would wait the
task's whole lifetime. The handle carries what is asked (`input_requests`)
and who has to answer (`waits_for`), `await_task` hands both to `on_input`,
and what `on_input` answers goes back with `tasks/update`.

**A task that is followed is not polled.** Once a `subscriptions/listen`
stream acknowledged a task (`TaskWatcher.follow`), its notifications carry
the whole task, outcome included: the wait makes no `tasks/get` at all, and
goes back to polling the moment the stream is lost (`TaskWatcher.unfollow`).
`TasksClient` opens that stream itself (`TaskListen`), right after the call
answered: one `subscriptions/listen` naming the call's task. The server
acknowledges the tasks it holds for the caller; one it left out is polled.
So a call that became a task costs two requests, `tools/call` and
`subscriptions/listen`, whatever the time it takes, and `tasks/get` only
where no stream follows it.

**A deadline raises.** A wait that gives up and returns `None` is
indistinguishable from a tool that produced nothing, and the caller will
render "no output" for work that is still running.

@module agent_runtimes.mcp.tasks
"""

from __future__ import annotations

import asyncio
import inspect
import itertools
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal, Mapping, Optional, Sequence

from mcp.client.extension import (
    ClaimContext,
    ClientExtension,
    NotificationBinding,
    ResultClaim,
)
from mcp.types import (
    CallToolRequest,
    CallToolRequestParams,
    CallToolResult,
    CancelTaskRequest,
    CancelTaskRequestParams,
    GetTaskPayloadRequest,
    GetTaskPayloadRequestParams,
    GetTaskRequest,
    GetTaskRequestParams,
    ListTasksRequest,
    ListTasksResult,
    PaginatedRequestParams,
    Request,
    RequestParams,
    Result,
)
from pydantic import BaseModel, ConfigDict, Field

# The extension's id is the one the reactor's MCP server serves it under: read
# from it, so the client declares what the server looks for and nothing else.
from reactor_mcp_server.extensions.tasks import TASKS_EXTENSION as TASKS_EXTENSION

logger = logging.getLogger(__name__)

#: The statuses from which nothing more happens.
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})

#: How often to ask when the server suggests nothing.
DEFAULT_POLL_SECONDS = 1.0

#: The fastest this will ever poll, whatever a server suggests. A server
#: answering `pollInterval: 1` would otherwise have this client asking a
#: thousand times a second — a self-inflicted denial of service that looks,
#: from the server, exactly like an attack.
MIN_POLL_SECONDS = 0.2

#: How long a wait runs before giving up. Not the task's lifetime — the task
#: keeps going, and the id is still good; this is only how long *this* call
#: is willing to sit there.
DEFAULT_DEADLINE_SECONDS = 3600.0

#: How a server's status message says whose answer a task waits for.
WAITS_FOR_PREFIX = "waits for "

#: What a call that became a task says in the extension's shape.
TASK_RESULT_TYPE = "task"


class TaskError(RuntimeError):
    """A task did not produce a result."""

    def __init__(self, task_id: str, message: str) -> None:
        super().__init__(message)
        self.task_id = task_id


class TaskFailed(TaskError):
    """The work failed. The message is the server's."""


class TaskCancelled(TaskError):
    """The work was cancelled. Distinct from failure on purpose.

    "You cancelled this" and "this broke" are different things to tell a
    person, and a caller that retries on failure must not retry on a cancel.
    """


class TaskTimeout(TaskError):
    """This wait gave up. The task itself is very likely still running.

    Carries the id, because the answer to this is to ask again later rather
    than to start the work a second time.
    """


class TaskHeld(TaskError):
    """The call waits for an approval: it did not run, and is not followed.

    The task is the approval's. What it ends with is the answer of whoever
    settles it, not the tool's: the same call is made again once approved.
    """

    def __init__(self, task_id: str, name: str = "") -> None:
        super().__init__(
            task_id,
            f"{name or 'The call'} was not run: it waits for an approval, and "
            "nothing was changed yet. `agent approvals ls` lists what waits; "
            "once it is approved, make the same call again.",
        )


class TaskUnsupported(TaskError):
    """The server has no such task, or does not serve `tasks/*` at all."""


@dataclass(frozen=True)
class TaskHandle:
    """A task the server created, as this client last saw it."""

    task_id: str
    status: str
    poll_interval_ms: int | None = None
    ttl_ms: int | None = None
    status_message: str | None = None
    #: The outcome, when the answer carried it (the extension's `tasks/get`
    #: and its notifications do; specification 2025-11-25 has `tasks/result`).
    result: dict[str, Any] | None = None
    #: Why it failed, as the server wrote it (`code`, `message`, `data`).
    error: dict[str, Any] | None = None
    #: What the task asks while `input_required`, by key.
    input_requests: dict[str, Any] | None = None
    #: When the server last changed it, as it writes it (`lastUpdatedAt`).
    last_updated_at: str | None = None

    @property
    def needs_input(self) -> bool:
        return self.status == "input_required"

    def is_older_than(self, other: "TaskHandle") -> bool:
        """Whether this state of the task was left behind by ``other``.

        Both are the same server's words for one task, so its timestamps
        compare as written; a state that says none is never older.
        """
        return bool(
            self.last_updated_at
            and other.last_updated_at
            and self.last_updated_at < other.last_updated_at
        )

    @property
    def waits_for(self) -> str | None:
        """Who has to answer, when the server says it.

        A server that stops a task on somebody's approval says whose in the
        status message (`waits for <who>`); a request may name it too
        (`waitsFor`). None when nobody is named: the caller is asked.
        """
        for request in (self.input_requests or {}).values():
            named = request.get("waitsFor") if isinstance(request, dict) else None
            if isinstance(named, str) and named:
                return named
        message = (self.status_message or "").strip()
        if message.lower().startswith(WAITS_FOR_PREFIX):
            return message[len(WAITS_FOR_PREFIX) :].strip() or None
        return None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    @property
    def poll_seconds(self) -> float:
        """How long to wait before asking again.

        The server's suggestion, floored. Honouring it matters: the interval
        is the server telling this client how much polling it can afford, and
        a client that picks its own is answering a question it was not asked.
        """
        if not self.poll_interval_ms:
            return DEFAULT_POLL_SECONDS
        return max(MIN_POLL_SECONDS, self.poll_interval_ms / 1000)


def _wire_of(answer: Any) -> dict[str, Any]:
    """An answer as it was on the wire, whatever it was validated into."""
    if isinstance(answer, BaseModel):
        return answer.model_dump(mode="json", by_alias=True, exclude_none=True)
    return dict(answer) if isinstance(answer, Mapping) else {}


def _handle_of(task: Any) -> TaskHandle:
    """A task, read from either shape (see the module's table)."""
    wire = _wire_of(task)

    def said(*keys: str) -> Any:
        return next((wire[key] for key in keys if wire.get(key) is not None), None)

    def record(key: str) -> dict[str, Any] | None:
        value = wire.get(key)
        return dict(value) if isinstance(value, Mapping) else None

    return TaskHandle(
        task_id=str(wire.get("taskId") or ""),
        status=str(wire.get("status") or "working"),
        poll_interval_ms=said("pollIntervalMs", "pollInterval"),
        ttl_ms=said("ttlMs", "ttl"),
        status_message=wire.get("statusMessage"),
        result=record("result"),
        error=record("error"),
        input_requests=record("inputRequests"),
        last_updated_at=said("lastUpdatedAt"),
    )


class _Answer(Result):
    """Any answer, kept whole: which shape it is in is read, not assumed."""

    model_config = ConfigDict(extra="allow")


class TaskCreated(Result):
    """`tools/call` answered as a task, in the extension's shape."""

    model_config = ConfigDict(extra="allow")

    result_type: Literal["task"] = Field(alias="resultType")
    task_id: str = Field(alias="taskId")
    status: str = "working"


class UpdateTaskRequestParams(RequestParams):
    """`tasks/update`: the responses to a task's input requests, by key."""

    task_id: str
    input_responses: dict[str, Any] = {}


class UpdateTaskRequest(Request[UpdateTaskRequestParams, Literal["tasks/update"]]):
    method: Literal["tasks/update"] = "tasks/update"
    params: UpdateTaskRequestParams


def client_extensions() -> dict[str, dict[str, Any]]:
    """What to pass as `ClientSession(extensions=...)`.

    Declaring it is not decoration. A server that knows the client
    understands tasks may answer `CreateTaskResult`; one that does not know
    should not, because a client that has never heard of a task would read
    that object as the tool's output.

    For a session that reads its answers itself (`call_tool_as_task`). A
    `Client` whose `call_tool` must go on working takes `TasksClient()`
    instead: it declares the same identifier and claims the task result.
    """
    return {TASKS_EXTENSION: {}}


async def call_tool_as_task(
    session: Any,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    ttl_ms: int | None = None,
) -> TaskHandle | CallToolResult:
    """Ask for this call to become a task.

    Answers a :class:`TaskHandle` when the server made one, and the ordinary
    `CallToolResult` when it did not — a server without task support answers
    the tool, and turning that into an error would make tasks a hard
    dependency of calling a tool.
    """
    params = CallToolRequestParams(name=name, arguments=arguments or {})
    # Set through the model rather than the constructor so this keeps working
    # if `task` moves to a `_meta` key: one place to change.
    params.task = _task_metadata(ttl_ms)
    answer = await session.send_request(
        CallToolRequest(params=params),
        # Kept whole, because which one comes back is the server's decision
        # and three are legitimate answers to this request: the tool's
        # result, a task of specification 2025-11-25, a task of the extension.
        _Answer,
    )
    return _started_of(answer, name)


def _held(wire: Mapping[str, Any], name: str = "") -> None:
    """Raise `TaskHeld` for an answer in both shapes at once: how the Datalayer
    MCP server says that a call waits for an approval.
    """
    task = wire.get("task")
    if wire.get("resultType") == TASK_RESULT_TYPE and isinstance(task, Mapping):
        raise TaskHeld(str(task.get("taskId") or ""), name)


def _started_of(answer: Any, name: str = "") -> TaskHandle | CallToolResult:
    """What a `tools/call` answered: a task in either shape, or the result."""
    if isinstance(answer, CallToolResult):
        return answer
    wire = _wire_of(answer)
    _held(wire, name)
    if isinstance(wire.get("task"), Mapping):
        return _handle_of(wire["task"])
    if wire.get("resultType") == TASK_RESULT_TYPE:
        return _handle_of(wire)
    return CallToolResult.model_validate(wire)


def _task_metadata(ttl_ms: int | None) -> Any:
    from mcp.types import TaskMetadata  # noqa: PLC0415

    return TaskMetadata(ttl=ttl_ms)


async def get_task(session: Any, task_id: str) -> TaskHandle:
    """One task's status."""
    answer = await session.send_request(
        GetTaskRequest(params=GetTaskRequestParams(task_id=task_id)), _Answer
    )
    return _handle_of(answer)


async def update_task(session: Any, task_id: str, responses: Mapping[str, Any]) -> None:
    """Answer what a task asks (`tasks/update`, the extension's shape).

    Acknowledged whatever it carried: a response to a request that is no
    longer outstanding is ignored by the server.
    """
    await session.send_request(
        UpdateTaskRequest(
            params=UpdateTaskRequestParams(
                task_id=task_id, input_responses=dict(responses)
            )
        ),
        _Answer,
    )


async def list_tasks(session: Any, *, cursor: str | None = None) -> list[TaskHandle]:
    """The tasks the server holds for this client."""
    answer = await session.send_request(
        ListTasksRequest(params=PaginatedRequestParams(cursor=cursor)), ListTasksResult
    )
    return [_handle_of(task) for task in answer.tasks]


async def cancel_task(session: Any, task_id: str) -> TaskHandle:
    """Stop a task. Idempotent: a finished one is answered as it is.

    Specification 2025-11-25 answers the task. The extension acknowledges
    (`{}`): the task ends as its work ended, which one read says.
    """
    answer = await session.send_request(
        CancelTaskRequest(params=CancelTaskRequestParams(task_id=task_id)),
        _Answer,
    )
    handle = _handle_of(answer)
    return handle if handle.task_id else await get_task(session, task_id)


async def task_result(
    session: Any, task_id: str, handle: TaskHandle | None = None
) -> CallToolResult:
    """The output of a finished task.

    Read from `handle` when it carries it (the extension's `tasks/get` does,
    and it serves no `tasks/result`): no request is made. Otherwise asked
    with `tasks/result`, and validated into `CallToolResult` rather than
    `GetTaskPayloadResult`: the payload *is* the original request's result,
    arriving as extra wire fields that `GetTaskPayloadResult` does not retain.
    """
    if handle is not None and handle.result is not None:
        return CallToolResult.model_validate(handle.result)
    return await session.send_request(
        GetTaskPayloadRequest(params=GetTaskPayloadRequestParams(task_id=task_id)),
        CallToolResult,
    )


class TaskWatcher:
    """Wakes a wait when the server says a task changed.

    Bind it with `NotificationBinding(method="notifications/tasks/status",
    params_type=TaskStatusNotificationParams, handler=watcher.on_status)`.

    Two strengths, and the server decides which. A status notification sent
    to the connection that created the task (specification 2025-11-25) is
    best effort: the wait still polls, and a notification only wakes it
    early. A `subscriptions/listen` stream that acknowledged the task (the
    extension) tells every change with the whole task: say so with
    `follow`, and the wait asks nothing until `unfollow` says the stream is
    gone, which wakes it to poll again.
    """

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}
        self._last: dict[str, TaskHandle] = {}
        self._followed: set[str] = set()

    async def on_task(self, params: Any) -> None:
        """`notifications/tasks`: the whole task, as `tasks/get` answers it."""
        await self.on_status(params)

    def follow(self, task_ids: Any) -> None:
        """
        Follow the tasks a `subscriptions/listen` stream acknowledged.

        Each is told of every change from now on, and is not polled.
        """
        self._followed.update(str(task_id) for task_id in task_ids)

    def unfollow(self, task_ids: Any = None) -> None:
        """
        Stop following: the stream ended, or lost these tasks.

        They are polled again, and whoever waits on one is woken to ask now.
        """
        gone = set(self._followed) if task_ids is None else set(task_ids)
        self._followed -= gone
        for task_id in gone:
            self._events.setdefault(task_id, asyncio.Event()).set()

    def follows(self, task_id: str) -> bool:
        return task_id in self._followed

    async def on_status(self, params: Any) -> None:
        handle = _handle_of(params)
        if not handle.task_id:
            return
        self._last[handle.task_id] = handle
        self._events.setdefault(handle.task_id, asyncio.Event()).set()

    def last_seen(self, task_id: str) -> TaskHandle | None:
        return self._last.get(task_id)

    async def wait_for_change(self, task_id: str, timeout: float) -> None:
        """Return when the task changed, or when `timeout` elapses.

        Never raises on the timeout: the caller polls next, which is the
        point — this only decides whether it polls now or in a moment.
        """
        event = self._events.setdefault(task_id, asyncio.Event())
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout)
        except (asyncio.TimeoutError, TimeoutError):
            return
        finally:
            event.clear()


#: The request a client follows its tasks with (revision 2026-07-28).
LISTEN_METHOD = "subscriptions/listen"

#: How long the server is given to acknowledge a listen before the task is polled.
ACKNOWLEDGED_WITHIN_SECONDS = 5.0

#: How long a stream's last notification is waited for once the stream closed.
LAST_WORD_SECONDS = 0.5

_LISTEN_IDS = itertools.count(1)


class TaskListen:
    """
    One `subscriptions/listen` stream that names tasks.

    The request stays open: the server acknowledges the tasks it follows for
    the caller, sends each one's state at once and at every change
    (`notifications/tasks`, which the session hands to the watcher), and
    closes the stream once all of them ended. The acknowledgement is the
    core protocol's and is read from the session's own route for a listen
    request, which the SDK keeps for its driver: on a session without one
    (an earlier SDK, an earlier revision) nothing is opened and every task
    is polled.

    Parameters
    ----------
    session : Any
        The SDK's `ClientSession`.
    task_ids : Sequence[str]
        The tasks to follow.
    watcher : TaskWatcher
        Who is told which tasks are followed, and no longer.
    """

    def __init__(
        self, session: Any, task_ids: Sequence[str], watcher: TaskWatcher
    ) -> None:
        self._session = session
        self._asked = tuple(dict.fromkeys(str(task_id) for task_id in task_ids))
        self._watcher = watcher
        self._stream: asyncio.Task[None] | None = None
        #: The tasks the server acknowledged: told of every change.
        self.followed: frozenset[str] = frozenset()

    @property
    def polled(self) -> frozenset[str]:
        """The tasks asked for that the server did not acknowledge."""
        return frozenset(self._asked) - self.followed

    async def open(self, within: float = ACKNOWLEDGED_WITHIN_SECONDS) -> frozenset[str]:
        """
        Send the request and wait for its acknowledgement.

        Parameters
        ----------
        within : float
            How long the acknowledgement is waited for, in seconds.

        Returns
        -------
        frozenset[str]
            The tasks the server follows for this caller; empty when the
            stream could not be opened or was not acknowledged in time.
        """
        session = self._session
        register = getattr(session, "_register_listen_route", None)
        unregister = getattr(session, "_unregister_listen_route", None)
        stamp = getattr(session, "_stamp", None)
        dispatcher = getattr(session, "_dispatcher", None)
        if (
            not self._asked
            or register is None
            or unregister is None
            or stamp is None
            or dispatcher is None
        ):
            return self.followed
        request_id = f"tasks-listen-{next(_LISTEN_IDS)}"
        data: dict[str, Any] = {
            "method": LISTEN_METHOD,
            "params": {"notifications": {"taskIds": list(self._asked)}},
        }
        opts: dict[str, Any] = {"request_id": request_id}
        try:
            stamp(data, opts)
            # Before the request is written, so the acknowledgement cannot race it.
            route = register(request_id)
        except Exception as error:  # noqa: BLE001 - polled instead
            logger.debug("Tasks are polled, no listen was opened: %s", error)
            return self.followed

        async def stream() -> None:
            try:
                await dispatcher.send_raw_request(
                    LISTEN_METHOD, data.get("params"), opts
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - the tasks are polled again
                logger.debug("The listen for tasks ended: %s", error)
            finally:
                followed, self.followed = self.followed, frozenset()
                unregister(request_id)
                # Whoever waits on one is woken, and asks now.
                self._watcher.unfollow(followed)

        self._stream = asyncio.get_running_loop().create_task(stream())
        acknowledged = asyncio.ensure_future(route.acked.wait())
        try:
            await asyncio.wait(
                {acknowledged, self._stream},
                timeout=within,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            acknowledged.cancel()
        honored = route.honored
        if honored is None or self._stream.done():
            if not self._stream.done():
                self.close()
            return self.followed
        named = (getattr(honored, "model_extra", None) or {}).get("taskIds") or ()
        self.followed = frozenset(str(task_id) for task_id in named) & frozenset(
            self._asked
        )
        self._watcher.follow(self.followed)
        return self.followed

    def close(self) -> None:
        """End the stream: its tasks are polled again."""
        if self._stream is not None and not self._stream.done():
            self._stream.cancel()


async def await_task(
    session: Any,
    task_id: str,
    *,
    deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
    watcher: TaskWatcher | None = None,
    on_status: Optional[Callable[[TaskHandle], Awaitable[None] | None]] = None,
    #: Asked once for each set of input requests a task stops on: answers the
    #: responses by key, sent back with `tasks/update`, or nothing when
    #: somebody else has to answer (`handle.waits_for` says who).
    on_input: Optional[
        Callable[[TaskHandle], Awaitable[Mapping[str, Any] | None]]
    ] = None,
    #: The clock, for the tests. The running loop's by default, because a
    #: deadline measured on the wall clock moves when NTP does.
    now: Optional[Callable[[], float]] = None,
    #: The task as an answer already said it (the call that created it): no
    #: first read is made.
    known: TaskHandle | None = None,
) -> CallToolResult:
    """Wait for a task and answer what it produced.

    Raises rather than returning anything falsy on every unhappy ending:
    `TaskFailed` with the server's message, `TaskCancelled` for a cancel, and
    `TaskTimeout` when *this wait* gave up — the task is very likely still
    running, and the id is still good.
    """
    clock = now or asyncio.get_running_loop().time
    started = clock()
    # What a stream that follows the task said already is the task: no read.
    told = watcher.last_seen(task_id) if watcher is not None else None
    if told is not None and watcher is not None and watcher.follows(task_id):
        handle = told
    elif known is not None and known.task_id == task_id:
        handle = known
    else:
        handle = await get_task(session, task_id)
    asked: frozenset[str] = frozenset()
    while True:
        if on_status is not None:
            outcome = on_status(handle)
            if inspect.isawaitable(outcome):
                await outcome
        if handle.is_terminal:
            break
        if clock() - started >= deadline_seconds:
            raise TaskTimeout(
                task_id,
                f"Task {task_id} was still {handle.status} after "
                f"{deadline_seconds:g}s. It is probably still running — ask "
                f"for it again rather than starting the work a second time.",
            )
        if handle.needs_input and on_input is not None:
            keys = frozenset(handle.input_requests or {})
            if keys != asked:
                # Once for what is asked: a poll that finds the same
                # requests still open does not ask the person again.
                asked = keys
                responses = await on_input(handle)
                if responses:
                    await update_task(session, task_id, responses)
                    handle = await get_task(session, task_id)
                    continue
        elif not handle.needs_input:
            asked = frozenset()
        if watcher is not None and watcher.follows(task_id):
            # Told of every change: nothing is asked until one comes, the
            # stream is lost (which wakes this) or the deadline passes.
            remaining = max(0.0, deadline_seconds - (clock() - started))
            await watcher.wait_for_change(task_id, remaining)
            seen = watcher.last_seen(task_id)
            if not watcher.follows(task_id) and not (seen and seen.is_terminal):
                # The stream ended. The server closes it once its tasks
                # ended, and what it said last may still be on its way here.
                await watcher.wait_for_change(task_id, LAST_WORD_SECONDS)
                seen = watcher.last_seen(task_id)
            if seen is not None and (watcher.follows(task_id) or seen.is_terminal):
                # A state the stream sent before what was read since (the
                # state it opens with, arriving after an answer was given)
                # is left behind: what it asked is not answered twice.
                if not seen.is_older_than(handle):
                    handle = seen
                continue
        else:
            pause = handle.poll_seconds
            if watcher is not None:
                await watcher.wait_for_change(task_id, pause)
            else:
                await asyncio.sleep(pause)
        handle = await get_task(session, task_id)

    if handle.status == "failed":
        raise TaskFailed(
            task_id,
            str((handle.error or {}).get("message") or "")
            or handle.status_message
            or f"Task {task_id} failed",
        )
    if handle.status == "cancelled":
        raise TaskCancelled(
            task_id, handle.status_message or f"Task {task_id} was cancelled"
        )
    return await task_result(session, task_id, handle)


async def call_tool_and_wait(
    session: Any,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    ttl_ms: int | None = None,
    deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
    watcher: TaskWatcher | None = None,
) -> CallToolResult:
    """Call a tool as a task and wait for it, in one call.

    For a caller that wants a long call to survive a *transport* hiccup
    without restructuring around task ids. A server that does not do tasks
    answers synchronously and this returns that, so the caller does not have
    to know which happened.
    """
    answer = await call_tool_as_task(session, name, arguments, ttl_ms=ttl_ms)
    if isinstance(answer, CallToolResult):
        return answer
    return await await_task(
        session, answer.task_id, deadline_seconds=deadline_seconds, watcher=watcher
    )


# ---------------------------------------------------------------------------
# The extension, as a client declares it
# ---------------------------------------------------------------------------


class TaskNotificationParams(BaseModel):
    """`notifications/tasks`: the whole task, as `tasks/get` answers it."""

    model_config = ConfigDict(extra="allow")


class TasksClient(ClientExtension):
    """The Tasks extension of a client: `Client(extensions=[TasksClient()])`.

    Declaring the identifier alone is half of it. A server that reads it
    answers a task tool with `resultType: "task"`, and a client with no
    claim on that result refuses it (`UnexpectedClaimedResult`): every call
    of a task tool would fail. This declares and claims: a `call_tool` that
    became a task is followed to its end and answers the tool's result, so
    a caller does not know which happened.

    The task is followed on a `subscriptions/listen` stream opened right
    after the call answered (`TaskListen`): the server tells every change
    with the whole task (`notifications/tasks`) and nothing is polled. A
    task the server did not acknowledge, or whose stream was lost, is read
    with `tasks/get` at the server's interval.
    """

    identifier = TASKS_EXTENSION

    def __init__(
        self,
        *,
        watcher: TaskWatcher | None = None,
        deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
        on_status: Optional[Callable[[TaskHandle], Awaitable[None] | None]] = None,
        on_input: Optional[
            Callable[[TaskHandle], Awaitable[Mapping[str, Any] | None]]
        ] = None,
        listens: bool = True,
    ) -> None:
        #: Whether a `subscriptions/listen` is opened for each call's task.
        self._listens = listens
        self.watcher = watcher or TaskWatcher()
        self._deadline_seconds = deadline_seconds
        self._on_status = on_status
        self._on_input = on_input

    async def resolve(self, created: TaskCreated, ctx: ClaimContext) -> CallToolResult:
        """Follow the task a `tools/call` became, to the tool's result."""
        _held(_wire_of(created))
        listen = TaskListen(ctx.session, [created.task_id], self.watcher)
        if self._listens:
            await listen.open()
        try:
            return await await_task(
                ctx.session,
                created.task_id,
                deadline_seconds=self._deadline_seconds,
                watcher=self.watcher,
                on_status=self._on_status,
                on_input=self._on_input,
                known=_handle_of(created),
            )
        finally:
            listen.close()

    def claims(self) -> Sequence[ResultClaim[Any]]:
        return (
            ResultClaim(
                result_type=TASK_RESULT_TYPE, model=TaskCreated, resolve=self.resolve
            ),
        )

    def notifications(self) -> Sequence[NotificationBinding[Any]]:
        return (
            NotificationBinding(
                method="notifications/tasks",
                params_type=TaskNotificationParams,
                handler=self.watcher.on_task,
            ),
            NotificationBinding(
                method="notifications/tasks/status",
                params_type=TaskNotificationParams,
                handler=self.watcher.on_status,
            ),
        )


# ---------------------------------------------------------------------------
# Awaiting a task from inside a durable workflow
# ---------------------------------------------------------------------------


@dataclass
class StartedCall:
    """What starting a call produced: a task to follow, or the answer itself."""

    task_id: str = ""
    #: Set when the server answered synchronously, so there is no task.
    result: dict[str, Any] | None = None

    def to_record(self) -> dict[str, Any]:
        """The plain shape a workflow engine can store and hand back."""
        return {"task_id": self.task_id, "result": self.result}

    @classmethod
    def from_record(cls, stored: dict[str, Any]) -> "StartedCall":
        return cls(
            task_id=str(stored.get("task_id") or ""), result=stored.get("result")
        )


#: What a workflow engine gives this module: run `factory` and remember the
#: answer under `key`, or — on a replay — hand back what was remembered
#: without running anything. `DBOS.step` is one; a dict is another.
Recorder = Callable[[str, Callable[[], Awaitable[Any]]], Awaitable[Any]]


async def durable_call_tool(
    session: Any,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    record: Recorder,
    ttl_ms: int | None = None,
    deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
    watcher: TaskWatcher | None = None,
    key: str = "",
) -> CallToolResult:
    """Call a tool from a durable workflow, and wait for it, replay-safe.

    The whole point of this function is where the recorded boundary falls.

    **Starting is recorded and must never repeat.** A workflow that replays —
    because the worker running it was replaced, which is the ordinary thing
    for a durable workflow to survive — must not send `tools/call` a second
    time. That would launch a second sandbox, execute a cell twice, and bill
    for both, with nothing to say it happened. So the start is one recorded
    step whose value is the task id, and a replay reads the id.

    **Waiting is recorded but safe to repeat.** Polling reads; re-running the
    wait after a crash costs a few requests and converges on the same answer.
    Recording it means a replay after the work finished returns the result
    without waiting again.

    So the durable workflow *follows* the work rather than owning it. The
    server is running the task; this workflow holds an id and asks. That is
    what makes a ten-minute cell survive the worker that started it.
    """
    prefix = key or f"mcp:{name}"

    async def start() -> dict[str, Any]:
        answer = await call_tool_as_task(session, name, arguments, ttl_ms=ttl_ms)
        if isinstance(answer, CallToolResult):
            return StartedCall(result=answer.model_dump(mode="json")).to_record()
        return StartedCall(task_id=answer.task_id).to_record()

    started = StartedCall.from_record(await record(f"{prefix}:start", start))
    if started.result is not None:
        # The server answered synchronously. Nothing to follow, and the
        # answer is already recorded — a replay will not call the tool again.
        return CallToolResult.model_validate(started.result)
    if not started.task_id:
        raise TaskUnsupported(
            "",
            f"Starting {name!r} as a task produced neither a task id nor a "
            f"result; the recorded step is unusable and the workflow cannot "
            f"safely retry it",
        )

    async def finish() -> dict[str, Any]:
        answer = await await_task(
            session,
            started.task_id,
            deadline_seconds=deadline_seconds,
            watcher=watcher,
        )
        return answer.model_dump(mode="json")

    return CallToolResult.model_validate(await record(f"{prefix}:await", finish))
