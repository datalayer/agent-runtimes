# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An approval lets through the call it was given for: the whole of it, for who asked, in its conversation."""

from __future__ import annotations

import asyncio
from typing import Any, Iterator, List

import pytest
from agent_shield.approvals import STANDING_SECONDS

from agent_runtimes.guardrails import tool_approvals as guard
from agent_runtimes.guardrails.approved_calls import SHOWN_CHARACTERS, digest_of, shown
from agent_runtimes.guardrails.tool_approvals import (
    ToolApprovalConfig,
    ToolApprovalManager,
    _grant_key,
    has_tool_grant_for_scope,
)
from agent_runtimes.routes import tool_approvals as store

LONG = "x" * SHOWN_CHARACTERS


@pytest.fixture(autouse=True)
def empty(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(store, "_APPROVALS", {})
    monkeypatch.setattr(guard, "_ASKED_BY", {})
    monkeypatch.setattr(guard, "_APPROVED_TOOL_GRANTS_BY_SCOPE", {})
    monkeypatch.setattr(guard, "_asked_by_person", lambda agent_id, tool: False)
    yield


def _manager() -> ToolApprovalManager:
    return ToolApprovalManager(ToolApprovalConfig(agent_id="a", timeout=2.0))


async def _answered(asking: Any, asked: List[str]) -> None:
    """Approve each approval as it is asked, and note it."""
    task = asyncio.ensure_future(asking)
    while not task.done():
        for uid, record in list(store._APPROVALS.items()):
            if record.status == "pending":
                asked.append(uid)
                await store._update_approval(uid, "approved", None)
        await asyncio.sleep(0.01)
    task.result()


def test_what_is_shown_is_cut_and_what_is_bound_is_not() -> None:
    first, second = {"text": LONG + "a"}, {"text": LONG + "b"}
    assert shown(first) == shown(second) == {"text": LONG}
    assert digest_of(first) != digest_of(second)
    # The same call, whatever its transport made of it.
    assert digest_of({"n": 1, "to": ["x"]}) == digest_of('{"to": ["x"], "n": "1"}')
    # What is not JSON is compared as it was written.
    assert digest_of("{one") != digest_of("{two")


@pytest.mark.asyncio
async def test_a_call_that_differs_past_what_is_shown_is_asked_again() -> None:
    asked: List[str] = []
    manager = _manager()
    first, second = {"text": LONG + "a"}, {"text": LONG + "b"}
    await _answered(
        manager.request_and_wait("send", shown(first), arguments=first), asked
    )
    assert len(asked) == 1
    await _answered(
        manager.request_and_wait("send", shown(first), arguments=first), asked
    )
    assert len(asked) == 1, "the same call, moments later, is not asked again"
    await _answered(
        manager.request_and_wait("send", shown(second), arguments=second), asked
    )
    assert len(asked) == 2


@pytest.mark.asyncio
async def test_an_approval_is_not_used_for_another_call() -> None:
    asked: List[str] = []
    first, second = {"text": LONG + "a"}, {"text": LONG + "b"}
    await _answered(
        _manager().request_and_wait("send", shown(first), arguments=first), asked
    )
    reserve = store._mark_approval_executing
    assert (
        await reserve(asked[0], agent_id="a", tool_name="send", tool_args=second)
        is None
    )
    assert await reserve(asked[0], agent_id="a", tool_name="send", tool_args=first)


def test_the_digest_is_never_sent() -> None:
    record = store.ToolApprovalRecord(
        uid="1", agent_id="a", tool_name="t", created_at="", updated_at=""
    ).model_copy(update={"arguments_digest": "d"})
    assert record.digest == "d"
    assert "arguments_digest" not in record.model_dump()


def test_a_grant_is_for_who_asked_and_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    digest = digest_of({"text": "hello"})
    now = [1000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    guard._APPROVED_TOOL_GRANTS_BY_SCOPE["chat"] = {
        _grant_key("echo", digest, "ada"): now[0]
    }
    assert has_tool_grant_for_scope("chat", "echo", digest, "ada")
    assert not has_tool_grant_for_scope("chat", "echo", digest, "bob")
    assert not has_tool_grant_for_scope("other", "echo", digest, "ada")
    now[0] += STANDING_SECONDS
    assert not has_tool_grant_for_scope("chat", "echo", digest, "ada")
