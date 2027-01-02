# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Local tool approval endpoints served by agent-runtimes.

These endpoints support the sync approval flow without requiring an external
ai-agents approval backend.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, WebSocket
from pydantic import BaseModel, Field

from agent_runtimes.guardrails.approved_calls import digest_of, is_for
from agent_runtimes.streams.pubsub import (
    publish_stream_event,
    stream_loop,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tool-approvals", tags=["tool-approvals"])
ws_router = APIRouter(
    prefix="/api/ai-agents/v1",
    tags=["tool-approvals"],
)


async def _decide_approval_via_ws(
    approval_id: str,
    approved: bool,
    note: str | None = None,
    tool_call_id: str | None = None,
) -> ToolApprovalRecord:
    resolved_approval_id = _resolve_local_approval_id(approval_id, tool_call_id)
    await _refuse_every_visitors(resolved_approval_id)
    return await _update_approval(
        resolved_approval_id,
        status="approved" if approved else "rejected",
        note=note,
    )


async def _delete_approval_via_ws(approval_id: str) -> ToolApprovalRecord:
    resolved_approval_id = _resolve_local_approval_id(approval_id)
    await _refuse_every_visitors(resolved_approval_id)
    return await _delete_approval(resolved_approval_id)


async def _refuse_every_visitors(approval_id: str) -> None:
    """Refuse a decision on an approval of an agent that serves a deployment, over this stream.

    Anybody reaches the runtime's monitoring stream; the person decides at
    ai-agents, whose decision reaches the run (`serves_a_deployment`).
    """
    from agent_runtimes.agents.principal import EVERY_VISITORS, serves_a_deployment

    record = await _get_approval(approval_id)
    if serves_a_deployment(record.agent_id):
        raise HTTPException(
            status_code=403, detail=EVERY_VISITORS.format(agent=record.agent_id)
        )


class ToolApprovalCreateRequest(BaseModel):
    """Payload to create a pending tool approval request."""

    agent_id: str = Field(default="default")
    runtime_name: str = Field(default="")
    tool_name: str
    tool_args: dict[str, Any] = Field(default_factory=dict)
    tool_call_id: str | None = None
    #: The digest of the call's whole arguments, when `tool_args` holds what is
    #: shown of them; empty, `tool_args` holds them whole.
    arguments_digest: str = ""


class ToolApprovalDecisionRequest(BaseModel):
    """Payload to approve or reject a pending request."""

    note: str | None = None


class ToolApprovalRecord(BaseModel):
    """Stored approval record."""

    uid: str
    agent_id: str
    runtime_name: str = ""
    tool_name: str
    tool_args: dict[str, Any] = Field(default_factory=dict)
    tool_call_id: str | None = None
    status: str = "pending"
    note: str | None = None
    execution_started_at: str | None = None
    execution_tool_call_id: str | None = None
    consumed_at: str | None = None
    execution_status: str | None = None
    execution_ref: str | None = None
    created_at: str
    updated_at: str
    #: The digest of the call's whole arguments (`digest`): this runtime's, never sent.
    arguments_digest: str = Field(default="", exclude=True)
    #: When it was answered, whatever became of it since: this runtime's, never sent.
    decided_at: str | None = Field(default=None, exclude=True)

    @property
    def answered_at(self) -> str:
        """When it was answered: what its time is counted from."""
        return self.decided_at or self.updated_at

    @property
    def digest(self) -> str:
        """What the approval is bound to: the digest of the call's whole arguments."""
        return self.arguments_digest or digest_of(self.tool_args)


_APPROVALS: dict[str, ToolApprovalRecord] = {}
_APPROVALS_LOCK = asyncio.Lock()

# ─── Remote approval ID registry ─────────────────────────────────────────────
# Maps local approval_id → (remote_approval_id, user_jwt_token) so that a
# decision received via the runtime-local WS can be relayed to the
# datalayer-ai-agents backend's WS and become visible in the main UI.

_REMOTE_APPROVAL_REGISTRY: dict[str, tuple[str, str]] = {}

# Per-approval JWT credentials used to (a) lazily forward the approval to
# ai-agents at decision time if the initial forward failed or was skipped
# and (b) relay the decision so observers on the datalayer-ai-agents WS
# (SaaS UI, other participants) always see the outcome, regardless of
# which surface made the decision.
_APPROVAL_CREDENTIALS: dict[str, str] = {}

# The filing of each approval at ai-agents, under way or done: a decision made
# on this runtime before it ends waits for it, rather than filing it again.
_FILINGS: dict[str, "asyncio.Task[str | None]"] = {}
_FILINGS_REMEMBERED = 256

#: How long a decision sent to ai-agents waits for its answer, in seconds.
RELAY_ANSWER_SECONDS = 5.0

# Each call a policy deferred that was filed at ai-agents, by its id there:
# the token it was filed with, the store the waiting call reads, and its id
# in that store.
_DEFERRALS_FILED: dict[str, tuple[str, Any, str]] = {}


def _record_sort_timestamp(record: "ToolApprovalRecord") -> str:
    return record.updated_at or record.created_at or ""


def _resolve_local_approval_id(
    approval_id: str,
    tool_call_id: str | None = None,
) -> str:
    """Resolve a decision/delete id to the local approval id.

    The frontend may send either the local runtime approval id or the
    ai-agents remote id (when approval state is sourced from ai-agents WS).
    """
    if approval_id in _APPROVALS:
        return approval_id
    for local_id, entry in _REMOTE_APPROVAL_REGISTRY.items():
        remote_id = entry[0]
        if remote_id == approval_id:
            return local_id
    if tool_call_id:
        matches = [
            (local_id, record)
            for local_id, record in _APPROVALS.items()
            if record.tool_call_id == tool_call_id and record.status != "deleted"
        ]
        if matches:
            matches.sort(key=lambda item: _record_sort_timestamp(item[1]), reverse=True)
            for local_id, record in matches:
                if record.status == "pending":
                    return local_id
            return matches[0][0]
    return approval_id


def _looks_like_uuid(value: str) -> bool:
    """Best-effort check for local runtime approval ids.

    Runtime-local records created by this module use UUID4 strings, while
    ai-agents records are typically ULID-like ids. This helps choose between
    lazy-forwarding and direct relay when no explicit remote mapping exists.
    """
    if not isinstance(value, str) or not value:
        return False
    try:
        UUID(value)
        return True
    except Exception:
        return False


def register_remote_approval_mapping(
    local_id: str,
    remote_id: str,
    user_jwt_token: str,
) -> None:
    """Associate a local approval record with its counterpart on ai-agents."""
    _REMOTE_APPROVAL_REGISTRY[local_id] = (remote_id, user_jwt_token)
    # Populate the reverse map used by the persistent ai-agents listener so
    # that decisions from other participants are mirrored locally.
    from agent_runtimes.routes.tool_approvals_listener import (
        register_remote_to_local,
    )

    register_remote_to_local(remote_id, local_id)


def remove_remote_approval_mapping(local_id: str) -> None:
    """Remove the remote mapping for a local approval (cleanup after decision)."""
    entry = _REMOTE_APPROVAL_REGISTRY.pop(local_id, None)
    if entry is not None:
        remote_id, _ = entry
        from agent_runtimes.routes.tool_approvals_listener import (
            unregister_remote_to_local,
        )

        unregister_remote_to_local(remote_id)


def register_approval_credentials(local_id: str, user_jwt_token: str) -> None:
    """Remember the JWT used to create an approval so we can always relay
    the eventual decision to ai-agents (and lazily forward the approval if
    the initial POST failed).

    Also starts a persistent ai-agents listener for this JWT so decisions
    from any participant (e.g. the SaaS UI) are mirrored locally.
    """
    if not user_jwt_token:
        return
    _APPROVAL_CREDENTIALS[local_id] = user_jwt_token
    # Start the persistent listener (no-op if one is already running for
    # this JWT). Fire-and-forget: we don't want to block creation.
    try:
        from agent_runtimes.routes.tool_approvals_listener import (
            ensure_listener,
        )

        asyncio.create_task(ensure_listener(user_jwt_token))
    except RuntimeError:
        # No running loop (unlikely in FastAPI context) — skip.
        logger.debug("[tool-approval] No running loop; skipping listener start")


def remove_approval_credentials(local_id: str) -> None:
    jwt = _APPROVAL_CREDENTIALS.pop(local_id, None)
    if jwt:
        try:
            from agent_runtimes.routes.tool_approvals_listener import (
                release_listener,
            )

            asyncio.create_task(release_listener(jwt))
        except RuntimeError:
            pass


async def _relay_decision_to_ai_agents_ws(
    remote_id: str,
    approved: bool,
    note: str | None,
    user_jwt_token: str,
) -> bool:
    """Send a decision taken on this runtime to ai-agents, where every surface sees it.

    It is sent over ai-agents' WebSocket as ``tool_approval_decision`` with a
    ``requestId``, and ai-agents answers that request: the approval as
    settled, or a refusal in a sentence, which is logged. Answers whether
    ai-agents settled it. A narrowed token decides nothing for a person:
    nothing is sent with one.
    """
    import json as _json

    from agent_runtimes.routes.tool_approvals_listener import (
        _no_websocket,
        is_narrowed,
    )

    if is_narrowed(user_jwt_token):
        logger.info(
            "[tool-approval:relay] remote_id=%s is decided at ai-agents by the person",
            remote_id,
        )
        return False
    if _no_websocket():
        return await _relay_decision_over_http(
            remote_id, approved, note, user_jwt_token
        )
    try:
        from datalayer_core.utils.urls import DatalayerURLs
        from websockets.asyncio.client import connect as ws_connect
    except Exception as exc:
        logger.warning(
            "[tool-approval:relay] websockets/datalayer_core not available; "
            "cannot relay decision for remote_id=%s: %s",
            remote_id,
            exc,
        )
        return False

    verb = "approval" if approved else "rejection"
    try:
        urls = DatalayerURLs.from_environment()
        ai_agents_url = getattr(urls, "ai_agents_url", None)
        if not ai_agents_url:
            logger.warning(
                "[tool-approval:relay] ai_agents_url not configured; "
                "cannot relay decision for remote_id=%s",
                remote_id,
            )
            return False

        from agent_runtimes.routes.tool_approvals_listener import _resolve_ws_url

        ws_url = _resolve_ws_url(str(ai_agents_url), user_jwt_token)
        request_id = uuid4().hex
        msg = _json.dumps(
            {
                "type": "tool_approval_decision",
                "approvalId": remote_id,
                "approved": approved,
                "requestId": request_id,
                **({"note": note} if note else {}),
            }
        )
        logger.info(
            "[tool-approval:relay] Sending the %s of remote_id=%s to ai-agents WS %s",
            verb,
            remote_id,
            ws_url.split("?", 1)[0],
        )
        async with ws_connect(
            ws_url,
            additional_headers={"Authorization": f"Bearer {user_jwt_token}"},
            close_timeout=5.0,
            open_timeout=5.0,
        ) as ws:
            await ws.send(msg)
            # The answer to this request; broadcasts on the socket are skipped.
            loop = asyncio.get_running_loop()
            deadline = loop.time() + RELAY_ANSWER_SECONDS
            while True:
                raw = await asyncio.wait_for(
                    ws.recv(), timeout=max(0.0, deadline - loop.time())
                )
                try:
                    answer = _json.loads(raw)
                except (TypeError, _json.JSONDecodeError):
                    continue
                if (
                    not isinstance(answer, dict)
                    or answer.get("requestId") != request_id
                ):
                    continue
                if "error" in answer:
                    logger.warning(
                        "[tool-approval:relay] ai-agents refused the %s of remote_id=%s (%s): %s",
                        verb,
                        remote_id,
                        answer.get("status"),
                        answer.get("error"),
                    )
                    return False
                logger.info(
                    "[tool-approval:relay] ai-agents settled the %s of remote_id=%s",
                    verb,
                    remote_id,
                )
                return True
    except asyncio.TimeoutError:
        logger.warning(
            "[tool-approval:relay] ai-agents did not answer the %s of remote_id=%s within %ss",
            verb,
            remote_id,
            RELAY_ANSWER_SECONDS,
        )
        return False
    except Exception as exc:
        logger.warning(
            "[tool-approval:relay] Failed to relay the %s of remote_id=%s: %s",
            verb,
            remote_id,
            type(exc).__name__,
        )
        return False


async def _relay_decision_over_http(
    remote_id: str,
    approved: bool,
    note: str | None,
    user_jwt_token: str,
) -> bool:
    """The decision sent to ai-agents over plain HTTP (``POST /tool-approvals/{id}/approve|reject``).

    What an Agent Substrate actor does instead of the WebSocket its egress
    gateway refuses: the same decision, by the person it waits on (the token
    that asked it), to ai-agents' usual name, where nothing is put in.
    """
    try:
        import httpx
        from datalayer_core.utils.urls import DatalayerURLs

        from agent_runtimes.routes.tool_approvals_listener import _service_base

        ai_agents_url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", None)
        if not ai_agents_url:
            logger.warning(
                "[tool-approval:relay] ai_agents_url not configured; cannot relay decision for remote_id=%s",
                remote_id,
            )
            return False
        verb = "approve" if approved else "reject"
        async with httpx.AsyncClient(
            timeout=10.0, headers={"Authorization": f"Bearer {user_jwt_token}"}
        ) as client:
            response = await client.post(
                f"{_service_base(str(ai_agents_url))}/api/ai-agents/v1/tool-approvals/{remote_id}/{verb}",
                json={"note": note} if note else {},
            )
        if response.status_code >= 300:
            try:
                detail = response.json().get("detail")
            except Exception:
                detail = None
            logger.warning(
                "[tool-approval:relay] ai-agents refused the %s of remote_id=%s (%s): %s",
                verb,
                remote_id,
                response.status_code,
                detail or "",
            )
            return False
        logger.info(
            "[tool-approval:relay] Sent the %s of remote_id=%s over HTTP",
            verb,
            remote_id,
        )
        return True
    except Exception as exc:
        logger.warning(
            "[tool-approval:relay] Failed to relay decision for remote_id=%s over HTTP: %s",
            remote_id,
            type(exc).__name__,
        )
        return False


# ─── Inline approval event registry (asyncio.Event-based) ────────────────────

_PENDING_APPROVAL_EVENTS: dict[str, tuple[asyncio.Event, dict[str, Any]]] = {}


def register_pending_approval_event(
    approval_id: str,
) -> tuple[asyncio.Event, dict[str, Any]]:
    """Register an asyncio.Event for inline approval blocking.

    Returns (event, result_dict).  The caller should ``await event.wait()`` and
    then read ``result_dict["approved"]`` (bool) and optionally ``result_dict["note"]``
    after the event is set.
    """
    event = asyncio.Event()
    result: dict[str, Any] = {}
    _PENDING_APPROVAL_EVENTS[approval_id] = (event, result)
    return event, result


def signal_approval_event(
    approval_id: str, approved: bool, note: str | None = None
) -> bool:
    """Signal the asyncio.Event for *approval_id*, returning True if found."""
    entry = _PENDING_APPROVAL_EVENTS.get(approval_id)
    if not entry:
        return False
    event, result = entry
    result["approved"] = approved
    result["note"] = note
    event.set()
    return True


def remove_pending_approval_event(approval_id: str) -> None:
    """Remove the asyncio.Event entry for *approval_id* (cleanup after wait)."""
    _PENDING_APPROVAL_EVENTS.pop(approval_id, None)


async def _publish_approval_event(
    *,
    event_type: str,
    payload: dict[str, Any],
    agent_id: str | None,
) -> None:
    """Publish a tool-approval event through the generic stream."""
    await publish_stream_event(
        event_type=event_type,
        payload=payload,
        agent_id=agent_id,
        list_approvals=_list_approvals,
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


async def mirror_approval_to_local(data: dict) -> ToolApprovalRecord:
    """Mirror an approval record from an external backend (e.g. ai-agents)
    into the local in-memory store so the frontend can discover it.

    ``arguments_digest`` is said when ``tool_args`` holds more, or less, than
    the call's own arguments (`guardrails.approved_calls.filed`).
    """
    now = _now_iso()
    record = ToolApprovalRecord(
        uid=data["uid"],
        agent_id=data.get("agent_id", ""),
        runtime_name=data.get("runtime_name", ""),
        tool_name=data.get("tool_name", ""),
        tool_args=data.get("tool_args", {}),
        tool_call_id=data.get("tool_call_id"),
        status=data.get("status", "pending"),
        created_at=data.get("created_at", now),
        updated_at=data.get("updated_at", now),
        arguments_digest=data.get("arguments_digest")
        or digest_of(data.get("tool_args", {})),
    )
    async with _APPROVALS_LOCK:
        _APPROVALS[record.uid] = record
    await _publish_approval_event(
        event_type="tool_approval_created",
        payload=record.model_dump(),
        agent_id=record.agent_id or None,
    )
    return record


async def get_local_approval_status(approval_id: str) -> str | None:
    """Check the status of an approval in the local in-memory store.
    Returns the status string or None if not found.
    """
    async with _APPROVALS_LOCK:
        record = _APPROVALS.get(approval_id)
    return record.status if record else None


async def update_local_approval_status(
    approval_id: str, status: str, note: str | None = None
) -> None:
    """Update the status of a local approval record and unblock any waiter.

    Called by the remote-bridge after it mirrors a decision from the
    datalayer-ai-agents backend.  Must signal the asyncio.Event so that
    ``ToolApprovalManager.request_and_wait`` is unblocked.
    """
    async with _APPROVALS_LOCK:
        record = _APPROVALS.get(approval_id)
        if record and record.status == "pending":
            updated = record.model_copy(
                update={
                    "status": status,
                    "note": note,
                    "updated_at": (now := _now_iso()),
                    "decided_at": now,
                }
            )
            _APPROVALS[approval_id] = updated
        else:
            updated = None
    if updated is not None:
        # Unblock any in-process coroutine waiting on this approval.
        signal_approval_event(approval_id, status == "approved", note)
        await _publish_approval_event(
            event_type=(
                "tool_approval_approved"
                if status == "approved"
                else "tool_approval_rejected"
            ),
            payload=updated.model_dump(),
            agent_id=updated.agent_id or None,
        )
        # Release registrations — the decision has already been made on
        # the ai-agents side, so no relay is needed from here.
        remove_remote_approval_mapping(approval_id)
        remove_approval_credentials(approval_id)


async def file_approval_once(
    record: "ToolApprovalRecord",
    user_jwt_token: str,
    *,
    waits_for: float | None = None,
) -> str | None:
    """File a pending approval at ai-agents, once, and answer its id there.

    Asked again while the first filing is under way, or after it: the same
    answer. One that failed is tried again.
    """
    filing = _FILINGS.get(record.uid)
    if filing is None or (filing.done() and not filing.result()):
        filing = asyncio.create_task(
            forward_approval_to_ai_agents(record, user_jwt_token, waits_for=waits_for)
        )
        _FILINGS[record.uid] = filing
        while len(_FILINGS) > _FILINGS_REMEMBERED:
            _FILINGS.pop(next(iter(_FILINGS)))
    return await asyncio.shield(filing)


async def file_deferral(
    store: Any,
    deferral: dict[str, Any],
    *,
    agent_id: str,
    runtime_name: str,
    tool_name: str,
    tool_call_id: str | None,
    user_jwt_token: str,
) -> str | None:
    """File a call the agent's policy deferred at ai-agents, as an approval of kind ``deferral``.

    It says the tool as the agent calls it, why, whom the policy names to settle it and until when;
    never the call's arguments. The decision heard there is written to
    ``store`` (`settle_deferral`), where the waiting call reads it. Answers
    its id at ai-agents, or ``None`` when it was not filed.
    """
    now = _now_iso()
    record = ToolApprovalRecord(
        uid=str(deferral["id"]),
        agent_id=agent_id,
        runtime_name=runtime_name,
        tool_name=tool_name,
        tool_args={},
        tool_call_id=tool_call_id,
        created_at=now,
        updated_at=now,
    )
    expires_at = datetime.fromisoformat(str(deferral["expires_at"]))
    remote_id = await forward_approval_to_ai_agents(
        record,
        user_jwt_token,
        waits_for=max(0.0, (expires_at - datetime.now(timezone.utc)).total_seconds()),
        kind="deferral",
        reason=str(deferral.get("reason") or ""),
        resolvers=[str(entry) for entry in deferral.get("resolvers") or []],
    )
    if not remote_id:
        return None
    _DEFERRALS_FILED[remote_id] = (user_jwt_token, store, record.uid)
    register_approval_credentials(f"deferral:{remote_id}", user_jwt_token)
    return remote_id


def forget_deferral(remote_id: str) -> None:
    """Stop listening for the decision of a deferral filed at ai-agents."""
    _DEFERRALS_FILED.pop(remote_id, None)
    remove_approval_credentials(f"deferral:{remote_id}")


def deferrals_filed_with(user_jwt_token: str) -> list[str]:
    """The ids at ai-agents of the deferrals filed with this token that wait."""
    return [
        remote_id
        for remote_id, (token, _, _) in list(_DEFERRALS_FILED.items())
        if token == user_jwt_token
    ]


def settle_deferral(record: dict[str, Any]) -> bool:
    """A decision heard from ai-agents on a deferral filed there, written to its store.

    It settles the waiting call as the resolver its policy names who decided
    (``resolved_by``, by uid or ``user:<uid>``), or as whoever decided when it
    names nobody. Answers whether the record was a deferral filed here; one
    decided by somebody the policy does not name leaves the call to its time.
    """
    from agent_shield.aarm.deferral import DeferralError

    remote_id = str(record.get("uid") or "")
    filed = _DEFERRALS_FILED.pop(remote_id, None)
    if filed is None:
        return False
    _, store, deferral_id = filed
    approved = str(record.get("status") or "").lower() in {
        "approved",
        "approved_with_changes",
    }
    named = [str(e) for e in (store.get(deferral_id) or {}).get("resolvers") or []]
    resolver = str(record.get("resolved_by") or "")
    by = next((e for e in named if e in (resolver, f"user:{resolver}")), None)
    if by is None and resolver and not named:
        # A policy that names nobody leaves it to the agent's owner, whom ai-agents checked.
        by = f"user:{resolver}"
    if by is None:
        logger.warning(
            "[tool-approval:deferral] remote_id=%s was decided by %s, whom its policy does not name: "
            "the call waits for its time",
            remote_id,
            resolver or "nobody",
        )
        return True
    note = record.get("note")
    try:
        store.resolve(
            deferral_id,
            "allow" if approved else "deny",
            by=by,
            method="api",
            note=note if isinstance(note, str) and note else None,
        )
    except DeferralError as already:
        logger.info(
            "[tool-approval:deferral] remote_id=%s not settled: %s", remote_id, already
        )
    return True


async def forward_approval_to_ai_agents(
    record: "ToolApprovalRecord",
    user_jwt_token: str | None,
    *,
    deployment_uid: str = "",
    waits_for: float | None = None,
    kind: str = "tool",
    reason: str = "",
    resolvers: list[str] | None = None,
) -> str | None:
    """Best-effort forward a pending approval to the datalayer-ai-agents backend.

    Called from ``ToolApprovalManager.request_and_wait`` so that approvals
    created via the inline ``ToolsGuardrailCapability`` path are visible in
    remote UI panels (e.g. the landing's Tool Approvals view) that poll
    the ai-agents service rather than the local agent-runtimes endpoints.

    ``deployment_uid`` is said only when the token is that deployment's
    principal's (a deployment's recommendation, asked as its agent):
    the approval then goes to the address that token is put in for, on a
    runtime that does not hold it (`principal.principal_address`). A person's
    own token never says it, and goes to the usual address.

    ``waits_for`` is how long the run waits for the answer, in seconds: past
    it the run has been refused, and the approval reads ``expired`` rather
    than inviting a decision that reaches nobody.

    ``kind`` is ``tool``, a question to the person, or ``deferral``, a call
    the agent's policy deferred: then ``reason`` says why and ``resolvers``
    whom its policy names to settle it.
    """
    if not user_jwt_token:
        return None
    try:
        import httpx
        from datalayer_core.utils.urls import DatalayerURLs

        urls = DatalayerURLs.from_environment()
        ai_agents_url = getattr(urls, "ai_agents_url", None)
        if not ai_agents_url:
            return None
        ai_agents_url = ai_agents_url.rstrip("/")
        if deployment_uid:
            from agent_runtimes.agents.principal import principal_address

            ai_agents_url = principal_address(deployment_uid, ai_agents_url).rstrip("/")
        remote_approval_id: str | None = None
        # The session whose turn asks it: a host mapping that session is
        # delivered it.
        from agent_runtimes.agents.record import current_session

        session_uid = current_session()
        # The agent that asks, by its uid: its session's agent, else the
        # Agent this runtime serves. `agent_id` is the runtime's own name
        # for it; a page keeps one agent's approvals by the uid.
        from agent_runtimes.agents.sessions import session_of
        from agent_runtimes.guardrails.managed_policies import agent_of_runtime

        live = session_of(session_uid) if session_uid else None
        agent_uid = (live.agent_uid if live is not None else "") or agent_of_runtime()
        async with httpx.AsyncClient(
            timeout=10.0,
            headers={"Authorization": f"Bearer {user_jwt_token}"},
        ) as client:
            resp = await client.post(
                f"{ai_agents_url}/api/ai-agents/v1/tool-approvals",
                json={
                    "agent_id": record.agent_id,
                    "runtime_name": record.runtime_name or "",
                    "tool_name": record.tool_name,
                    "tool_args": record.tool_args or {},
                    "tool_call_id": record.tool_call_id,
                    **({"session_uid": session_uid} if session_uid else {}),
                    **({"agent_uid": agent_uid} if agent_uid else {}),
                    **(
                        {
                            "kind": kind,
                            "reason": reason,
                            "resolvers": list(resolvers or []),
                        }
                        if kind != "tool"
                        else {}
                    ),
                    **(
                        {
                            "expires_at": (
                                datetime.now(timezone.utc)
                                + timedelta(seconds=waits_for)
                            ).isoformat()
                        }
                        if waits_for is not None
                        else {}
                    ),
                },
            )
            resp.raise_for_status()
            try:
                payload = resp.json()
            except Exception:
                payload = None

            if isinstance(payload, dict):
                # ai-agents answers the record it made, named by its uid.
                candidate = payload.get("uid")
                if isinstance(candidate, str) and candidate:
                    remote_approval_id = candidate
        logger.info(
            "[tool-approval:forward] Synced approval %s (tool=%s) to ai-agents backend"
            " (remote_id=%s)",
            record.uid,
            record.tool_name,
            remote_approval_id,
        )
        return remote_approval_id
    except Exception as exc:
        # Said: an approval ai-agents was never told of is one nobody can decide.
        logger.warning(
            "[tool-approval:forward] Could not sync approval %s to ai-agents: %s",
            getattr(record, "uid", "?"),
            type(exc).__name__,
        )
        return None


async def _create_approval(
    body: ToolApprovalCreateRequest, asker: tuple[str, str] | None = None
) -> ToolApprovalRecord:
    """
    File an approval, or find the one this very call already has.

    Parameters
    ----------
    body : ToolApprovalCreateRequest
        The call to approve.
    asker : tuple of str, optional
        Who asks, and in which conversation (`guardrails.tool_approvals.asker_now`).
        An approval is found again for them alone, while it stands.

    Returns
    -------
    ToolApprovalRecord
        The approval, pending when it is new.
    """
    from agent_runtimes.guardrails.tool_approvals import (
        asked_by_and_current,
        remember_asker,
    )

    digest = body.arguments_digest or digest_of(body.tool_args)
    if body.tool_call_id:
        async with _APPROVALS_LOCK:
            for record in _APPROVALS.values():
                if is_for(
                    record,
                    digest,
                    agent_id=body.agent_id,
                    tool_name=body.tool_name,
                    tool_call_id=body.tool_call_id,
                ) and (
                    record.status not in {"deleted", "executing", "consumed"}
                    and asked_by_and_current(record, asker)
                ):
                    # Return an exact-envelope match so continuation turns don't
                    # create a duplicate approval for the same logical call.
                    return record

    now = _now_iso()
    record = ToolApprovalRecord(
        uid=str(uuid4()),
        agent_id=body.agent_id,
        runtime_name=body.runtime_name,
        tool_name=body.tool_name,
        tool_args=body.tool_args or {},
        tool_call_id=body.tool_call_id,
        status="pending",
        created_at=now,
        updated_at=now,
        arguments_digest=digest,
    )
    if asker is not None:
        remember_asker(record.uid, asker)
    async with _APPROVALS_LOCK:
        _APPROVALS[record.uid] = record
    await _publish_approval_event(
        event_type="tool_approval_created",
        payload=record.model_dump(),
        agent_id=record.agent_id or None,
    )
    return record


async def _list_approvals(
    agent_id: str | None = None,
    status: str | None = None,
) -> list[ToolApprovalRecord]:
    async with _APPROVALS_LOCK:
        values = list(_APPROVALS.values())

    if agent_id is not None:
        values = [item for item in values if item.agent_id == agent_id]
    if status is not None:
        values = [item for item in values if item.status == status]
    return values


async def _get_approval(approval_id: str) -> ToolApprovalRecord:
    async with _APPROVALS_LOCK:
        record = _APPROVALS.get(approval_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Tool approval not found")
    return record


async def _update_approval(
    approval_id: str,
    status: str,
    note: str | None,
) -> ToolApprovalRecord:
    async with _APPROVALS_LOCK:
        record = _APPROVALS.get(approval_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Tool approval not found")

        if record.status != "pending":
            return record

        updated = record.model_copy(
            update={
                "status": status,
                "note": note,
                "updated_at": (now := _now_iso()),
                "decided_at": now,
            }
        )
        _APPROVALS[approval_id] = updated

    # Signal any in-process coroutine waiting on this approval (e.g.
    # ToolsGuardrailCapability.before_tool_execute using asyncio.Event).
    signal_approval_event(approval_id, status == "approved", note)

    await _publish_approval_event(
        event_type=(
            "tool_approval_approved"
            if status == "approved"
            else "tool_approval_rejected"
        ),
        payload=updated.model_dump(),
        agent_id=updated.agent_id or None,
    )

    # Relay the decision to the global ai-agents backend via WS so every
    # observer (SaaS UI, other participants) sees the outcome — regardless
    # of which surface submitted the decision.
    # We read the registries without removing entries here; the helpers
    # below decrement the persistent-listener refcount correctly.
    entry = _REMOTE_APPROVAL_REGISTRY.get(approval_id)
    jwt_token = _APPROVAL_CREDENTIALS.get(approval_id)
    # Release registrations (also decrements listener refcount).
    remove_remote_approval_mapping(approval_id)
    remove_approval_credentials(approval_id)
    import asyncio as _asyncio

    if entry is not None:
        remote_id, registered_jwt = entry
        effective_jwt = jwt_token or registered_jwt
        logger.info(
            "[tool-approval] Scheduling relay of %s decision to ai-agents "
            "(local_id=%s, remote_id=%s)",
            status,
            approval_id,
            remote_id,
        )
        _asyncio.create_task(
            _relay_decision_to_ai_agents_ws(
                remote_id=remote_id,
                approved=status == "approved",
                note=note,
                user_jwt_token=effective_jwt,
            )
        )
    elif jwt_token:
        # No explicit mapping. Local approval IDs can be ULID-like as well,
        # so ID shape is not a reliable signal for remote identity.
        # Always create/resolve a remote record first, then relay decision.
        logger.info(
            "[tool-approval] No remote mapping for local_id=%s — lazily "
            "forwarding to ai-agents before relaying %s decision",
            approval_id,
            status,
        )
        _asyncio.create_task(
            _lazy_forward_and_relay(
                record=updated,
                approved=status == "approved",
                note=note,
                user_jwt_token=jwt_token,
            )
        )
    else:
        logger.warning(
            "[tool-approval] No JWT credentials for local_id=%s — cannot "
            "relay %s decision to ai-agents. Other participants will not "
            "see this outcome.",
            approval_id,
            status,
        )

    return updated


async def _mark_approval_executing(
    approval_id: str,
    *,
    agent_id: str,
    tool_name: str,
    tool_args: Any,
    execution_tool_call_id: str | None = None,
) -> ToolApprovalRecord | None:
    """Atomically reserve an approved envelope before its tool can execute."""

    now = _now_iso()
    digest = digest_of(tool_args)
    async with _APPROVALS_LOCK:
        record = _APPROVALS.get(approval_id)
        if record is None:
            return None
        if not is_for(record, digest, agent_id=agent_id, tool_name=tool_name):
            return None
        if record.status == "executing":
            # Idempotent reservation: the same in-flight call (e.g. a second
            # guardrail capability or a re-entrant continuation pass) already
            # reserved this envelope — do not fail or double-reserve.
            if (
                execution_tool_call_id is not None
                and record.execution_tool_call_id == execution_tool_call_id
            ):
                return record
            return None
        if record.status != "approved":
            return None

        updated = record.model_copy(
            update={
                "status": "executing",
                "execution_started_at": now,
                "execution_tool_call_id": execution_tool_call_id,
                "updated_at": now,
            }
        )
        _APPROVALS[approval_id] = updated

    await _publish_approval_event(
        event_type="tool_approval_execution_started",
        payload=updated.model_dump(),
        agent_id=updated.agent_id or None,
    )
    return updated


async def _mark_approval_consumed(
    *,
    agent_id: str,
    tool_name: str,
    tool_args: Any,
    tool_call_id: str | None = None,
    execution_status: str,
    execution_ref: str | None = None,
) -> ToolApprovalRecord | None:
    """Mark the executing envelope as consumed after the tool call terminates.

    Approval reuse is useful while a tool call is resuming before execution.
    Once the tool has actually run, the same approval should not authorize a
    second side effect.
    """

    now = _now_iso()
    digest = digest_of(tool_args)
    async with _APPROVALS_LOCK:
        candidates = [
            record
            for record in _APPROVALS.values()
            if record.status == "executing"
            and is_for(record, digest, agent_id=agent_id, tool_name=tool_name)
            and (
                tool_call_id is None
                or record.execution_tool_call_id == tool_call_id
                or (
                    record.execution_tool_call_id is None
                    and record.tool_call_id == tool_call_id
                )
            )
        ]
        if not candidates:
            return None

        candidates.sort(key=_record_sort_timestamp, reverse=True)
        record = candidates[0]
        updated = record.model_copy(
            update={
                "status": "consumed",
                "consumed_at": now,
                "execution_status": execution_status,
                "execution_ref": execution_ref,
                "updated_at": now,
            }
        )
        _APPROVALS[record.uid] = updated

    await _publish_approval_event(
        event_type="tool_approval_consumed",
        payload=updated.model_dump(),
        agent_id=updated.agent_id or None,
    )
    return updated


async def _lazy_forward_and_relay(
    record: ToolApprovalRecord,
    approved: bool,
    note: str | None,
    user_jwt_token: str,
) -> None:
    """Create the approval on ai-agents (if it doesn't exist yet) then relay
    the decision.

    Used when the initial forward at creation time was skipped or failed,
    ensuring observers always see the outcome.
    """
    try:
        remote_id = await file_approval_once(record, user_jwt_token)
    except Exception as exc:
        logger.warning(
            "[tool-approval:lazy-relay] forward failed for local_id=%s: %s",
            record.uid,
            exc,
            exc_info=True,
        )
        return
    if not remote_id:
        logger.warning(
            "[tool-approval:lazy-relay] forward returned no remote_id for "
            "local_id=%s — cannot relay decision",
            record.uid,
        )
        return
    await _relay_decision_to_ai_agents_ws(
        remote_id=remote_id,
        approved=approved,
        note=note,
        user_jwt_token=user_jwt_token,
    )


async def _delete_approval(approval_id: str) -> ToolApprovalRecord:
    async with _APPROVALS_LOCK:
        record = _APPROVALS.get(approval_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Tool approval not found")

        updated = record.model_copy(
            update={
                "status": "deleted",
                "updated_at": _now_iso(),
            }
        )
        _APPROVALS[approval_id] = updated

    await _publish_approval_event(
        event_type="tool_approval_deleted",
        payload=updated.model_dump(),
        agent_id=updated.agent_id or None,
    )
    # Release listener refcount + reverse map for deleted approvals.
    remove_remote_approval_mapping(approval_id)
    remove_approval_credentials(approval_id)
    return updated


# Public REST endpoints are intentionally removed. Tool-approval state is
# propagated and consumed over websocket streams only.


# ─── WebSocket endpoints ─────────────────────────────────────────────


@router.websocket("/ws")
async def tool_approvals_ws(
    websocket: WebSocket,
    agent_id: str | None = Query(default=None),
) -> None:
    await stream_loop(
        websocket,
        agent_id,
        list_approvals=_list_approvals,
        decide_approval=_decide_approval_via_ws,
        delete_approval=_delete_approval_via_ws,
    )


@ws_router.websocket("/ws")
async def ai_agents_stream_ws(
    websocket: WebSocket,
    agent_id: str | None = Query(default=None),
) -> None:
    await stream_loop(
        websocket,
        agent_id,
        list_approvals=_list_approvals,
        decide_approval=_decide_approval_via_ws,
        delete_approval=_delete_approval_via_ws,
    )
