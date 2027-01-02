# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The A2A binding.

Standard A2A first: the mapping is the one in the mapping table — an
execution is a Task, an objective is a Message, a status is a task status,
an output is an Artifact, a cancel is a task cancellation — and a worker
that has never heard of Datalayer is expected to work. What travels in the
message's ``metadata`` beside the objective, the model budget and the
execution's credential, is ignored by a worker that does not read it.

It is built on ``agent_runtimes.subagents.a2a``, which already launches or
resolves a remote agent, streams its run, republishes it on the parent's
monitoring stream and cancels it from both ends. A second A2A client here
would be a second set of those decisions, and they would diverge; so the
``emit`` this adapter hands the relay does two things at once — it forwards
the ``agent.subagent`` phases to whatever the parent was already listening
to, and it turns the same phases into canonical observations.

What a plain A2A worker does not get is the fifth decision, and it is
declared in ``A2A_CAPABILITIES`` rather than discovered:

- No acceptance acknowledgement. A2A's ``submitted`` says an endpoint took
  the message; the acknowledgement milestones exist because that is not a worker taking
  responsibility. This adapter reports ``received`` there and never
  ``accepted``.
- No checkpoint, no steering, no pause, no resume, no terminate. A2A has
  none of them, and inventing them client-side would be inventing state.
- No lease. A dispatch that loses its stream is re-attached by polling
  ``tasks/get`` through ``subscribe``, which is all "no lease beyond
  polling" means.
- The objective travels as one text part rather than a structured DataPart.
  The structured form belongs with the extension package.

Every one of those is on the execution's own event stream before anything is
dispatched, because ``dispatch`` yields ``capability_report`` first.

A worker whose agent card declares the Datalayer orchestration extension
(``EXTENSION_URI``) gets steering, pause and resume back, from the worker
rather than invented here. ``resolve`` gives it
``A2A_EXTENDED_CAPABILITIES``; its delegation names the execution, and the
checkpoint when the attempt resumes; ``pause`` and ``steer`` post to the
routes its card names, on the worker's own origin; and a task that ends
``canceled`` naming the checkpoint it kept is read as a pause, not a
cancellation.

The trace is carried the only way standard A2A leaves
open: a ``traceparent`` header on the HTTP requests the relay makes, which
reaches them because the attempt span instruments ``httpx`` rather than
because this module reaches into a client it does not own. A worker that
ignores the header shows up as a broken link in the tree's trace, which is
what the item asks for — the alternative, a second trace nobody joins to the
first, is the thing worth avoiding.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import uuid
from dataclasses import dataclass
from typing import Any, AsyncIterator, Mapping, Sequence
from urllib.parse import unquote, urlsplit

from datalayer_core.orchestration import (
    AcknowledgementKind,
    AgentBinding,
    AgentProtocol,
    Artifact,
    ArtifactProvenance,
    ArtifactType,
    Attempt,
    ContextReference,
    ErrorCode,
    Execution,
    LifecycleEvent,
    OrchestrationError,
    WorkerOperation,
)

from agent_runtimes.context.delegation import (
    EXTENSION_URI,
    paused_at,
    session_of_meta,
    spent_of,
)
from agent_runtimes.guardrails.credentials import cut
from agent_runtimes.monitoring.otel import attempt_span
from agent_runtimes.orchestration.adapter import (
    AdapterCapabilities,
    Observation,
    OperationOutcome,
    Performed,
    ResolvedWorker,
    Unsupported,
    WorkerAdapter,
    answer_artifact,
    capability_report,
    now,
    objective_prompt,
    resume_in_a_new_attempt,
    resumed_without_the_extension,
    trace_id_of,
)
from agent_runtimes.orchestration.budget import budget_refusal, delegation_meta
from agent_runtimes.subagents.a2a import (
    TERMINAL_STATES,
    A2ARemoteAgent,
    A2ARemoteTarget,
    _artifact_text,
    approval_request_of,
    cancel_remote_task,
    ensure_remote_agent,
    fetch_agent_card,
    refusing_option,
    relay_a2a_task,
    spec_id_of,
)

logger = logging.getLogger(__name__)

__all__ = [
    "A2A_CAPABILITIES",
    "A2A_EXTENDED_CAPABILITIES",
    "A2AWorkerAdapter",
    "SESSION_ENDPOINT_SEGMENT",
    "a2a_context_of",
]


#: What an A2A task state is evidence of, in canonical terms. A2A's states
#: are not canonical states and are not treated as any: the lifecycle
#: decides what an event produces. ``submitted`` is deliberately
#: absent — it is an acknowledgement that the endpoint has the message, not
#: a worker taking the work — and so are the terminal states, which are read
#: after the stream ends, when the reason for ending is known too.
A2A_OBSERVED: Mapping[str, LifecycleEvent] = {
    "working": LifecycleEvent.START,
    "input-required": LifecycleEvent.WAIT,
    "auth-required": LifecycleEvent.WAIT,
}

#: How an A2A task's last state is read once the stream is over. The error
#: code is what tells conformance scenario 3 (a worker refusing before it
#: accepts) from scenario 4 (one that took the work and then failed), and
#: ``retryable`` is what the retry policy reads: another attempt on a worker
#: that refused this one has nothing new to offer.
A2A_ENDINGS: Mapping[str, tuple[LifecycleEvent, ErrorCode | None, bool]] = {
    "completed": (LifecycleEvent.COMPLETE, None, False),
    "canceled": (LifecycleEvent.CANCEL, None, False),
    "failed": (LifecycleEvent.FAIL, ErrorCode.INTERNAL, True),
    "rejected": (LifecycleEvent.FAIL, ErrorCode.WORKER_REJECTED, False),
}


#: What the endpoint of a worker reached on one session names before the
#: session's uid: a seat on AWS AgentCore, through ai-agents' relay
#: (``…/agents/deployments/<uid>/agentcore/a2a/sessions/<session uid>``).
SESSION_ENDPOINT_SEGMENT = "/agentcore/a2a/sessions/"


def a2a_context_of(execution: Execution, endpoint: str | None) -> str:
    """
    The A2A context an execution's task is sent in.

    Parameters
    ----------
    execution : Execution
        The execution being dispatched.
    endpoint : str | None
        Where its worker answers.

    Returns
    -------
    str
        The session the endpoint names, when the worker is reached on one
        (the relay refuses a message of another context); else the tree's
        root execution.
    """
    path = urlsplit(endpoint or "").path.rstrip("/")
    _, found, session = path.rpartition(SESSION_ENDPOINT_SEGMENT)
    if found and session and "/" not in session:
        return unquote(session)
    return execution.root_execution_id


def _refused(operation: WorkerOperation, reason: str) -> Unsupported:
    """
    One refusal, for the capability report below.

    Parameters
    ----------
    operation : WorkerOperation
        What cannot be done over A2A.
    reason : str
        Why not, in the words a person reading the execution needs.

    Returns
    -------
    Unsupported
        The refusal.
    """
    return Unsupported(operation=operation, protocol=AgentProtocol.A2A, reason=reason)


#: The reduction a worker speaking the orchestration extension does not have.
_NO_CHECKPOINTED = (
    "No 'checkpointed' acknowledgement: A2A has no worker-side "
    "checkpoint, so recovery here is a retry and not a resume."
)

#: the fifth decision as data: created, assigned, running, completed,
#: failed, cancelled, artifacts and cancellation, and nothing else.
A2A_CAPABILITIES = AdapterCapabilities(
    protocol=AgentProtocol.A2A,
    supported=frozenset(
        {
            WorkerOperation.DELEGATE,
            WorkerOperation.CANCEL,
            WorkerOperation.SUBSCRIBE,
        }
    ),
    unsupported=(
        _refused(
            WorkerOperation.STEER,
            "A2A has no way to add instructions to a task that is already "
            "running; a plain worker gets a new task or nothing",
        ),
        _refused(
            WorkerOperation.PAUSE,
            "A2A has no pause: a task runs or it is cancelled",
        ),
        _refused(
            WorkerOperation.RESUME,
            "nothing can be resumed that could not be paused",
        ),
        _refused(
            WorkerOperation.CHECKPOINT,
            "A2A has no worker-side checkpoint; the control plane persists "
            "what it holds, which is why recovery here is a retry and not a "
            "resume",
        ),
        _refused(
            WorkerOperation.COLLECT,
            "artifacts are read from the execution store, where they were "
            "registered as they arrived, not fetched from the worker",
        ),
        _refused(
            WorkerOperation.TERMINATE,
            "A2A's tasks/cancel stops a task, it does not release a worker; "
            "agent-runtimes' own terminate endpoint is not A2A and a worker "
            "that never heard of Datalayer does not serve it",
        ),
    ),
    #: Never 'accepted': see the module docstring.
    acknowledgements=frozenset(
        {
            AcknowledgementKind.RECEIVED,
            AcknowledgementKind.STARTED,
            AcknowledgementKind.COMPLETED,
        }
    ),
    #: A reduction that is about a milestone names it in quotes, so the
    #: conformance harness can find the adapter's own reason for skipping a
    #: scenario about that milestone rather than inventing one.
    reductions=(
        "No 'accepted' acknowledgement: A2A's 'submitted' says the endpoint "
        "took the message, not that a worker took responsibility (6.3).",
        _NO_CHECKPOINTED,
        "No lease: an attempt that loses its stream is re-attached by "
        "polling tasks/get, which is the 'no lease beyond polling' rule.",
        "The objective and its context references travel as one text part, "
        "not as a structured DataPart (7.1); the structured form arrives "
        "with the extension package (O3-02).",
        "The trace reaches the worker as a traceparent header on the HTTP "
        "requests, not in the A2A message, so a worker that reads only the "
        "message body shows as a broken link rather than a second trace "
        "(O0-11).",
    ),
)

#: A worker whose agent card declares the Datalayer orchestration extension:
#: steered within its task, paused at a checkpoint it reports, and
#: resumed by an attempt that names that checkpoint.
A2A_EXTENDED_CAPABILITIES = A2A_CAPABILITIES.extended(
    without=(_NO_CHECKPOINTED,),
    reductions=(
        "A pause keeps the conversation — what was asked and what the worker "
        "had said — and not the tool calls of the turn it stopped, so a "
        "resumed attempt may make them again (O2-05).",
        "A resume is a new A2A task in the same context whose delegation "
        "names the checkpoint: the paused task stays canceled, as A2A "
        "restarts no task that ended.",
        "A steer reaches the model's next request in the running task; one "
        "sent when the task is not working reaches nobody, and the worker "
        "answers so.",
    ),
)


@dataclass
class _Seen:
    """What the relay has told us so far, kept so the end can be read.

    The stream reports the same A2A state many times. Only a change is
    worth an observation: a second ``working`` would ask the lifecycle to
    start an execution that is already running, and be recorded as the
    invalid transition it is.
    """

    task_id: str | None = None
    state: str | None = None
    acknowledged: bool = False
    #: The final status message's metadata, which names the model budget's
    #: limit when that is what stopped the worker, and the checkpoint
    #: it kept when it paused.
    metadata: dict[str, Any] | None = None
    #: Whether the worker speaks the orchestration extension: only then is a
    #: canceled task that names a checkpoint a pause.
    extended: bool = False
    #: Whether this attempt resumes from a checkpoint: the worker's first
    #: 'working' is then the execution resuming, not starting.
    resumed: bool = False


class A2AWorkerAdapter(WorkerAdapter):
    """One execution, delegated to an agent that speaks standard A2A.

    Parameters
    ----------
    emit : Callable[..., None] | None
        The parent's ``agent.subagent`` emitter, when this dispatch is
        happening inside a parent agent's run. Passing it keeps the events
        the transcript already shows: an orchestration that made the
        subagent stream go quiet would be a regression dressed as progress.
    poll_interval_seconds : float
        How often ``subscribe`` asks the worker where its task has got to.
    """

    def __init__(
        self,
        *,
        emit: Any = None,
        poll_interval_seconds: float = 2.0,
        credential: str | None = None,
        account_uid: str | None = None,
        approvals: Any = None,
    ) -> None:
        """
        Hold the parent's emitter, the polling interval, and the execution's credential and account.

        Parameters
        ----------
        emit : Callable[..., None] | None
            The parent's subagent emitter, if any.
        poll_interval_seconds : float
            Seconds between ``tasks/get`` polls in ``subscribe``.
        credential : str | None
            The execution's token for the run, handed to the worker with the
            delegation.
        account_uid : str | None
            The account the execution belongs to, named to a worker that
            speaks the extension, which asks for its children in it.
        approvals : ApprovalResponder | None
            Who answers an approval the worker's task waits on
            (``input-required`` carrying ``datalayer.approvalRequest``): the
            control plane files it as a tool approval under the execution and
            returns the option the person chose. Without it, the
            task's wait is recorded and nothing answers it.
        """
        self._approvals = approvals
        self._emit = emit
        self._poll_interval_seconds = poll_interval_seconds
        self._credential = credential
        self._account_uid = account_uid

    def capabilities(self) -> AdapterCapabilities:
        """
        What A2A can do, before a worker has been met.

        Returns
        -------
        AdapterCapabilities
            The fifth decision.
        """
        return A2A_CAPABILITIES

    async def resolve(self, binding: AgentBinding) -> ResolvedWorker:
        """
        Find the worker, or launch it from the agentspec the binding names.

        A binding with an endpoint is an agent already answering. A binding
        without one names an agentspec, and launching it — beside this
        server or on a Datalayer runtime — is what ``ensure_remote_agent``
        already does for subagents; doing it a second way here is how the
        two would come to disagree about what a launched agent is.

        A worker whose agent card declares the orchestration extension is
        resolved with ``A2A_EXTENDED_CAPABILITIES``, and one whose card does
        not, or that serves no card, with ``A2A_CAPABILITIES``.

        Parameters
        ----------
        binding : AgentBinding
            Which worker, and where.

        Returns
        -------
        ResolvedWorker
            The worker, its capabilities and the handle to reach it.

        Raises
        ------
        ValueError
            When the binding is not an A2A binding.
        """
        if binding.protocol is not AgentProtocol.A2A:
            raise ValueError(
                f"The A2A adapter was given a '{binding.protocol.value}' binding."
            )
        target = A2ARemoteTarget(
            url=binding.endpoint,
            spec_id=None if binding.endpoint else spec_id_of(binding.agent_id),
        )
        remote = await ensure_remote_agent(
            binding.agent_id,
            f"A2A worker for '{binding.capability}'",
            target,
        )
        return ResolvedWorker(
            binding=binding.model_copy(update={"endpoint": remote.url}),
            capabilities=A2A_EXTENDED_CAPABILITIES
            if _extension_of(remote.card) is not None
            else A2A_CAPABILITIES,
            endpoint=remote.url,
            # What the worker says about itself, shown and never followed.
            details=remote.describe(),
            handle=remote,
        )

    async def asked_with(self, worker: ResolvedWorker, token: str) -> ResolvedWorker:
        """
        The worker, asked with ``token`` from now on, as its card reads to it.

        A worker behind a relay that answers only for whom it is asked on
        behalf of — a team seat on AWS AgentCore, through ai-agents, which
        exchanges the bearer for a token of the agent runtime — serves its
        card to that token alone: resolved without it, it reads as serving
        none, and its delegations would name no execution. Its card is read
        again with the token, and its capabilities are what that card says.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker, from ``resolve``.
        token : str
            The bearer it is asked with.

        Returns
        -------
        ResolvedWorker
            The same worker, its handle holding the token and the card.

        Raises
        ------
        LookupError
            When the worker serves no card to the token either, in a sentence.
        """
        remote = _remote(worker)
        remote.token = token
        card = await fetch_agent_card(remote.url, token)
        if card is None:
            raise LookupError(
                f"The A2A worker at {remote.url} serves no agent card to the token it is asked with."
            )
        remote.card = card
        return ResolvedWorker(
            binding=worker.binding,
            capabilities=A2A_EXTENDED_CAPABILITIES
            if _extension_of(card) is not None
            else A2A_CAPABILITIES,
            endpoint=worker.endpoint,
            details=remote.describe(),
            handle=remote,
        )

    async def dispatch(
        self, worker: ResolvedWorker, execution: Execution, attempt: Attempt
    ) -> AsyncIterator[Observation]:
        """
        Send the objective as an A2A message and report the task it becomes.

        The caller has already assigned the execution: choosing a worker is
        a control-plane decision, not something an adapter observes. From
        here everything is observation — the endpoint has the message, the
        worker started, it is waiting on input, it produced artifacts, it
        ended — and what each of those means to the execution is decided
        where the execution lives.

        Stopping the iteration cancels the remote task rather than
        abandoning it, so a step boundary or a cancelled parent does not
        leave a worker spending on an answer nobody will read.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker, from ``resolve``.
        execution : Execution
            The execution, with its objective and context manifest.
        attempt : Attempt
            This dispatch.

        Yields
        ------
        Observation
            What the worker did, as it did it.
        """
        remote = _remote(worker)
        # One span for this dispatch, inside the tree's trace. It
        # stays current across the yields below, so the events the caller
        # records between observations land on it, and it is what puts the
        # traceparent on the relay's outgoing requests.
        with attempt_span(execution, attempt, operation=WorkerOperation.DELEGATE):
            yield capability_report(worker.capabilities)
            refused = resumed_without_the_extension(worker, attempt)
            if refused is not None:
                yield Observation.moved(
                    LifecycleEvent.FAIL, message=refused.message, error=refused
                )
                return

            queue: asyncio.Queue[Observation | None] = asyncio.Queue()
            seen = _Seen(
                extended=EXTENSION_URI in worker.capabilities.extensions,
                resumed=attempt.resumed_from is not None,
            )
            relay = asyncio.create_task(
                self._relay(remote, execution, attempt, queue, seen)
            )
            try:
                while True:
                    observation = await queue.get()
                    if observation is None:
                        break
                    yield observation
            finally:
                if not relay.done():
                    # relay_a2a_task tells the remote agent on the way out.
                    relay.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await relay

            if relay.cancelled():
                return
            failure = relay.exception()
            if failure is not None:
                # `relay_a2a_task` raises for two different reasons, and
                # only one of them means the stream itself is fine: a task
                # the worker's own stream explicitly ended 'failed',
                # 'canceled' or 'rejected' already set `seen.state` to that
                # before raising, so `_ending` below already has the real,
                # authoritative answer — reattaching would only ask the
                # worker to repeat what it already said. The other reason
                # is the stream breaking before any such ending arrived
                # (`seen.state` is still empty, 'submitted' or 'working'):
                # the task itself may not have broken at all. Check over a
                # fresh, short `tasks/get` before declaring the worker
                # unreachable — the same recovery `subscribe` already does
                # after a restart (the "no lease beyond polling" rule),
                # reused here because a dropped long-lived connection is
                # that same situation, just discovered inside the same
                # attempt instead of a later one: a worker working for minutes
                # may have its stream closed by something in between, and is
                # not unreachable for it.
                if seen.task_id and seen.state not in TERMINAL_STATES:
                    async for observation in self._reattach(
                        remote, execution, attempt, worker, seen.task_id
                    ):
                        yield observation
                    return
                for observation in self._ending(seen, str(failure)):
                    yield observation
                return

            answer = str(relay.result() or "")
            # The whole body travels with the observation, for the durable
            # worker to write to the platform; the record keeps a
            # summary and the body's hash.
            for artifact, body in await self._artifacts(
                remote, execution, attempt, seen, answer
            ):
                yield Observation.produced(artifact, data={"text": body})
            yield Observation.moved(
                LifecycleEvent.COMPLETE,
                message=seen.state or "completed",
                protocol_task_id=seen.task_id,
                # The agent session a team seat worked in, on the
                # completed status as on any other ending: kept on the run
                # and handed the seat's next task (MH-P05).
                session_id=session_of_meta(seen.metadata),
                # What the worker says the task spent, on its final status.
                usage=spent_of(seen.metadata),
            )
            yield Observation.acknowledged(
                AcknowledgementKind.COMPLETED,
                message="The A2A task ended and its artifacts are registered.",
                protocol_task_id=seen.task_id,
            )

    async def subscribe(
        self, worker: ResolvedWorker, execution: Execution, attempt: Attempt
    ) -> AsyncIterator[Observation]:
        """
        Re-attach to a task already dispatched, by polling ``tasks/get``.

        This is the whole of the "no lease beyond polling" rule, and the
        recovery path of conformance scenario 4. The first poll reports
        where the task stands as progress rather than as a state change: an
        execution that was running before the disconnect is still running,
        and saying so again would be an adapter inventing a transition. Only
        a change since then, and the ending, are reported as moves.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker, resolved again.
        execution : Execution
            The execution.
        attempt : Attempt
            The attempt, carrying the A2A task id to re-attach to.

        Yields
        ------
        Observation
            Where the task stands, and what it does next.
        """
        remote = _remote(worker)
        # The re-attach is part of the same attempt, so it goes under the
        # same span: restoring the execution's traceparent is what rejoins
        # the tree's trace after the step that dispatched it has gone.
        with attempt_span(execution, attempt, operation=WorkerOperation.SUBSCRIBE):
            task_id = attempt.protocol_task_id
            if not task_id:
                yield Observation.failed(
                    OrchestrationError(
                        code=ErrorCode.NOT_FOUND,
                        message=(
                            "This attempt has no A2A task id, so there is nothing to "
                            "re-attach to; it never reached the worker."
                        ),
                        retryable=True,
                        source="adapter:a2a",
                    )
                )
                return
            async for observation in self._reattach(
                remote, execution, attempt, worker, task_id
            ):
                yield observation

    async def _reattach(
        self,
        remote: A2ARemoteAgent,
        execution: Execution,
        attempt: Attempt,
        worker: ResolvedWorker,
        task_id: str,
    ) -> AsyncIterator[Observation]:
        """
        Poll ``tasks/get`` until the task ends, reporting what changed.

        The shared core of two callers that both mean "the stream watching
        this task is gone, not necessarily the task": `subscribe`,
        reattaching after a restart, and `dispatch`'s own recovery when its
        *own* streaming connection drops mid-task. Declaring the worker
        unreachable on a broken stream without checking first turns a
        connection hiccup into a fabricated task failure — this is
        the "no lease beyond polling" rule either way.

        The first poll reports where the task stands as progress rather
        than as a state change: a task that was running before the stream
        broke is still running, and saying so again would be this method
        inventing a transition. Only a change since then, and the ending,
        are reported as moves.

        Parameters
        ----------
        remote : A2ARemoteAgent
            The worker.
        execution : Execution
            The execution.
        attempt : Attempt
            The attempt.
        worker : ResolvedWorker
            The worker, for its capabilities (whether it speaks the
            extension, which changes how its ending is read).
        task_id : str
            The A2A task to poll.

        Yields
        ------
        Observation
            Where the task stands, and what it does next.
        """
        seen = _Seen(task_id=task_id)
        first = True
        while True:
            task = await self._get_task(remote, task_id)
            if task is None:
                yield Observation.failed(
                    OrchestrationError(
                        code=ErrorCode.WORKER_UNREACHABLE,
                        message=f"The worker did not answer for task '{task_id}'.",
                        retryable=True,
                        source="adapter:a2a",
                    )
                )
                return
            status = task.get("status") or {}
            state = str(status.get("state") or "")
            if state in TERMINAL_STATES:
                for artifact, body in _task_artifacts(task, execution, attempt):
                    yield Observation.produced(artifact, data={"text": body})
                # The final status message says why it ended: the budget
                # that stopped it, or the checkpoint it paused at.
                message = status.get("message")
                metadata = (
                    message.get("metadata") if isinstance(message, Mapping) else None
                )
                ended = _Seen(
                    task_id=task_id,
                    state=state,
                    metadata=dict(metadata) if isinstance(metadata, Mapping) else None,
                    extended=EXTENSION_URI in worker.capabilities.extensions,
                )
                for observation in self._ending(ended, None):
                    yield observation
                return
            if first:
                yield Observation.progress(
                    f"Re-attached to A2A task '{task_id}', which is '{state}'.",
                    protocol_task_id=task_id,
                )
            elif state != seen.state:
                observed = A2A_OBSERVED.get(state)
                yield (
                    Observation.moved(observed, message=state, protocol_task_id=task_id)
                    if observed
                    else Observation.progress(
                        f"A2A task '{task_id}' is '{state}'.",
                        protocol_task_id=task_id,
                    )
                )
            seen.state, first = state, False
            asked = (
                approval_request_of(status.get("message"))
                if state == "input-required" and self._approvals is not None
                else None
            )
            if asked is not None:
                # Re-attached to a task waiting on an approval: filed and
                # answered as the dispatch would have (the responder is keyed
                # on the call, so nobody is asked twice).
                option = await self._answer(asked) or refusing_option(asked)
                await self._send_answer(remote, task, option)
                continue
            await asyncio.sleep(self._poll_interval_seconds)

    async def cancel(
        self,
        worker: ResolvedWorker,
        execution: Execution,
        attempt: Attempt,
        *,
        reason: str | None = None,
    ) -> OperationOutcome:
        """
        Stop the task, both ways a worker of ours can be asked.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker.
        execution : Execution
            The execution being cancelled.
        attempt : Attempt
            The attempt whose task is to stop.
        reason : str | None
            Why, for the record; A2A carries no reason on a cancellation.

        Returns
        -------
        OperationOutcome
            What was asked of the worker.
        """
        task_id = attempt.protocol_task_id
        if not task_id:
            return Performed(
                operation=WorkerOperation.CANCEL,
                detail="There is no A2A task to cancel; nothing reached the worker.",
            )
        await cancel_remote_task(_remote(worker), task_id)
        return Performed(
            operation=WorkerOperation.CANCEL,
            detail=f"Asked the worker to stop task '{task_id}'."
            + (f" Reason: {reason}" if reason else ""),
        )

    async def steer(
        self,
        worker: ResolvedWorker,
        execution: Execution,
        attempt: Attempt,
        *,
        instructions: str,
        references: Sequence[ContextReference] = (),
    ) -> OperationOutcome:
        """
        Steer the running task through the route the worker's card names.

        The worker adds the instructions to its model's next request, within
        the task. A plain A2A worker has no such route, and is refused.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker.
        execution : Execution
            The execution being steered.
        attempt : Attempt
            The attempt whose task takes the instructions.
        instructions : str
            What to add.
        references : Sequence[ContextReference]
            Context to add with it, named rather than resolved.

        Returns
        -------
        OperationOutcome
            What the worker answered, or why it could not be asked.
        """
        refused = worker.capabilities.refusal(WorkerOperation.STEER) or _untasked(
            WorkerOperation.STEER, attempt
        )
        if refused is not None:
            return refused
        lines = [instructions]
        if references:
            lines += ["", "Further context references:"]
            lines += [f"- {reference.uri}" for reference in references]
        return await self._ask(
            worker,
            WorkerOperation.STEER,
            {"task_id": attempt.protocol_task_id, "instructions": "\n".join(lines)},
        )

    async def pause(
        self,
        worker: ResolvedWorker,
        execution: Execution,
        attempt: Attempt,
        *,
        reason: str | None = None,
    ) -> OperationOutcome:
        """
        Ask the running task to pause, through the route the worker's card names.

        What this answers is only that the worker was asked. The pause itself
        arrives on the stream of the dispatch watching the task: it ends
        ``canceled``, naming the checkpoint it kept, and ``_ending`` reads
        that as the execution pausing.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker.
        execution : Execution
            The execution being paused.
        attempt : Attempt
            The attempt whose task is to pause.
        reason : str | None
            Why, for the record; the route carries none.

        Returns
        -------
        OperationOutcome
            What the worker answered, or why it could not be asked.
        """
        refused = worker.capabilities.refusal(WorkerOperation.PAUSE) or _untasked(
            WorkerOperation.PAUSE, attempt
        )
        if refused is not None:
            return refused
        return await self._ask(
            worker, WorkerOperation.PAUSE, {"task_id": attempt.protocol_task_id}
        )

    async def resume(
        self,
        worker: ResolvedWorker,
        execution: Execution,
        attempt: Attempt,
        *,
        checkpoint_id: str | None = None,
    ) -> OperationOutcome:
        """
        Say how the execution resumes: a new task whose delegation names the checkpoint.

        Nothing is sent here: A2A restarts no task that ended, so the next
        attempt is dispatched as a new task in the same context, and the
        worker starts it from the checkpoint's conversation.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker.
        execution : Execution
            The execution being resumed.
        attempt : Attempt
            The attempt that paused.
        checkpoint_id : str | None
            The checkpoint to resume from.

        Returns
        -------
        OperationOutcome
            How it resumes, or why it cannot.
        """
        return resume_in_a_new_attempt(
            worker, checkpoint_id, next_attempt="a new A2A task"
        )

    # -- Working parts. ------------------------------------------------------

    async def _ask(
        self,
        worker: ResolvedWorker,
        operation: WorkerOperation,
        body: Mapping[str, Any],
    ) -> OperationOutcome:
        """
        Post one request of the orchestration extension, and say what the worker answered.

        Parameters
        ----------
        worker : ResolvedWorker
            The worker, whose card names the route.
        operation : WorkerOperation
            The operation, which is the name of its route in the card.
        body : Mapping[str, Any]
            What the route is posted.

        Returns
        -------
        OperationOutcome
            What the worker answered, or a refusal when its card names no
            usable route.
        """
        route = _extension_route(worker, operation.value)
        if route is None:
            return Unsupported(
                operation=operation,
                protocol=AgentProtocol.A2A,
                reason=(
                    "the worker declares the orchestration extension and its card "
                    f"names no '{operation.value}' route on its own origin"
                ),
            )
        answer = await self._post_extension(_remote(worker), route, body)
        said = str(answer.get("message") or "")
        if answer.get("success") is True:
            return Performed(operation=operation, detail=said or None)
        return Performed(
            operation=operation,
            detail=f"The worker did not take the {operation.value}"
            + (f": {said}" if said else "."),
        )

    async def _post_extension(
        self, remote: A2ARemoteAgent, route: str, body: Mapping[str, Any]
    ) -> dict[str, Any]:
        """
        Post to one route of the orchestration extension on the worker.

        Parameters
        ----------
        remote : A2ARemoteAgent
            The worker, whose token the request carries.
        route : str
            The route, already on the worker's own origin.
        body : Mapping[str, Any]
            The request.

        Returns
        -------
        dict[str, Any]
            The worker's answer.
        """
        import httpx

        headers = {"Authorization": f"Bearer {remote.token}"} if remote.token else {}
        async with httpx.AsyncClient(headers=headers, timeout=30.0) as http:
            response = await http.post(route, json=dict(body))
            response.raise_for_status()
            answer = response.json()
        return answer if isinstance(answer, dict) else {}

    async def _relay(
        self,
        remote: A2ARemoteAgent,
        execution: Execution,
        attempt: Attempt,
        queue: "asyncio.Queue[Observation | None]",
        seen: _Seen,
    ) -> str:
        """
        Run the shared relay, turning its phases into observations.

        Parameters
        ----------
        remote : A2ARemoteAgent
            The worker.
        execution : Execution
            The execution being dispatched.
        attempt : Attempt
            This dispatch, which names the checkpoint when it resumes.
        queue : asyncio.Queue[Observation | None]
            Where observations go; ``None`` ends the stream.
        seen : _Seen
            What has been observed, read after the relay returns.

        Returns
        -------
        str
            The worker's answer.
        """

        def emit(phase: str, **payload: Any) -> None:
            """
            Republish one step of the remote run, twice over.

            Parameters
            ----------
            phase : str
                The subagent phase the relay is reporting.
            **payload : Any
                What it is reporting.
            """
            if self._emit is not None:
                # The parent's transcript keeps the events it already had.
                self._emit(phase, **payload)
            for observation in _observe(phase, payload, seen):
                queue.put_nowait(observation)

        try:
            return await relay_a2a_task(
                remote,
                objective_prompt(execution, attempt),
                # One tree, one A2A context: the mapping table maps context
                # references onto A2A, and the root is what groups a tree —
                # unless the worker is reached on one session (a seat on AWS
                # AgentCore), whose context is that session.
                context_id=a2a_context_of(execution, remote.url),
                emit=emit,
                # The model budget the worker's run is held to, the
                # execution's token it reaches Datalayer with, and, to
                # a worker speaking the extension, the execution and the
                # checkpoint this attempt resumes from.
                metadata=delegation_meta(
                    execution,
                    credential=self._credential,
                    extended=seen.extended,
                    resumed_from=attempt.resumed_from,
                    account_uid=self._account_uid,
                ),
                # An approval the task waits on is the control plane's to
                # file and answer.
                **({"on_input": self._answer} if self._approvals is not None else {}),
            )
        finally:
            queue.put_nowait(None)

    async def _answer(self, asked: Mapping[str, Any]) -> str | None:
        """
        The option a person chose for an approval the worker's task waits on.

        The worker's ``approvalRequest`` is said as a permission request
        (``toolCall {toolCallId, title, kind, rawInput}``, ``options``), the
        shape the control plane's responder files for ACP workers too.

        Parameters
        ----------
        asked : Mapping[str, Any]
            The ``datalayer.approvalRequest`` of the ``input-required`` status.

        Returns
        -------
        str | None
            The option chosen, ``None`` for none (a refusal).
        """
        return await self._approvals(permission_request_of(asked))

    def _ending(self, seen: _Seen, detail: str | None) -> list[Observation]:
        """
        Read the end of a task: which lifecycle event, and which failure.

        A worker speaking the orchestration extension that ends a task
        ``canceled`` and names the checkpoint it kept has paused: the
        execution pauses, and the milestone names the checkpoint a resume
        will name.

        Parameters
        ----------
        seen : _Seen
            What the stream last said.
        detail : str | None
            What the relay said when it refused to return an answer.

        Returns
        -------
        list[Observation]
            The terminal move, with the error when there is one; or the pause
            and the checkpoint it kept. The move carries what the worker says
            the task spent, when it says so.
        """
        state = seen.state or ""
        spent = spent_of(seen.metadata)
        # The agent session a team seat worked in: the attempt's
        # session, which the control plane keeps on the run and hands the
        # seat's next task (MH-P05).
        session = session_of_meta(seen.metadata)
        checkpoint_id = (
            paused_at(seen.metadata) if seen.extended and state == "canceled" else None
        )
        if checkpoint_id is not None:
            return [
                Observation.moved(
                    LifecycleEvent.PAUSE,
                    message=f"Paused at checkpoint '{checkpoint_id}'.",
                    protocol_task_id=seen.task_id,
                    session_id=session,
                    usage=spent,
                ),
                Observation.acknowledged(
                    AcknowledgementKind.CHECKPOINTED,
                    message="The worker kept its conversation as it paused.",
                    protocol_task_id=seen.task_id,
                    checkpoint_id=checkpoint_id,
                ),
            ]
        refused = (
            budget_refusal(seen.metadata, source="adapter:a2a")
            if state == "failed"
            else None
        )
        if refused is not None:
            # Stopped by the model budget the delegation set: not a worker
            # that broke, and nothing another attempt could spend.
            return [
                Observation.moved(
                    LifecycleEvent.FAIL,
                    message=refused.message,
                    error=refused,
                    protocol_task_id=seen.task_id,
                    session_id=session,
                    usage=spent,
                )
            ]
        event, code, retryable = A2A_ENDINGS.get(
            state, (LifecycleEvent.FAIL, ErrorCode.WORKER_UNREACHABLE, True)
        )
        error = (
            OrchestrationError(
                code=code,
                message=detail or f"The A2A task ended '{state or 'unknown'}'.",
                retryable=retryable,
                source="adapter:a2a",
            )
            if code is not None
            else None
        )
        return [
            Observation.moved(
                event,
                message=detail or state or None,
                error=error,
                protocol_task_id=seen.task_id,
                session_id=session,
                usage=spent,
            )
        ]

    async def _artifacts(
        self,
        remote: A2ARemoteAgent,
        execution: Execution,
        attempt: Attempt,
        seen: _Seen,
        answer: str,
    ) -> list[tuple[Artifact, str]]:
        """
        The task's A2A artifacts, or the answer it streamed instead.

        A worker that registered artifacts has them read back with their own
        names and identifiers, so the canonical artifact is the worker's
        artifact rather than a rendering of it. A worker that only streamed
        an answer has that answer registered — which is not a lesser version
        of the same thing but a different observation, and it is recorded as
        what it is.

        Parameters
        ----------
        remote : A2ARemoteAgent
            The worker.
        execution : Execution
            The execution.
        attempt : Attempt
            The attempt that produced them.
        seen : _Seen
            What the stream said, including the task id.
        answer : str
            What the relay returned.

        Returns
        -------
        list[tuple[Artifact, str]]
            The artifacts to register, each with its body.
        """
        task = await self._get_task(remote, seen.task_id) if seen.task_id else None
        artifacts = _task_artifacts(task or {}, execution, attempt)
        if artifacts:
            return artifacts
        return [(answer_artifact(execution, attempt, answer), answer)] if answer else []

    async def _send_answer(
        self, remote: A2ARemoteAgent, task: Mapping[str, Any], option: str | None
    ) -> None:
        """
        Answer a waiting task with the option chosen, over ``message/send`` naming it.

        Parameters
        ----------
        remote : A2ARemoteAgent
            The worker.
        task : Mapping[str, Any]
            The task waiting on the approval.
        option : str | None
            The option chosen; ``None`` answers *no*.
        """
        import httpx
        from fasta2a.client import A2AClient
        from fasta2a.schema import Message, Part

        answer = Message(
            role="user",
            parts=[Part(text=option or "no")],
            message_id=str(uuid.uuid4()),
            context_id=str(task.get("context_id") or ""),
            task_id=str(task.get("id") or ""),
        )
        if option:
            answer["metadata"] = {"datalayer": {"approval": {"optionId": option}}}
        headers = {"Authorization": f"Bearer {remote.token}"} if remote.token else {}
        async with httpx.AsyncClient(
            base_url=remote.url, headers=headers, timeout=30.0
        ) as http:
            await A2AClient(agent=remote.url, http_client=http).send_message(answer)

    async def _get_task(
        self, remote: A2ARemoteAgent, task_id: str | None
    ) -> dict[str, Any] | None:
        """
        Ask the worker where a task stands, over standard ``tasks/get``.

        Parameters
        ----------
        remote : A2ARemoteAgent
            The worker.
        task_id : str | None
            The task to ask about.

        Returns
        -------
        dict[str, Any] | None
            The task, or ``None`` when the worker did not answer with one.
        """
        if not task_id:
            return None
        import httpx
        from fasta2a.client import A2AClient

        headers = {"Authorization": f"Bearer {remote.token}"} if remote.token else {}
        try:
            async with httpx.AsyncClient(
                base_url=remote.url, headers=headers, timeout=30.0
            ) as http:
                # `agent`, not `base_url` — see subagents/a2a.py's note on
                # the same rename. Caught here by the surrounding try, so
                # only a broken re-attach was masked, silently, as an
                # unreachable worker.
                response = await A2AClient(agent=remote.url, http_client=http).get_task(
                    task_id
                )
        except Exception:  # noqa: BLE001 - an unreachable worker is an observation
            logger.debug("tasks/get failed for %s", task_id, exc_info=True)
            return None
        result = response.get("result") if isinstance(response, dict) else None
        return result if isinstance(result, dict) else None


def permission_request_of(asked: Mapping[str, Any]) -> dict[str, Any]:
    """
    An A2A ``approvalRequest`` as a permission request: what a responder reads.

    Parameters
    ----------
    asked : Mapping[str, Any]
        ``{toolCall: {id, title, kind, sentence, …the call's input}, options, expiresAt}``.

    Returns
    -------
    dict[str, Any]
        ``{toolCall: {toolCallId, title, kind, rawInput}, options, expiresAt}``.
    """
    call = dict(asked.get("toolCall") or {})
    raw = {
        key: value for key, value in call.items() if key not in ("id", "title", "kind")
    }
    return {
        "toolCall": {
            "toolCallId": str(call.get("id") or ""),
            "title": str(call.get("title") or ""),
            "kind": str(call.get("kind") or "other"),
            "rawInput": raw,
        },
        "options": [dict(o) for o in asked.get("options") or [] if isinstance(o, dict)],
        "expiresAt": asked.get("expiresAt"),
    }


def _extension_of(card: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """
    The Datalayer orchestration extension an agent card declares, when it does.

    Parameters
    ----------
    card : Mapping[str, Any] | None
        The worker's agent card, or ``None`` when it serves none.

    Returns
    -------
    Mapping[str, Any] | None
        The extension's entry under ``capabilities.extensions``.
    """
    capabilities = card.get("capabilities") if isinstance(card, Mapping) else None
    extensions = (
        capabilities.get("extensions") if isinstance(capabilities, Mapping) else None
    )
    for extension in extensions if isinstance(extensions, list) else []:
        if isinstance(extension, Mapping) and extension.get("uri") == EXTENSION_URI:
            return extension
    return None


def _extension_route(worker: ResolvedWorker, name: str) -> str | None:
    """
    Where the worker's card says an operation of the extension is asked.

    The card comes from the worker, so what it names is not followed to
    anywhere else: only a path is taken, and it is joined to the
    origin the worker was resolved at, so the token the request carries
    never goes to a host a card chose.

    Parameters
    ----------
    worker : ResolvedWorker
        The worker, with the card it was resolved with.
    name : str
        The operation, as the extension's params name its route.

    Returns
    -------
    str | None
        The route on the worker's origin, or ``None`` when the card names
        none that is a path.
    """
    remote = _remote(worker)
    extension = _extension_of(remote.card)
    params = extension.get("params") if extension is not None else None
    path = params.get(name) if isinstance(params, Mapping) else None
    if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
        return None
    origin = urlsplit(remote.url)
    return f"{origin.scheme}://{origin.netloc}{path}"


def _untasked(operation: WorkerOperation, attempt: Attempt) -> Unsupported | None:
    """
    The refusal for asking a task of an attempt that has none yet.

    Parameters
    ----------
    operation : WorkerOperation
        What was asked.
    attempt : Attempt
        The attempt it was asked of.

    Returns
    -------
    Unsupported | None
        The refusal, or ``None`` when the attempt has its task.
    """
    if attempt.protocol_task_id:
        return None
    return Unsupported(
        operation=operation,
        protocol=AgentProtocol.A2A,
        reason=(
            f"this attempt has no A2A task yet, and a {operation.value} is asked "
            "of a task"
        ),
    )


def _remote(worker: ResolvedWorker) -> A2ARemoteAgent:
    """
    The A2A handle on a resolved worker, or a refusal to guess.

    Parameters
    ----------
    worker : ResolvedWorker
        The worker as resolved.

    Returns
    -------
    A2ARemoteAgent
        The handle.

    Raises
    ------
    ValueError
        When the worker was not resolved by this adapter.
    """
    if not isinstance(worker.handle, A2ARemoteAgent):
        raise ValueError(
            "This worker was not resolved by the A2A adapter; resolve it again "
            "rather than reusing a handle from another step."
        )
    return worker.handle


def _observe(phase: str, payload: Mapping[str, Any], seen: _Seen) -> list[Observation]:
    """
    Turn one relayed subagent phase into observations, or into none.

    Parameters
    ----------
    phase : str
        The phase the relay reported.
    payload : Mapping[str, Any]
        What it reported.
    seen : _Seen
        What has been observed so far, which decides what is new.

    Returns
    -------
    list[Observation]
        What is worth reporting, which is often nothing: the stream repeats
        a state many times and only a change means anything.
    """
    if phase != "status":
        message = {
            "text": str(payload.get("text") or ""),
            "tool_call": f"Calling '{payload.get('toolName') or ''}'.",
            "tool_result": f"'{payload.get('toolName') or ''}' answered.",
        }.get(phase, f"The worker reported '{phase}'.")
        return [
            Observation.progress(
                message or None,
                data={"phase": phase, **payload},
                protocol_task_id=seen.task_id,
            )
        ]

    task_id = payload.get("taskId") or seen.task_id
    state = str(payload.get("state") or "")
    seen.task_id = task_id
    observations: list[Observation] = []
    if not seen.acknowledged:
        # The first status of any kind is the endpoint saying it has the
        # message. That is 'received', and on standard A2A it is the only
        # acknowledgement there is.
        seen.acknowledged = True
        observations.append(
            Observation.acknowledged(
                AcknowledgementKind.RECEIVED,
                message=f"The A2A endpoint has the task, in state '{state}'.",
                protocol_task_id=task_id,
            )
        )
    if state == seen.state:
        return observations
    seen.state = state
    if state in TERMINAL_STATES:
        # Read after the stream ends, where the reason is known too.
        if isinstance(payload.get("metadata"), Mapping):
            seen.metadata = dict(payload["metadata"])
        return observations
    observed = A2A_OBSERVED.get(state)
    if observed is None:
        observations.append(
            Observation.progress(
                f"The A2A task is '{state}'.", protocol_task_id=task_id
            )
        )
        return observations
    starting = observed is LifecycleEvent.START
    if starting and seen.resumed:
        # The attempt resumes from a checkpoint: the worker working is the
        # paused execution resuming, once.
        observed, seen.resumed = LifecycleEvent.RESUME, False
    observations.append(
        Observation.moved(observed, message=state, protocol_task_id=task_id)
    )
    if starting:
        # Started is a milestone as well as a move, and the move goes first:
        # an acknowledgement never lands on an execution the lifecycle has
        # not yet let start.
        observations.append(
            Observation.acknowledged(
                AcknowledgementKind.STARTED,
                message=f"The worker is running task '{task_id}'.",
                protocol_task_id=task_id,
            )
        )
    return observations


def _notebook_part(raw: Mapping[str, Any]) -> str | None:
    """
    The notebook an A2A artifact carries, as JSON text, when it carries one.

    In a file part under the notebook media type with its bytes inline, or in
    a data part that is an nbformat document itself.

    Parameters
    ----------
    raw : Mapping[str, Any]
        The A2A artifact.

    Returns
    -------
    str | None
        The notebook's JSON, or ``None``.
    """
    import base64
    import json

    from agent_runtimes.orchestration.documents import NOTEBOOK_MEDIA_TYPE, notebook_of

    for part in raw.get("parts") or []:
        if not isinstance(part, dict):
            continue
        file = part.get("file")
        if (
            isinstance(file, dict)
            and (file.get("mimeType") or file.get("mime_type")) == NOTEBOOK_MEDIA_TYPE
            and file.get("bytes")
        ):
            try:
                text = base64.b64decode(str(file["bytes"])).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                return None
            return text if notebook_of(text) is not None else None
        data = part.get("data")
        if isinstance(data, dict) and notebook_of(json.dumps(data)) is not None:
            return json.dumps(data)
    return None


def _claimed_provenance(raw: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The ``artifactProvenance`` a worker put on an artifact's metadata, when it did."""
    meta = raw.get("metadata")
    ours = meta.get("datalayer") if isinstance(meta, Mapping) else None
    claimed = ours.get("artifactProvenance") if isinstance(ours, Mapping) else None
    return claimed if isinstance(claimed, Mapping) else None


def _task_artifacts(
    task: Mapping[str, Any], execution: Execution, attempt: Attempt
) -> list[tuple[Artifact, str]]:
    """
    The A2A artifacts of a task, as canonical artifacts with provenance.

    Each comes with its body, which the observation carries for the durable
    worker to write to the platform: the notebook, when a part is
    one, and the artifact's text otherwise. The record keeps a summary and
    the body's hash.

    Parameters
    ----------
    task : Mapping[str, Any]
        The task as the worker returned it.
    execution : Execution
        The execution.
    attempt : Attempt
        The attempt that produced them.

    Returns
    -------
    list[tuple[Artifact, str]]
        One canonical artifact per A2A artifact, with its body.
    """
    from agent_runtimes.orchestration.documents import NOTEBOOK_MEDIA_TYPE, notebook_of

    registered: list[tuple[Artifact, str]] = []
    for raw in task.get("artifacts") or []:
        if not isinstance(raw, dict):
            continue
        notebook = _notebook_part(raw)
        # The same reader the relay uses, so an artifact says the same thing
        # whether it arrived on the stream or from tasks/get.
        text = notebook if notebook is not None else _artifact_text(raw)
        body = text.encode("utf-8")
        digest = f"sha256:{hashlib.sha256(body).hexdigest()}"
        if notebook is not None:
            cells = len((notebook_of(notebook) or {}).get("cells") or [])
            summary = f"A notebook of {cells} cells"
        else:
            summary = cut(text, 200, "…")
        # What the worker claims of it (the extension's `artifactProvenance`):
        # the hash is computed here from the body received, and
        # a claim that differs is said rather than taken.
        claimed = _claimed_provenance(raw)
        if claimed and claimed.get("contentHash") not in (None, digest):
            summary = (
                f"{summary} (the worker's content hash {claimed['contentHash']} "
                f"differs from the body's {digest})"
            )
        # The part's own media type, when it says one: a harness's diff is
        # `text/x-diff`, named by its path.
        media_type = next(
            (
                str(part["media_type"])
                for part in raw.get("parts") or []
                if isinstance(part, dict) and part.get("media_type") and "text" in part
            ),
            "text/plain",
        )
        registered.append(
            (
                Artifact(
                    artifact_id=str(
                        raw.get("artifactId")
                        or raw.get("artifact_id")
                        or f"art_{uuid.uuid4().hex}"
                    ),
                    type=ArtifactType.NOTEBOOK
                    if notebook is not None
                    else ArtifactType.FILE,
                    name=str(raw.get("name") or "artifact"),
                    media_type=NOTEBOOK_MEDIA_TYPE
                    if notebook is not None
                    else media_type,
                    size_bytes=len(body),
                    provenance=[
                        ArtifactProvenance(
                            execution_id=execution.execution_id,
                            attempt_id=attempt.attempt_id,
                            agent_id=attempt.agent_id,
                            produced_at=now(),
                            source_references=[
                                reference.uri
                                for reference in execution.context.references
                            ],
                            content_hash=digest,
                            trace_id=trace_id_of(execution.trace.traceparent),
                        )
                    ],
                    summary=summary,
                ),
                text,
            )
        )
    return registered
