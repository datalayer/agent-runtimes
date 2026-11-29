# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An application that is a PAP company: an operation is proposed, confirmed at its exact revision, performed once."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from agentspecs.apps import parse_app
from personal_agent_protocol.demo.kit import AgentIdentity
from personal_agent_protocol.models import Approval, Operation

from agent_runtimes.apps import Application
from agent_runtimes.apps.poppy_company import (
    Performing,
    PoppyTurn,
    enter_poppy_turn,
    leave_poppy_turn,
    performs,
    poppy_artifacts,
    propose,
)

#: The one personal agent this company accepts: its `client_id` URL, as the
#: SDK's demo identity publishes it.
ATLAS = AgentIdentity(domain="atlas.example", name="Atlas").client_id

app = Application(
    "pap-company-role",
    "chat",
    # Its interface: the Reactor plugins of agentspecs/ui it is drawn with.
    ui=[{"plugin": "chat"}],
    agent="blank:0.0.1",
    name="PAP Company Role",
    description=(
        "An application that is a company personal agents work with: an "
        "exchange is proposed, confirmed at its exact revision, done once."
    ),
    instructions=(
        "Use explain_company_role. A chat message is never a confirmation: "
        "only the person confirms an operation's exact terms."
    ),
)

# The company role (`pap.company`, its typed builder).
app.as_company(
    # A personal agent may ask before the person signs in.
    signed_out=True,
    interfaces=["agent", "openapi", "mcp"],
    # Its own scopes, each with what it allows (PAP draft 0.3 §4.4).
    scopes=[
        {"name": "orders:read", "description": "Read your orders", "changes": "none"},
        {"name": "orders:write", "description": "Exchange an order you approved"},
    ],
    extensions=["operations"],
    personal_agents="registered",
    registered_agents=[ATLAS],
)

#: What `exchange_order` did: the company's side effect, counted.
EXCHANGED: list[dict[str, Any]] = []


@app.company_operation(
    "orders.exchange", summary="Exchange order {order_id} for size {size}"
)
@app.tool(does="write")
async def exchange_order(order_id: str, size: str) -> dict[str, Any]:
    """Exchange an order for another size: the declared operation's tool."""

    EXCHANGED.append({"order_id": order_id, "size": size})
    return {"order_id": order_id, "size": size, "status": "exchanged"}


def _revision(proposal: dict[str, Any], revision: str) -> Operation:
    """The proposal as the company service returns it to the person: one revision, opaque."""

    return Operation(
        operation_id="op_exchange_A1001",
        revision=revision,
        summary=proposal["summary"],
        terms=proposal["terms"],
        expires_at=datetime(2026, 10, 25, tzinfo=timezone.utc),
    )


@app.tool(does="read")
async def explain_company_role() -> dict[str, Any]:
    """Walk one operation through the runtime's company gate; return only safe evidence."""

    spec = app.spec
    # The whole block, as agentspecs validates it; the runtime keeps the
    # operations, Datalayer's company service the rest.
    company = parse_app(app.document).pap.company
    EXCHANGED.clear()

    # 1. A conversation turn asked by a personal agent: the model's call of the
    #    declared tool is proposed, never made.
    asked = PoppyTurn()
    token = enter_poppy_turn(asked)
    try:
        first_said = propose(
            spec, "exchange_order", {"order_id": "A-1001", "size": "L"}
        )
        # Size L is out of stock: the next turn proposes the terms again, with XL.
        propose(spec, "exchange_order", {"order_id": "A-1001", "size": "XL"})
    finally:
        leave_poppy_turn(token)
    [artifact] = poppy_artifacts(asked)
    first, second = asked.proposals

    # 2. The company service shows the person each revision; they approved the
    #    first, which no longer matches what would be done.
    revision_1 = _revision(first, "rev_a")
    revision_2 = _revision(second, "rev_b")
    approval = Approval(
        operation_id=revision_1.operation_id,
        revision=revision_1.revision,
        approver="user",
    )
    stale = approval.revision != revision_2.revision
    confirmed = Approval(
        operation_id=revision_2.operation_id,
        revision=revision_2.revision,
        approver="user",
    )

    # 3. The perform turn, redeemed for the confirmed revision: the declared
    #    tool, with exactly those terms, once.
    performing = PoppyTurn(
        ticket="ticket-redeemed-once",
        performing=Performing(
            action=second["action"], tool="exchange_order", terms=second["terms"]
        ),
    )
    token = enter_poppy_turn(performing)
    try:
        other_terms = performs(
            spec, "exchange_order", {"order_id": "A-1001", "size": "L"}
        )
        allowed = performs(spec, "exchange_order", second["terms"])
        if allowed:
            await exchange_order(**second["terms"])
        retried = performs(spec, "exchange_order", second["terms"])
    finally:
        leave_poppy_turn(token)
    [performed] = poppy_artifacts(performing)

    return {
        "company_enabled": company.enabled,
        "signed_out_allowed": company.signed_out,
        "interfaces": [interface.value for interface in company.interfaces],
        "scopes_offered": [scope.name for scope in company.scopes],
        "personal_agents": company.personal_agents.value,
        "registered_agents": company.registered_agents,
        "declared_operations": [
            {"action": operation.action, "tool": operation.tool}
            for operation in company.operations
        ],
        "the_model_was_told": first_said,
        "proposed_artifact_parts": [sorted(part["data"]) for part in artifact["parts"]],
        "proposed_summaries": [first["summary"], second["summary"]],
        "approval_of_revision_1_is_stale_for_revision_2": stale,
        "confirmed_revision": confirmed.revision,
        "other_terms_refused": other_terms is False,
        "confirmed_call_allowed": allowed is True,
        "retry_refused": retried is False,
        "performed": performed["parts"][0]["data"]["pap_performed"],
        "times_the_tool_ran": len(EXCHANGED),
    }
