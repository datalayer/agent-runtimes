# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An approval lets through the call it was given for: the whole of it, for who asked, in its conversation."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, AsyncIterator, Iterator, List, cast

import pytest
from agent_shield.approvals import STANDING_SECONDS
from pydantic_ai.messages import ToolCallPart

from agent_runtimes.agents.switches import ConversationSwitches, conversation_switches
from agent_runtimes.guardrails import tool_approvals as guard
from agent_runtimes.guardrails.approved_calls import SHOWN_CHARACTERS, digest_of, shown
from agent_runtimes.guardrails.tool_approvals import (
    ToolApprovalConfig,
    ToolApprovalManager,
    _grant_key,
    has_tool_grant_for_scope,
)
from agent_runtimes.routes import tool_approvals as store
from agent_runtimes.transports._agui_approvals import wrap_agui_stream_with_approvals
from agent_runtimes.transports.vercel_ai import _wrap_streaming_body_with_approvals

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


def test_a_grant_is_for_who_asked_in_their_conversation_and_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    digest = digest_of({"text": "hello"})
    now = [1000.0]
    ada, bob, elsewhere = ("ada", "one"), ("bob", "one"), ("ada", "two")
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    guard._APPROVED_TOOL_GRANTS_BY_SCOPE["chat"] = {
        _grant_key("echo", digest, ada): now[0]
    }
    assert has_tool_grant_for_scope("chat", "echo", digest, ada)
    assert not has_tool_grant_for_scope("chat", "echo", digest, bob)
    assert not has_tool_grant_for_scope("chat", "echo", digest, elsewhere)
    assert not has_tool_grant_for_scope("other", "echo", digest, ada)
    now[0] += STANDING_SECONDS
    assert not has_tool_grant_for_scope("chat", "echo", digest, ada)


# --- the approvals a transport files as it streams ---------------------------------

ARGS = {"text": "hello"}


async def _vercel(call: str, token: str) -> str:
    events = [
        {"type": kind, "toolCallId": call, "toolName": "echo", "input": ARGS}
        for kind in ("tool-input-available", "tool-approval-request")
    ]

    async def body() -> AsyncIterator[str]:
        for event in events:
            yield f"data: {json.dumps(event)}\n\n"

    wrapped = _wrap_streaming_body_with_approvals(
        body(), approval_tool_ids=["echo"], agent_id="a", user_jwt_token=token
    )
    return "".join([chunk async for chunk in wrapped])


async def _agui(call: str, token: str) -> str:
    events = [
        {"type": "TOOL_CALL_START", "toolCallId": call, "toolCallName": "echo"},
        {"type": "TOOL_CALL_ARGS", "toolCallId": call, "delta": json.dumps(ARGS)},
        {"type": "TOOL_CALL_END", "toolCallId": call},
    ]

    async def body() -> AsyncIterator[bytes]:
        for event in events:
            yield f"data: {json.dumps(event)}\n\n".encode()

    wrapped = wrap_agui_stream_with_approvals(
        body(), approval_tool_ids=["echo"], agent_id="a", user_jwt_token=token
    )
    return "".join(
        [
            chunk.decode() if isinstance(chunk, bytes) else chunk
            async for chunk in wrapped
        ]
    )


@pytest.fixture
def unfiled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing is filed with the platform: an address nothing answers at."""
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("DATALAYER_RUN_URL", "http://127.0.0.1:9")


@pytest.mark.parametrize("streamed", (_vercel, _agui))
@pytest.mark.asyncio
async def test_a_streamed_approval_is_reused_for_who_asked_in_their_conversation(
    streamed: Any, unfiled: None
) -> None:
    one, two = ConversationSwitches(key="one"), ConversationSwitches(key="two")
    with conversation_switches("a", one):
        await streamed("call-1", "ada")
    (first,) = store._APPROVALS
    await store._update_approval(first, "approved", None)

    with conversation_switches("a", one):
        await streamed("call-2", "ada")
    assert len(store._APPROVALS) == 1, "the same call, moments later"
    with conversation_switches("a", one):
        await streamed("call-3", "bob")
    assert len(store._APPROVALS) == 2, "another person's"
    with conversation_switches("a", two):
        await streamed("call-4", "ada")
    assert len(store._APPROVALS) == 3, "another conversation's"


@pytest.mark.asyncio
async def test_a_used_approval_past_its_time_is_asked_again(unfiled: None) -> None:
    await _vercel("call-1", "ada")
    (first,) = store._APPROVALS
    used = store._APPROVALS[first].model_copy(
        update={"status": "consumed", "updated_at": _ago(STANDING_SECONDS - 60)}
    )
    store._APPROVALS[first] = used
    await _vercel("call-2", "ada")
    assert len(store._APPROVALS) == 1
    store._APPROVALS[first] = used.model_copy(
        update={"updated_at": _ago(STANDING_SECONDS + 60)}
    )
    await _vercel("call-3", "ada")
    assert len(store._APPROVALS) == 2


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


@pytest.mark.asyncio
async def test_an_approval_nobody_is_known_to_have_asked_lets_nothing_through() -> None:
    record = await store._create_approval(
        store.ToolApprovalCreateRequest(agent_id="a", tool_name="echo", tool_args=ARGS)
    )
    await store._update_approval(record.uid, "approved", None)
    asked: List[str] = []
    await _answered(_manager().request_and_wait("echo", ARGS), asked)
    assert len(asked) == 1 and asked != [record.uid]


async def _filed(asker: Any, call: str = "call-1") -> store.ToolApprovalRecord:
    return await store._create_approval(
        store.ToolApprovalCreateRequest(
            agent_id="a", tool_name="echo", tool_args=ARGS, tool_call_id=call
        ),
        asker,
    )


@pytest.mark.asyncio
async def test_the_id_of_a_call_does_not_say_whose_it_is() -> None:
    ada, bob, elsewhere = ("ada", "one"), ("bob", "one"), ("ada", "two")
    first = await _filed(ada)
    await store._update_approval(first.uid, "approved", None)
    assert (await _filed(ada)).uid == first.uid
    for other in (bob, elsewhere, None):
        assert (await _filed(other)).status == "pending"


@pytest.mark.asyncio
async def test_an_approval_s_time_is_counted_from_its_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ada = guard.asker_now(ToolApprovalConfig(agent_id="a"))
    first = await _filed(ada)
    await store._update_approval(first.uid, "approved", None)
    hour = STANDING_SECONDS / 8

    def answered(ago: float) -> None:
        store._APPROVALS[first.uid] = store._APPROVALS[first.uid].model_copy(
            update={"decided_at": _ago(ago)}
        )

    guardrail = guard.ToolsGuardrailCapability(
        config=ToolApprovalConfig(
            agent_id="a", timeout=0.01, tools_requiring_approval=["echo"]
        )
    )

    async def call(call_id: str) -> Any:
        return await guardrail.before_tool_execute(
            cast(Any, None),
            call=ToolCallPart(tool_name="echo", args=ARGS, tool_call_id=call_id),
            tool_def=cast(Any, None),
            args=dict(ARGS),
        )

    # Resumed seven hours after the yes: it stands one hour more, not eight.
    answered(7 * hour)
    assert await call("call-1") == ARGS
    clock = SimpleNamespace(monotonic=lambda: time.monotonic() + 0.5 * hour)
    monkeypatch.setattr(guard, "time", clock)
    assert await call("call-2") == ARGS
    clock.monotonic = lambda: time.monotonic() + 1.5 * hour
    with pytest.raises(guard.ToolApprovalTimeoutError):
        await call("call-3")
    # Resumed nine hours after it: asked again.
    guard._APPROVED_TOOL_GRANTS_BY_SCOPE.clear()
    store._APPROVALS[first.uid] = store._APPROVALS[first.uid].model_copy(
        update={"status": "approved"}
    )
    answered(9 * hour)
    with pytest.raises(guard.ToolApprovalTimeoutError):
        await call("call-1")
    # Nor does a chat's continuation, which says it was answered just now, make it last.
    store._APPROVALS[first.uid] = store._APPROVALS[first.uid].model_copy(
        update={"status": "approved", "updated_at": _ago(0)}
    )
    with pytest.raises(guard.ToolApprovalTimeoutError):
        await call("call-4")
