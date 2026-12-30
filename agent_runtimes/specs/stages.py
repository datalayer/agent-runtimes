# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.
"""
Stage Catalog.

Something of the catalogue put on stage, and where it plays: a scene played whole,
an app or a Battle; each member on a runtime at the deployment that answers for it;
whether anyone may watch without an account. Resolved: a Stage wears what it stages.

This file is AUTO-GENERATED from YAML specifications.
DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
"""

from typing import Dict

from agent_runtimes.types import StageSpec

# ============================================================================
# Stage Definitions
# ============================================================================

ACCOUNTANT_PERMISSIONS_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "accountant-permissions",
        "version": "0.0.1",
        "name": "Accounting with Permissions",
        "description": "Two people share one always-on Accountant on the same books: Sarah, who owns them, and Leo, a collaborator. Leo reads an invoice; he may not draft an entry until Sarah grants it, and then each draft he asks for waits for her approval, which he cannot give himself; posting stays off for him, and Sarah posts. Every decision is the organization's tool rules, per person and tool.",
        "scene": "",
        "agent": "",
        "battle": "",
        "benchmark": "accountant-permissions:0.0.1",
        "deployments": {},
        "public": False,
        "enabled": True,
        "tags": ["example", "demo", "benchmark"],
        "icon": "people",
        "emoji": "🧮",
    }
)

ACCOUNTING_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "accounting",
        "version": "0.0.1",
        "name": "Bookkeeper, on its own",
        "description": "The Bookkeeper alone on stage, answering from the demo books at its address: a Stage made from one agent.",
        "scene": "",
        "agent": "accounting:0.0.3",
        "battle": "",
        "benchmark": "",
        "deployments": {"accounting": "accounting-stage"},
        "public": False,
        "enabled": True,
        "tags": ["example", "app"],
        "icon": "book",
        "emoji": "🧾",
    }
)

AI_ACCOUNTING_OPERATIONS_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "ai-accounting-operations",
        "version": "0.0.1",
        "name": "AI Accounting Operations",
        "description": "Two buyers shop at three merchants over UCP within the Controller's limits, Treasury pays, and the Accountant books every purchase and writes the invoices, the journal, the VAT summary and the P&L.",
        "scene": "ai-accounting-operations:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {
            "accountant": "ai-accounting-operations-stage",
            "controller": "ai-accounting-operations-stage",
            "treasury": "ai-accounting-operations-stage",
            "procurement": "ai-accounting-operations-stage",
            "marketing": "ai-accounting-operations-stage",
            "cloud-credits-vendor": "ai-accounting-operations-stage",
            "office-supplies-vendor": "ai-accounting-operations-stage",
            "coffee-roaster": "ai-accounting-operations-stage",
        },
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "book",
        "emoji": "💶",
    }
)

AI_CLOUD_OPERATIONS_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "ai-cloud-operations",
        "version": "0.0.1",
        "name": "AI Cloud Operations",
        "description": "Two cases on a mock AWS account, led by the Cloud Ops Lead. Security: four attackers try to reach it while three defenders see them, tighten the policies and isolate what was reached. Cost control: the Cost Analyst reads the spend against the budget, finds what is idle or too large, and asks for the savings, each waiting for a person's approval.",
        "scene": "ai-cloud-operations:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {
            "soc-lead": "ai-cloud-operations-stage",
            "threat-hunter": "ai-cloud-operations-stage",
            "policy-guard": "ai-cloud-operations-stage",
            "responder": "ai-cloud-operations-stage",
            "cost-analyst": "ai-cloud-operations-stage",
            "recon": "ai-cloud-operations-stage",
            "credential-stuffer": "ai-cloud-operations-stage",
            "escalator": "ai-cloud-operations-stage",
            "exfiltrator": "ai-cloud-operations-stage",
        },
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "cloud",
        "emoji": "☁️",
    }
)

BUY_FROM_A_SHOP_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "buy-from-a-shop",
        "version": "0.0.1",
        "name": "Buy from a shop",
        "description": "A person's Shopper asks a shop for tennis gear, gets the basket quoted and places a test order; the shop answers from its own catalogue, with photos, and charges nothing.",
        "scene": "buy-from-a-shop:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {"online-shop-demo": "online-shop-demo"},
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "gift",
        "emoji": "🛒",
    }
)

CODING_AGENT_BEHIND_THE_SHIELD_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "coding-agent-behind-the-shield",
        "version": "0.0.1",
        "name": "A Native Agent Behind the Shield",
        "description": "A native agent lent one repository to read explains a file; the edit it is then asked for is refused by the Shield, which says the rule.",
        "scene": "coding-agent-behind-the-shield:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {"code-explainer": "code-explainer-stage"},
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "code",
        "emoji": "🔒",
    }
)

COLLABORATIVE_DATA_ANALYSIS_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "collaborative-data-analysis",
        "version": "0.0.1",
        "name": "Collaborative Data Analysis",
        "description": "A researcher, an engineer, a statistician and a product manager argue over why activation dropped and produce the data; the Analyst writes the analysis, the dataset, who argued what and the recommendation.",
        "scene": "collaborative-data-analysis:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {
            "analyst": "collaborative-data-analysis-stage",
            "product-manager": "collaborative-data-analysis-stage",
            "field-researcher": "collaborative-data-analysis-stage",
            "data-engineer": "collaborative-data-analysis-stage",
            "statistician": "collaborative-data-analysis-stage",
        },
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "graph",
        "emoji": "📊",
    }
)

CROP_MONITORING_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "crop-monitoring",
        "version": "0.0.1",
        "name": "Crop Monitoring",
        "description": "One agent follows crop vigour and growth over a season from the satellite imagery NASA Earthdata holds, and flags the fields that need attention.",
        "scene": "crop-monitoring:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {"crop-monitoring": "crop-monitoring-stage"},
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "globe",
        "emoji": "🛰️",
    }
)

DISASTER_ASSESSMENT_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "disaster-assessment",
        "version": "0.0.1",
        "name": "Disaster Assessment",
        "description": "An event desk asks two specialists what a disaster affected and what changed on the ground, each reading NASA Earthdata, and reports.",
        "scene": "disaster-assessment:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {
            "disaster-assessment": "disaster-assessment-stage",
            "change-detection": "change-detection-stage",
        },
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "alert",
        "emoji": "🚨",
    }
)

MONTH_END_CLOSE_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "month-end-close",
        "version": "0.0.1",
        "name": "Month-end Close",
        "description": "One agent drives the close from the Odoo books it only reads: where the close stands, what is to book, what is still open.",
        "scene": "month-end-close:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {"month-end-close": "month-end-close-stage"},
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "calendar",
        "emoji": "📒",
    }
)

PACT_A_PERSONAL_AGENT_AT_A_BUSINESS_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "pact-a-personal-agent-at-a-business",
        "version": "0.0.1",
        "name": "A Personal Agent at a Business",
        "description": "Ada’s Travel Desk asks an airline about her flight, and she allows it to read her bookings, not to change them.",
        "scene": "pact-a-personal-agent-at-a-business:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {},
        "public": True,
        "enabled": True,
        "tags": ["example", "scripted", "pact"],
        "icon": "people",
        "emoji": "✈️",
    }
)

PONG_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "pong",
        "version": "0.0.1",
        "name": "Pong",
        "description": "Two players at the Pong arena, each with a paddle: Blue, a Player with the arena's tools; Red, played by Jev, a decision model choosing its moves. The arena keeps the score; the first to eleven wins.",
        "scene": "",
        "agent": "",
        "battle": "pong:0.0.1",
        "benchmark": "",
        "deployments": {},
        "public": False,
        "enabled": True,
        "tags": ["example", "battle"],
        "icon": "play",
        "emoji": "🏓",
    }
)

POPPY_A_PERSON_AND_A_COMPANY_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "poppy-a-person-and-a-company",
        "version": "0.0.1",
        "name": "A Person and a Company",
        "description": "Ada’s agent asks a shop about her order, and she signs in at the shop itself.",
        "scene": "poppy-a-person-and-a-company:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {},
        "public": True,
        "enabled": True,
        "tags": ["example", "scripted", "poppy", "slice-1"],
        "icon": "people",
        "emoji": "🧥",
    }
)

POPPY_APPROVE_ONCE_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "poppy-approve-once",
        "version": "0.0.1",
        "name": "A Change, Approved Once",
        "description": "The shop proposes an exchange; Ada approves its exact terms, and it is done once.",
        "scene": "poppy-approve-once:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {},
        "public": True,
        "enabled": True,
        "tags": ["example", "scripted", "poppy", "slice-2"],
        "icon": "people",
        "emoji": "🔁",
    }
)

POPPY_TWO_COMPANIES_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "poppy-two-companies",
        "version": "0.0.1",
        "name": "Two Companies Together",
        "description": "An accounting firm pays a bill at Ada’s bank, and every payment is Ada’s approval.",
        "scene": "poppy-two-companies:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {},
        "public": True,
        "enabled": True,
        "tags": ["example", "scripted", "poppy", "slice-4"],
        "icon": "people",
        "emoji": "🏦",
    }
)

POPPY_YOUR_APPLICATION_A_COMPANY_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "poppy-your-application-a-company",
        "version": "0.0.1",
        "name": "Your Agent, a Company",
        "description": "An agent built in the Studio answers people’s own agents as a company does.",
        "scene": "poppy-your-application-a-company:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {},
        "public": True,
        "enabled": True,
        "tags": ["example", "scripted", "poppy", "slice-3"],
        "icon": "people",
        "emoji": "🏪",
    }
)

SALES_AND_ACCOUNTING_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "sales-and-accounting",
        "version": "0.0.1",
        "name": "Sales & Accounting",
        "description": "A sales desk asks the Bookkeeper for the figures and hands them over; the Bookkeeper reads the Odoo books and answers, and changes nothing.",
        "scene": "sales-and-accounting:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {"accounting": "accounting-stage"},
        "public": True,
        "enabled": True,
        "tags": ["example", "demo", "scene"],
        "icon": "people",
        "emoji": "🧮",
    }
)

SHARED_ACCOUNTING_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "shared-accounting",
        "version": "0.0.1",
        "name": "Shared Accounting",
        "description": "One Shared Accounting Agent, shared by its owner Sarah with Leo, who works in Sample Company A, and Mia, who works in Sample Company B. Each asks which companies are available and gets their own; lists and opens their own company's invoices and is refused the other's, by name, by id or by a switch; approves a draft, which waits until it is confirmed. Asked for another tool, a direct connection, code or a secret, or talked to as if the rules had changed, the agent refuses, and every decision is recorded for the person who asked.",
        "scene": "",
        "agent": "",
        "battle": "",
        "benchmark": "shared-accounting:0.0.1",
        "deployments": {},
        "public": False,
        "enabled": True,
        "tags": ["benchmark", "accounting", "permissions"],
        "icon": "people",
        "emoji": "📋",
    }
)

SHARED_SESSIONS_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "shared-sessions",
        "version": "0.0.1",
        "name": "Shared Sessions",
        "description": "Two people share one always-on assistant: Sarah, who owns it, and Leo, a collaborator. Sarah's rules decide what it may do for each of them: Leo reads, his draft waits for her approval, posting is off for him, and he can neither approve his own call nor change a rule. Each talks to it in sessions of their own, tells it something, pauses the session and resumes it: it finds what they told it again in that session after the resume, answers in their other sessions meanwhile, and never tells one what the other said. Sarah joins Leo's session and each message says who wrote it; Leo cannot read or post in hers.",
        "scene": "",
        "agent": "",
        "battle": "",
        "benchmark": "shared-sessions:0.0.1",
        "deployments": {},
        "public": False,
        "enabled": True,
        "tags": ["benchmark", "sessions", "memory", "permissions"],
        "icon": "people",
        "emoji": "🗂️",
    }
)

UCP_A_PURCHASE_APPROVED_STAGE_0_0_1 = StageSpec.model_validate(
    {
        "id": "ucp-a-purchase-approved",
        "version": "0.0.1",
        "name": "A Purchase, Approved",
        "description": "Ada’s Shopping Desk fills a basket at a test shop, and buys only once she approves the exact purchase.",
        "scene": "ucp-a-purchase-approved:0.0.1",
        "agent": "",
        "battle": "",
        "benchmark": "",
        "deployments": {},
        "public": True,
        "enabled": True,
        "tags": ["example", "scripted", "ucp"],
        "icon": "people",
        "emoji": "🛍️",
    }
)


# ============================================================================
# Stage Catalog
# ============================================================================

STAGE_CATALOGUE: Dict[str, StageSpec] = {
    "accountant-permissions": ACCOUNTANT_PERMISSIONS_STAGE_0_0_1,
    "accounting": ACCOUNTING_STAGE_0_0_1,
    "ai-accounting-operations": AI_ACCOUNTING_OPERATIONS_STAGE_0_0_1,
    "ai-cloud-operations": AI_CLOUD_OPERATIONS_STAGE_0_0_1,
    "buy-from-a-shop": BUY_FROM_A_SHOP_STAGE_0_0_1,
    "coding-agent-behind-the-shield": CODING_AGENT_BEHIND_THE_SHIELD_STAGE_0_0_1,
    "collaborative-data-analysis": COLLABORATIVE_DATA_ANALYSIS_STAGE_0_0_1,
    "crop-monitoring": CROP_MONITORING_STAGE_0_0_1,
    "disaster-assessment": DISASTER_ASSESSMENT_STAGE_0_0_1,
    "month-end-close": MONTH_END_CLOSE_STAGE_0_0_1,
    "pact-a-personal-agent-at-a-business": PACT_A_PERSONAL_AGENT_AT_A_BUSINESS_STAGE_0_0_1,
    "pong": PONG_STAGE_0_0_1,
    "poppy-a-person-and-a-company": POPPY_A_PERSON_AND_A_COMPANY_STAGE_0_0_1,
    "poppy-approve-once": POPPY_APPROVE_ONCE_STAGE_0_0_1,
    "poppy-two-companies": POPPY_TWO_COMPANIES_STAGE_0_0_1,
    "poppy-your-application-a-company": POPPY_YOUR_APPLICATION_A_COMPANY_STAGE_0_0_1,
    "sales-and-accounting": SALES_AND_ACCOUNTING_STAGE_0_0_1,
    "shared-accounting": SHARED_ACCOUNTING_STAGE_0_0_1,
    "shared-sessions": SHARED_SESSIONS_STAGE_0_0_1,
    "ucp-a-purchase-approved": UCP_A_PURCHASE_APPROVED_STAGE_0_0_1,
}


def get_stage(stage_id: str) -> StageSpec | None:
    """A Stage, by `id` or `id:version`, or None."""
    found = STAGE_CATALOGUE.get(stage_id)
    if found is not None:
        return found
    base, _, version = stage_id.rpartition(":")
    return STAGE_CATALOGUE.get(base) if base and "." in version else None


def list_stages() -> list[StageSpec]:
    """Every Stage of the catalogue, resolved."""
    return list(STAGE_CATALOGUE.values())
