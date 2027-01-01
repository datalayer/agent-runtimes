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
from agent_shield.rules import RuleDecision
from agent_shield.rules.bridge import SHIELD_LABEL, agent_document
from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
from pydantic_ai.tools import ToolDefinition
from typer.testing import CliRunner

from agent_runtimes.agents.enforcement import (
    SHIELD,
    AgentRuleBlockedError,
    AgentRulesCapability,
)
from agent_runtimes.agents.record import AgentRecorder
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
        self.asked: List[tuple[str, RuleDecision]] = []
        self.recorded: List[Any] = []
        self.receipts: List[Dict[str, Any]] = []
        self.approve = approve

        async def ask(tool: str, args: dict, decision: RuleDecision) -> None:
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
async def test_a_team_tool_is_allowed_as_a_write_and_a_document_still_decides_it() -> (
    None
):
    """What an agent says in its agent team is done by its own rules, and put to
    the mediator with its class: an organization's document is still heard."""
    reply = ToolDefinition(name="team_reply", toolset_id="datalayer-teams")
    said = {"session": "01J0000000000000000000000S", "text": "Done."}
    desk = Desk()
    assert await desk.call("team_reply", said, tool_def=reply) == said
    assert desk.decisions() == ["ALLOW"] and desk.asked == []
    assert desk.receipts[0]["action"]["class"] == "write"
    refusing = Desk(
        organization(
            rules=[Rule(name="nothing is written", decision="deny", classes=["write"])]
        )
    )
    with pytest.raises(AgentRuleBlockedError, match="nothing is written"):
        await refusing.call("team_reply", said, tool_def=reply)
    assert refusing.recorded[-1].decision.because == SHIELD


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
                    after=[SHIELD_LABEL],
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


@pytest.mark.parametrize(
    "decision,claim", [("allow", "did:test"), ("deny", "sensitive")]
)
@pytest.mark.asyncio
async def test_what_an_import_claims_makes_a_decision_stricter_never_looser(
    decision: str, claim: str
) -> None:
    """A claimed `did:test` opens nothing; a claimed `sensitive` still closes."""
    from agent_shield.guardrails.session_use import counted_by

    from agent_runtimes.agents.record import _SESSION
    from agent_runtimes.guardrails.session_use import session_uses

    rule = ContextRule(
        name="after it", decision=decision, after=[claim], classes=["send"]
    )
    unproven = [{"send": "deny"}] if decision == "allow" else []
    desk = Desk(
        organization(
            rules=[Rule(name="no send", decision="deny", classes=["send"])]
            if unproven
            else [],
            aarm=Aarm(context=[rule]),
        )
    )
    session_uses().clear()
    before = _SESSION.set("imported")
    try:
        await desk.call(SEARCH, {"query": "x"})
        mediators = desk.capability.mediators
        assert mediators is not None
        use = mediators.use_of("imported")
        use.take(counted_by({"": {"labels": [claim]}})[""])
        mediator = desk.mediator("imported")
        assert claim not in mediator.context.labels
        with pytest.raises(AgentRuleBlockedError):
            await desk.call(SEND, {"to": "marta@example.com"})
        if decision == "allow":
            # Done here, it is proven.
            use.labels.add(claim)
            await desk.call(SEND, {"to": "marta@example.com"})
    finally:
        _SESSION.reset(before)
        session_uses().clear()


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


def iam_route(
    signing: Any, *, status: int = 200, tenant: str = "app-1"
) -> httpx.MockTransport:
    """Serve IAM's receipt routes as IAM does: the agent's key, for that agent alone."""
    from agent_shield.aarm import key_id_of
    from cryptography.hazmat.primitives import serialization

    public = signing.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    key_id = key_id_of(public)
    seen: List[str] = []
    paths: List[str] = []

    def b64url(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        paths.append(request.url.path)
        if status != 200:
            return httpx.Response(status, json={"detail": "refused"})
        if not request.url.path.startswith(f"/api/iam/v1/agents/{tenant}/aarm/"):
            return httpx.Response(
                403,
                json={"detail": "A runtime signs the receipts of its own agent alone."},
            )
        if request.url.path.endswith("/key"):
            return httpx.Response(
                200,
                json={
                    "key_id": key_id,
                    "public_key": b64url(public),
                    "algorithm": "Ed25519",
                },
            )
        digest = bytes.fromhex(json.loads(request.content)["hash"])
        return httpx.Response(
            200, json={"key_id": key_id, "signature": b64url(signing.sign(digest))}
        )

    transport = httpx.MockTransport(handle)
    transport.seen = seen
    transport.paths = paths
    return transport


IAM = {aarm.SIGNING_URL_VARIABLE: "https://iam.example"}


def test_a_runtime_given_the_signing_route_signs_with_the_key_iam_holds() -> None:
    from agent_shield.aarm import AgentIdentity, Mediator, public_keys
    from agent_shield.policy import Action, Context
    from cryptography.hazmat.primitives.asymmetric import ed25519

    signing = ed25519.Ed25519PrivateKey.generate()
    transport = iam_route(signing)
    signer = aarm.receipt_signer(
        lambda: "the-runtime-token",
        agentspec_uid="app-1",
        environ=IAM,
        transport=transport,
    )
    mediator = Mediator(
        signer, AgentIdentity("app-1"), receipts=ReceiptLog(persist=False)
    )
    outcome = mediator.evaluate(
        Action(kind="tool", action_class="read", title="look"),
        Context(workspace=""),
        [agent_document("allow", "read", "reading")],
    )
    assert outcome.decision == "ALLOW"
    # IAM's own routes, as IAM serves them.
    assert transport.paths == [
        "/api/iam/v1/agents/app-1/aarm/key",
        "/api/iam/v1/agents/app-1/aarm/sign",
    ]
    assert set(transport.seen) == {"Bearer the-runtime-token"}
    # Its public half is beside the others, for `agent conformance aarm verify` here.
    assert verify([outcome.receipt], public_keys()).ok


def test_a_person_s_runtime_signs_as_their_own_agent() -> None:
    from cryptography.hazmat.primitives.asymmetric import ed25519

    claims = base64.urlsafe_b64encode(b'{"user": {"uid": "01PERSON"}}').decode()
    token = f"e30.{claims.rstrip('=')}.sig"
    transport = iam_route(ed25519.Ed25519PrivateKey.generate(), tenant="user-01PERSON")
    aarm.receipt_signer(lambda: token, environ=IAM, transport=transport)
    assert transport.paths == ["/api/iam/v1/agents/user-01PERSON/aarm/key"]


def test_a_signing_route_that_refuses_signs_nothing_in_its_place() -> None:
    from cryptography.hazmat.primitives.asymmetric import ed25519

    with pytest.raises(aarm.ReceiptSigningUnavailable, match="403"):
        aarm.receipt_signer(
            lambda: "token",
            agentspec_uid="app-1",
            environ=IAM,
            transport=iam_route(ed25519.Ed25519PrivateKey.generate(), status=403),
        )
    # Another agent's key is IAM's refusal, said as IAM says it.
    with pytest.raises(aarm.ReceiptSigningUnavailable, match="its own agent alone"):
        aarm.receipt_signer(
            lambda: "token",
            agentspec_uid="app-2",
            environ=IAM,
            transport=iam_route(ed25519.Ed25519PrivateKey.generate()),
        )
    with pytest.raises(aarm.ReceiptSigningUnavailable, match="no credential"):
        aarm.receipt_signer(lambda: "", agentspec_uid="app-1", environ=IAM)


def test_a_signing_route_that_cannot_be_reached_signs_nothing() -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(aarm.ReceiptSigningUnavailable, match="could not be reached"):
        aarm.receipt_signer(
            lambda: "token",
            agentspec_uid="app-1",
            environ=IAM,
            transport=httpx.MockTransport(unreachable),
        )
    assert not (aarm.shield_home() / "keys" / "agent.ed25519").exists()


@pytest.mark.asyncio
async def test_with_the_route_set_and_unreachable_the_call_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No receipt, no action: the call is refused, and no key of the pod signs in IAM's place."""
    monkeypatch.setenv(aarm.SIGNING_URL_VARIABLE, "http://127.0.0.1:9")
    desk = Desk(credential=lambda: "the-runtime-token", agentspec_uid="app-1")
    with pytest.raises(AgentRuleBlockedError):
        await desk.call(SEARCH, {"query": "x"})
    assert desk.receipts == []
    assert not (aarm.shield_home() / "keys" / "agent.ed25519").exists()


def test_a_runtime_without_the_route_signs_with_a_key_of_its_own() -> None:
    signer = aarm.receipt_signer(environ={})
    assert isinstance(signer, LocalSigner)
    assert aarm.receipt_signer(environ={}) is signer


# --- a managed runtime: the key IAM keeps for the agent, as a harness's -------------


IAM_URL = "https://iam.example"


def person_token(uid: str = "01PERSON") -> str:
    claims = base64.urlsafe_b64encode(
        json.dumps({"user": {"uid": uid}}).encode()
    ).decode()
    return f"e30.{claims.rstrip('=')}.sig"


@pytest.fixture
def managed_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """A managed runtime (a credential and DATALAYER_IAM_URL), its signing route not named."""
    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: True)
    monkeypatch.setenv("DATALAYER_IAM_URL", IAM_URL)
    monkeypatch.delenv(aarm.SIGNING_URL_VARIABLE, raising=False)


def iam_key_held(tenant: str, credential: str) -> Any:
    """Hold IAM's key for ``tenant``, read once as the runtime reads it at DATALAYER_IAM_URL."""
    from cryptography.hazmat.primitives.asymmetric import ed25519

    key = ed25519.Ed25519PrivateKey.generate()
    aarm.receipt_signer(
        lambda: credential,
        agentspec_uid="" if tenant.startswith("user-") else tenant,
        managed=True,
        environ={"DATALAYER_IAM_URL": IAM_URL},
        transport=iam_route(key, tenant=tenant),
    )
    return key


def iam_keys(key: Any) -> Dict[str, bytes]:
    from agent_shield.aarm import key_id_of
    from cryptography.hazmat.primitives import serialization

    public = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return {key_id_of(public): public}


def no_local_key() -> bool:
    return not (aarm.shield_home() / "keys" / "agent.ed25519").exists()


@pytest.mark.asyncio
async def test_a_managed_runtime_signs_at_its_iam_with_the_agent_spec_s_key(
    managed_runtime: None,
) -> None:
    """No signing route named: IAM at DATALAYER_IAM_URL signs, for the agent spec, never a local key."""
    key = iam_key_held("app-1", "the-runtime-token")
    desk = Desk(credential=lambda: "the-runtime-token", agentspec_uid="app-1")
    await desk.call(SEARCH, {"query": "x"})
    assert desk.decisions() == ["ALLOW"]
    rows = ReceiptLog(default_receipts_path()).rows()
    assert {row["agent"]["id"] for row in rows} == {"app-1"}
    # As the gateway verifies them: against the keys IAM publishes for the agent.
    assert verify(rows, iam_keys(key)).ok
    assert no_local_key()


@pytest.mark.asyncio
async def test_a_managed_runtime_s_agent_of_no_spec_signs_as_the_person_s_agent(
    managed_runtime: None,
) -> None:
    """The id IAM signs for and the gateway reads, ``user-<account>``: not the runtime's agent id."""
    token = person_token()
    key = iam_key_held("user-01PERSON", token)
    desk = Desk(credential=lambda: token, agent_id="runtime-agent-7")
    await desk.call(SEARCH, {"query": "x"})
    rows = ReceiptLog(default_receipts_path()).rows()
    assert {row["agent"]["id"] for row in rows} == {"user-01PERSON"}
    assert verify(rows, iam_keys(key)).ok
    assert no_local_key()


@pytest.mark.asyncio
async def test_a_managed_runtime_naming_no_iam_refuses_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: True)
    monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
    with pytest.raises(aarm.ReceiptSigningUnavailable, match="names no IAM"):
        aarm.receipt_signer(lambda: "token", agentspec_uid="app-1")
    desk = Desk(credential=lambda: "token", agentspec_uid="app-1")
    with pytest.raises(AgentRuleBlockedError):
        await desk.call(SEARCH, {"query": "x"})
    assert desk.receipts == []
    assert no_local_key()


@pytest.mark.asyncio
async def test_a_managed_runtime_whose_iam_does_not_answer_refuses_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: True)
    monkeypatch.setenv("DATALAYER_IAM_URL", "http://127.0.0.1:9")
    monkeypatch.delenv(aarm.SIGNING_URL_VARIABLE, raising=False)
    desk = Desk(credential=lambda: "token", agentspec_uid="app-1")
    with pytest.raises(AgentRuleBlockedError):
        await desk.call(SEARCH, {"query": "x"})
    assert desk.receipts == []
    assert no_local_key()


@pytest.mark.asyncio
async def test_on_a_person_s_machine_the_local_key_signs_as_the_agent_s_own_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: False)
    monkeypatch.setenv("DATALAYER_IAM_URL", IAM_URL)
    desk = Desk(credential=person_token, agent_id="runtime-agent-7")
    await desk.call(SEARCH, {"query": "x"})
    rows = ReceiptLog(default_receipts_path()).rows()
    assert {row["agent"]["id"] for row in rows} == {"runtime-agent-7"}
    assert verify(rows, keys()).ok
    assert isinstance(aarm.receipt_signer(), LocalSigner)


def test_the_gateway_and_the_signer_read_one_test_of_managed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A runtime the receipts' signer holds managed sends them to the gateway, or makes no agent."""
    from agent_shield.saas.receipts import ReceiptGatewayUnconfigured

    from agent_runtimes.guardrails import aarm_gateway

    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: True)
    monkeypatch.delenv(aarm_gateway.GATEWAY_URL_VARIABLE, raising=False)
    with pytest.raises(ReceiptGatewayUnconfigured):
        aarm_gateway.managed_gateway()
    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: False)
    assert aarm_gateway.managed_gateway() is None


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
