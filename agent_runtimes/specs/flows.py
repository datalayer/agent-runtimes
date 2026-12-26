# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.
"""
Flow Catalog.

The Agent Flows of the catalogue: DAGs of agents, each given the outputs
of the agents before it. The model is agentspecs' (`agentspecs.flows`).

This file is AUTO-GENERATED from YAML specifications.
DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
"""

from typing import Dict, List, Optional

from agentspecs.flows import FlowSpec

ANALYSIS_WITH_CRITIC_FLOW = FlowSpec.model_validate(
    {
        "name": "Analysis with a Critic",
        "description": "An analyst drafts, a critic checks the draft's claims, and the formatter is "
        "given both — the draft and the critique — to answer with the corrected result.",
        "tags": ["example", "flow", "analysis"],
        "start": {"position": {"x": 110.0, "y": -140.0}},
        "end": {"position": {"x": 110.0, "y": 420.0}},
        "nodes": [
            {
                "id": "draft",
                "agentspec": "data-analyst:0.0.2",
                "label": "Draft",
                "prompt": "Analyze last quarter's churn by customer segment and draw "
                "conclusions.",
                "position": {"x": 0.0, "y": 0.0},
            },
            {
                "id": "critique",
                "agentspec": "analysis-critic:0.0.1",
                "label": "Critique",
                "prompt": "Check the analysis below: which claims the data does not support, "
                "which steps are wrong, and what is missing.",
                "position": {"x": 220.0, "y": 140.0},
            },
            {
                "id": "final",
                "agentspec": "output-formatter:0.0.1",
                "label": "Final answer",
                "prompt": "Answer with the analysis corrected by the critique, as a table of "
                "the segments and three conclusions.",
                "position": {"x": 0.0, "y": 280.0},
            },
        ],
        "edges": [
            {"source": "start", "target": "draft"},
            {"source": "draft", "target": "critique"},
            {"source": "draft", "target": "final"},
            {"source": "critique", "target": "final"},
            {"source": "final", "target": "end"},
        ],
        "id": "analysis-with-critic",
        "version": "0.0.1",
        "enabled": True,
        "pattern": "critic",
        "icon": "checklist",
        "emoji": "🔍",
    }
)

DATA_QUALITY_PIPELINE_FLOW = FlowSpec.model_validate(
    {
        "name": "Data Quality Pipeline",
        "description": "Acquires a dataset and cleans it; then the quality check and the analysis run "
        "together on the cleaned data, and the report joins them.",
        "tags": ["example", "flow", "data"],
        "start": {"position": {"x": 0.0, "y": -140.0}},
        "end": {"position": {"x": 0.0, "y": 560.0}},
        "nodes": [
            {
                "id": "acquire",
                "agentspec": "data-acquisition:0.0.2",
                "label": "Acquire",
                "prompt": "Fetch the latest monthly sales dataset and describe its columns.",
                "position": {"x": 0.0, "y": 0.0},
            },
            {
                "id": "clean",
                "agentspec": "data-cleaning:0.0.2",
                "label": "Clean",
                "prompt": "Clean the dataset described below and say what was changed.",
                "position": {"x": 0.0, "y": 140.0},
            },
            {
                "id": "quality",
                "agentspec": "data-quality:0.0.4",
                "label": "Check quality",
                "prompt": "Which anomalies remain in the cleaned data, and which come first?",
                "position": {"x": -200.0, "y": 280.0},
            },
            {
                "id": "analyze",
                "agentspec": "data-analyst:0.0.2",
                "label": "Analyze",
                "prompt": "Profile the cleaned data and chart the monthly sales by region.",
                "position": {"x": 200.0, "y": 280.0},
            },
            {
                "id": "report",
                "agentspec": "pipeline-report:0.0.3",
                "label": "Report",
                "prompt": "Report on the dataset from the quality check and the analysis "
                "below: what it shows, and what must be fixed before it is used.",
                "position": {"x": 0.0, "y": 420.0},
            },
        ],
        "edges": [
            {"source": "start", "target": "acquire"},
            {"source": "acquire", "target": "clean"},
            {"source": "clean", "target": "quality"},
            {"source": "clean", "target": "analyze"},
            {"source": "quality", "target": "report"},
            {"source": "analyze", "target": "report"},
            {"source": "report", "target": "end"},
        ],
        "id": "data-quality-pipeline",
        "version": "0.0.1",
        "enabled": True,
        "pattern": "diamond",
        "icon": "database",
        "emoji": "🧹",
    }
)

MARKET_BRIEFING_FLOW = FlowSpec.model_validate(
    {
        "name": "Market Briefing",
        "description": "Three specialists run together — competitors, the news, the trends — and the "
        "briefing agent merges their outputs into one weekly executive briefing.",
        "tags": ["example", "flow", "market"],
        "start": {"position": {"x": 0.0, "y": -140.0}},
        "end": {"position": {"x": 0.0, "y": 320.0}},
        "nodes": [
            {
                "id": "competitors",
                "agentspec": "competitive-intelligence:0.0.1",
                "label": "Competitors",
                "prompt": "What did our three main competitors announce or ship this week?",
                "position": {"x": -260.0, "y": 0.0},
            },
            {
                "id": "news",
                "agentspec": "news-aggregator:0.0.1",
                "label": "News",
                "prompt": "Gather this week's news on AI agents and data platforms.",
                "position": {"x": 0.0, "y": 0.0},
            },
            {
                "id": "trends",
                "agentspec": "trends-seeker:0.0.1",
                "label": "Trends",
                "prompt": "Which trends in AI agents gained momentum this week?",
                "position": {"x": 260.0, "y": 0.0},
            },
            {
                "id": "briefing",
                "agentspec": "weekly-executive-briefing:0.0.2",
                "label": "Briefing",
                "prompt": "Write the weekly executive briefing from the three inputs below: "
                "what changed, the top risks, and the recommended actions.",
                "position": {"x": 0.0, "y": 180.0},
            },
        ],
        "edges": [
            {"source": "start", "target": "competitors"},
            {"source": "start", "target": "news"},
            {"source": "start", "target": "trends"},
            {"source": "competitors", "target": "briefing"},
            {"source": "news", "target": "briefing"},
            {"source": "trends", "target": "briefing"},
            {"source": "briefing", "target": "end"},
        ],
        "id": "market-briefing",
        "version": "0.0.1",
        "enabled": True,
        "pattern": "fan-out-fan-in",
        "icon": "git-merge",
        "emoji": "📈",
    }
)

MONTH_END_BOOKKEEPING_FLOW = FlowSpec.model_validate(
    {
        "name": "Month-end Bookkeeping",
        "description": "Prepares a review-ready close for one client and period from Mercury cash "
        "activity, Xero books, Pipedrive deal context and the Karbon close checklist. "
        "Sandbox checks produce spreadsheet-ready exceptions, source references and "
        "proposed actions for an accountant to approve.",
        "tags": [
            "example",
            "flow",
            "accounting",
            "bookkeeping",
            "mercury",
            "xero",
            "pipedrive",
            "karbon",
        ],
        "start": {"position": {"x": 360.0, "y": -110.0}},
        "end": {"position": {"x": 360.0, "y": 440.0}},
        "nodes": [
            {
                "id": "bank",
                "agentspec": "mercury-bookkeeper:0.0.1",
                "label": "Cash · Mercury",
                "prompt": "Read cash activity for the selected client and close period. "
                "Report opening and closing balances, receipts, and references to "
                "the source transactions. Report any missing access explicitly.",
                "position": {"x": 0.0, "y": 0.0},
            },
            {
                "id": "ledger",
                "agentspec": {
                    "extends": "xero-bookkeeper:0.0.1",
                    "mcp_servers": [
                        "!replace",
                        {"server": "xero:0.0.1", "access": "read", "as": "owner"},
                    ],
                },
                "label": "Books · Xero",
                "prompt": "Read the selected client's Xero organization for the close period. "
                "Return open invoices and bills, trial balance movements and tax "
                "lines, with source IDs and currency. Report any missing access "
                "explicitly.",
                "position": {"x": 240.0, "y": 0.0},
            },
            {
                "id": "deals",
                "agentspec": "spreadsheet-analyst:0.0.1",
                "label": "Deals · Pipedrive",
                "prompt": "Extract customer, won-deal, amount and source references from the "
                "approved Pipedrive export if available in the run's workspace. "
                "Report the export as missing when it is absent. Treat a won deal "
                "as context for a possible billing gap, never as ledger evidence.",
                "position": {"x": 480.0, "y": 0.0},
            },
            {
                "id": "checklist",
                "agentspec": {
                    "extends": "spreadsheet-analyst:0.0.1",
                    "mcp_servers": [
                        {"server": "karbon:0.0.1", "access": "read", "as": "owner"}
                    ],
                },
                "label": "Checklist · Karbon",
                "prompt": "Use the Karbon close checklist for this client and period to "
                "report incomplete tasks, owners and review status. Use an approved "
                "checklist export if the connection is unavailable, or report the "
                "missing input.",
                "position": {"x": 720.0, "y": 0.0},
            },
            {
                "id": "checks",
                "agentspec": "spreadsheet-analyst:0.0.1",
                "label": "Check in a sandbox",
                "prompt": "Use sandbox calculations where available to compare Mercury "
                "receipts with Xero invoices and compare the ledger against the "
                "prior period. Flag overdue balances, unusual movements and "
                "possible billing gaps using Pipedrive context. Use the Karbon "
                "checklist to flag blocked close tasks. Return spreadsheet-ready "
                "exception rows with amount, currency, source reference, check "
                "applied and proposed follow-up. Say which checks could not run and "
                "carry forward missing inputs.",
                "position": {"x": 360.0, "y": 145.0},
            },
            {
                "id": "close",
                "agentspec": "spreadsheet-analyst:0.0.1",
                "label": "Review pack and actions",
                "prompt": "Prepare a close review pack with the spreadsheet-ready exception "
                "rows, evidence references and proposed actions. Distinguish "
                "requesting missing evidence, assigning a Karbon follow-up and "
                "drafting a Xero adjustment for accountant review. Leave decisions "
                "for the accountant to record, and identify posting as a separate "
                "approval. This scheduled flow prepares the review pack and "
                "performs no external writes.",
                "position": {"x": 360.0, "y": 295.0},
            },
        ],
        "edges": [
            {"source": "start", "target": "bank"},
            {"source": "start", "target": "ledger"},
            {"source": "start", "target": "deals"},
            {"source": "start", "target": "checklist"},
            {"source": "bank", "target": "checks"},
            {"source": "ledger", "target": "checks"},
            {"source": "deals", "target": "checks"},
            {"source": "checklist", "target": "checks"},
            {"source": "checks", "target": "close"},
            {"source": "close", "target": "end"},
        ],
        "id": "month-end-bookkeeping",
        "version": "0.0.2",
        "enabled": True,
        "pattern": "fan-out-fan-in",
        "icon": "book",
        "emoji": "📒",
    }
)

RESEARCH_TO_REPORT_FLOW = FlowSpec.model_validate(
    {
        "name": "Research to Report",
        "description": "Researches a topic on the web, summarizes what was found, and writes the "
        "report: three agents in a row, each given the output of the one before it.",
        "tags": ["example", "flow", "research"],
        "start": {"position": {"x": 0.0, "y": -140.0}},
        "end": {"position": {"x": 0.0, "y": 420.0}},
        "nodes": [
            {
                "id": "research",
                "agentspec": "web-investigator:0.0.4",
                "label": "Research",
                "prompt": "Research the state of open-source AI agent frameworks this month: "
                "the projects, their releases, and what changed. Cite every source.",
                "position": {"x": 0.0, "y": 0.0},
            },
            {
                "id": "summarize",
                "agentspec": "summarize-documents:0.0.2",
                "label": "Summarize",
                "prompt": "Summarize the research below in an executive summary and five key "
                "findings, each with its source.",
                "position": {"x": 0.0, "y": 140.0},
            },
            {
                "id": "write",
                "agentspec": "document-writer:0.0.1",
                "label": "Write the report",
                "prompt": "Write a two-page report from the summary below: a title, the "
                "executive summary, the findings, and the sources.",
                "position": {"x": 0.0, "y": 280.0},
            },
        ],
        "edges": [
            {"source": "start", "target": "research"},
            {"source": "research", "target": "summarize"},
            {"source": "summarize", "target": "write"},
            {"source": "write", "target": "end"},
        ],
        "id": "research-to-report",
        "version": "0.0.1",
        "enabled": True,
        "pattern": "sequential",
        "icon": "git-commit",
        "emoji": "📝",
    }
)


FLOW_SPECS: Dict[str, FlowSpec] = {
    "analysis-with-critic": ANALYSIS_WITH_CRITIC_FLOW,
    "data-quality-pipeline": DATA_QUALITY_PIPELINE_FLOW,
    "market-briefing": MARKET_BRIEFING_FLOW,
    "month-end-bookkeeping": MONTH_END_BOOKKEEPING_FLOW,
    "research-to-report": RESEARCH_TO_REPORT_FLOW,
}


def get_flow_spec(flow_id: str) -> Optional[FlowSpec]:
    """A flow of the catalogue by id (`<id>` or `<id>:<version>`), or None."""
    base, _, version = flow_id.partition(":")
    spec = FLOW_SPECS.get(base)
    if spec is None or (version and spec.version != version):
        return None
    return spec


def list_flow_specs() -> List[FlowSpec]:
    """Every flow of the catalogue."""
    return list(FLOW_SPECS.values())
