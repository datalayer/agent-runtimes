# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An approval forwarded to the platform says when its run stops waiting.

A run waits for its answer for a while, then is refused; the platform was not
told when, and kept the question in the person's list, where a decision
reached nobody.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from agent_runtimes.routes.tool_approvals import (
    ToolApprovalRecord,
    forward_approval_to_ai_agents,
)


@pytest.mark.asyncio
async def test_the_deadline_is_the_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []

    async def post(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        sent.append(json.loads(json.dumps(kwargs["json"])))
        return httpx.Response(
            200, json={"uid": "r-1"}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    asked = ToolApprovalRecord(
        uid="a-1",
        agent_id="helper",
        tool_name="tavily_search",
        tool_call_id="call-1",
        created_at="",
        updated_at="",
    )
    before = datetime.now(timezone.utc)
    assert await forward_approval_to_ai_agents(asked, "t", waits_for=300) == "r-1"
    until = datetime.fromisoformat(sent[0]["expires_at"])
    assert timedelta(seconds=299) < until - before < timedelta(seconds=310)
    assert sent[0]["tool_call_id"] == "call-1"

    # One that waits with no end says none.
    await forward_approval_to_ai_agents(asked, "t")
    assert "expires_at" not in sent[1]
