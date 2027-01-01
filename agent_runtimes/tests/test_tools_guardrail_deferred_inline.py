# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Tests for inline deferred approval handling in ToolsGuardrailCapability."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic_ai import DeferredToolRequests
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDenied

from agent_runtimes.guardrails.tool_approvals import (
    _APPROVED_TOOL_GRANTS_BY_SCOPE,
    ToolApprovalConfig,
    ToolsGuardrailCapability,
    asker_now,
    remember_asker,
)
from agent_runtimes.routes.tool_approvals import (
    _APPROVALS,
    _APPROVALS_LOCK,
    ToolApprovalCreateRequest,
    ToolApprovalRecord,
    _create_approval,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


async def _reset_approvals() -> None:
    async with _APPROVALS_LOCK:
        _APPROVALS.clear()
    # Cross-turn grants are process-global; clear them so tests stay isolated.
    _APPROVED_TOOL_GRANTS_BY_SCOPE.clear()


async def _put_record(record: ToolApprovalRecord) -> None:
    """Keep an approval, asked by whoever asks in the test."""
    config = ToolApprovalConfig(agent_id=record.agent_id)
    remember_asker(record.uid, asker_now(config))
    async with _APPROVALS_LOCK:
        _APPROVALS[record.uid] = record


def _capability() -> ToolsGuardrailCapability:
    return ToolsGuardrailCapability(
        config=ToolApprovalConfig(
            agent_id="agent-1",
            tools_requiring_approval=["runtime-sensitive-echo"],
        )
    )


@pytest.mark.asyncio
async def test_inline_handle_uses_existing_approved_decision() -> None:
    await _reset_approvals()
    try:
        await _put_record(
            ToolApprovalRecord(
                uid="approval-1",
                agent_id="agent-1",
                runtime_name="",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-1",
                status="approved",
                note=None,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

        capability = _capability()
        requests = DeferredToolRequests(
            approvals=[
                ToolCallPart(
                    tool_name="runtime_sensitive_echo",
                    args={"text": "hello"},
                    tool_call_id="tool-1",
                )
            ]
        )

        result = await capability.handle_deferred_tool_calls(
            None,
            requests=requests,
        )

        assert result is not None
        assert result.approvals == {"tool-1": True}
    finally:
        await _reset_approvals()


@pytest.mark.asyncio
async def test_inline_handle_does_not_reuse_same_tool_call_id_with_changed_args() -> (
    None
):
    """Changed args must not reuse an approved deferred decision."""
    await _reset_approvals()
    try:
        await _put_record(
            ToolApprovalRecord(
                uid="approval-args-old",
                agent_id="agent-1",
                runtime_name="",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-args",
                status="approved",
                note=None,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

        capability = _capability()
        requests = DeferredToolRequests(
            approvals=[
                ToolCallPart(
                    tool_name="runtime_sensitive_echo",
                    args={"text": "danger"},
                    tool_call_id="tool-args",
                )
            ]
        )

        result = await capability.handle_deferred_tool_calls(
            None,
            requests=requests,
        )

        assert result is None
    finally:
        await _reset_approvals()


@pytest.mark.asyncio
async def test_inline_handle_uses_existing_rejected_decision() -> None:
    await _reset_approvals()
    try:
        await _put_record(
            ToolApprovalRecord(
                uid="approval-2",
                agent_id="agent-1",
                runtime_name="",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-2",
                status="rejected",
                note="Not allowed",
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

        capability = _capability()
        requests = DeferredToolRequests(
            approvals=[
                ToolCallPart(
                    tool_name="runtime_sensitive_echo",
                    args={"text": "hello"},
                    tool_call_id="tool-2",
                )
            ]
        )

        result = await capability.handle_deferred_tool_calls(
            None,
            requests=requests,
        )

        assert result is not None
        denied = result.approvals["tool-2"]
        assert isinstance(denied, ToolDenied)
        assert denied.message == "Not allowed"
    finally:
        await _reset_approvals()


@pytest.mark.asyncio
async def test_inline_handle_leaves_unresolved_requests_to_caller() -> None:
    await _reset_approvals()
    capability = _capability()
    requests = DeferredToolRequests(
        approvals=[
            ToolCallPart(
                tool_name="runtime_sensitive_echo",
                args={"text": "hello"},
                tool_call_id="tool-3",
            )
        ]
    )

    result = await capability.handle_deferred_tool_calls(
        None,
        requests=requests,
    )

    assert result is None


@pytest.mark.asyncio
async def test_inline_handle_accepts_json_string_args() -> None:
    await _reset_approvals()
    try:
        await _put_record(
            ToolApprovalRecord(
                uid="approval-4",
                agent_id="agent-1",
                runtime_name="",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello", "reason": "audit"},
                tool_call_id="tool-4",
                status="approved",
                note=None,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

        capability = _capability()
        requests = DeferredToolRequests(
            approvals=[
                ToolCallPart(
                    tool_name="runtime_sensitive_echo",
                    args='{"text":"hello","reason":"audit"}',
                    tool_call_id="tool-4",
                )
            ]
        )

        result = await capability.handle_deferred_tool_calls(
            None,
            requests=requests,
        )

        assert result is not None
        assert result.approvals == {"tool-4": True}
    finally:
        await _reset_approvals()


@pytest.mark.asyncio
async def test_inline_handle_json_string_args_without_match_returns_none() -> None:
    await _reset_approvals()
    capability = _capability()
    requests = DeferredToolRequests(
        approvals=[
            ToolCallPart(
                tool_name="runtime_sensitive_echo",
                args='{"text":"hello","reason":"audit"}',
                tool_call_id="tool-5",
            )
        ]
    )

    result = await capability.handle_deferred_tool_calls(
        None,
        requests=requests,
    )

    assert result is None


@pytest.mark.asyncio
async def test_create_approval_reuses_existing_record_for_matching_envelope() -> None:
    """A matching approval envelope reuses the existing record."""
    await _reset_approvals()
    try:
        await _put_record(
            ToolApprovalRecord(
                uid="approval-create-existing",
                agent_id="agent-1",
                runtime_name="",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-create",
                status="approved",
                note=None,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

        record = await _create_approval(
            ToolApprovalCreateRequest(
                agent_id="agent-1",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-create",
            ),
            asker_now(ToolApprovalConfig(agent_id="agent-1")),
        )

        assert record.uid == "approval-create-existing"
    finally:
        await _reset_approvals()


@pytest.mark.asyncio
async def test_create_approval_mints_new_record_for_changed_args() -> None:
    """Changed args with the same tool_call_id mint a new approval."""
    await _reset_approvals()
    try:
        await _put_record(
            ToolApprovalRecord(
                uid="approval-create-old",
                agent_id="agent-1",
                runtime_name="",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-create",
                status="approved",
                note=None,
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

        record = await _create_approval(
            ToolApprovalCreateRequest(
                agent_id="agent-1",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "danger"},
                tool_call_id="tool-create",
            )
        )

        assert record.uid != "approval-create-old"
        assert record.status == "pending"
        assert record.tool_args == {"text": "danger"}
    finally:
        await _reset_approvals()


@pytest.mark.asyncio
async def test_create_approval_does_not_reuse_executing_record() -> None:
    """An in-flight execution can never authorize a new tool attempt."""
    await _reset_approvals()
    try:
        await _put_record(
            ToolApprovalRecord(
                uid="approval-create-executing",
                agent_id="agent-1",
                runtime_name="",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-create",
                status="executing",
                note=None,
                execution_started_at=_now_iso(),
                execution_tool_call_id="tool-create",
                created_at=_now_iso(),
                updated_at=_now_iso(),
            )
        )

        record = await _create_approval(
            ToolApprovalCreateRequest(
                agent_id="agent-1",
                tool_name="runtime_sensitive_echo",
                tool_args={"text": "hello"},
                tool_call_id="tool-create",
            )
        )

        assert record.uid != "approval-create-executing"
        assert record.status == "pending"
    finally:
        await _reset_approvals()


@pytest.mark.asyncio
async def test_a_visitors_turn_refuses_a_call_that_waits_for_a_person() -> None:
    """Nobody is there to approve for a visitor: the call is refused in the
    visitor's sentence and the run goes on, rather than ending an A2A task
    whose run takes no DeferredToolRequests."""
    from agent_runtimes.agents.visitors import (
        enter_visitor_run,
        leave_visitor_run,
    )

    await _reset_approvals()
    token = enter_visitor_run("visitor-1")
    try:
        requests = DeferredToolRequests(
            approvals=[
                ToolCallPart(
                    tool_name="runtime_sensitive_echo",
                    args={"text": "hello"},
                    tool_call_id="tool-v",
                )
            ]
        )
        result = await _capability().handle_deferred_tool_calls(None, requests=requests)
        assert result is not None
        denied = result.approvals["tool-v"]
        assert isinstance(denied, ToolDenied)
        assert denied.message == (
            "Without an account nobody is asked: `runtime_sensitive_echo` waits "
            "for a person, so it did nothing."
        )
    finally:
        leave_visitor_run(token)
        await _reset_approvals()
