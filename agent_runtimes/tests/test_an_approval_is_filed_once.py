# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An approval decided before the platform has it is filed there once.

A person who approves in the chat at once decides on the runtime while the
approval is still being filed at ai-agents. It was filed a second time to say
the decision, with the agent's own token, which the platform refuses to take a
decision from: two approvals stayed in the person's list for a call that had
run.
"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

import pytest

from agent_runtimes.guardrails.tool_approvals import (
    ToolApprovalConfig,
    ToolApprovalManager,
)
from agent_runtimes.routes import tool_approvals, tool_approvals_listener


def _token(**claims: Any) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{body}.s"


NARROWED = _token(authorization_details=[{"type": "preview"}])
A_PERSONS = _token(sub="person")


@pytest.mark.asyncio
@pytest.mark.parametrize(("token", "told"), [(NARROWED, []), (A_PERSONS, ["remote-1"])])
async def test_a_decision_made_while_it_is_filed_files_nothing_more(
    monkeypatch: pytest.MonkeyPatch, token: str, told: list[str]
) -> None:
    filed: list[str] = []
    relayed: list[str] = []
    under_way = asyncio.Event()
    answer = asyncio.Event()

    async def forward(record: Any, jwt: str, **_: Any) -> str:
        filed.append(record.uid)
        under_way.set()
        await answer.wait()
        return f"remote-{len(filed)}"

    async def relay_over_http(remote_id: str, *_: Any) -> None:
        relayed.append(remote_id)

    async def no_listener(jwt: str) -> None:
        return None

    monkeypatch.setattr(tool_approvals, "forward_approval_to_ai_agents", forward)
    monkeypatch.setattr(tool_approvals, "_relay_decision_over_http", relay_over_http)
    monkeypatch.setattr(tool_approvals_listener, "_no_websocket", lambda: True)
    monkeypatch.setattr(tool_approvals_listener, "ensure_listener", no_listener)
    monkeypatch.setattr(tool_approvals_listener, "release_listener", no_listener)

    manager = ToolApprovalManager(
        ToolApprovalConfig(agent_id="helper", user_jwt_token=token, timeout=5)
    )
    waiting = asyncio.create_task(
        # Its own arguments: a call approved already is not asked again.
        manager.request_and_wait("search", {"q": token}, tool_call_id=f"call-{token}")
    )
    await asyncio.wait_for(under_way.wait(), 5)
    await tool_approvals._update_approval(filed[0], "approved", None)
    answer.set()
    assert (await waiting)["status"] == "approved"
    await asyncio.sleep(0.05)
    assert len(filed) == 1
    assert relayed == told
    assert filed[0] not in tool_approvals._REMOTE_APPROVAL_REGISTRY


@pytest.mark.asyncio
async def test_a_filing_that_failed_is_tried_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = [None, "remote-2"]

    async def forward(*_: Any, **__: Any) -> str | None:
        return answers.pop(0)

    monkeypatch.setattr(tool_approvals, "forward_approval_to_ai_agents", forward)
    record = tool_approvals.ToolApprovalRecord(
        uid="failed-once", agent_id="a", tool_name="t", created_at="", updated_at=""
    )
    assert await tool_approvals.file_approval_once(record, "t") is None
    assert await tool_approvals.file_approval_once(record, "t") == "remote-2"
    assert await tool_approvals.file_approval_once(record, "t") == "remote-2"
    assert answers == []
