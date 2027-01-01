# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A deferred call is an approval of ai-agents, settled by the decision heard there.

With a person's token, a call the agent's policy defers is filed at ai-agents
as an approval of kind ``deferral``: why, whom the policy names, until when,
and never the call's arguments. The decision ai-agents tells back, by a
resolver the policy names, settles the waiting call. With no token, on a
local machine, it waits in the deferral store alone.

A decision taken on the runtime is sent to ai-agents with a ``requestId`` and
counts only once ai-agents answered that request: a refusal is logged with
its sentence.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any, Dict, List

import httpx
import pytest
from agent_shield.aarm import FileDeferrals
from agent_shield.policy import Policy
from agent_shield.policy.aarm import Aarm, ContextRule, Timeouts
from agent_shield.rules.bridge import SHIELD_LABEL
from pydantic_ai.messages import ToolCallPart

from agent_runtimes.agents.enforcement import (
    AgentRuleBlockedError,
    AgentRulesCapability,
)
from agent_runtimes.guardrails import aarm
from agent_runtimes.routes import tool_approvals, tool_approvals_listener
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

TRIAGE = AGENT_CATALOGUE["inbox-triage"]
SEARCH = "google-workspace__search_gmail_messages"
AGENTS = "https://ai-agents.test"


def _token(**claims: Any) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{body}.s"


PERSON = _token(sub="person")
NARROWED = _token(authorization_details=[{"type": "preview"}])


def deferring(seconds: int) -> Policy:
    return Policy(
        scope="organization",
        aarm=Aarm(
            context=[
                ContextRule(
                    name="a resolver reads mail searches",
                    decision="defer",
                    after=[SHIELD_LABEL],
                    classes=["read"],
                )
            ],
            timeouts=Timeouts(defer_seconds=seconds),
            resolvers=["user:u-2"],
        ),
    )


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    """Stand in for ai-agents as the runtime reaches it, keeping what is posted."""
    posted: List[Dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        posted.append({"path": request.url.path, **body})
        return httpx.Response(200, json={"uid": f"remote-{len(posted)}"})

    transport = httpx.MockTransport(answer)
    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda *a, **k: real(*a, **{"transport": transport, **k})
    )

    async def no_listener(jwt: str) -> None:
        return None

    monkeypatch.setattr(tool_approvals_listener, "ensure_listener", no_listener)
    monkeypatch.setattr(tool_approvals_listener, "release_listener", no_listener)
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AGENTS)
    # The agent's own key signs its receipts: no IAM is reached.
    monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: False)
    monkeypatch.setenv("AGENT_ID", "triage")
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "runtime-1")
    return posted


async def _call(capability: AgentRulesCapability) -> Dict[str, Any]:
    arguments = {"query": "from:bank"}
    call = ToolCallPart(SEARCH, arguments, tool_call_id="call-1")
    return await capability.before_tool_execute(
        None, call=call, tool_def=None, args=arguments
    )


async def _filed() -> str:
    while not tool_approvals._DEFERRALS_FILED:
        await asyncio.sleep(0.02)
    return next(iter(tool_approvals._DEFERRALS_FILED))


def _desk(seconds: int, receipts: List[Dict[str, Any]]) -> AgentRulesCapability:
    async def ask(tool: str, args: dict, decision: Any) -> None:
        raise AssertionError("a deferral asks nobody in the session")

    return AgentRulesCapability(
        app=TRIAGE,
        ask=ask,
        documents=lambda: [deferring(seconds)],
        receipted=receipts.append,
    )


@pytest.mark.asyncio
async def test_a_deferred_call_is_filed_at_ai_agents_and_settled_by_the_decision_heard(
    ai_agents: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATALAYER_USER_TOKEN", PERSON)
    # The Agent this runtime serves: filed by its uid, beside the runtime's name for it.
    monkeypatch.setenv("DATALAYER_AGENT_UID", "01MAGENT00000000000000000A")
    receipts: List[Dict[str, Any]] = []
    waiting = asyncio.create_task(_call(_desk(60, receipts)))
    remote_id = await asyncio.wait_for(_filed(), 5)

    [filed] = ai_agents
    assert filed["agent_uid"] == "01MAGENT00000000000000000A"
    assert filed["path"] == "/api/ai-agents/v1/tool-approvals"
    assert filed["kind"] == "deferral"
    assert filed["reason"]
    assert filed["resolvers"] == ["user:u-2"]
    assert filed["tool_name"] == SEARCH
    assert filed["tool_call_id"] == "call-1"
    assert filed["agent_id"] == "triage"
    assert filed["runtime_name"] == "runtime-1"
    assert filed["expires_at"]
    # The call's arguments are never sent.
    assert filed["tool_args"] == {}
    assert "from:bank" not in json.dumps(filed)

    await tool_approvals_listener._handle_record(
        {"uid": remote_id, "status": "approved", "resolved_by": "u-2", "note": "go"}
    )
    assert await asyncio.wait_for(waiting, 5) == {"query": "from:bank"}
    assert [receipt["decision"] for receipt in receipts] == ["DEFER", "ALLOW"]
    resolution = receipts[1]["resolution"]
    assert (resolution["by"], resolution["method"], resolution["note"]) == (
        "user:u-2",
        "api",
        "go",
    )
    assert tool_approvals._DEFERRALS_FILED == {}


@pytest.mark.asyncio
async def test_a_deferral_rejected_at_ai_agents_refuses_the_call(
    ai_agents: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATALAYER_USER_TOKEN", PERSON)
    receipts: List[Dict[str, Any]] = []
    waiting = asyncio.create_task(_call(_desk(60, receipts)))
    remote_id = await asyncio.wait_for(_filed(), 5)
    await tool_approvals_listener._handle_record(
        {"uid": remote_id, "status": "rejected", "resolved_by": "u-2"}
    )
    with pytest.raises(AgentRuleBlockedError, match="refused it"):
        await asyncio.wait_for(waiting, 5)
    assert [receipt["decision"] for receipt in receipts] == ["DEFER", "DENY"]


@pytest.mark.asyncio
async def test_a_decision_by_nobody_the_policy_names_leaves_the_call_to_its_time(
    ai_agents: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATALAYER_USER_TOKEN", PERSON)
    receipts: List[Dict[str, Any]] = []
    waiting = asyncio.create_task(_call(_desk(1, receipts)))
    remote_id = await asyncio.wait_for(_filed(), 5)
    await tool_approvals_listener._handle_record(
        {"uid": remote_id, "status": "approved", "resolved_by": "u-9"}
    )
    with pytest.raises(AgentRuleBlockedError, match="nobody answered in time"):
        await asyncio.wait_for(waiting, 5)
    assert receipts[1]["resolution"]["method"] == "timeout"


@pytest.mark.asyncio
async def test_a_narrowed_token_s_deferrals_are_read_one_by_one(
    ai_agents: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATALAYER_USER_TOKEN", NARROWED)
    waiting = asyncio.create_task(_call(_desk(60, [])))
    remote_id = await asyncio.wait_for(_filed(), 5)
    read: List[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        read.append(request.url.path)
        return httpx.Response(
            200, json={"uid": remote_id, "status": "approved", "resolved_by": "u-2"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        watching = asyncio.create_task(
            tool_approvals_listener._watch_approvals(NARROWED, AGENTS, client)
        )
        assert await asyncio.wait_for(waiting, 5) == {"query": "from:bank"}
        watching.cancel()
    assert read[0] == f"/api/ai-agents/v1/tool-approvals/{remote_id}"


@pytest.mark.asyncio
async def test_on_a_local_machine_with_no_token_it_waits_in_the_store_alone(
    ai_agents: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    receipts: List[Dict[str, Any]] = []
    waiting = asyncio.create_task(_call(_desk(60, receipts)))
    store = FileDeferrals()
    while not store.pending():
        await asyncio.sleep(0.02)
    store.resolve(store.pending()[0]["id"], "allow", by="user:u-2", method="cli")
    assert await asyncio.wait_for(waiting, 5) == {"query": "from:bank"}
    assert ai_agents == []


# --- a decision taken on the runtime, sent to ai-agents ---------------------------


class _Socket:
    """Stand in for ai-agents' WebSocket: keep what is sent, give answers in turn."""

    def __init__(self, answers: List[Any]) -> None:
        self.sent: List[Dict[str, Any]] = []
        self.answers = answers

    async def __aenter__(self) -> "_Socket":
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    async def recv(self) -> str:
        if not self.answers:
            await asyncio.sleep(3600)
        answer = self.answers.pop(0)
        if callable(answer):
            answer = answer(self.sent[-1])
        return json.dumps(answer)


@pytest.fixture
def socket_of(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("AGENT_RUNTIMES_TARGET", raising=False)
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", AGENTS)

    def make(answers: List[Any]) -> _Socket:
        socket = _Socket(answers)
        monkeypatch.setattr("websockets.asyncio.client.connect", lambda *a, **k: socket)
        return socket

    return make


def _answered(**fields: Any) -> Any:
    return lambda sent: {
        "type": "tool_approval_decision",
        "requestId": sent["requestId"],
        "approvalId": sent["approvalId"],
        **fields,
    }


@pytest.mark.asyncio
async def test_a_decision_is_sent_with_a_request_id_and_settled_once_answered(
    socket_of: Any,
) -> None:
    socket = socket_of(
        [
            # A broadcast on the same socket is not the answer.
            {"channel": "user:u-1", "event": "tool_approval_approved", "data": {}},
            _answered(data={"approval": {"uid": "remote-1", "status": "approved"}}),
        ]
    )
    assert await tool_approvals._relay_decision_to_ai_agents_ws(
        "remote-1", True, "ok", PERSON
    )
    [sent] = socket.sent
    assert sent["type"] == "tool_approval_decision"
    assert (sent["approvalId"], sent["approved"], sent["note"]) == (
        "remote-1",
        True,
        "ok",
    )
    assert sent["requestId"]


@pytest.mark.asyncio
async def test_a_refused_decision_is_logged_with_its_sentence_and_not_settled(
    socket_of: Any, caplog: pytest.LogCaptureFixture
) -> None:
    socket_of([_answered(error="Its policy names user:u-2 to settle it.", status=403)])
    with caplog.at_level(logging.WARNING):
        settled = await tool_approvals._relay_decision_to_ai_agents_ws(
            "remote-1", False, None, PERSON
        )
    assert settled is False
    assert "Its policy names user:u-2 to settle it." in caplog.text


@pytest.mark.asyncio
async def test_a_runtime_s_narrowed_token_decides_nothing_for_a_person(
    socket_of: Any,
) -> None:
    socket = socket_of([])
    assert not await tool_approvals._relay_decision_to_ai_agents_ws(
        "remote-1", True, None, NARROWED
    )
    assert socket.sent == []


def test_a_policy_that_names_nobody_takes_the_decision_ai_agents_took(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settled: List[Any] = []

    class Store:
        def get(self, deferral_id: str) -> Dict[str, Any]:
            return {"id": deferral_id, "resolvers": []}

        def resolve(self, deferral_id: str, decision: str, **said: Any) -> None:
            settled.append((deferral_id, decision, said["by"]))

    filed = {"remote-1": ("jwt", Store(), "d-1")}
    monkeypatch.setattr(tool_approvals, "_DEFERRALS_FILED", filed)
    assert tool_approvals.settle_deferral(
        {"uid": "remote-1", "status": "approved", "resolved_by": "u-1"}
    )
    assert settled == [("d-1", "allow", "user:u-1")]
