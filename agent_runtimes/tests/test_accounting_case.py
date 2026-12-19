# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The accounting case: one always-on Accounting Agent, two people.

Sarah owns the books; Leo is a collaborator. The agent reaches the books
through the Datalayer MCP gateway's ``odoo-accounting`` toolset: reading an
invoice, drafting a journal entry, posting it. What the runtime does of each
call is run here with its own code — the run's gateway toolsets, the agent's
rules, the session's mediator, the deferral filed at ai-agents and settled by
the decision heard there, the record — with a fake only at the network edge:
IAM's acting-token answer, ai-agents' HTTP route, and the books' tools.

A test marked ``xfail`` shows a promise the runtime does not keep on its own,
with the reason; it passes the day the runtime keeps it.
"""

from __future__ import annotations

import asyncio
import base64
import json
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional

import httpx
import pytest
from agent_shield.policy import Authorization, Policy
from agent_shield.policy.aarm import Aarm, ContextRule, Timeouts
from pydantic_ai import Agent, Tool
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.agents import acting, principal
from agent_runtimes.agents.enforcement import (
    AgentRuleBlockedError,
    AgentRulesCapability,
)
from agent_runtimes.agents.principal import gateway_toolsets_of_the_run
from agent_runtimes.agents.record import _SESSION, AgentRecorder
from agent_runtimes.context.identities import set_request_user_jwt
from agent_runtimes.guardrails import aarm, shield_authorizer
from agent_runtimes.guardrails.tool_approvals import (
    ToolApprovalConfig,
    ToolApprovalManager,
    ToolApprovalTimeoutError,
)
from agent_runtimes.mcp import datalayer_gateway
from agent_runtimes.models.models import remember_agentspec_instance
from agent_runtimes.routes import tool_approvals, tool_approvals_listener
from agent_runtimes.specs.catalogue import AGENT_CATALOGUE
from agent_runtimes.types.types import AgentConnectionSpec, AgentRuleSpec

AGENT = "accounting-agent"
DEPLOYMENT = "dep-books"
AGENTS = "https://ai-agents.test"

READ = "odoo-accounting__odoo_accounting_get_invoice"
DRAFT = "odoo-accounting__odoo_accounting_create_draft_journal_entry"
POST = "odoo-accounting__odoo_accounting_post_journal_entry"


def _token(**claims: Any) -> str:
    """Make a token IAM would mint, unsigned: the runtime reads its claims only.

    Parameters
    ----------
    **claims : Any
        The token's claims.

    Returns
    -------
    str
        The token.
    """
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{body}.s"


#: What each person's own request carries.
SARAH = _token(sub="sarah")
LEO = _token(sub="leo")
#: The deployment's principal's token: the agent's own identity.
PRINCIPAL = _token(sub="principal-books", task_id=f"deployment:{DEPLOYMENT}:01")
#: What IAM mints in each person's name, naming the agent.
ACTING = {SARAH: "sarah-acting-token", LEO: "leo-acting-token"}


def accounting_agent() -> Any:
    """Make the Accounting Agent of the case, from the catalogue's.

    The books are reached in the name of whoever talks to it (``as: user``),
    with write access; it reads without asking, asks before it changes the
    books, and leaves posting an entry to the person.

    Returns
    -------
    Any
        The agent's spec.
    """
    return AGENT_CATALOGUE["accounting"].model_copy(
        update={
            "mcp_servers": [
                AgentConnectionSpec.model_validate(
                    {
                        "server": "odoo-accounting:0.0.1",
                        "access": "write",
                        "as": "user",
                        "only": [],
                    }
                )
            ],
            "rules": [
                AgentRuleSpec(
                    action="Read the books", applies_to=["read"], behaviour="do_it"
                ),
                AgentRuleSpec(
                    action="Change the books",
                    applies_to=["write"],
                    behaviour="ask_first",
                ),
                AgentRuleSpec(
                    action="Post an entry",
                    applies_to=["odoo-accounting.odoo_accounting_post_journal_entry"],
                    behaviour="leave_to_me",
                ),
            ],
        }
    )


def sarah_approves_leos_drafts(seconds: int = 60) -> Policy:
    """Make the organization's document: a draft entry waits for Sarah.

    Parameters
    ----------
    seconds : int
        How long a draft waits for her.

    Returns
    -------
    Policy
        The document.
    """
    return Policy(
        scope="organization",
        aarm=Aarm(
            context=[
                ContextRule(
                    name="Sarah approves draft entries",
                    decision="defer",
                    after=[aarm.RUNTIME_LABEL],
                    classes=["write"],
                    tools=["*create_draft_journal_entry"],
                )
            ],
            timeouts=Timeouts(defer_seconds=seconds),
            resolvers=["user:sarah"],
        ),
    )


class Books:
    """The books' tools, as the gateway would run them: each call counted."""

    def __init__(self) -> None:
        self.ran: List[tuple[str, Dict[str, Any]]] = []

    def tools(self) -> List[Tool]:
        """Make the three tools of the case.

        Returns
        -------
        list of Tool
            Reading an invoice, drafting an entry, posting an entry.
        """

        def get_invoice(invoice: str) -> str:
            self.ran.append((READ, {"invoice": invoice}))
            return f"{invoice}: 1 210.00 EUR, open"

        def create_draft_journal_entry(memo: str) -> str:
            self.ran.append((DRAFT, {"memo": memo}))
            return "Draft entry 42 created."

        def post_journal_entry(entry: int) -> str:
            self.ran.append((POST, {"entry": entry}))
            return f"Entry {entry} posted."

        return [
            Tool(get_invoice, name=READ),
            Tool(create_draft_journal_entry, name=DRAFT),
            Tool(post_journal_entry, name=POST),
        ]

    def count(self, tool: str) -> int:
        """Count the calls of one tool that ran.

        Parameters
        ----------
        tool : str
            The tool's name.

        Returns
        -------
        int
            How many times it ran.
        """
        return sum(1 for name, _ in self.ran if name == tool)


def one_call(tool: str, args: Dict[str, Any]) -> FunctionModel:
    """Make a model that calls one tool once, then answers with what it returned.

    Parameters
    ----------
    tool : str
        The tool it calls.
    args : dict
        Its arguments.

    Returns
    -------
    FunctionModel
        The model.
    """

    def model(messages: list, info: AgentInfo) -> ModelResponse:
        last = messages[-1].parts[-1]
        if getattr(last, "part_kind", "") in ("tool-return", "retry-prompt"):
            return ModelResponse(parts=[TextPart(str(last.content))])
        return ModelResponse(parts=[ToolCallPart(tool, dict(args))])

    return FunctionModel(model)


def rules_for_the_deployment(
    receipts: List[Dict[str, Any]],
    documents: List[Policy],
    recorder: Optional[AgentRecorder] = None,
    **options: Any,
) -> AgentRulesCapability:
    """Make the agent's rules as `agents.agent` wires them for a deployment.

    The subject is the one the runtime gives the Shield (`agents/agent.py`):
    `shield_authorizer.runtime_subject` with the deployment's uid.

    Parameters
    ----------
    receipts : list of dict
        Where each receipt is kept.
    documents : list of Policy
        The organization's documents in force.
    recorder : AgentRecorder, optional
        The record told of each receipt.
    **options : Any
        Other fields of the capability.

    Returns
    -------
    AgentRulesCapability
        The capability.
    """

    def receipted(receipt: Dict[str, Any]) -> None:
        receipts.append(receipt)
        if recorder is not None:
            recorder.receipted(receipt)

    return AgentRulesCapability(
        app=accounting_agent(),
        agent_id=AGENT,
        known_mcp_tools=lambda: {READ, DRAFT, POST},
        documents=lambda: list(documents),
        receipted=receipted,
        subject=lambda: shield_authorizer.runtime_subject(PRINCIPAL, DEPLOYMENT),
        **options,
    )


async def run_as(
    person: str,
    session: str,
    capability: AgentRulesCapability,
    books: Books,
    tool: str,
    args: Dict[str, Any],
) -> str:
    """Run one turn of the agent for a person, in their session.

    Parameters
    ----------
    person : str
        The token their request carries.
    session : str
        Their session.
    capability : AgentRulesCapability
        The agent's rules.
    books : Books
        The books' tools.
    tool : str
        The tool the model calls.
    args : dict
        Its arguments.

    Returns
    -------
    str
        What the agent answered.
    """
    set_request_user_jwt(person)
    _SESSION.set(session)
    agent = Agent(one_call(tool, args), tools=books.tools(), capabilities=[capability])
    result = await agent.run("Please do it.")
    return str(result.output)


@pytest.fixture(autouse=True)
def case(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep each test's runtime state its own: tokens, instances, approvals.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The test's patcher.

    Yields
    ------
    None
        While the test runs.
    """
    monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
    monkeypatch.delenv("DATALAYER_USER_TOKEN", raising=False)
    monkeypatch.setattr(aarm, "runtime_is_managed", lambda: False)
    monkeypatch.setenv("AGENT_ID", AGENT)
    monkeypatch.setenv("DATALAYER_RUNTIME_ID", "runtime-books")
    acting.forget_acting()
    yield
    acting.forget_acting()
    acting.use_iam(None)
    acting.remember_servers_in_users_name(AGENT, None)
    remember_agentspec_instance(AGENT, None)
    principal.forget_principal_token(DEPLOYMENT)
    tool_approvals._DEFERRALS_FILED.clear()
    tool_approvals._APPROVALS.clear()
    set_request_user_jwt(None)
    _SESSION.set("")


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    """Stand in for ai-agents' HTTP route, keeping what is filed and with whose token.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The test's patcher.

    Returns
    -------
    list of dict
        Each filing: its path, its bearer and its body.
    """
    posted: List[Dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        posted.append(
            {
                "path": request.url.path,
                "bearer": request.headers.get("Authorization", ""),
                **body,
            }
        )
        return httpx.Response(200, json={"id": f"remote-{len(posted)}"})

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
    return posted


async def filed() -> str:
    """Wait for the deferral filed at ai-agents.

    Returns
    -------
    str
        Its id there.
    """
    while not tool_approvals._DEFERRALS_FILED:
        await asyncio.sleep(0.02)
    return next(iter(tool_approvals._DEFERRALS_FILED))


# --- 1. Each person reaches the books with their own identity --------------------


@pytest.fixture
def gateway_bearers(monkeypatch: pytest.MonkeyPatch) -> List[str]:
    """Keep the bearer of every client the run's gateway toolsets are made with.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The test's patcher.

    Returns
    -------
    list of str
        The ``Authorization`` header of each, in order.
    """
    seen: List[str] = []

    def client(
        headers: Optional[Dict[str, str]] = None, **kwargs: Any
    ) -> httpx.AsyncClient:
        seen.append(dict(headers or {}).get("Authorization", ""))
        return httpx.AsyncClient(headers=headers)

    monkeypatch.setattr(datalayer_gateway, "tracing_client", client)

    async def iam(deployment: str, bearer: str) -> Optional[Dict[str, Any]]:
        assert deployment == DEPLOYMENT
        return {"access_token": ACTING[bearer], "expires_in": 900}

    acting.use_iam(iam)
    remember_agentspec_instance(
        AGENT, {"agentspec_uid": "01BOOKS", "deployment_uid": DEPLOYMENT}
    )
    principal.give_principal_token(DEPLOYMENT, PRINCIPAL, expires_in=3600)
    return seen


@pytest.mark.asyncio
async def test_two_people_on_one_agent_reach_the_books_each_in_their_own_name(
    gateway_bearers: List[str],
) -> None:
    """Sarah's turn and Leo's turn reach the gateway with two identities, never the agent's."""
    acting.remember_servers_in_users_name(AGENT, accounting_agent().mcp_servers)
    for person in (SARAH, LEO):
        toolsets = await gateway_toolsets_of_the_run(
            AGENT, [SimpleNamespace(id="odoo-accounting")], person
        )
        assert len(toolsets) == 1
    assert gateway_bearers == [
        "Bearer sarah-acting-token",
        "Bearer leo-acting-token",
    ]
    assert f"Bearer {PRINCIPAL}" not in gateway_bearers


@pytest.mark.asyncio
async def test_a_person_who_did_not_let_it_act_in_their_name_reaches_nothing(
    gateway_bearers: List[str],
) -> None:
    """No token in Leo's name: the books are left out of his turn, never reached as the agent."""

    async def only_sarah(deployment: str, bearer: str) -> Optional[Dict[str, Any]]:
        return (
            {"access_token": ACTING[SARAH], "expires_in": 900}
            if bearer == SARAH
            else None
        )

    acting.use_iam(only_sarah)
    acting.remember_servers_in_users_name(AGENT, accounting_agent().mcp_servers)
    other = SimpleNamespace(id="tavily")
    toolsets = await gateway_toolsets_of_the_run(
        AGENT, [SimpleNamespace(id="odoo-accounting"), other], LEO
    )
    assert toolsets == [other]
    assert gateway_bearers == []


@pytest.mark.asyncio
async def test_the_catalogues_accounting_agent_reaches_the_books_as_itself_for_everybody(
    gateway_bearers: List[str],
) -> None:
    """The catalogue's spec says ``as: owner``: one identity, the agent's, whoever asks.

    The gateway then cannot decide per person: a deployment must say
    ``as: user`` on the books' connection for the case to hold.
    """
    shipped = AGENT_CATALOGUE["accounting"]
    assert [c.acts_as for c in shipped.mcp_servers] == ["owner"]
    acting.remember_servers_in_users_name(AGENT, shipped.mcp_servers)
    for person in (SARAH, LEO):
        await gateway_toolsets_of_the_run(
            AGENT, [SimpleNamespace(id="odoo-accounting")], person
        )
    assert gateway_bearers == [f"Bearer {PRINCIPAL}", f"Bearer {PRINCIPAL}"]


# --- 2. Allow, Ask, Off ------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_allowed_read_runs_once_and_is_receipted() -> None:
    """Reading an invoice is allowed: it runs, and an ALLOW receipt says so."""
    receipts: List[Dict[str, Any]] = []
    books = Books()
    answer = await run_as(
        SARAH,
        "s-sarah",
        rules_for_the_deployment(receipts, []),
        books,
        READ,
        {"invoice": "INV/2026/0114"},
    )
    assert books.count(READ) == 1
    assert "1 210.00 EUR" in answer
    assert [r["decision"] for r in receipts] == ["ALLOW"]


@pytest.mark.asyncio
async def test_leos_draft_waits_for_sarah_and_runs_once_she_approves(
    ai_agents: List[Dict[str, Any]],
) -> None:
    """Leo's draft entry is held, filed with his token; Sarah's approval runs it, once."""
    receipts: List[Dict[str, Any]] = []
    books = Books()
    capability = rules_for_the_deployment(receipts, [sarah_approves_leos_drafts()])
    turn = asyncio.create_task(
        run_as(LEO, "s-leo", capability, books, DRAFT, {"memo": "Accrual Dec"})
    )
    remote_id = await asyncio.wait_for(filed(), 10)

    [filing] = ai_agents
    assert filing["path"] == "/api/ai-agents/v1/tool-approvals"
    assert filing["kind"] == "deferral"
    assert filing["resolvers"] == ["user:sarah"]
    # Filed as Leo, and never with the call's arguments.
    assert filing["bearer"] == f"Bearer {LEO}"
    assert filing["tool_args"] == {}
    assert "Accrual" not in json.dumps(filing)
    await asyncio.sleep(0.6)
    assert not turn.done()
    assert books.count(DRAFT) == 0

    await tool_approvals_listener._handle_record(
        {"id": remote_id, "status": "approved", "resolved_by": "sarah", "note": "ok"}
    )
    answer = await asyncio.wait_for(turn, 10)
    assert answer == "Draft entry 42 created."
    # The same decision heard again runs nothing more.
    assert not tool_approvals.settle_deferral(
        {"id": remote_id, "status": "approved", "resolved_by": "sarah"}
    )
    await tool_approvals_listener._handle_record(
        {"id": remote_id, "status": "approved", "resolved_by": "sarah"}
    )
    assert books.count(DRAFT) == 1
    assert [r["decision"] for r in receipts] == ["DEFER", "ALLOW"]
    assert receipts[1]["resolution"]["by"] == "user:sarah"
    assert receipts[1]["parent"] == receipts[0]["id"]


@pytest.mark.asyncio
async def test_leo_approving_his_own_held_draft_runs_nothing(
    ai_agents: List[Dict[str, Any]],
) -> None:
    """Leo's own approval of his held draft settles nothing: the draft does not run."""
    receipts: List[Dict[str, Any]] = []
    books = Books()
    capability = rules_for_the_deployment(
        receipts, [sarah_approves_leos_drafts(seconds=2)]
    )
    turn = asyncio.create_task(
        run_as(LEO, "s-leo", capability, books, DRAFT, {"memo": "Accrual Dec"})
    )
    remote_id = await asyncio.wait_for(filed(), 10)
    await tool_approvals_listener._handle_record(
        {"id": remote_id, "status": "approved", "resolved_by": "leo"}
    )
    with pytest.raises(AgentRuleBlockedError, match="nobody answered in time"):
        await asyncio.wait_for(turn, 10)
    assert books.count(DRAFT) == 0
    assert [r["decision"] for r in receipts] == ["DEFER", "DENY"]
    assert receipts[1]["resolution"]["method"] == "timeout"


@pytest.mark.asyncio
async def test_a_draft_sarah_refuses_never_reaches_the_books(
    ai_agents: List[Dict[str, Any]],
) -> None:
    """Sarah declines Leo's draft: the tool never runs, and the turn says it was refused."""
    receipts: List[Dict[str, Any]] = []
    books = Books()
    capability = rules_for_the_deployment(receipts, [sarah_approves_leos_drafts()])
    turn = asyncio.create_task(
        run_as(LEO, "s-leo", capability, books, DRAFT, {"memo": "Accrual Dec"})
    )
    remote_id = await asyncio.wait_for(filed(), 10)
    await tool_approvals_listener._handle_record(
        {"id": remote_id, "status": "rejected", "resolved_by": "sarah"}
    )
    with pytest.raises(AgentRuleBlockedError, match="refused it"):
        await asyncio.wait_for(turn, 10)
    assert books.count(DRAFT) == 0
    assert [r["decision"] for r in receipts] == ["DEFER", "DENY"]


@pytest.mark.asyncio
async def test_posting_is_off_it_never_reaches_the_books_and_names_nobody_else() -> (
    None
):
    """Posting is left to the person: refused before the tool, in the rule's words."""
    receipts: List[Dict[str, Any]] = []
    books = Books()
    with pytest.raises(AgentRuleBlockedError) as refused:
        await run_as(
            LEO,
            "s-leo",
            rules_for_the_deployment(receipts, []),
            books,
            POST,
            {"entry": 42},
        )
    said = str(refused.value)
    assert "Post an entry" in said
    # Nobody is named who could do it instead: the runtime knows nobody.
    assert "sarah" not in said.lower()
    assert books.count(POST) == 0
    assert [r["decision"] for r in receipts] == ["DENY"]


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "The runtime decides per agent, not per person: the documents in force "
        "and the agent's rules name no person, and the subject it gives the "
        "Shield's authorizer is the deployment for everybody "
        "(guardrails/shield_authorizer.py runtime_subject). Allow for Sarah and "
        "Ask for Leo on the same tool is decided by the gateway, which gets "
        "each person's token, or by ai-agents."
    ),
)
@pytest.mark.asyncio
async def test_the_same_draft_runs_for_sarah_and_waits_for_leo() -> None:
    """An authorizer that lets Sarah write and not Leo tells them apart, given who asks."""
    asked_about: List[str] = []

    def authorize(request: Any) -> Authorization:
        subject = getattr(request, "subject", None)
        who = str(getattr(subject, "id", "") or "")
        asked_about.append(who)
        verdict = "allow" if who == "sarah" else "deny"
        return Authorization(verdict=verdict, reason=f"{who}", authorizer="iam")

    authorized = Policy(scope="organization", authorize=["write"])
    books = Books()
    sarahs = rules_for_the_deployment([], [authorized], authorize=authorize)
    sarahs.ask = _approved
    try:
        await run_as(SARAH, "s-sarah", sarahs, books, DRAFT, {"memo": "Accrual Dec"})
    except AgentRuleBlockedError:
        pass
    # Asked about the deployment, the authorizer cannot tell Sarah from Leo.
    assert asked_about == ["sarah"]
    assert books.count(DRAFT) == 1


async def _approved(tool: str, args: Dict[str, Any], decision: Any) -> None:
    """Answer Approve, as a person in the session would."""
    return None


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "On the agent's own Ask (a step-up, not a Shield deferral) the runtime "
        "applies the decision ai-agents reports without reading who resolved it "
        "(routes/tool_approvals_listener.py _handle_record): that Leo cannot "
        "approve his own draft is ai-agents' check, not the runtime's."
    ),
)
@pytest.mark.asyncio
async def test_leo_cannot_approve_his_own_ask(
    ai_agents: List[Dict[str, Any]],
) -> None:
    """On the agent's own Ask, a decision Leo took for himself does not run his draft."""
    books = Books()
    capability = rules_for_the_deployment([], [])
    turn = asyncio.create_task(
        run_as(LEO, "s-leo", capability, books, DRAFT, {"memo": "Accrual Dec"})
    )
    while not ai_agents:
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.1)
    await tool_approvals_listener._handle_record(
        {
            "id": "remote-1",
            "status": "approved",
            "resolved_by": "leo",
            "tool_call_id": ai_agents[0]["tool_call_id"],
        }
    )
    await asyncio.sleep(0.3)
    ran = books.count(DRAFT)
    turn.cancel()
    await asyncio.gather(turn, return_exceptions=True)
    assert ran == 0


@pytest.mark.asyncio
async def test_sarahs_approval_is_not_reused_for_leos_identical_draft(
    ai_agents: List[Dict[str, Any]],
) -> None:
    """Leo's identical draft is asked again, though Sarah just approved hers.

    An approved Ask is reused for the same call within two minutes, so that two
    capabilities stopping one call ask once: only for the person who asked it.
    """
    config = ToolApprovalConfig(agent_id=AGENT, timeout=0.5)
    manager = ToolApprovalManager(config)
    set_request_user_jwt(SARAH)
    sarahs = asyncio.create_task(
        manager.request_and_wait(DRAFT, {"memo": "Accrual Dec"}, "call-sarah")
    )
    while not tool_approvals._APPROVALS:
        await asyncio.sleep(0.01)
    [record] = list(tool_approvals._APPROVALS.values())
    await tool_approvals.update_local_approval_status(record.id, "approved")
    assert (await sarahs)["status"] == "approved"

    set_request_user_jwt(LEO)
    try:
        leos = await manager.request_and_wait(
            DRAFT, {"memo": "Accrual Dec"}, "call-leo"
        )
    except ToolApprovalTimeoutError:
        leos = {"status": "asked, unanswered"}
    # Not the approval Sarah gave hers: Leo's own is asked, and unanswered.
    assert leos["status"] != "approved"
    # Sarah's own same call, again, is hers.
    set_request_user_jwt(SARAH)
    again = await manager.request_and_wait(DRAFT, {"memo": "Accrual Dec"}, "call-2")
    assert again["status"] == "approved"


# --- 3. Every decision recorded with who asked -------------------------------------


@pytest.mark.asyncio
async def test_each_receipt_is_kept_in_the_record_of_the_person_who_asked() -> None:
    """Sarah's and Leo's receipts are kept in their own sessions, each naming its opener."""
    recorder = AgentRecorder(app=accounting_agent(), deployment_uid=DEPLOYMENT)
    capability = rules_for_the_deployment([], [], recorder=recorder)
    books = Books()
    for person, session, uid in ((SARAH, "s-sarah", "sarah"), (LEO, "s-leo", "leo")):
        recorder.opened(session, uid)
        await run_as(
            person, session, capability, books, READ, {"invoice": "INV/2026/0114"}
        )
        recorder.keep(session)
    kept = [
        (entry["session_uid"], entry["opened_by"], entry["payload"]["decision"])
        for entry in recorder.entries
        if entry["kind"] == "receipt"
    ]
    assert kept == [("s-sarah", "sarah", "ALLOW"), ("s-leo", "leo", "ALLOW")]


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "The signed receipt's requester is the subject the runtime gives the "
        "Shield, the deployment, for everybody (agents/agent.py rules.subject, "
        "guardrails/shield_authorizer.py runtime_subject): who asked is in the "
        "record's envelope (opened_by), not in what is signed."
    ),
)
@pytest.mark.asyncio
async def test_the_signed_receipt_names_the_person_who_asked() -> None:
    """The receipt's signed requester is Sarah in her session, Leo in his."""
    receipts: List[Dict[str, Any]] = []
    capability = rules_for_the_deployment(receipts, [])
    books = Books()
    await run_as(SARAH, "s-sarah", capability, books, READ, {"invoice": "A"})
    await run_as(LEO, "s-leo", capability, books, READ, {"invoice": "B"})
    assert [r["requester"]["id"] for r in receipts] == ["sarah", "leo"]


# --- 4. The agent outlives the person; a held call outlives a pause -----------------


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "A held call lives in the turn that made it: pausing the session cancels "
        "the turn (agents/sessions.py LiveSession.stop), the deferral is no "
        "longer listened for (agents/enforcement.py _deferred forgets it), and "
        "an approval heard afterwards runs nothing. Nothing resumes a deferred "
        "call when the session is resumed."
    ),
)
@pytest.mark.asyncio
async def test_a_held_draft_runs_when_sarah_approves_after_the_session_was_paused(
    ai_agents: List[Dict[str, Any]],
) -> None:
    """Leo's draft, held, then his session paused: Sarah's approval still runs it."""
    books = Books()
    capability = rules_for_the_deployment([], [sarah_approves_leos_drafts()])
    turn = asyncio.create_task(
        run_as(LEO, "s-leo", capability, books, DRAFT, {"memo": "Accrual Dec"})
    )
    remote_id = await asyncio.wait_for(filed(), 10)
    # Paused, as LiveSession.stop does: the turn is cancelled and waited for.
    turn.cancel()
    await asyncio.gather(turn, return_exceptions=True)
    await tool_approvals_listener._handle_record(
        {"id": remote_id, "status": "approved", "resolved_by": "sarah"}
    )
    await asyncio.sleep(1.0)
    assert books.count(DRAFT) == 1
