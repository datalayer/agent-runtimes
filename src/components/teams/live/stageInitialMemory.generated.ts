/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a stage's memory holds when an episode starts, by scene: the
 * scene's `memory.initial`, each item as the stage serves it
 * (`/live/memory/<id>`), a notebook as nbformat 4. A recorded stage
 * opens its tabs on them with no network; the scenes with none are
 * left out.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 *
 * @module components/teams/live/stageInitialMemory.generated
 */

import type { StageMemoryContent } from './stageLiveTypes';

/** Each stage's initial memory items, by scene id. */
export const STAGE_INITIAL_MEMORY: Readonly<
  Record<string, readonly StageMemoryContent[]>
> = {
  "ai-accounting-operations": [
    {
      "id": "purchase-policy",
      "kind": "document",
      "title": "Purchase policy",
      "content": "# Purchase policy\n\nA mock company: mock merchants, a mock bank and an in-memory ledger. No money moves.\n\n## How a purchase goes\n\n1. A buyer compares the merchants' offers.\n2. The **Controller** approves what fits the buyer's limit, and refuses what does not.\n3. **Treasury** pays what was approved, from the bank account.\n4. The **Accountant** writes the invoice, matches it to its payment and books both.\n\n## The limits\n\n- **Procurement**: 1,000 EUR a purchase.\n- **Marketing**: 100 EUR a purchase.\n\n## The books\n\nOne bank account in EUR, opening at **25,000 EUR**. Each purchase is booked net, with its VAT at **21%** apart.\n"
    },
    {
      "id": "offers",
      "kind": "spreadsheet",
      "title": "Offers this month",
      "content": {
        "columns": [
          "Merchant",
          "Item",
          "Price (EUR)",
          "Offer"
        ],
        "rows": [
          [
            "Cloud Credits Vendor",
            "100 credits",
            90,
            ""
          ],
          [
            "Cloud Credits Vendor",
            "1,000 credits",
            800,
            "10% off this month"
          ],
          [
            "Office Supplies Vendor",
            "paper, 5 reams",
            24,
            "free delivery over 100 EUR"
          ],
          [
            "Office Supplies Vendor",
            "standing desk",
            420,
            "free delivery over 100 EUR"
          ],
          [
            "Coffee Roaster",
            "espresso beans, 1 kg",
            28,
            ""
          ],
          [
            "Coffee Roaster",
            "event pack, 5 kg",
            120,
            "96 EUR this week"
          ]
        ]
      }
    },
    {
      "id": "month-opening",
      "kind": "deck",
      "title": "Month opening",
      "content": {
        "slides": [
          {
            "title": "25,000 EUR in the bank",
            "body": "One account, in EUR. Nothing bought yet this month."
          },
          {
            "title": "Two buyers, two limits",
            "body": "Procurement buys up to 1,000 EUR a purchase, Marketing up to 100 EUR. The Controller refuses what is above."
          },
          {
            "title": "Every purchase leaves a trail",
            "body": "An approval, an invoice, a payment and a journal entry with its VAT at 21%."
          }
        ]
      }
    },
    {
      "id": "vat-check",
      "kind": "notebook",
      "title": "VAT check",
      "content": {
        "cells": [
          {
            "cell_type": "markdown",
            "id": "vat-check-1",
            "metadata": {},
            "source": "# VAT check\nA purchase is booked net, with its VAT at 21% apart. The check, on an invoice of 121.00 EUR."
          },
          {
            "cell_type": "code",
            "id": "vat-check-2",
            "metadata": {},
            "source": "gross = 121.00\nnet = round(gross / 1.21, 2)\nvat = round(gross - net, 2)\nprint(\"net\", net, \"VAT\", vat)",
            "execution_count": 1,
            "outputs": [
              {
                "output_type": "stream",
                "name": "stdout",
                "text": "net 100.0 VAT 21.0"
              }
            ]
          },
          {
            "cell_type": "code",
            "id": "vat-check-3",
            "metadata": {},
            "source": "print(\"balanced:\", net + vat == gross)",
            "execution_count": 2,
            "outputs": [
              {
                "output_type": "stream",
                "name": "stdout",
                "text": "balanced: True"
              }
            ]
          }
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5
      }
    }
  ],
  "ai-cloud-operations": [
    {
      "id": "runbook",
      "kind": "document",
      "title": "Cloud operations runbook",
      "content": "# Cloud operations runbook\n\nThe mock AWS account **111122223333**, region **eu-west-1**. Nothing here is a real account.\n\n## What is watched\n\n- **Security**: the customer data bucket, the deploy role, the web fleet, the orders database, the billing function, the public API and the audit trail.\n- **Cost**: the month's spend by service, against a budget of **10,000 USD**.\n\n## Who does what\n\n- The **Threat Hunter** reads the audit trail and names what it sees.\n- The **Policy Guard** checks each role and each bucket against the rules.\n- The **Responder** turns off what was breached.\n- The **Cost Analyst** reads the spend and proposes the savings.\n- The **Cloud Ops Lead** writes it up: the timeline, the findings, the reports.\n\n## Who decides\n\nThe agents read and propose. A change that stops, resizes or spends waits for a person's approval.\n"
    },
    {
      "id": "spend",
      "kind": "spreadsheet",
      "title": "Spend by service",
      "content": {
        "columns": [
          "Service",
          "Month to date (USD)",
          "Share"
        ],
        "rows": [
          [
            "EC2",
            6200,
            "56%"
          ],
          [
            "RDS",
            2900,
            "26%"
          ],
          [
            "S3",
            1150,
            "10%"
          ],
          [
            "Lambda",
            420,
            "4%"
          ],
          [
            "API Gateway",
            310,
            "3%"
          ],
          [
            "CloudTrail",
            120,
            "1%"
          ],
          [
            "Total",
            11100,
            "100%"
          ],
          [
            "Monthly budget",
            10000,
            ""
          ]
        ]
      }
    },
    {
      "id": "weekly-review",
      "kind": "deck",
      "title": "Weekly cloud review",
      "content": {
        "slides": [
          {
            "title": "One account, two questions",
            "body": "Is it safe, and what does it cost? The mock account 111122223333, in eu-west-1."
          },
          {
            "title": "Security posture",
            "body": "The customer data bucket is private, the audit trail is on, the public login is rate limited, and the deploy role can deploy and nothing more."
          },
          {
            "title": "Spend",
            "body": "11,100 USD month to date against a budget of 10,000 USD. EC2 is more than half of it."
          },
          {
            "title": "Who decides",
            "body": "The agents read and propose. A change waits for a person's approval."
          }
        ]
      }
    },
    {
      "id": "spend-analysis",
      "kind": "notebook",
      "title": "Spend against budget",
      "content": {
        "cells": [
          {
            "cell_type": "markdown",
            "id": "spend-analysis-1",
            "metadata": {},
            "source": "# Spend against budget\nThe month to date of the mock account, by service, from Cost Explorer."
          },
          {
            "cell_type": "code",
            "id": "spend-analysis-2",
            "metadata": {},
            "source": "spend.groupby(\"service\")[\"usd\"].sum().sort_values(ascending=False)",
            "execution_count": 1,
            "outputs": [
              {
                "output_type": "stream",
                "name": "stdout",
                "text": "service\nEC2            6200\nRDS            2900\nS3             1150\nLambda          420\nAPI Gateway     310\nCloudTrail      120"
              }
            ]
          },
          {
            "cell_type": "code",
            "id": "spend-analysis-3",
            "metadata": {},
            "source": "total = spend[\"usd\"].sum()\nprint(total, \"USD spent,\", total - budget, \"USD above the budget of\", budget)",
            "execution_count": 2,
            "outputs": [
              {
                "output_type": "stream",
                "name": "stdout",
                "text": "11100 USD spent, 1100 USD above the budget of 10000"
              }
            ]
          }
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5
      }
    }
  ],
  "collaborative-data-analysis": [
    {
      "id": "analysis-plan",
      "kind": "document",
      "title": "Analysis plan",
      "content": "# Analysis plan\n\n## The question\n\nWhat did the new onboarding change in activation?\n\n## What each one brings\n\n- The **Product Manager**: the question, and the product metrics.\n- The **Field Researcher**: what customers say of the new onboarding.\n- The **Data Engineer**: the onboarding events, loaded and cleaned.\n- The **Statistician**: what holds, and how sure.\n- The **Analyst**: the notebook, the dataset and the recommendation.\n\n## How it is settled\n\nEight weeks of generated data: four before the change, four after. Activation is compared before and after, then split by step. A difference counts when its interval does not hold zero.\n"
    },
    {
      "id": "sources",
      "kind": "spreadsheet",
      "title": "Data sources",
      "content": {
        "columns": [
          "Source",
          "Holds",
          "Brought by",
          "Span"
        ],
        "rows": [
          [
            "Product metrics",
            "sign-ups, activation, retention",
            "Product Manager",
            "8 weeks"
          ],
          [
            "Events warehouse",
            "onboarding events, sessions",
            "Data Engineer",
            "generated each episode"
          ],
          [
            "Field survey",
            "answers about the new onboarding",
            "Field Researcher",
            "generated each episode"
          ]
        ]
      }
    },
    {
      "id": "kick-off",
      "kind": "deck",
      "title": "Kick-off",
      "content": {
        "slides": [
          {
            "title": "One question",
            "body": "What did the new onboarding change in activation?"
          },
          {
            "title": "Three sources",
            "body": "The product metrics, the onboarding events and the field survey. All generated, nothing real."
          },
          {
            "title": "How we decide",
            "body": "Before against after, then step by step. We say how sure we are, and who argued what."
          }
        ]
      }
    },
    {
      "id": "baseline",
      "kind": "notebook",
      "title": "Activation, the baseline",
      "content": {
        "cells": [
          {
            "cell_type": "markdown",
            "id": "baseline-1",
            "metadata": {},
            "source": "# Activation, the baseline\nGenerated data: the four weeks before the new onboarding."
          },
          {
            "cell_type": "code",
            "id": "baseline-2",
            "metadata": {},
            "source": "before = metrics[metrics[\"period\"] == \"before\"]\nprint(len(before[\"week\"].unique()), \"weeks\")",
            "execution_count": 1,
            "outputs": [
              {
                "output_type": "stream",
                "name": "stdout",
                "text": "4 weeks"
              }
            ]
          },
          {
            "cell_type": "code",
            "id": "baseline-3",
            "metadata": {},
            "source": "before[\"activated\"].mean().round(2)",
            "execution_count": 2,
            "outputs": [
              {
                "output_type": "stream",
                "name": "stdout",
                "text": "0.31"
              }
            ]
          }
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5
      }
    }
  ]
};
