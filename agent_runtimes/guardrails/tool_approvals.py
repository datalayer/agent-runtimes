# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Capability-native async tool approval flow.

When an Agentspec marks tools as requiring human approval, this module
provides:

1. ``ToolApprovalConfig`` — configuration for the approval flow.
2. ``ToolApprovalManager`` — manages approval records locally and waits for
   human decisions via asyncio.Event (in-process signaling over WebSocket).
3. ``ToolsGuardrailCapability`` — a pydantic-ai ``AbstractCapability`` that
   intercepts tool calls needing approval via ``before_tool_execute``.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json as json_mod
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from agent_shield.approvals import STANDING_SECONDS
from pydantic_ai import DeferredToolRequests, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import DeferredToolResults, ToolDefinition, ToolDenied

from agent_runtimes.guardrails.credentials import cut

from .approved_calls import digest_of, filed, is_for, shown
from .common import GuardrailBlockedError, RefusedError

logger = logging.getLogger(__name__)

#: The calls a person approved, by chat: each by its key (`_grant_key`), with
#: when. Held here so that one is reused in its chat even when the capability is
#: made again for each request, until `STANDING_SECONDS` have passed.
_APPROVED_TOOL_GRANTS_BY_SCOPE: dict[str, dict[str, float]] = {}

#: Who asked each approval the manager filed, and in which conversation, by its
#: local id: the digest of the token their request carried (``""`` for none)
#: and the conversation's key (``""`` for none, `switches.conversation_in_force`).
#: An approval is reused only for the person who asked it, in the conversation
#: they asked it in: another's same call on the same agent, and the same
#: person's in another conversation, are asked again. So is the call of an
#: approval nobody is known to have asked.
_ASKED_BY: dict[str, tuple[str, str]] = {}
_ASKED_BY_REMEMBERED = 1024


def _asker_of(token: str | None) -> str:
    """Name who asks by the digest of their request's token, never the token.

    Parameters
    ----------
    token : str or None
        The token the request carries.

    Returns
    -------
    str
        Its SHA-256 digest, or ``""`` for no token.
    """
    if not token:
        return ""
    import hashlib

    return hashlib.sha256(token.encode()).hexdigest()


def _agent_scope_key(agent_id: str | None) -> str:
    """Build the scope key used when no chat/conversation id is available.

    See ``ToolsGuardrailCapability._approval_scope_key``.
    """
    return f"agent:{agent_id or 'default-agent'}"


def _request_token(config_token: str | None) -> str | None:
    """The token of the request under way, else the one the runtime was given."""
    try:
        from ..context.identities import get_request_user_jwt

        return get_request_user_jwt() or config_token
    except Exception:
        return config_token


def _grant_key(tool_name: str, digest: str, asker: tuple[str, str]) -> str:
    """What a grant is for: who asked and in which conversation, the tool, and the digest of the whole arguments."""
    person, conversation = asker
    tool = tool_name.strip().lower().replace("-", "_")
    return f"{person}|{conversation}|{tool}|{digest}"


def remember_asker(approval_id: str, asker: tuple[str, str]) -> None:
    """Keep who asked an approval, and in which conversation (`_ASKED_BY`).

    The first one said stays: an approval found again is the one they asked.
    """
    _ASKED_BY.setdefault(approval_id, asker)
    while len(_ASKED_BY) > _ASKED_BY_REMEMBERED:
        _ASKED_BY.pop(next(iter(_ASKED_BY)))


def asked_by(approval_id: str, person: str) -> bool:
    """Whether an approval is known to have been asked by ``person`` (`_asker_of`)."""
    asked = _ASKED_BY.get(approval_id)
    return asked is not None and asked[0] == person


def _seconds_since_answered(approval: Any) -> float | None:
    """How long ago an approval was answered; None when that cannot be told."""
    try:
        answered = datetime.fromisoformat(approval.answered_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    age = (datetime.now(timezone.utc) - answered).total_seconds()
    return age if age >= 0 else None


def asked_by_and_current(approval: Any, asker: tuple[str, str] | None) -> bool:
    """
    Whether an approval found again for its own call is still theirs to use.

    Parameters
    ----------
    approval : Any
        The approval's record.
    asker : tuple of str or None
        Who asks now, and in which conversation; None when it is not known.

    Returns
    -------
    bool
        True when they asked it, in this conversation, and, once approved,
        its time is not over: a call's id alone says neither.
    """
    if _ASKED_BY.get(approval.uid) != asker:
        return False
    if approval.status not in {"approved", "executing"}:
        return True
    age = _seconds_since_answered(approval)
    return age is not None and age < STANDING_SECONDS


def stands_for(
    approval: Any,
    digest: str,
    *,
    agent_id: str,
    tool_name: str,
    asker: tuple[str, str],
    seconds: float,
) -> bool:
    """
    Whether an approval lets a call through without asking again.

    Parameters
    ----------
    approval : Any
        The approval's record.
    digest : str
        The digest of the call's whole arguments.
    agent_id : str
        The agent that calls.
    tool_name : str
        The tool it calls.
    asker : tuple of str
        Who asks now, and in which conversation (`asker_now`).
    seconds : float
        How long after it was answered an approval is reused.

    Returns
    -------
    bool
        True when it is for this very call, asked by them in this
        conversation, and answered within that time.
    """
    if _ASKED_BY.get(approval.uid) != asker:
        return False
    if not is_for(approval, digest, agent_id=agent_id, tool_name=tool_name):
        return False
    age = _seconds_since_answered(approval)
    return age is not None and age <= seconds


def has_tool_grant_for_scope(
    scope_key: str, tool_name: str, digest: str, asker: tuple[str, str]
) -> bool:
    """Whether this very call was already approved in ``scope_key``, for who asks now, in their conversation.

    Shared with the streaming approval wrapper so it can suppress duplicate
    approval banners / remote (ai-agents) records for already-granted calls.
    """
    granted = _APPROVED_TOOL_GRANTS_BY_SCOPE.get(scope_key)
    if not granted:
        return False
    since = granted.get(_grant_key(tool_name, digest, asker))
    return since is not None and time.monotonic() - since < STANDING_SECONDS


_HOOK_DECISION_ALIASES = {
    "allow": "allow",
    "allowed": "allow",
    "deny": "deny",
    "denied": "deny",
    "approval_required": "approval-needed",
    "approval-needed": "approval-needed",
    "approval_needed": "approval-needed",
    "approvalneeded": "approval-needed",
    "delegated_allow": "delegated-allow",
    "delegated-allow": "delegated-allow",
    "delegatedallow": "delegated-allow",
}


def _now_iso() -> str:
    """Return the current UTC time in ISO 8601 with a Z."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _normalize_decision(value: Any) -> str:
    """Map a hook's decision to its canonical name."""
    if not isinstance(value, str):
        return "approval-needed"
    key = value.strip().lower()
    return _HOOK_DECISION_ALIASES.get(key, "approval-needed")


def _extract_resource(tool_name: str, args: dict[str, Any]) -> str:
    """Return the resource a tool call targets, from its arguments."""
    candidate_keys = (
        "resource",
        "path",
        "file",
        "url",
        "uri",
        "domain",
        "table",
        "dataset",
    )
    for key in candidate_keys:
        value = args.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return f"tool://{tool_name}"


def _risk_class_for_tool(tool_name: str, args: dict[str, Any]) -> str:
    """Classify a tool call's risk as high, medium or low."""
    lowered = tool_name.lower()
    if any(token in lowered for token in ("sudo", "shell", "exec", "delete")):
        return "high"
    if any(token in lowered for token in ("write", "mail", "sensitive", "approve")):
        return "medium"
    if any(token in args for token in ("path", "file", "url", "uri")):
        return "medium"
    return "low"


def _append_audit_log(path: str, payload: dict[str, Any]) -> bool:
    """Append one JSON line to the audit log; True when written."""
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fp:
            fp.write(json_mod.dumps(payload, ensure_ascii=False) + "\n")
        return True
    except Exception:
        logger.debug("[tool-hooks] Failed to append audit log", exc_info=True)
        return False


def _default_audit_log_path() -> str:
    """Return the default audit log path in the temp directory."""
    return str(
        Path(tempfile.gettempdir()) / "agent_runtimes_tool_approvals_audit.jsonl"
    )


def _normalize_hook_steps(raw: Any) -> list[dict[str, Any]]:
    """Normalize a phase's hook configuration into a list of steps."""
    if raw is None:
        return []

    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        return [{"python": text}]

    if isinstance(raw, dict):
        return [raw]

    if isinstance(raw, list):
        normalized: list[dict[str, Any]] = []
        for item in raw:
            if isinstance(item, str):
                text = item.strip()
                if text:
                    normalized.append({"python": text})
            elif isinstance(item, dict):
                normalized.append(item)
        return normalized

    return []


def _normalize_hook_tool_filter(raw: Any) -> list[str] | None:
    """Normalize a step's tool filter into names, or None for all."""
    if raw is None:
        return None
    if isinstance(raw, str):
        value = raw.strip()
        return [value] if value else None
    if isinstance(raw, list):
        values: list[str] = []
        for item in raw:
            if not isinstance(item, str):
                continue
            value = item.strip()
            if value:
                values.append(value)
        return values or None
    return None


def _asked_by_person(agent_id: str | None, tool_name: str) -> bool:
    """Whether the person said this tool must ask (the tool menu): no reuse of an earlier approval."""
    try:
        from agent_runtimes.streams.pubsub import is_mcp_tool_asked

        return is_mcp_tool_asked(agent_id, tool_name)
    except Exception:
        # Fail safe: when it cannot be read, nothing earlier is reused.
        return True


def _parse_timeout_hms(value: Any, *, default: float) -> float:
    """Parse timeout values from duration format into seconds.

    Accepts:
    - float/int seconds
    - string durations with optional month/day/hour/minute/second tokens
        (e.g. 1mo2d3h4m5s, 2d6h, 0h5m0s)

    Notes:
    - "mo" means months (treated as 30 days)
    - "m" means minutes
    """
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return default
        token_pattern = re.compile(r"(?i)(\d+)(mo|d|h|m|s)")
        pos = 0
        totals = {"mo": 0, "d": 0, "h": 0, "m": 0, "s": 0}
        for match in token_pattern.finditer(raw):
            if match.start() != pos:
                break
            amount = int(match.group(1))
            unit = match.group(2).lower()
            totals[unit] += amount
            pos = match.end()
        if pos == len(raw) and any(totals.values()):
            months = totals["mo"]
            days = totals["d"]
            hours = totals["h"]
            minutes = totals["m"]
            seconds = totals["s"]
            return float(
                months * 30 * 86400
                + days * 86400
                + hours * 3600
                + minutes * 60
                + seconds
            )
    raise ValueError(
        f"Invalid timeout '{value}'. Expected duration format like '0h5m0s', '2d6h', or '1mo2d3h4m5s', or numeric seconds."
    )


# ============================================================================
# Configuration
# ============================================================================


@dataclass
class ToolApprovalConfig:
    """Configuration for the tool-approval flow."""

    agent_id: str = "default"
    runtime_name: str = ""
    tools_requiring_approval: list[str] = field(default_factory=list)
    timeout: float = 300.0
    tool_hooks: dict[str, Any] = field(default_factory=dict)
    audit_log_path: str = field(default_factory=_default_audit_log_path)
    actor: str | None = field(default=None)
    current_delegations: list[str] = field(default_factory=list)
    # JWT token used to authenticate requests to the datalayer-ai-agents backend
    # so that newly-created approvals are broadcast to remote UI panels.
    user_jwt_token: str | None = field(default=None)

    agent_sudo_policy_path: str | None = field(default=None)
    agent_sudo_audit_log_path: str | None = field(default=None)
    agent_sudo_delegations_file: str | None = field(default=None)
    agent_sudo_pending_approvals_file: str | None = field(default=None)

    @classmethod
    def from_env(cls) -> ToolApprovalConfig:
        """Read the configuration from the environment."""
        import os

        # The runtime's uid, set on the pod by the Operator. An approval is
        # filed under it, which is what the platform knows the runtime by.
        runtime_name = os.environ.get("DATALAYER_RUNTIME_ID") or ""

        return cls(
            agent_id=os.environ.get("AGENT_ID", "default"),
            runtime_name=runtime_name,
            actor=os.environ.get("DATALAYER_ACTOR") or os.environ.get("USER") or None,
            audit_log_path=os.environ.get(
                "DATALAYER_TOOL_APPROVAL_AUDIT_LOG",
                _default_audit_log_path(),
            ),
            # DATALAYER_USER_TOKEN is populated by the configure-from-spec endpoint
            # so that the approval manager can authenticate against ai-agents.
            user_jwt_token=os.environ.get("DATALAYER_USER_TOKEN") or None,
        )

    @classmethod
    def from_spec(cls, spec_config: dict) -> ToolApprovalConfig:
        """Build from Agentspec configuration.

        Expected structure::

            tool_approval:
              tools:
                - "deploy.*"
                - "send_email"
                - "write_file"
              timeout: 300
        """
        base = cls.from_env()
        base.tools_requiring_approval = spec_config.get("tools", [])
        base.timeout = _parse_timeout_hms(spec_config.get("timeout"), default=300.0)
        if isinstance(spec_config.get("tool_hooks"), dict):
            base.tool_hooks = spec_config.get("tool_hooks") or {}
        if isinstance(spec_config.get("toolHooks"), dict):
            base.tool_hooks = spec_config.get("toolHooks") or {}
        audit_log_path = spec_config.get("audit_log_path")
        if isinstance(audit_log_path, str):
            base.audit_log_path = audit_log_path
        audit_log_path_camel = spec_config.get("auditLogPath")
        if isinstance(audit_log_path_camel, str):
            base.audit_log_path = audit_log_path_camel
        actor = spec_config.get("actor")
        if isinstance(actor, str):
            base.actor = actor
        current_delegations = spec_config.get("current_delegations")
        if isinstance(current_delegations, list):
            base.current_delegations = [str(item) for item in current_delegations]
        current_delegations_camel = spec_config.get("currentDelegations")
        if isinstance(current_delegations_camel, list):
            base.current_delegations = [str(item) for item in current_delegations_camel]

        agent_sudo_policy_path = spec_config.get(
            "agent_sudo_policy_path"
        ) or spec_config.get("agentSudoPolicyPath")
        if isinstance(agent_sudo_policy_path, str):
            base.agent_sudo_policy_path = agent_sudo_policy_path

        agent_sudo_audit_log_path = spec_config.get(
            "agent_sudo_audit_log_path"
        ) or spec_config.get("agentSudoAuditLogPath")
        if isinstance(agent_sudo_audit_log_path, str):
            base.agent_sudo_audit_log_path = agent_sudo_audit_log_path

        agent_sudo_delegations_file = spec_config.get(
            "agent_sudo_delegations_file"
        ) or spec_config.get("agentSudoDelegationsFile")
        if isinstance(agent_sudo_delegations_file, str):
            base.agent_sudo_delegations_file = agent_sudo_delegations_file

        agent_sudo_pending_approvals_file = spec_config.get(
            "agent_sudo_pending_approvals_file"
        ) or spec_config.get("agentSudoPendingApprovalsFile")
        if isinstance(agent_sudo_pending_approvals_file, str):
            base.agent_sudo_pending_approvals_file = agent_sudo_pending_approvals_file

        return base


# ============================================================================
# Exceptions
# ============================================================================


def unanswered(tool_name: str) -> str:
    """The sentence of a call whose approval nobody answered in its time."""
    return f"Nobody answered in time whether `{tool_name}` may run, so it did not run."


class ToolApprovalTimeoutError(RefusedError):
    """Raised when the approval request times out."""


class ToolApprovalRejectedError(RefusedError):
    """Raised when the tool call is rejected: by the person asked, or by a policy."""

    def __init__(self, tool_name: str, note: str | None = None, by: str = "A person"):
        """Name the rejected tool, the note given, and who refused it."""
        self.tool_name = tool_name
        self.note = note
        msg = f"{by} refused the call of `{tool_name}`, so it did not run"
        super().__init__(f"{msg}: {note}" if note else f"{msg}.")


class ToolApprovalExecutionReservationError(GuardrailBlockedError):
    """Raised when an approval cannot be reserved before tool execution."""

    def __init__(self, tool_name: str, approval_id: str | None = None):
        """Name the tool and approval that could not be reserved."""
        suffix = f" (approval_id={approval_id})" if approval_id else ""
        super().__init__(
            f"Tool '{tool_name}' was blocked because its approval could not be "
            f"reserved for execution{suffix}"
        )


def asker_now(config: ToolApprovalConfig) -> tuple[str, str]:
    """Who asks an approval now, and in which conversation (`_ASKED_BY`)."""
    from agent_runtimes.agents.switches import conversation_in_force

    return (
        _asker_of(_request_token(config.user_jwt_token)),
        conversation_in_force(config.agent_id),
    )


def asker_of_stream(agent_id: str, token: str | None) -> tuple[str, str]:
    """
    Who asks the approvals a transport files as its answer streams.

    Parameters
    ----------
    agent_id : str
        The agent that answers.
    token : str or None
        The token of the request it answers.

    Returns
    -------
    tuple of str
        The same as the guardrail finds for that turn (`asker_now`): an
        approval filed here is one the guardrail reuses for them alone.
    """
    config = ToolApprovalConfig.from_env()
    config.agent_id = agent_id
    config.user_jwt_token = token or config.user_jwt_token
    return asker_now(config)


# ============================================================================
# Approval Manager
# ============================================================================


class ToolApprovalManager:
    """Manages tool approval requests using in-process asyncio.Event signaling.

    When a tool call needs approval, an approval record is created in the
    local in-memory store (visible to WebSocket clients via snapshots).
    The manager then blocks on an asyncio.Event until a WebSocket
    ``tool_approval_decision`` message signals a decision.  No HTTP polling
    is required — the event is signaled entirely in-process.
    """

    def __init__(self, config: ToolApprovalConfig):
        """Keep the configuration."""
        self.config = config

    async def close(self) -> None:
        """Nothing to release: this manager owns no external resources.

        Adapters call ``await approval_manager.close()`` after approval rounds.
        """
        return None

    def requires_approval(self, tool_name: str) -> bool:
        """Check whether a tool requires human approval."""
        tool_name_variants = {
            tool_name,
            tool_name.replace("-", "_"),
            tool_name.replace("_", "-"),
        }
        for pattern in self.config.tools_requiring_approval:
            if any(
                re.search(pattern, variant, re.IGNORECASE)
                for variant in tool_name_variants
            ):
                return True
        return False

    async def request_and_wait(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
        tool_call_id: str | None = None,
        *,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a local approval record and block until a decision arrives.

        ``tool_args`` is what the person is shown. Where that is cut,
        ``arguments`` is the call's whole: what the approval is bound to.

        The decision is delivered by ``signal_approval_event`` which is called
        from the WebSocket stream loop when a ``tool_approval_decision`` message
        is received from the frontend.
        """
        from agent_runtimes.routes.tool_approvals import (
            _APPROVALS,
            _APPROVALS_LOCK,
            ToolApprovalCreateRequest,
            _create_approval,
            file_approval_once,
            register_approval_credentials,
            register_pending_approval_event,
            register_remote_approval_mapping,
            remove_pending_approval_event,
        )

        # Dedup against any recently-approved record for the same tool BEFORE
        # creating a new approval. This catches the case where multiple
        # capabilities (e.g. ToolsGuardrailCapability + MCPToolsGuardrailCapability)
        # both intercept the same tool call and would otherwise each create
        # an independent approval record causing the user to approve twice.
        # Reuse only applies to the same approved tool-call envelope.
        recent_window_seconds = 120.0
        now = datetime.now(timezone.utc)
        # Resolve the user JWT token: prefer per-request context (set by transports
        # like vercel_ai/agui/acp) and fall back to the static config token loaded
        # from env. This ensures MCP and skill capabilities — which build their own
        # ToolApprovalManager via ToolApprovalConfig.from_env() and would otherwise
        # have no token — still forward approvals to the ai-agents backend so the
        # SaaS UI sees them.
        effective_user_jwt = _request_token(self.config.user_jwt_token)
        digest = digest_of(tool_args if arguments is None else arguments)
        asker = asker_now(self.config)
        async with _APPROVALS_LOCK:
            for approval in _APPROVALS.values():
                if approval.status != "approved":
                    continue
                # Another person's approval is theirs, and one given in
                # another conversation is that conversation's: on an agent
                # two people talk to, or one person in two conversations,
                # the same call is asked again.
                if not asked_by_and_current(approval, asker):
                    continue
                if not is_for(
                    approval,
                    digest,
                    agent_id=self.config.agent_id,
                    tool_name=tool_name,
                ):
                    continue
                if tool_call_id and approval.tool_call_id == tool_call_id:
                    logger.info(
                        "[tool-approval:request_and_wait] Tool '%s' already approved "
                        "for the same envelope (approval_id=%s, tool_call_id=%s) — skipping",
                        tool_name,
                        approval.uid,
                        tool_call_id,
                    )
                    return {
                        "status": "approved",
                        "uid": approval.uid,
                        "tool_name": tool_name,
                    }
                try:
                    ts = datetime.fromisoformat(
                        approval.updated_at.replace("Z", "+00:00")
                    )
                    age = (now - ts).total_seconds()
                except Exception as parse_exc:
                    logger.warning(
                        "[tool-approval:request_and_wait] Could not parse updated_at='%s' "
                        "for approval_id=%s: %s",
                        approval.updated_at,
                        approval.uid,
                        parse_exc,
                    )
                    continue
                # A tool the person said must ask (the tool menu, unticking
                # Approved) asks on each call: only the same call is reused.
                if 0 <= age <= recent_window_seconds and not _asked_by_person(
                    self.config.agent_id, tool_name
                ):
                    logger.info(
                        "[tool-approval:request_and_wait] Tool '%s' already approved "
                        "recently for the same envelope (approval_id=%s, age=%.2fs) — skipping",
                        tool_name,
                        approval.uid,
                        age,
                    )
                    return {
                        "status": "approved",
                        "uid": approval.uid,
                        "tool_name": tool_name,
                    }

        req = ToolApprovalCreateRequest(
            agent_id=self.config.agent_id,
            runtime_name=self.config.runtime_name,
            tool_name=tool_name,
            tool_args=tool_args,
            tool_call_id=tool_call_id,
            arguments_digest=digest,
        )
        record = await _create_approval(req, asker)
        approval_id = record.uid

        # Fast-path: if the record was already decided (e.g. continuation turn
        # returned an existing approved/rejected record), skip the wait.
        if record.status == "approved":
            logger.info(
                "Tool '%s' already approved (approval_id=%s) — skipping wait",
                tool_name,
                approval_id,
            )
            return {"status": "approved", "uid": approval_id, "tool_name": tool_name}
        if record.status == "rejected":
            logger.info(
                "Tool '%s' already rejected (approval_id=%s) — skipping wait",
                tool_name,
                approval_id,
            )
            raise ToolApprovalRejectedError(tool_name, record.note)

        # Register waiter first so any mirrored decision can immediately unblock.
        event, result = register_pending_approval_event(approval_id)

        remote_approval_id: str | None = None
        if effective_user_jwt:
            # Always remember the JWT so that even if the upfront forward
            # fails or ai-agents is momentarily unavailable, the eventual
            # decision can still be relayed (lazily forwarding on decision
            # if needed) so all observers see the outcome.
            register_approval_credentials(approval_id, effective_user_jwt)
            # Sync creation to ai-agents first so we can correlate future decisions
            # by its remote approval id even when tool_call_id is missing.
            remote_approval_id = await file_approval_once(
                record, effective_user_jwt, waits_for=self.config.timeout
            )
            # Decided here meanwhile: there is nothing left to listen for.
            if remote_approval_id and not event.is_set():
                # Store the local→remote mapping so that a WS decision arriving
                # on the runtime-local socket is relayed back to the ai-agents
                # backend and becomes visible in the main UI tool-approvals view.
                register_remote_approval_mapping(
                    approval_id, remote_approval_id, effective_user_jwt
                )

        logger.info(
            "Waiting for human approval of tool '%s' (approval_id=%s, timeout=%ss)",
            tool_name,
            approval_id,
            self.config.timeout,
        )
        try:
            await asyncio.wait_for(event.wait(), timeout=self.config.timeout)
        except asyncio.TimeoutError:
            raise ToolApprovalTimeoutError(unanswered(tool_name))
        finally:
            remove_pending_approval_event(approval_id)

        if result.get("approved"):
            logger.info("Tool '%s' approved (approval_id=%s)", tool_name, approval_id)
            return {"status": "approved", "uid": approval_id, "tool_name": tool_name}

        note = result.get("note")
        logger.info(
            "Tool '%s' rejected (approval_id=%s, note=%s)",
            tool_name,
            approval_id,
            note,
        )
        raise ToolApprovalRejectedError(tool_name, note)


# ============================================================================
# Capability
# ============================================================================


@dataclass
class ToolsGuardrailCapability(AbstractCapability[Any]):
    """Capability that gates tool execution behind async human approval.

    When a tool requires approval, an in-memory approval record is created and
    broadcast to WebSocket clients via snapshot.  Execution is suspended on an
    asyncio.Event until the frontend sends a ``tool_approval_decision`` message,
    which signals the event and resumes (or rejects) the tool call.
    """

    config: ToolApprovalConfig = field(default_factory=ToolApprovalConfig)
    _manager: ToolApprovalManager | None = field(default=None, init=False, repr=False)
    _decision_by_tool_call: dict[str, dict[str, Any]] = field(
        default_factory=dict, init=False, repr=False
    )
    _sudo_gateway: Any = field(default=None, init=False, repr=False)
    _sudo_lock: asyncio.Lock = field(
        default_factory=asyncio.Lock, init=False, repr=False
    )

    def _asker(self) -> tuple[str, str]:
        """Who asks now, and in which conversation (`_ASKED_BY`)."""
        return asker_now(self.config)

    def _approval_scope_key(self, ctx: RunContext[Any]) -> str:
        """Derive a stable scope key for chat-local approval reuse."""
        for attr_name in ("conversation_id", "session_id", "thread_id", "chat_id"):
            value = getattr(ctx, attr_name, None)
            if isinstance(value, str) and value.strip():
                return f"{attr_name}:{value.strip()}"
        agent_id = self.config.agent_id or "default-agent"
        return f"agent:{agent_id}"

    def _has_tool_grant(self, *, scope_key: str, tool_name: str, digest: str) -> bool:
        """Tell whether the scope already holds a grant for this call."""
        return has_tool_grant_for_scope(scope_key, tool_name, digest, self._asker())

    def _remember_tool_grant(
        self, *, scope_key: str, tool_name: str, digest: str, approval: Any = None
    ) -> None:
        """Remember a grant for this call in the scope, from when its approval was answered."""
        key = _grant_key(tool_name, digest, self._asker())
        age = _seconds_since_answered(approval) if approval is not None else None
        since = time.monotonic() - (age or 0.0)
        _APPROVED_TOOL_GRANTS_BY_SCOPE.setdefault(scope_key, {})[key] = since

    def __post_init__(self) -> None:
        """Check the configured hooks."""
        has_agent_sudo_local = False
        hooks = self.config.tool_hooks or {}
        for phase, steps in hooks.items():
            normalized_steps = _normalize_hook_steps(steps)
            for step in normalized_steps:
                if step.get("handler") == "agent_sudo_local":
                    has_agent_sudo_local = True
                    break
        if has_agent_sudo_local:
            try:
                import agent_sudo  # noqa: F401
            except ImportError as exc:
                raise ImportError(
                    "The 'agent-sudo' package is required but not installed because "
                    "'handler: agent_sudo_local' is explicitly configured."
                ) from exc

    def _get_manager(self) -> ToolApprovalManager:
        """Return the approval manager, made on first use."""
        if self._manager is None:
            self._manager = ToolApprovalManager(self.config)
        return self._manager

    def _build_authorization_request(
        self,
        *,
        ctx: RunContext[Any],
        call: ToolCallPart,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        """Build the payload hooks decide a tool call on."""
        actor = self.config.actor or os.environ.get("USER") or "unknown"
        run_id = (
            getattr(ctx, "run_id", None)
            or getattr(ctx, "conversation_id", None)
            or getattr(call, "tool_call_id", None)
        )
        resource = _extract_resource(call.tool_name, args)
        risk_class = _risk_class_for_tool(call.tool_name, args)
        current_delegations = list(self.config.current_delegations or [])

        return {
            "actor": actor,
            "tool": call.tool_name,
            "arguments": args,
            "resource": resource,
            "current_delegations": current_delegations,
            "risk_class": risk_class,
            "run_id": run_id,
            "tool_call_id": getattr(call, "tool_call_id", None),
            "agent_id": self.config.agent_id,
            "runtime_name": self.config.runtime_name,
        }

    def _get_steps_for_phase(
        self,
        *,
        phase: str,
    ) -> list[dict[str, Any]]:
        """Return the hook steps configured for ``phase``."""
        hooks = self.config.tool_hooks or {}
        return _normalize_hook_steps(hooks.get(phase))

    async def _run_function_hook(
        self,
        function_ref: str,
        payload: dict[str, Any],
        step: dict[str, Any],
    ) -> Any:
        """Call a ``module:function`` hook with the payload."""
        module_name, sep, attr_name = function_ref.partition(":")
        if not sep or not module_name or not attr_name:
            raise ValueError(
                "Hook function must be formatted as 'module.path:function_name'"
            )
        module = importlib.import_module(module_name)
        fn = getattr(module, attr_name)
        raw_kwargs = step.get("kwargs")
        kwargs: dict[str, Any] = raw_kwargs if isinstance(raw_kwargs, dict) else {}
        result = fn(payload, **kwargs)
        if inspect.isawaitable(result):
            result = await result
        return result

    async def _run_python_hook(
        self,
        script: str,
        payload: dict[str, Any],
        step: dict[str, Any],
    ) -> Any:
        """Run an inline Python hook script on the payload."""
        local_vars: dict[str, Any] = {
            "payload": payload,
            "request": payload,
            "decision": None,
            "hook_result": None,
            "step": step,
        }
        # Hook scripts come from trusted spec/tool hook config and run with an isolated local scope.
        exec(script, {}, local_vars)  # nosec B102
        if local_vars.get("hook_result") is not None:
            return local_vars.get("hook_result")
        if local_vars.get("decision") is not None:
            return {"decision": local_vars.get("decision")}
        return None

    async def _run_tool_hooks(
        self,
        *,
        phase: str,
        payload: dict[str, Any],
    ) -> list[Any]:
        """Run the hooks of ``phase`` that apply; return their outputs."""
        steps = self._get_steps_for_phase(phase=phase)
        outputs: list[Any] = []
        tool_name = str(payload.get("tool") or "")

        for step in steps:
            step_tools = _normalize_hook_tool_filter(step.get("tools"))
            if step_tools is not None and tool_name not in set(step_tools):
                continue

            timeout_seconds = _parse_timeout_hms(step.get("timeout"), default=5.0)

            try:
                function_ref = step.get("function")
                python_script = step.get("python")
                handler = step.get("handler")
                if isinstance(function_ref, str):
                    out = await asyncio.wait_for(
                        self._run_function_hook(function_ref, payload, step),
                        timeout=timeout_seconds,
                    )
                elif isinstance(python_script, str):
                    out = await asyncio.wait_for(
                        self._run_python_hook(python_script, payload, step),
                        timeout=timeout_seconds,
                    )
                elif handler == "agent_sudo_local":
                    try:
                        import agent_sudo  # noqa: F401
                    except ImportError as exc:
                        out = {
                            "decision": "deny",
                            "reason": f"agent_sudo_not_installed: {exc}",
                        }
                    else:
                        async with self._sudo_lock:
                            try:
                                if self._sudo_gateway is None:
                                    from agent_sudo.approvals import ApprovalProvider
                                    from agent_sudo.audit import AuditLogger
                                    from agent_sudo.delegations import DelegationStore
                                    from agent_sudo.gateway import PermissionGateway
                                    from agent_sudo.pending_approvals import (
                                        PendingApprovalStore,
                                    )
                                    from agent_sudo.policy import (
                                        load_default_policy,
                                        load_policy,
                                    )

                                    # Resolve policy path
                                    policy_path = (
                                        step.get("agent_sudo_policy_path")
                                        or step.get("agentSudoPolicyPath")
                                        or self.config.agent_sudo_policy_path
                                    )
                                    policy = (
                                        load_policy(Path(policy_path))
                                        if policy_path
                                        else load_default_policy()
                                    )

                                    # Resolve audit log path
                                    audit_log_path = (
                                        step.get("agent_sudo_audit_log_path")
                                        or step.get("agentSudoAuditLogPath")
                                        or self.config.agent_sudo_audit_log_path
                                    )
                                    audit_logger = (
                                        AuditLogger(Path(audit_log_path))
                                        if audit_log_path
                                        else AuditLogger(
                                            Path(".agent-sudo/audit.jsonl")
                                        )
                                    )

                                    # Resolve delegation store path
                                    delegations_file = (
                                        step.get("agent_sudo_delegations_file")
                                        or step.get("agentSudoDelegationsFile")
                                        or self.config.agent_sudo_delegations_file
                                    )
                                    delegation_store = (
                                        DelegationStore(Path(delegations_file))
                                        if delegations_file
                                        else DelegationStore()
                                    )

                                    # Resolve pending approval store path
                                    pending_approvals_file = (
                                        step.get("agent_sudo_pending_approvals_file")
                                        or step.get("agentSudoPendingApprovalsFile")
                                        or self.config.agent_sudo_pending_approvals_file
                                    )
                                    if pending_approvals_file:
                                        pending_approval_store = PendingApprovalStore(
                                            Path(pending_approvals_file),
                                            audit_logger=audit_logger,
                                        )
                                    else:
                                        pending_approval_store = PendingApprovalStore(
                                            audit_logger=audit_logger
                                        )

                                    approvals = ApprovalProvider(
                                        stdin_is_tty=lambda: False
                                    )
                                    self._sudo_gateway = PermissionGateway(
                                        policy=policy,
                                        approvals=approvals,
                                        audit_logger=audit_logger,
                                        delegation_store=delegation_store,
                                        pending_approval_store=pending_approval_store,
                                    )

                                from agent_runtimes.plugins.agent_sudo import (
                                    authorize_tool_call_local,
                                )

                                out = await asyncio.wait_for(
                                    asyncio.to_thread(
                                        authorize_tool_call_local,
                                        payload,
                                        self._sudo_gateway,
                                    ),
                                    timeout=timeout_seconds,
                                )
                            except Exception as exc:
                                out = {
                                    "decision": "deny",
                                    "reason": f"policy_evaluation_crashed: {exc}",
                                }
                else:
                    continue
                outputs.append(out)
            except Exception as exc:
                logger.warning(
                    "[tool-hooks] %s hook step failed for tool '%s': %s",
                    phase,
                    payload.get("tool"),
                    exc,
                )
                _append_audit_log(
                    self.config.audit_log_path,
                    {
                        "ts": _now_iso(),
                        "event": "hook-error",
                        "phase": phase,
                        "tool": payload.get("tool"),
                        "tool_call_id": payload.get("tool_call_id"),
                        "error": str(exc),
                    },
                )

        return outputs

    def _extract_decision(self, outputs: list[Any]) -> tuple[str, str | None]:
        """Return the first decision and note among hook outputs."""
        for output in outputs:
            if isinstance(output, str):
                return _normalize_decision(output), None
            if isinstance(output, dict):
                decision = _normalize_decision(output.get("decision"))
                note = output.get("reason") or output.get("note")
                return decision, str(note) if note else None
        return "approval-needed", None

    def _remember_decision(
        self,
        *,
        tool_call_id: str | None,
        decision: str,
        note: str | None,
        request_payload: dict[str, Any],
    ) -> None:
        """Remember the decision taken for a tool call."""
        if not tool_call_id:
            return
        self._decision_by_tool_call[tool_call_id] = {
            "decision": decision,
            "note": note,
            "request": request_payload,
            "ts": _now_iso(),
        }

    def _log_decision(self, payload: dict[str, Any]) -> None:
        """Write an authorization decision to the audit log."""
        _append_audit_log(
            self.config.audit_log_path,
            {
                "ts": _now_iso(),
                "event": "tool-authorization-decision",
                **payload,
            },
        )

    def _log_execution_result(self, payload: dict[str, Any]) -> str | None:
        """Write an execution result to the audit log; return its ref."""
        execution_ref = f"tool-execution:{uuid4()}"
        payload["execution_ref"] = execution_ref
        persisted = _append_audit_log(
            self.config.audit_log_path,
            {
                "ts": _now_iso(),
                "event": "tool-execution-result",
                **payload,
            },
        )
        if not persisted:
            logger.warning(
                "[tool-approval] Execution result audit receipt could not be persisted"
            )
            return None
        return execution_ref

    async def _reserve_approval_for_execution(
        self,
        *,
        approval_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        tool_call_id: str | None,
        request_payload: dict[str, Any],
    ) -> None:
        """Mark the approval executing, or raise when it cannot be."""
        from agent_runtimes.routes.tool_approvals import _mark_approval_executing

        try:
            reserved = await _mark_approval_executing(
                approval_id,
                agent_id=self.config.agent_id,
                tool_name=tool_name,
                tool_args=arguments,
                execution_tool_call_id=tool_call_id,
            )
        except Exception as exc:
            logger.warning(
                "[tool-approval] Failed to reserve approval_id=%s before execution",
                approval_id,
                exc_info=True,
            )
            raise ToolApprovalExecutionReservationError(tool_name, approval_id) from exc

        if reserved is None:
            raise ToolApprovalExecutionReservationError(tool_name, approval_id)

        self._remember_decision(
            tool_call_id=tool_call_id,
            decision="approval-needed",
            note="approved",
            request_payload=request_payload,
        )

    async def handle_deferred_tool_calls(
        self,
        ctx: RunContext[Any],
        *,
        requests: DeferredToolRequests,
    ) -> DeferredToolResults | None:
        """Inline-handle deferred approvals that already have a local decision.

        This lets pydantic-ai continue the run in a single call when the
        corresponding approval was already approved/rejected (e.g. from a recent
        turn or a mirrored WS decision), while unresolved approvals still bubble
        out as DeferredToolRequests for the stop-the-world flow.
        """
        if not requests.approvals:
            return None

        # A visitor's turn has nobody to ask: a call that waits for a person
        # is refused in the visitor's sentence and the run goes on — deferred,
        # it ended an A2A task whose run takes no `DeferredToolRequests`
        # (Disaster Assessment's *Storm* on the home page).
        from agent_shield.rules import ASK_FIRST

        from agent_runtimes.agents.visitors import (
            in_visitor_turn,
            visitor_refusal,
        )

        if in_visitor_turn():
            refused: dict[str, bool | ToolDenied] = {
                call.tool_call_id: ToolDenied(
                    visitor_refusal(call.tool_name, ["read"], ASK_FIRST)
                )
                for call in requests.approvals
                if getattr(call, "tool_call_id", None)
            }
            if hasattr(requests, "build_results"):
                return requests.build_results(approvals=refused)
            return DeferredToolResults(approvals=refused)

        # Nor has a turn written from a session's channel: its author is no
        # person signed in, and no approval is addressed to anybody.
        from agent_runtimes.sessions.channels import channel_refusal

        if channel_refusal("", ASK_FIRST):
            unasked: dict[str, bool | ToolDenied] = {
                call.tool_call_id: ToolDenied(
                    channel_refusal(call.tool_name, ASK_FIRST)
                )
                for call in requests.approvals
                if getattr(call, "tool_call_id", None)
            }
            if hasattr(requests, "build_results"):
                return requests.build_results(approvals=unasked)
            return DeferredToolResults(approvals=unasked)

        manager = self._get_manager()
        approvals: dict[str, bool | ToolDenied] = {}
        now = datetime.now(timezone.utc)
        recent_window_seconds = 120.0
        approval_scope_key = self._approval_scope_key(ctx)
        asker = self._asker()

        from agent_runtimes.routes.tool_approvals import (
            _APPROVALS,
            _APPROVALS_LOCK,
        )

        async with _APPROVALS_LOCK:
            records = list(_APPROVALS.values())

        for call in requests.approvals:
            if not manager.requires_approval(call.tool_name):
                continue

            call_tool_id = getattr(call, "tool_call_id", None)
            digest = digest_of(getattr(call, "args", {}))

            # Chat-scoped reuse: once this exact tool+args was approved by a
            # human in this chat, auto-approve later identical calls.
            if call_tool_id and self._has_tool_grant(
                scope_key=approval_scope_key,
                tool_name=call.tool_name,
                digest=digest,
            ):
                logger.info(
                    "[tool-approval] Reusing chat grant for deferred tool='%s' "
                    "scope=%s tool_call_id=%s — auto-approving",
                    call.tool_name,
                    approval_scope_key,
                    call_tool_id,
                )
                approvals[call_tool_id] = True
                continue

            matched = None

            # Strong match: same tool_call_id and same tool-call envelope.
            if call_tool_id:
                for approval in records:
                    if approval.status in {"deleted", "pending"}:
                        continue
                    if approval.tool_call_id != call_tool_id:
                        continue
                    if not asked_by_and_current(approval, asker):
                        # Another person's, another conversation's, or its time is over.
                        continue
                    if not is_for(
                        approval,
                        digest,
                        agent_id=self.config.agent_id,
                        tool_name=call.tool_name,
                        tool_call_id=call_tool_id,
                    ):
                        continue
                    matched = approval
                    break

            # Fallback: recent approved/rejected decision for same tool name.
            if matched is None:
                for approval in records:
                    if approval.status not in {"approved", "rejected"}:
                        continue
                    if not asked_by_and_current(approval, asker):
                        # Another person's, another conversation's, or its time is over.
                        continue
                    if not is_for(
                        approval,
                        digest,
                        agent_id=self.config.agent_id,
                        tool_name=call.tool_name,
                    ):
                        continue
                    try:
                        ts = datetime.fromisoformat(
                            approval.updated_at.replace("Z", "+00:00")
                        )
                        age_seconds = (now - ts).total_seconds()
                    except Exception:
                        age_seconds = 0.0
                    if 0 <= age_seconds <= recent_window_seconds:
                        matched = approval
                        break

            if matched is None:
                continue

            # pydantic-ai result maps are keyed by tool_call_id.
            if not call_tool_id:
                continue

            if matched.status == "approved":
                approvals[call_tool_id] = True
                # Remember the grant so future turns in this chat skip the prompt.
                self._remember_tool_grant(
                    scope_key=approval_scope_key,
                    tool_name=call.tool_name,
                    digest=digest,
                    approval=matched,
                )
            elif matched.status == "rejected":
                approvals[call_tool_id] = ToolDenied(
                    matched.note or "Tool call denied by reviewer"
                )

        if not approvals:
            return None

        if hasattr(requests, "build_results"):
            return requests.build_results(approvals=approvals)

        return DeferredToolResults(approvals=approvals)

    async def before_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        """Decide a tool call before it runs: allow, ask or refuse."""
        manager = self._get_manager()
        if not manager.requires_approval(call.tool_name):
            return args

        # If this tool call was already approved (DeferredToolRequests continuation),
        # skip the approval gate so the tool executes without creating a new record.
        #
        # In some continuation paths, pydantic-ai can re-emit the same logical
        # approval turn with a different tool_call_id. To avoid duplicate prompts,
        # we also allow a narrow fallback: same tool and whole arguments that
        # was approved very recently.
        tool_call_id = getattr(call, "tool_call_id", None)
        from agent_runtimes.routes.tool_approvals import (
            _APPROVALS,
            _APPROVALS_LOCK,
        )

        safe_args = shown(args)
        digest = digest_of(args)
        approval_scope_key = self._approval_scope_key(ctx)

        auth_request = self._build_authorization_request(
            ctx=ctx,
            call=call,
            args=safe_args,
        )
        hook_outputs = await self._run_tool_hooks(
            phase="before_tool_execute",
            payload=auth_request,
        )
        hook_decision, hook_note = self._extract_decision(hook_outputs)

        self._log_decision(
            {
                "agent_id": self.config.agent_id,
                "tool": call.tool_name,
                "tool_call_id": getattr(call, "tool_call_id", None),
                "decision": hook_decision,
                "note": hook_note,
                "actor": auth_request.get("actor"),
                "resource": auth_request.get("resource"),
                "risk_class": auth_request.get("risk_class"),
                "current_delegations": auth_request.get("current_delegations"),
                "arguments": safe_args,
            }
        )

        if hook_decision in {"allow", "delegated-allow"}:
            # Persist grant for this chat scope so subsequent identical calls in
            # the same chat do not require another prompt.
            self._remember_tool_grant(
                scope_key=approval_scope_key,
                tool_name=call.tool_name,
                digest=digest,
            )
            self._remember_decision(
                tool_call_id=getattr(call, "tool_call_id", None),
                decision=hook_decision,
                note=hook_note,
                request_payload=auth_request,
            )
            return args

        if hook_decision == "deny":
            self._remember_decision(
                tool_call_id=getattr(call, "tool_call_id", None),
                decision=hook_decision,
                note=hook_note,
                request_payload=auth_request,
            )
            raise ToolApprovalRejectedError(
                call.tool_name,
                hook_note or "Denied by tool authorization policy hook",
                by="A policy",
            )

        if self._has_tool_grant(
            scope_key=approval_scope_key,
            tool_name=call.tool_name,
            digest=digest,
        ):
            logger.info(
                "[tool-approval] Reusing chat grant for tool='%s' scope=%s "
                "tool_call_id=%s — skipping re-approval",
                call.tool_name,
                approval_scope_key,
                tool_call_id,
            )
            self._remember_decision(
                tool_call_id=getattr(call, "tool_call_id", None),
                decision="delegated-allow",
                note="reused prior human approval in the same chat",
                request_payload=auth_request,
            )
            return args

        recent_window_seconds = 120.0
        now = datetime.now(timezone.utc)
        approval_to_execute: Any = None
        asker = self._asker()

        logger.info(
            "[tool-approval] before_tool_execute entered tool='%s' "
            "tool_call_id=%s (checking dedupe against %d existing records)",
            call.tool_name,
            tool_call_id,
            len(_APPROVALS),
        )

        async with _APPROVALS_LOCK:
            for approval in _APPROVALS.values():
                # Log every candidate for diagnostics
                logger.info(
                    "[tool-approval:dedup-scan] candidate id=%s tool_name=%s "
                    "status=%s tool_call_id=%s updated_at=%s",
                    approval.uid,
                    approval.tool_name,
                    approval.status,
                    approval.tool_call_id,
                    approval.updated_at,
                )

                if approval.status not in ("approved", "pending", "executing"):
                    # Skip rejected/deleted/consumed
                    continue

                if tool_call_id and approval.tool_call_id == tool_call_id:
                    envelope_matches = is_for(
                        approval,
                        digest,
                        agent_id=self.config.agent_id,
                        tool_name=call.tool_name,
                        tool_call_id=tool_call_id,
                    )
                    if not asked_by_and_current(approval, asker):
                        # Another person's, another conversation's, or its time is over.
                        continue
                    if not envelope_matches:
                        logger.info(
                            "[tool-approval:dedup] matching tool_call_id=%s has "
                            "different tool envelope (approval_id=%s) — not deduping",
                            tool_call_id,
                            approval.uid,
                        )
                        continue
                    if approval.status in ("approved", "executing"):
                        # 'executing' means this same call was already reserved
                        # by another pass/capability — resume idempotently.
                        logger.info(
                            "Tool '%s' already approved via deferred continuation "
                            "for the same envelope (approval_id=%s, tool_call_id=%s) — skipping re-approval",
                            call.tool_name,
                            approval.uid,
                            tool_call_id,
                        )
                        approval_to_execute = approval
                        break
                    # tool_call_id matches but still pending — this is the
                    # original outstanding approval for this very call. Bail
                    # out of the loop and go wait on it rather than creating
                    # a new duplicate record.
                    logger.info(
                        "Tool '%s' has a pending approval already "
                        "(approval_id=%s, tool_call_id=%s) — waiting on existing",
                        call.tool_name,
                        approval.uid,
                        tool_call_id,
                    )
                    break

                if approval.status != "approved":
                    continue
                if not asked_by_and_current(approval, asker):
                    # Another person's, another conversation's, or its time is over.
                    continue

                # Fallback dedupe for continuation turns where tool_call_id is
                # regenerated by the framework. Match by tool_name + normalized
                # args + recent time window so approvals stay bound to the
                # approved call envelope.
                if not is_for(
                    approval,
                    digest,
                    agent_id=self.config.agent_id,
                    tool_name=call.tool_name,
                ):
                    continue

                updated_at = approval.updated_at
                try:
                    ts = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                except Exception as parse_exc:
                    logger.warning(
                        "[tool-approval:dedup] Could not parse updated_at='%s' "
                        "for approval_id=%s: %s",
                        updated_at,
                        approval.uid,
                        parse_exc,
                    )
                    continue
                age_seconds = (now - ts).total_seconds()
                if 0 <= age_seconds <= recent_window_seconds:
                    logger.info(
                        "Tool '%s' already approved recently for the same envelope "
                        "(approval_id=%s, age=%.2fs) — skipping re-approval",
                        call.tool_name,
                        approval.uid,
                        age_seconds,
                    )
                    approval_to_execute = approval
                    break
                else:
                    logger.info(
                        "[tool-approval:dedup] candidate approval_id=%s tool='%s' "
                        "outside window (age=%.2fs > %.2fs) — not deduping",
                        approval.uid,
                        approval.tool_name,
                        age_seconds,
                        recent_window_seconds,
                    )

        if approval_to_execute is not None:
            await self._reserve_approval_for_execution(
                approval_id=approval_to_execute.uid,
                tool_name=call.tool_name,
                arguments=args,
                tool_call_id=tool_call_id,
                request_payload=auth_request,
            )
            self._remember_tool_grant(
                scope_key=approval_scope_key,
                tool_name=call.tool_name,
                digest=digest,
                approval=approval_to_execute,
            )
            return args

        logger.info(
            "[tool-approval] No dedupe match for tool='%s' tool_call_id=%s — "
            "requesting new approval",
            call.tool_name,
            tool_call_id,
        )
        from agent_runtimes.agents.enforcement import catalogue_classes

        approval_result = await manager.request_and_wait(
            call.tool_name,
            filed(
                args,
                classes=catalogue_classes(call.tool_name, args),
                tool_def=tool_def,
            ),
            tool_call_id,
            arguments=args,
        )

        approval_id = (
            approval_result.get("uid") if isinstance(approval_result, dict) else None
        )
        if not isinstance(approval_id, str) or not approval_id:
            raise ToolApprovalExecutionReservationError(call.tool_name)
        await self._reserve_approval_for_execution(
            approval_id=approval_id,
            tool_name=call.tool_name,
            arguments=args,
            tool_call_id=tool_call_id,
            request_payload=auth_request,
        )
        self._remember_tool_grant(
            scope_key=approval_scope_key,
            tool_name=call.tool_name,
            digest=digest,
            approval=_APPROVALS.get(approval_id),
        )

        self._log_decision(
            {
                "agent_id": self.config.agent_id,
                "tool": call.tool_name,
                "tool_call_id": tool_call_id,
                "decision": "approval-needed",
                "final": "approved",
                "actor": auth_request.get("actor"),
                "resource": auth_request.get("resource"),
                "risk_class": auth_request.get("risk_class"),
                "current_delegations": auth_request.get("current_delegations"),
                "arguments": safe_args,
            }
        )
        return args

    async def after_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        result: Any,
    ) -> Any:
        """Run the after hooks and log the tool's result."""
        tool_call_id = getattr(call, "tool_call_id", None)
        decision_entry = (
            self._decision_by_tool_call.get(tool_call_id) if tool_call_id else None
        )
        request_payload = (
            decision_entry.get("request")
            if isinstance(decision_entry, dict)
            else self._build_authorization_request(
                ctx=ctx,
                call=call,
                args=shown(args),
            )
        )

        result_payload = {
            "agent_id": self.config.agent_id,
            "tool": call.tool_name,
            "tool_call_id": tool_call_id,
            "decision": (
                decision_entry.get("decision")
                if isinstance(decision_entry, dict)
                else "approval-needed"
            ),
            "status": "success",
            "result": cut(str(result), 4000),
            "request": request_payload,
        }
        execution_ref = self._log_execution_result(result_payload)
        if execution_ref is not None:
            try:
                from agent_runtimes.routes.tool_approvals import _mark_approval_consumed

                consumed = await _mark_approval_consumed(
                    agent_id=self.config.agent_id,
                    tool_name=call.tool_name,
                    tool_args=args,
                    tool_call_id=tool_call_id,
                    execution_status="success",
                    execution_ref=execution_ref,
                )
                if consumed is None and isinstance(decision_entry, dict):
                    if decision_entry.get("decision") == "approval-needed":
                        logger.warning(
                            "[tool-approval] Executing approval was not found for "
                            "successful tool_call_id=%s",
                            tool_call_id,
                        )
            except Exception:
                logger.warning(
                    "[tool-approval] Failed to mark approval consumed", exc_info=True
                )

        await self._run_tool_hooks(
            phase="after_tool_execute",
            payload=result_payload,
        )
        if tool_call_id:
            self._decision_by_tool_call.pop(tool_call_id, None)
        return result

    async def on_tool_execute_error(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        error: Exception,
    ) -> Any:
        """Run the error hooks and log the tool's failure, then raise it again."""
        tool_call_id = getattr(call, "tool_call_id", None)
        decision_entry = (
            self._decision_by_tool_call.get(tool_call_id) if tool_call_id else None
        )
        request_payload = (
            decision_entry.get("request")
            if isinstance(decision_entry, dict)
            else self._build_authorization_request(
                ctx=ctx,
                call=call,
                args=shown(args),
            )
        )

        error_payload = {
            "agent_id": self.config.agent_id,
            "tool": call.tool_name,
            "tool_call_id": tool_call_id,
            "decision": (
                decision_entry.get("decision")
                if isinstance(decision_entry, dict)
                else "approval-needed"
            ),
            "status": "error",
            "error": str(error),
            "error_type": type(error).__name__,
            "request": request_payload,
        }
        execution_ref = self._log_execution_result(error_payload)
        if execution_ref is not None:
            try:
                from agent_runtimes.routes.tool_approvals import _mark_approval_consumed

                consumed = await _mark_approval_consumed(
                    agent_id=self.config.agent_id,
                    tool_name=call.tool_name,
                    tool_args=args,
                    tool_call_id=tool_call_id,
                    execution_status="error",
                    execution_ref=execution_ref,
                )
                if consumed is None and isinstance(decision_entry, dict):
                    if decision_entry.get("decision") == "approval-needed":
                        logger.warning(
                            "[tool-approval] Executing approval was not found for "
                            "failed tool_call_id=%s",
                            tool_call_id,
                        )
            except Exception:
                logger.warning(
                    "[tool-approval] Failed to mark approval consumed", exc_info=True
                )

        await self._run_tool_hooks(
            phase="on_tool_execute_error",
            payload=error_payload,
        )
        if tool_call_id:
            self._decision_by_tool_call.pop(tool_call_id, None)
        # Raised again, never returned: a returned value is the tool's result.
        raise error
