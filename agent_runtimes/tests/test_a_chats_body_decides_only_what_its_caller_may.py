# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A chat's continuation decides an approval only for its own agent, and never a refusal.

The body of a chat's continuation says ``approval-responded`` for the tool calls
its person answered (the Vercel AI SDK's way, and AG-UI's too): the runtime takes
it as the decision (`transports.vercel_ai._presignal_deferred_approvals`). That
is the caller's word, so it decides nothing it may not: another agent's pending
approval stays pending, a call a person rejected stays rejected, and in a
visitor's turn — where nobody is asked — nothing is decided at all.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from agent_runtimes.agents.visitors import enter_visitor_run, leave_visitor_run
from agent_runtimes.context.identities import set_request_user_jwt
from agent_runtimes.guardrails import tool_approvals as guard
from agent_runtimes.routes import tool_approvals
from agent_runtimes.routes.tool_approvals import ToolApprovalRecord
from agent_runtimes.transports.vercel_ai import _presignal_deferred_approvals

NOW = "2026-12-26T00:00:00Z"


def _record(record_id: str, agent_id: str, status: str = "pending") -> Any:
    """An approval, asked by whoever chats in the test."""
    guard.remember_asker(record_id, guard.asker_of_stream(agent_id, None))
    return ToolApprovalRecord(
        uid=record_id,
        agent_id=agent_id,
        tool_name="send_mail",
        tool_call_id=f"call-{record_id}",
        status=status,
        created_at=NOW,
        updated_at=NOW,
    )


def _approved(*record_ids: str) -> dict[str, Any]:
    """A continuation whose person approved these records."""
    return {
        "messages": [
            {
                "role": "assistant",
                "parts": [
                    {
                        "type": "dynamic-tool",
                        "state": "approval-responded",
                        "toolCallId": f"call-{record_id}",
                        "approval": {"id": record_id, "approved": True},
                    }
                    for record_id in record_ids
                ],
            }
        ]
    }


@pytest.fixture
def decided(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The approvals' store, empty, and what the decision path is asked."""
    asked: list[tuple[str, str]] = []

    async def update(record_id: str, status: str, note: Any = None) -> Any:
        asked.append((record_id, status))
        record = tool_approvals._APPROVALS[record_id]
        tool_approvals._APPROVALS[record_id] = record.model_copy(
            update={"status": status}
        )
        return tool_approvals._APPROVALS[record_id]

    monkeypatch.setattr(tool_approvals, "_APPROVALS", {})
    monkeypatch.setattr(tool_approvals, "_update_approval", update)
    monkeypatch.setattr(tool_approvals, "signal_approval_event", lambda *a, **k: None)
    return asked


def test_a_chat_with_one_agent_decides_nothing_of_anothers(
    decided: list[tuple[str, str]],
) -> None:
    tool_approvals._APPROVALS["mine"] = _record("mine", "agent-a")
    tool_approvals._APPROVALS["theirs"] = _record("theirs", "agent-b")

    asyncio.run(_presignal_deferred_approvals(_approved("mine", "theirs"), "agent-a"))

    assert decided == [("mine", "approved")]
    assert tool_approvals._APPROVALS["theirs"].status == "pending"


def test_a_person_s_chat_answers_nothing_another_person_asked(
    decided: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "_ASKED_BY", {})
    ada = guard.asker_of_stream("agent-a", "ada")
    for name, asker in (("hers", ada), ("his", guard.asker_of_stream("agent-a", "bo"))):
        tool_approvals._APPROVALS[name] = _record(name, "agent-a")
        guard._ASKED_BY[name] = asker
    tool_approvals._APPROVALS["whose"] = _record("whose", "agent-a")
    del guard._ASKED_BY["whose"]

    async def as_ada() -> None:
        set_request_user_jwt("ada")
        await _presignal_deferred_approvals(
            _approved("hers", "his", "whose"), "agent-a"
        )

    asyncio.run(as_ada())

    assert decided == [("hers", "approved")]


def test_a_rejected_call_stays_rejected_whatever_the_body_says(
    decided: list[tuple[str, str]],
) -> None:
    tool_approvals._APPROVALS["refused"] = _record("refused", "agent-a", "rejected")

    asyncio.run(_presignal_deferred_approvals(_approved("refused"), "agent-a"))

    assert decided == []
    assert tool_approvals._APPROVALS["refused"].status == "rejected"


def test_an_approved_call_is_still_refreshed_for_its_continuation(
    decided: list[tuple[str, str]],
) -> None:
    tool_approvals._APPROVALS["done"] = _record("done", "agent-a", "approved")

    asyncio.run(_presignal_deferred_approvals(_approved("done"), "agent-a"))

    assert tool_approvals._APPROVALS["done"].status == "approved"
    assert tool_approvals._APPROVALS["done"].updated_at != NOW


def test_a_visitors_turn_decides_nothing(decided: list[tuple[str, str]]) -> None:
    tool_approvals._APPROVALS["mine"] = _record("mine", "agent-a")

    async def as_a_visitor() -> None:
        token = enter_visitor_run("embed:visit-1")
        try:
            await _presignal_deferred_approvals(_approved("mine"), "agent-a")
        finally:
            leave_visitor_run(token)

    asyncio.run(as_a_visitor())

    assert decided == []
    assert tool_approvals._APPROVALS["mine"].status == "pending"
