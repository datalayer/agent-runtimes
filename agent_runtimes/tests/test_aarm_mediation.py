# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Every tool call of an agent is decided by its session's mediator (AARM).

The agent's Rules say what a call is and what they decide of it; the
mediator decides it beside the organization's and the teams' documents,
strictest first, in one of AARM's five decisions, and writes a signed,
chained receipt of it — which a person verifies offline with ``agent conformance aarm``.
"""

from __future__ import annotations

import asyncio
import base64
import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import httpx
import pytest
from agent_shield.aarm import (
    FileDeferrals,
    LocalSigner,
    ReceiptLog,
    default_receipts_path,
    verify,
)
from agent_shield.policy import Policy, Rule
from agent_shield.policy.aarm import Aarm, ContextRule, Modify, Timeouts
from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
from pydantic_ai.tools import ToolDefinition
from typer.testing import CliRunner

from agent_runtimes.agents.enforcement import (
    SHIELD,
    AgentRuleBlockedError,
    AgentRulesCapability,
)
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.agents.rules import Decision
from agent_runtimes.guardrails import aarm
from agent_runtimes.guardrails.tool_approvals import ToolApprovalTimeoutError
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE

TRIAGE = AGENT_CATALOGUE["inbox-triage"]

SEARCH = "google-workspace__search_gmail_messages"
SEND = "google-workspace__send_gmail_message"
LABELS = "google-workspace__modify_gmail_message_labels"
AWS = "AKIA" + "ABCDEFGHIJKLMNOP"


def organization(**fields: Any) -> Policy:
    return Policy(scope="organization", **fields)


class Desk:
    """The inbox triage agent, its person, its record and the documents in force."""

    def __init__(
        self,
        *documents: Policy,
        approve: bool = True,
        answer_after: float = 0.0,
        **options: Any,
    ) -> None:
        self.asked: List[tuple[str, Decision]] = []
        self.recorded: List[Any] = []
        self.receipts: List[Dict[str, Any]] = []
        self.approve = approve

        async def ask(tool: str, args: dict, decision: Decision) -> None:
            self.asked.append((tool, decision))
            if answer_after:
                await asyncio.sleep(answer_after)
            if not self.approve:
                raise AgentRuleBlockedError(decision)

        self.capability = AgentRulesCapability(
            app=TRIAGE,
            ask=ask,
            record=self.recorded.append,
            known_mcp_tools=lambda: {SEND, "tavily_search"},
            documents=lambda: list(documents),
            receipted=self.receipts.append,
            **options,
        )

    async def call(
        self,
        tool: str,
        args: Optional[dict] = None,
        *,
        ctx: Any = None,
        tool_def: Any = None,
        result: Any = None,
    ) -> dict:
        arguments = dict(args or {})
        call = ToolCallPart(tool, arguments)
        ran = await self.capability.before_tool_execute(
            ctx, call=call, tool_def=tool_def, args=arguments
        )
        await self.capability.after_tool_execute(
            ctx, call=call, tool_def=tool_def, args=ran, result=result
        )
        return ran

    def mediator(self, session: str = "") -> Any:
        assert self.capability.mediators is not None
        return self.capability.mediators.of(session)

    def decisions(self) -> List[str]:
        return [receipt["decision"] for receipt in self.receipts]


def keys() -> Dict[str, bytes]:
    signer = LocalSigner()
    return {signer.key_id: signer.public_key()}


# --- the five decisions ----------------------------------------------------------


@pytest.mark.asyncio
async def test_what_the_agent_does_is_allowed_with_a_signed_receipt_that_verifies() -> (
    None
):
    desk = Desk()
    args = {"query": "is:unread"}
    assert await desk.call(SEARCH, args) == args
    assert desk.decisions() == ["ALLOW"]
    receipt = desk.receipts[0]
    assert receipt["action"]["class"] == "read"
    assert receipt["action"]["tool"] == "google-workspace___search_gmail_messages"
    # The receipt names the action by its digest, never its arguments.
    assert "is:unread" not in json.dumps(receipt)
    log = ReceiptLog(default_receipts_path())
    assert verify(log.rows(), keys()).ok


@pytest.mark.asyncio
async def test_what_the_agent_leaves_to_the_person_is_a_deny_no_document_lifts() -> (
    None
):
    lifting = organization(
        rules=[Rule(name="anything goes", decision="allow", classes=["delete"])]
    )
    desk = Desk(lifting)
    with pytest.raises(AgentRuleBlockedError, match="Delete anything"):
        await desk.call(LABELS, {"add_label_ids": ["TRASH"]})
    assert desk.decisions() == ["DENY"]
    assert desk.receipts[0]["base"]["decided_by"] == "authorizer"
    assert desk.receipts[0]["base"]["authorizer"] == aarm.AGENT_RULES


@pytest.mark.asyncio
async def test_the_organization_s_deny_refuses_what_the_agent_would_do() -> None:
    desk = Desk(
        organization(
            rules=[Rule(name="no mail is read", decision="deny", classes=["read"])]
        )
    )
    with pytest.raises(AgentRuleBlockedError, match="no mail is read"):
        await desk.call(SEARCH, {"query": "x"})
    assert desk.decisions() == ["DENY"]
    assert desk.recorded[-1].decision.behaviour == "leave_to_me"
    assert desk.recorded[-1].decision.because == SHIELD


@pytest.mark.asyncio
async def test_a_document_that_asks_first_asks_the_person_and_the_call_goes_on() -> (
    None
):
    desk = Desk(
        organization(
            rules=[Rule(name="ask before reading", decision="ask", classes=["read"])]
        )
    )
    await desk.call(SEARCH, {"query": "x"})
    assert [(tool, decision.behaviour) for tool, decision in desk.asked] == [
        (SEARCH, "ask_first")
    ]
    assert desk.decisions() == ["STEP_UP", "ALLOW"]
    assert desk.receipts[1]["parent"] == desk.receipts[0]["id"]
    assert desk.receipts[1]["resolution"]["outcome"] == "allow"


@pytest.mark.asyncio
async def test_a_document_allowing_a_class_does_not_lift_the_agent_s_ask_first() -> (
    None
):
    desk = Desk(
        organization(
            rules=[Rule(name="send freely", decision="allow", classes=["send"])]
        )
    )
    await desk.call(SEND, {"to": "marta@example.com"})
    assert [decision.rule for _, decision in desk.asked] == ["Send a message"]
    assert desk.decisions() == ["STEP_UP", "ALLOW"]


@pytest.mark.asyncio
async def test_a_declined_step_up_is_a_deny_receipt_and_the_call_does_not_run() -> None:
    desk = Desk(approve=False)
    with pytest.raises(AgentRuleBlockedError):
        await desk.call(SEND, {"to": "marta@example.com"})
    assert desk.decisions() == ["STEP_UP", "DENY"]
    assert desk.receipts[1]["resolution"]["outcome"] == "deny"


@pytest.mark.asyncio
async def test_a_step_up_nobody_answers_in_time_is_a_deny() -> None:
    answered: List[str] = []
    desk = Desk(
        organization(aarm=Aarm(timeouts=Timeouts(step_up_seconds=1))),
        answer_after=30,
        answered=lambda tool, under, said, note: answered.append(said),
    )
    with pytest.raises(ToolApprovalTimeoutError, match="nobody answered"):
        await desk.call(SEND, {"to": "marta@example.com"})
    assert desk.decisions() == ["STEP_UP", "DENY"]
    assert desk.receipts[1]["resolution"]["method"] == "timeout"
    assert answered == ["unanswered"]


@pytest.mark.asyncio
async def test_a_document_s_modification_runs_the_call_with_the_modified_arguments() -> (
    None
):
    desk = Desk(
        organization(
            aarm=Aarm(modify=[Modify(name="no cc", classes=["read"], remove=["cc"])])
        )
    )
    ran = await desk.call(SEARCH, {"query": "x", "cc": "everyone@example.com"})
    assert ran == {"query": "x"}
    assert desk.decisions() == ["MODIFY"]
    assert desk.receipts[0]["modifications"] == ["no cc"]


def deferring(seconds: int) -> Policy:
    return organization(
        aarm=Aarm(
            context=[
                ContextRule(
                    name="a resolver reads mail searches",
                    decision="defer",
                    after=[aarm.RUNTIME_LABEL],
                    classes=["read"],
                )
            ],
            timeouts=Timeouts(defer_seconds=seconds),
        )
    )


@pytest.mark.asyncio
async def test_a_deferred_call_waits_until_a_resolver_outside_the_session_allows_it() -> (
    None
):
    desk = Desk(deferring(60))

    async def resolver() -> None:
        store = FileDeferrals()
        while not store.pending():
            await asyncio.sleep(0.05)
        store.resolve(store.pending()[0]["id"], "allow", by="ana", method="cli")

    resolving = asyncio.create_task(resolver())
    ran = await desk.call(SEARCH, {"query": "x"})
    await resolving
    assert ran == {"query": "x"}
    assert desk.decisions() == ["DEFER", "ALLOW"]
    assert desk.receipts[1]["resolution"]["by"] == "ana"


@pytest.mark.asyncio
async def test_a_deferred_call_nobody_resolves_in_time_is_a_deny() -> None:
    desk = Desk(deferring(1))
    with pytest.raises(AgentRuleBlockedError, match="nobody answered in time"):
        await desk.call(SEARCH, {"query": "x"})
    assert desk.decisions() == ["DEFER", "DENY"]


@pytest.mark.asyncio
async def test_anything_that_fails_on_the_way_refuses_the_call() -> None:
    def unreadable() -> list:
        raise RuntimeError("IAM is down")

    desk = Desk()
    desk.capability.documents = unreadable
    with pytest.raises(AgentRuleBlockedError, match="could not decide"):
        await desk.call(SEARCH, {"query": "x"})


# --- what the session accumulates ------------------------------------------------


@pytest.mark.asyncio
async def test_a_result_holding_a_credential_labels_the_session() -> None:
    no_send_after_a_secret = organization(
        aarm=Aarm(
            context=[
                ContextRule(
                    name="no send after a secret",
                    decision="deny",
                    after=["sensitive"],
                    classes=["send"],
                )
            ]
        )
    )
    desk = Desk(no_send_after_a_secret)
    await desk.call(SEARCH, {"query": "keys"}, result=f"the key is {AWS}")
    assert "sensitive" in desk.mediator().context.labels
    with pytest.raises(AgentRuleBlockedError, match="no send after a secret"):
        await desk.call(SEND, {"to": "marta@example.com"})
    assert desk.asked == []


@pytest.mark.asyncio
async def test_an_mcp_tool_s_annotations_label_what_it_touched() -> None:
    destructive = ToolDefinition(
        name=SEARCH, metadata={"annotations": {"destructiveHint": True}}
    )
    desk = Desk()
    await desk.call(SEARCH, {"query": "x"}, tool_def=destructive)
    assert "destructive" in desk.mediator().context.labels


@pytest.mark.asyncio
async def test_the_session_s_first_prompt_is_what_it_was_asked() -> None:
    ctx = SimpleNamespace(
        messages=[ModelRequest(parts=[UserPromptPart("Triage my unread mail")])],
        prompt="and now the newsletters",
        conversation_id="s-9",
        run_id="r-1",
    )
    desk = Desk()
    await desk.call(SEARCH, {"query": "x"}, ctx=ctx)
    assert desk.mediator("s-9").context.intent == "Triage my unread mail"
    assert desk.receipts[0]["session"] == "s-9"


# --- the record and the key --------------------------------------------------------


@pytest.mark.asyncio
async def test_each_receipt_is_an_entry_of_the_session_s_record_that_verifies() -> None:
    recorder = AgentRecorder(app=TRIAGE, agentspec_uid="app-1")
    recorder.ran("s-1")
    desk = Desk()
    desk.capability.receipted = recorder.receipted
    await desk.call(SEARCH, {"query": "x"})
    recorder.keep("s-1")
    kept = [e for e in recorder.entries_of("s-1") if e["kind"] == "receipt"]
    assert [entry["payload"]["decision"] for entry in kept] == ["ALLOW"]
    assert verify([kept[0]["payload"]], keys(), prev=kept[0]["payload"]["prev"]).ok


def iam_route(signing: Any, *, status: int = 200) -> httpx.MockTransport:
    from cryptography.hazmat.primitives import serialization

    public = signing.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    seen: List[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        if status != 200:
            return httpx.Response(status, json={"detail": "refused"})
        if request.url.path.endswith("/key"):
            return httpx.Response(
                200,
                json={
                    "keyid": "k-1",
                    "public_key": base64.b64encode(public).decode(),
                    "algorithm": "ed25519",
                },
            )
        digest = bytes.fromhex(json.loads(request.content)["hash"])
        return httpx.Response(
            200,
            json={
                "keyid": "k-1",
                "signature": base64.b64encode(signing.sign(digest)).decode(),
            },
        )

    transport = httpx.MockTransport(handle)
    transport.seen = seen  # type: ignore[attr-defined]
    return transport


def test_a_runtime_given_the_signing_route_signs_with_the_key_iam_holds() -> None:
    from agent_shield.aarm import AgentIdentity, Mediator
    from agent_shield.policy import Action, Context
    from cryptography.hazmat.primitives.asymmetric import ed25519

    signing = ed25519.Ed25519PrivateKey.generate()
    transport = iam_route(signing)
    signer = aarm.receipt_signer(
        lambda: "the-runtime-token",
        environ={aarm.SIGNING_URL_VARIABLE: "https://iam.example/agents/a-1/receipts"},
        transport=transport,
    )
    mediator = Mediator(
        signer, AgentIdentity("a-1"), receipts=ReceiptLog(persist=False)
    )
    outcome = mediator.evaluate(
        Action(kind="tool", action_class="read", title="look"),
        Context(workspace=""),
        [aarm.agent_document("allow", "read", "reading")],
    )
    assert outcome.decision == "ALLOW"
    assert verify([outcome.receipt], {signer.key_id: signer.public_key()}).ok
    assert set(transport.seen) == {"Bearer the-runtime-token"}  # type: ignore[attr-defined]


def test_a_signing_route_that_refuses_signs_nothing_in_its_place() -> None:
    from cryptography.hazmat.primitives.asymmetric import ed25519

    environ = {aarm.SIGNING_URL_VARIABLE: "https://iam.example/agents/a-1/receipts"}
    with pytest.raises(aarm.ReceiptSigningUnavailable, match="403"):
        aarm.receipt_signer(
            lambda: "token",
            environ=environ,
            transport=iam_route(ed25519.Ed25519PrivateKey.generate(), status=403),
        )
    with pytest.raises(aarm.ReceiptSigningUnavailable, match="no credential"):
        aarm.receipt_signer(lambda: "", environ=environ)


def test_a_runtime_without_the_route_signs_with_a_key_of_its_own() -> None:
    signer = aarm.receipt_signer(environ={})
    assert isinstance(signer, LocalSigner)
    assert aarm.receipt_signer(environ={}) is signer


# --- the CLI -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_aarm_lists_a_session_s_receipts_and_verifies_the_chain() -> None:
    from agent_runtimes.commands.aarm import app

    ctx = SimpleNamespace(messages=[], prompt="x", conversation_id="s-7", run_id="r")
    desk = Desk()
    await desk.call(SEARCH, {"query": "x"}, ctx=ctx)
    await desk.call(SEARCH, {"query": "y"})
    runner = CliRunner()
    listed = runner.invoke(app, ["receipts", "--session", "s-7", "--json"])
    assert listed.exit_code == 0
    assert [row["session"] for row in json.loads(listed.output)] == ["s-7"]
    verified = runner.invoke(app, ["verify"])
    assert verified.exit_code == 0 and "2 receipts verify" in verified.output
    # A receipt rewritten after it was signed breaks the chain.
    path = default_receipts_path()
    path.write_text(path.read_text().replace('"ALLOW"', '"DENY"', 1))
    broken = runner.invoke(app, ["verify"])
    assert broken.exit_code == 1 and "changed after it was signed" in broken.output


def test_agent_aarm_lists_and_resolves_what_is_suspended_and_runs_the_selftest() -> (
    None
):
    from agent_shield.aarm.deferral import new_deferral

    from agent_runtimes.commands.aarm import app

    FileDeferrals().create(
        new_deferral(
            "d1",
            session="s-1",
            receipt="r1",
            reason="context rule",
            title="`search`",
            tool="search",
            action_class="read",
            action="0" * 64,
            requester=None,
            agent={"id": "a-1"},
            resolvers=[],
            timeout_seconds=60,
        )
    )
    runner = CliRunner()
    listed = runner.invoke(app, ["deferrals"])
    assert listed.exit_code == 0 and "d1" in listed.output
    resolved = runner.invoke(app, ["resolve", "d1", "allow", "--by", "ana"])
    assert resolved.exit_code == 0 and "resolved allow by ana" in resolved.output
    assert FileDeferrals().pending() == []
    selftest = runner.invoke(app, ["selftest", "--records"])
    assert selftest.exit_code == 0
    assert {row["status"] for row in json.loads(selftest.output)} <= {"pass", "na"}
