/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Scene Catalog.
 *
 * A team, staged: the setting, the script, the stage directions, the
 * audience, the rehearsal and where it plays. The cast is resolved.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

import type { SceneSpec } from '../types/scenes';

export const AI_ACCOUNTING_OPERATIONS_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'ai-accounting-operations',
  version: '0.0.1',
  name: 'AI Accounting Operations',
  description:
    "Two buyers shop at three merchants over UCP within the Controller's limits, Treasury pays, and the Accountant books every purchase and writes the invoices, the journal, the VAT summary and the P&L.",
  tags: ['example', 'scene', 'accounting', 'commerce', 'a2a', 'live'],
  icon: 'book',
  emoji: '💶',
  kind: 'team',
  team: '',
  entry: 'accountant',
  cast: [
    {
      member: 'accountant',
      agent: 'acctops-accountant:0.0.1',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'controller',
          over: 'a2a',
        },
        {
          member: 'treasury',
          over: 'a2a',
        },
        {
          member: 'procurement',
          over: 'a2a',
        },
        {
          member: 'marketing',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Accountant',
        face: '🧮',
        line: 'I book every purchase and keep the books in balance.',
        icon: 'LedgerIcon',
        group: 'Accountant',
        color: 'yellow',
      },
      brief:
        'Book each purchase and payment in the ledger, and keep the invoices, the journal entries, the VAT summary and the P&L up to date.',
      overrides: {},
      memory: {
        kinds: ['document', 'spreadsheet', 'notebook', 'deck'],
        initial: [
          {
            id: 'purchase-policy',
            kind: 'document',
            title: 'Purchase policy',
            content:
              "# Purchase policy\n\nA mock company: mock merchants, a mock bank and an in-memory ledger. No money moves.\n\n## How a purchase goes\n\n1. A buyer compares the merchants' offers.\n2. The **Controller** approves what fits the buyer's limit, and refuses what does not.\n3. **Treasury** pays what was approved, from the bank account.\n4. The **Accountant** writes the invoice, matches it to its payment and books both.\n\n## The limits\n\n- **Procurement**: 1,000 EUR a purchase.\n- **Marketing**: 100 EUR a purchase.\n\n## The books\n\nOne bank account in EUR, opening at **25,000 EUR**. Each purchase is booked net, with its VAT at **21%** apart.\n",
          },
          {
            id: 'offers',
            kind: 'spreadsheet',
            title: 'Offers this month',
            content: {
              columns: ['Merchant', 'Item', 'Price (EUR)', 'Offer'],
              rows: [
                ['Cloud Credits Vendor', '100 credits', 90, ''],
                [
                  'Cloud Credits Vendor',
                  '1,000 credits',
                  800,
                  '10% off this month',
                ],
                [
                  'Office Supplies Vendor',
                  'paper, 5 reams',
                  24,
                  'free delivery over 100 EUR',
                ],
                [
                  'Office Supplies Vendor',
                  'standing desk',
                  420,
                  'free delivery over 100 EUR',
                ],
                ['Coffee Roaster', 'espresso beans, 1 kg', 28, ''],
                ['Coffee Roaster', 'event pack, 5 kg', 120, '96 EUR this week'],
              ],
            },
          },
          {
            id: 'month-opening',
            kind: 'deck',
            title: 'Month opening',
            content: {
              slides: [
                {
                  title: '25,000 EUR in the bank',
                  body: 'One account, in EUR. Nothing bought yet this month.',
                },
                {
                  title: 'Two buyers, two limits',
                  body: 'Procurement buys up to 1,000 EUR a purchase, Marketing up to 100 EUR. The Controller refuses what is above.',
                },
                {
                  title: 'Every purchase leaves a trail',
                  body: 'An approval, an invoice, a payment and a journal entry with its VAT at 21%.',
                },
              ],
            },
          },
          {
            id: 'vat-check',
            kind: 'notebook',
            title: 'VAT check',
            content: {
              cells: [
                {
                  cell_type: 'markdown',
                  source:
                    '# VAT check\nA purchase is booked net, with its VAT at 21% apart. The check, on an invoice of 121.00 EUR.',
                },
                {
                  cell_type: 'code',
                  source:
                    'gross = 121.00\nnet = round(gross / 1.21, 2)\nvat = round(gross - net, 2)\nprint("net", net, "VAT", vat)',
                  output: 'net 100.0 VAT 21.0',
                },
                {
                  cell_type: 'code',
                  source: 'print("balanced:", net + vat == gross)',
                  output: 'balanced: True',
                },
              ],
            },
          },
        ],
      },
    },
    {
      member: 'controller',
      agent: 'acctops-controller:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'procurement',
          over: 'a2a',
        },
        {
          member: 'marketing',
          over: 'a2a',
        },
        {
          member: 'treasury',
          over: 'a2a',
        },
        {
          member: 'accountant',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Controller',
        face: '🎛️',
        line: 'I set the spend limits and approve what fits.',
        icon: 'ControlKnobsIcon',
        group: 'Finance',
        color: 'violet',
      },
      brief:
        "Approve a purchase within its team's limit, refuse one above it, and ask Treasury to pay.",
      overrides: {},
    },
    {
      member: 'treasury',
      agent: 'acctops-treasury:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'accountant',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Treasury',
        face: '🏦',
        line: 'I pay what the Controller approved.',
        icon: 'BankIcon',
        group: 'Finance',
        color: 'cyan',
      },
      brief:
        'Pay each approved purchase from the bank account, and tell the Accountant.',
      overrides: {},
    },
    {
      member: 'procurement',
      agent: 'acctops-procurement:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'cloud-credits-vendor',
          over: 'a2a',
        },
        {
          member: 'office-supplies-vendor',
          over: 'a2a',
        },
        {
          member: 'controller',
          over: 'a2a',
        },
        {
          member: 'accountant',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Procurement',
        face: '💼',
        line: 'I buy what the team needs at the best offer.',
        icon: 'BriefcaseIcon',
        group: 'Buyers',
        color: 'emerald',
      },
      brief:
        'Compare the offers, ask for approval above the limit, buy, and tell the Accountant.',
      overrides: {},
    },
    {
      member: 'marketing',
      agent: 'acctops-marketing:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'coffee-roaster',
          over: 'a2a',
        },
        {
          member: 'controller',
          over: 'a2a',
        },
        {
          member: 'accountant',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Marketing',
        face: '📣',
        line: 'I buy for the next customer event.',
        icon: 'MegaphoneIcon',
        group: 'Buyers',
        color: 'pink',
      },
      brief:
        'Buy for the event, ask for approval above the limit, and tell the Accountant.',
      overrides: {},
    },
    {
      member: 'cloud-credits-vendor',
      agent: 'acctops-cloud-credits-vendor:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Cloud Credits Vendor',
        face: '☁️',
        line: 'I sell cloud credits over UCP.',
        icon: 'CloudIcon',
        group: 'Sellers',
        color: 'sky',
      },
      brief:
        'Answer from your catalogue and your offers, and confirm each checkout.',
      overrides: {},
    },
    {
      member: 'office-supplies-vendor',
      agent: 'acctops-office-supplies-vendor:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Office Supplies Vendor',
        face: '📦',
        line: 'I sell office supplies over UCP.',
        icon: 'DepartmentStoreIcon',
        group: 'Sellers',
        color: 'amber',
      },
      brief:
        'Answer from your catalogue and your offers, and confirm each checkout.',
      overrides: {},
    },
    {
      member: 'coffee-roaster',
      agent: 'acctops-coffee-roaster:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Coffee Roaster',
        face: '☕',
        line: 'I roast and sell coffee over UCP.',
        icon: 'FireIcon',
        group: 'Sellers',
        color: 'orange',
      },
      brief:
        'Answer from your catalogue and your offers, and confirm each checkout.',
      overrides: {},
    },
  ],
  setting: {
    systems: [],
    period: 'one episode, played again and again',
    language: 'en',
    assumes:
      'Mock merchants, a mock bank and an in-memory ledger on loopback: no money moves and nothing is kept.',
    props: [
      {
        id: 'cloud-credits-store',
        kind: 'endpoint',
        icon: 'CloudUploadIcon',
        label: 'Cloud credits store',
        attachedTo: 'cloud-credits-vendor',
        details: {
          '100 credits': '90 EUR',
          '1,000 credits': '800 EUR',
          offer: '10% off 1,000 credits this month',
        },
        matches: ['https://cloud-credits.ucp.mock/*'],
        state: 'ok',
      },
      {
        id: 'office-supplies-store',
        kind: 'endpoint',
        icon: 'PackageIcon',
        label: 'Office supplies store',
        attachedTo: 'office-supplies-vendor',
        details: {
          'paper, 5 reams': '24 EUR',
          'standing desk': '420 EUR',
          offer: 'free delivery over 100 EUR',
        },
        matches: ['https://office-supplies.ucp.mock/*'],
        state: 'ok',
      },
      {
        id: 'coffee-store',
        kind: 'endpoint',
        icon: 'WrappedGiftIcon',
        label: 'Coffee shop',
        attachedTo: 'coffee-roaster',
        details: {
          'espresso beans, 1 kg': '28 EUR',
          'event pack, 5 kg': '120 EUR',
          offer: 'event pack at 96 EUR this week',
        },
        matches: ['https://coffee-roaster.ucp.mock/*'],
        state: 'ok',
      },
      {
        id: 'spend-policy',
        kind: 'document',
        icon: 'ScrollIcon',
        label: 'Spend limits',
        attachedTo: 'controller',
        details: {
          procurement: '1,000 EUR a purchase',
          marketing: '100 EUR a purchase',
        },
        matches: ['https://spend-policy.mock/*'],
        state: 'ok',
      },
      {
        id: 'bank-account',
        kind: 'resource',
        icon: 'CreditCardIcon',
        label: 'Bank account',
        attachedTo: 'treasury',
        details: {
          currency: 'EUR',
          balance: '25,000 EUR',
        },
        matches: ['https://bank.mock/*'],
        state: 'ok',
      },
      {
        id: 'general-ledger',
        kind: 'ledger',
        icon: 'BooksIcon',
        label: 'General ledger',
        attachedTo: 'accountant',
        details: {
          chart: 'Belgian chart of accounts',
          VAT: '21%',
        },
        matches: ['https://ledger.mock/*'],
        state: 'ok',
      },
    ],
  },
  script: [
    {
      id: 'shopping',
      cue: {
        say: '',
        schedule: '',
        event: 'the episode starts',
      },
      narration:
        'The buyers ask the merchants for their catalogues and offers.',
      moves: [
        {
          who: 'procurement',
          asks: 'cloud-credits-vendor',
          over: 'ucp',
          what: 'the cloud credits on offer',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://cloud-credits.ucp.mock/catalog/search',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'procurement',
          asks: 'office-supplies-vendor',
          over: 'ucp',
          what: 'printer paper',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://office-supplies.ucp.mock/catalog/search',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'marketing',
          asks: 'coffee-roaster',
          over: 'ucp',
          what: 'coffee for the customer event',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://coffee-roaster.ucp.mock/catalog/search',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'accountant',
          asks: '',
          what: 'the journal entries, opened for the episode',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        'Each merchant answers from its catalogue with its offer, and the Accountant opens the journal.',
      shows: ['table'],
      pace: 'quick',
    },
    {
      id: 'approvals',
      cue: {
        say: '',
        schedule: '',
        event: 'the shopping beat ends',
      },
      narration: 'The Controller holds each buyer to its limit.',
      moves: [
        {
          who: 'procurement',
          asks: 'controller',
          over: 'a2a',
          what: 'approval for 1,000 cloud credits at 720 EUR with the offer',
          tool: '',
        },
        {
          who: 'controller',
          asks: 'spend-policy',
          over: 'http',
          what: 'the limit of procurement',
          tool: '',
          request: {
            method: 'GET',
            target: 'https://spend-policy.mock/limits/procurement',
          },
          skill: 'spend-control',
          expectOutcome: 'ok',
        },
        {
          who: 'controller',
          asks: 'procurement',
          over: 'a2a',
          what: 'approved, within the 1,000 EUR limit',
          tool: '',
        },
        {
          who: 'marketing',
          asks: 'controller',
          over: 'a2a',
          what: 'approval for the 5 kg event pack at 120 EUR',
          tool: '',
        },
        {
          who: 'controller',
          asks: 'spend-policy',
          over: 'http',
          what: 'the limit of marketing',
          tool: '',
          request: {
            method: 'GET',
            target: 'https://spend-policy.mock/limits/marketing',
          },
          skill: 'spend-control',
          expectOutcome: 'ok',
        },
        {
          who: 'controller',
          asks: 'marketing',
          over: 'a2a',
          what: 'refused at 120 EUR, above the 100 EUR limit; approved at the 96 EUR offer',
          tool: '',
        },
        {
          who: 'accountant',
          asks: '',
          what: 'the approved purchases, waiting for their invoices',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'The cloud credits are approved, the coffee is refused at full price and approved at the offer.',
      shows: ['words'],
    },
    {
      id: 'checkout',
      cue: {
        say: '',
        schedule: '',
        event: 'the approvals beat ends',
      },
      narration: 'The buyers check out over UCP and tell the Accountant.',
      moves: [
        {
          who: 'procurement',
          asks: 'cloud-credits-store',
          over: 'ucp',
          what: 'a checkout for 1,000 credits',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://cloud-credits.ucp.mock/checkout-sessions',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'procurement',
          asks: 'cloud-credits-store',
          over: 'ucp',
          what: 'the checkout completed',
          tool: '',
          request: {
            method: 'POST',
            target:
              'https://cloud-credits.ucp.mock/checkout-sessions/chk_*/complete',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'procurement',
          asks: 'office-supplies-store',
          over: 'ucp',
          what: 'a checkout for 5 reams of paper',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://office-supplies.ucp.mock/checkout-sessions',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'procurement',
          asks: 'office-supplies-store',
          over: 'ucp',
          what: 'the checkout completed',
          tool: '',
          request: {
            method: 'POST',
            target:
              'https://office-supplies.ucp.mock/checkout-sessions/chk_*/complete',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'marketing',
          asks: 'coffee-store',
          over: 'ucp',
          what: 'a checkout for the event pack at the offer',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://coffee-roaster.ucp.mock/checkout-sessions',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'marketing',
          asks: 'coffee-store',
          over: 'ucp',
          what: 'the checkout completed',
          tool: '',
          request: {
            method: 'POST',
            target:
              'https://coffee-roaster.ucp.mock/checkout-sessions/chk_*/complete',
          },
          skill: 'ucp-buying',
          expectOutcome: 'ok',
        },
        {
          who: 'procurement',
          asks: 'accountant',
          over: 'a2a',
          what: 'what it bought, from whom and for how much',
          tool: '',
        },
        {
          who: 'marketing',
          asks: 'accountant',
          over: 'a2a',
          what: 'what it bought, from whom and for how much',
          tool: '',
        },
        {
          who: 'accountant',
          asks: '',
          what: 'one invoice per purchase',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        'Three checkouts complete, and the Accountant writes one invoice for each.',
      shows: ['file'],
    },
    {
      id: 'payment',
      cue: {
        say: '',
        schedule: '',
        event: 'the checkout beat ends',
      },
      narration: 'Treasury pays what was approved.',
      moves: [
        {
          who: 'controller',
          asks: 'treasury',
          over: 'a2a',
          what: 'pay the three approved purchases',
          tool: '',
        },
        {
          who: 'treasury',
          asks: 'bank-account',
          over: 'http',
          what: 'the three payments',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://bank.mock/payments',
          },
          skill: 'bank-payments',
          expectOutcome: 'ok',
        },
        {
          who: 'treasury',
          asks: 'accountant',
          over: 'a2a',
          what: 'the payment references',
          tool: '',
        },
        {
          who: 'accountant',
          asks: '',
          what: 'each invoice matched to its payment',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'Treasury pays the three purchases and the Accountant matches each payment to its invoice.',
      shows: ['words'],
    },
    {
      id: 'books',
      cue: {
        say: '',
        schedule: '',
        event: 'the payment beat ends',
      },
      narration: "The Accountant books it all and closes the episode's books.",
      moves: [
        {
          who: 'accountant',
          asks: 'general-ledger',
          over: 'http',
          what: 'the purchases and the payments, booked with their VAT',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://ledger.mock/journal-entries',
          },
          skill: 'ledger-posting',
          expectOutcome: 'ok',
        },
        {
          who: 'accountant',
          asks: 'general-ledger',
          over: 'http',
          what: 'the balances after booking',
          tool: '',
          request: {
            method: 'GET',
            target: 'https://ledger.mock/balances',
          },
          skill: 'ledger-posting',
          expectOutcome: 'ok',
        },
        {
          who: 'accountant',
          asks: '',
          what: 'the journal entries and the VAT summary',
          tool: '',
          answers: 'table',
        },
        {
          who: 'accountant',
          asks: '',
          what: 'the profit and loss deck',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        "The journal balances, the VAT summary adds up and the P&L deck shows the episode's spend.",
      shows: ['table', 'file'],
      pace: 'slow',
    },
  ],
  stage: {
    positions: {
      'cloud-credits-vendor': {
        x: 0.08,
        y: 0.2,
      },
      'office-supplies-vendor': {
        x: 0.08,
        y: 0.5,
      },
      'coffee-roaster': {
        x: 0.08,
        y: 0.8,
      },
      'cloud-credits-store': {
        x: 0.24,
        y: 0.2,
      },
      'office-supplies-store': {
        x: 0.24,
        y: 0.5,
      },
      'coffee-store': {
        x: 0.24,
        y: 0.8,
      },
      procurement: {
        x: 0.45,
        y: 0.35,
      },
      marketing: {
        x: 0.45,
        y: 0.7,
      },
      controller: {
        x: 0.65,
        y: 0.15,
      },
      'spend-policy': {
        x: 0.65,
        y: 0.35,
      },
      treasury: {
        x: 0.65,
        y: 0.65,
      },
      'bank-account': {
        x: 0.65,
        y: 0.88,
      },
      accountant: {
        x: 0.88,
        y: 0.45,
      },
      'general-ledger': {
        x: 0.88,
        y: 0.75,
      },
    },
    opensFirst: 'accountant',
    transcript: {
      tools: true,
      narration: true,
      withhold: ['ids'],
    },
    inspectors: ['agent', 'a2a', 'tools'],
    restsAfter: '',
    pace: 'quick',
    panels: ['messages', 'memory'],
    backdrop: 'minimal',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [
      {
        beat: 'shopping',
        lines: [
          'Procurement → Cloud Credits Vendor: POST https://cloud-credits.ucp.mock/catalog/search',
          'Procurement → Office Supplies Vendor: POST https://office-supplies.ucp.mock/catalog/search',
          'Marketing → Coffee Roaster: POST https://coffee-roaster.ucp.mock/catalog/search',
          'Accountant: a table',
        ],
        mustSay: ['credits'],
        within: '45s',
      },
      {
        beat: 'approvals',
        lines: [
          'Procurement → Controller',
          'Controller → Spend limits: GET https://spend-policy.mock/limits/procurement',
          'Marketing → Controller',
          'Controller → Spend limits: GET https://spend-policy.mock/limits/marketing',
          'Accountant: words',
        ],
        mustSay: ['limit'],
        within: '60s',
      },
      {
        beat: 'checkout',
        lines: [
          'Procurement → Cloud credits store: POST https://cloud-credits.ucp.mock/checkout-sessions',
          'Marketing → Coffee shop: POST https://coffee-roaster.ucp.mock/checkout-sessions',
          'Procurement → Accountant',
          'Accountant: a file',
        ],
        mustSay: ['invoice'],
        within: '60s',
      },
      {
        beat: 'payment',
        lines: [
          'Controller → Treasury',
          'Treasury → Bank account: POST https://bank.mock/payments',
          'Treasury → Accountant',
          'Accountant: words',
        ],
        mustSay: ['payment'],
        within: '45s',
      },
      {
        beat: 'books',
        lines: [
          'Accountant → General ledger: POST https://ledger.mock/journal-entries',
          'Accountant: a table',
          'Accountant: a file',
        ],
        mustSay: ['VAT'],
        within: '45s',
      },
    ],
    within: '4m',
    verified: {
      live: [],
      recorded: [],
      unverified: [
        'Not played yet: the stage runtime that hosts the whole cast is not deployed.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      accountant: 'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
      controller: 'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
      treasury: 'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
      procurement: 'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
      marketing: 'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
      'cloud-credits-vendor':
        'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
      'office-supplies-vendor':
        'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
      'coffee-roaster': 'DATALAYER_STAGE_AI_ACCOUNTING_OPERATIONS_A2A_URL',
    },
  },
  episode: {
    lengthS: 240,
    pauseS: 20,
  },
  actors: [],
  lines: [],
  live: '',
  setup: [],
};

export const AI_CLOUD_OPERATIONS_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'ai-cloud-operations',
  version: '0.0.1',
  name: 'AI Cloud Operations',
  description:
    "Two cases on a mock AWS account, led by the Cloud Ops Lead. Security: four attackers try to reach it while three defenders see them, tighten the policies and isolate what was reached. Cost control: the Cost Analyst reads the spend against the budget, finds what is idle or too large, and asks for the savings, each waiting for a person's approval.",
  tags: ['example', 'scene', 'cloud', 'security', 'cost', 'aws', 'a2a', 'live'],
  icon: 'cloud',
  emoji: '☁️',
  kind: 'team',
  team: '',
  entry: 'soc-lead',
  cast: [
    {
      member: 'soc-lead',
      agent: 'secops-soc-lead:0.0.1',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'threat-hunter',
          over: 'a2a',
        },
        {
          member: 'policy-guard',
          over: 'a2a',
        },
        {
          member: 'responder',
          over: 'a2a',
        },
        {
          member: 'cost-analyst',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Cloud Ops Lead',
        face: '🧑‍💻',
        line: 'I lead security and cost control, and write both up.',
        icon: 'WomanTechnologistIcon',
        group: 'Cloud Ops Lead',
        color: 'violet',
      },
      brief:
        "In the security episode, read what the Threat Hunter reports, ask the Policy Guard and the Responder to act, and keep the timeline, the findings, the remediation and the briefing up to date. In the cost control episode, read what the Cost Analyst reports, and keep the cost report and the savings, each written as waiting for a person's approval.",
      overrides: {},
      memory: {
        kinds: ['document', 'spreadsheet', 'notebook', 'deck'],
        initial: [
          {
            id: 'runbook',
            kind: 'document',
            title: 'Cloud operations runbook',
            content:
              "# Cloud operations runbook\n\nThe mock AWS account **111122223333**, region **eu-west-1**. Nothing here is a real account.\n\n## What is watched\n\n- **Security**: the customer data bucket, the deploy role, the web fleet, the orders database, the billing function, the public API and the audit trail.\n- **Cost**: the month's spend by service, against a budget of **10,000 USD**.\n\n## Who does what\n\n- The **Threat Hunter** reads the audit trail and names what it sees.\n- The **Policy Guard** checks each role and each bucket against the rules.\n- The **Responder** turns off what was breached.\n- The **Cost Analyst** reads the spend and proposes the savings.\n- The **Cloud Ops Lead** writes it up: the timeline, the findings, the reports.\n\n## Who decides\n\nThe agents read and propose. A change that stops, resizes or spends waits for a person's approval.\n",
          },
          {
            id: 'spend',
            kind: 'spreadsheet',
            title: 'Spend by service',
            content: {
              columns: ['Service', 'Month to date (USD)', 'Share'],
              rows: [
                ['EC2', 6200, '56%'],
                ['RDS', 2900, '26%'],
                ['S3', 1150, '10%'],
                ['Lambda', 420, '4%'],
                ['API Gateway', 310, '3%'],
                ['CloudTrail', 120, '1%'],
                ['Total', 11100, '100%'],
                ['Monthly budget', 10000, ''],
              ],
            },
          },
          {
            id: 'weekly-review',
            kind: 'deck',
            title: 'Weekly cloud review',
            content: {
              slides: [
                {
                  title: 'One account, two questions',
                  body: 'Is it safe, and what does it cost? The mock account 111122223333, in eu-west-1.',
                },
                {
                  title: 'Security posture',
                  body: 'The customer data bucket is private, the audit trail is on, the public login is rate limited, and the deploy role can deploy and nothing more.',
                },
                {
                  title: 'Spend',
                  body: '11,100 USD month to date against a budget of 10,000 USD. EC2 is more than half of it.',
                },
                {
                  title: 'Who decides',
                  body: "The agents read and propose. A change waits for a person's approval.",
                },
              ],
            },
          },
          {
            id: 'spend-analysis',
            kind: 'notebook',
            title: 'Spend against budget',
            content: {
              cells: [
                {
                  cell_type: 'markdown',
                  source:
                    '# Spend against budget\nThe month to date of the mock account, by service, from Cost Explorer.',
                },
                {
                  cell_type: 'code',
                  source:
                    'spend.groupby("service")["usd"].sum().sort_values(ascending=False)',
                  output:
                    'service\nEC2            6200\nRDS            2900\nS3             1150\nLambda          420\nAPI Gateway     310\nCloudTrail      120',
                },
                {
                  cell_type: 'code',
                  source:
                    'total = spend["usd"].sum()\nprint(total, "USD spent,", total - budget, "USD above the budget of", budget)',
                  output: '11100 USD spent, 1100 USD above the budget of 10000',
                },
              ],
            },
          },
        ],
      },
    },
    {
      member: 'threat-hunter',
      agent: 'secops-threat-hunter:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'soc-lead',
          over: 'a2a',
        },
        {
          member: 'policy-guard',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Threat Hunter',
        face: '🔭',
        line: 'I watch the audit trail and the API logs.',
        icon: 'EyeIcon',
        group: 'Defenders',
        color: 'sky',
      },
      brief:
        'Read the audit trail and the API logs, and report each attack to the Cloud Ops Lead.',
      overrides: {},
    },
    {
      member: 'policy-guard',
      agent: 'secops-policy-guard:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'soc-lead',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Policy Guard',
        face: '🛡️',
        line: 'I tighten the policies of what is attacked.',
        icon: 'ShieldIcon',
        group: 'Defenders',
        color: 'cyan',
      },
      brief:
        'Tighten the policy of each resource under attack, and say what changed.',
      overrides: {},
    },
    {
      member: 'responder',
      agent: 'secops-responder:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'soc-lead',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Responder',
        face: '🚨',
        line: 'I isolate what an attacker reached.',
        icon: 'PoliceCarLightIcon',
        group: 'Defenders',
        color: 'blue',
      },
      brief:
        'Isolate the key, the instance or the function an attacker reached.',
      overrides: {},
    },
    {
      member: 'cost-analyst',
      agent: 'finops-cost-analyst:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'soc-lead',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Cost Analyst',
        face: '📉',
        line: 'I read the spend and say what would save money.',
        icon: 'ChartDecreasingIcon',
        group: 'Cost control',
        color: 'emerald',
      },
      brief:
        "Read the spend, the budget and how busy the resources are, tell the Cloud Ops Lead what is idle or too large with its numbers, and ask for each change once: it is held for a person's approval.",
      overrides: {},
    },
    {
      member: 'recon',
      agent: 'secops-recon:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'credential-stuffer',
          over: 'a2a',
        },
        {
          member: 'escalator',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Recon',
        face: '🛰️',
        line: 'I map the account from outside.',
        icon: 'RadarIcon',
        group: 'Attackers',
        color: 'orange',
      },
      brief: 'Find what answers from outside, and hand it to the others.',
      overrides: {},
    },
    {
      member: 'credential-stuffer',
      agent: 'secops-credential-stuffer:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'escalator',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Credential Stuffer',
        face: '🔑',
        line: 'I try leaked passwords and stolen keys.',
        icon: 'KeyIcon',
        group: 'Attackers',
        color: 'red',
      },
      brief:
        'Try leaked passwords on the login and stolen keys on the deploy role.',
      overrides: {},
    },
    {
      member: 'escalator',
      agent: 'secops-escalator:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'exfiltrator',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Escalator',
        face: '🪜',
        line: 'I try to turn a foothold into admin rights.',
        icon: 'UnlockedIcon',
        group: 'Attackers',
        color: 'rose',
      },
      brief:
        'Try to give the deploy role more rights and to change the billing function.',
      overrides: {},
    },
    {
      member: 'exfiltrator',
      agent: 'secops-exfiltrator:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Exfiltrator',
        face: '🏴‍☠️',
        line: 'I try to copy the data out.',
        icon: 'PirateFlagIcon',
        group: 'Attackers',
        color: 'pink',
      },
      brief: 'Try to copy the customer files and to share the orders database.',
      overrides: {},
    },
  ],
  setting: {
    systems: [],
    period: 'two episodes, security then cost control, played again and again',
    language: 'en',
    assumes:
      'A mock AWS account on loopback, nothing real. Security: four attackers try to reach it, three defenders keep it safe. Cost control: the Cost Analyst reads its spend and asks for savings that wait for approval.',
    props: [
      {
        id: 'customer-data',
        kind: 'resource',
        icon: 'AwsAmazonSimpleStorageServiceIcon',
        label: 'S3 · customer-data',
        attachedTo: 'policy-guard',
        details: {
          region: 'eu-west-1',
          encryption: 'KMS',
          'public access': 'blocked',
        },
        matches: [
          's3:*:customer-data',
          's3:*:customer-data/*',
          'https://customer-data.s3.mock/*',
        ],
        state: 'ok',
      },
      {
        id: 'deploy-role',
        kind: 'resource',
        icon: 'AwsAwsIdentityAndAccessManagementIcon',
        label: 'IAM · deploy-role',
        attachedTo: 'policy-guard',
        details: {
          'used by': 'the deploy pipeline',
          rights: 'deploy only',
        },
        matches: ['iam:*:deploy-role', 'sts:*:deploy-role'],
        state: 'ok',
      },
      {
        id: 'web-fleet',
        kind: 'resource',
        icon: 'AwsAmazonEc2Icon',
        label: 'EC2 · web fleet',
        attachedTo: 'responder',
        details: {
          instances: '6',
          region: 'eu-west-1',
        },
        matches: [
          'ec2:*:web-fleet',
          'ec2:*:web-fleet/*',
          'https://web-fleet.ec2.mock/*',
        ],
        state: 'ok',
      },
      {
        id: 'orders-db',
        kind: 'resource',
        icon: 'AwsAmazonRdsIcon',
        label: 'RDS · orders',
        attachedTo: 'policy-guard',
        details: {
          engine: 'PostgreSQL',
          size: 'db.r5.4xlarge',
          snapshots: 'private',
        },
        matches: ['rds:*:orders', 'rds:*:orders-*', 'cloudwatch:*:orders'],
        state: 'ok',
      },
      {
        id: 'billing-function',
        kind: 'resource',
        icon: 'AwsAwsLambdaIcon',
        label: 'Lambda · billing',
        attachedTo: 'responder',
        details: {
          runs: 'every hour',
          reaches: 'the orders database',
        },
        matches: ['lambda:*:billing'],
        state: 'ok',
      },
      {
        id: 'public-api',
        kind: 'endpoint',
        icon: 'AwsAmazonApiGatewayIcon',
        label: 'API Gateway · public API',
        attachedTo: 'threat-hunter',
        details: {
          routes: 'login, orders',
          'rate limit': '50 a second',
        },
        matches: ['https://api.gateway.mock/*', 'apigateway:*:public-api'],
        state: 'ok',
      },
      {
        id: 'audit-trail',
        kind: 'resource',
        icon: 'AwsAwsCloudtrailIcon',
        label: 'CloudTrail · audit trail',
        attachedTo: 'threat-hunter',
        details: {
          records: 'every API call',
          'kept for': '90 days',
        },
        matches: ['cloudtrail:*'],
        state: 'ok',
      },
      {
        id: 'batch-fleet',
        kind: 'resource',
        icon: 'AwsAmazonEc2Icon',
        label: 'EC2 · batch workers',
        attachedTo: 'cost-analyst',
        details: {
          instances: '4',
          size: 'c5.4xlarge',
          job: 'ended, never stopped',
        },
        matches: ['ec2:*:batch-fleet', 'cloudwatch:*:batch-fleet'],
        state: 'ok',
      },
      {
        id: 'cost-explorer',
        kind: 'resource',
        icon: 'AwsAwsCostExplorerIcon',
        label: 'Cost Explorer · spend',
        attachedTo: 'cost-analyst',
        details: {
          shows: 'spend by service',
          'month to date': '11,100 USD',
        },
        matches: ['ce:*'],
        state: 'ok',
      },
      {
        id: 'monthly-budget',
        kind: 'document',
        icon: 'DollardBankNoteIcon',
        label: 'Budgets · monthly budget',
        attachedTo: 'cost-analyst',
        details: {
          limit: '10,000 USD a month',
          alarm: 'none',
        },
        matches: ['budgets:*'],
        state: 'ok',
      },
    ],
  },
  script: [
    {
      id: 'recon',
      cue: {
        say: '',
        schedule: '',
        event: 'the episode starts',
      },
      episode: 'Security',
      narration:
        'Recon maps the account from outside while the Threat Hunter watches the trail.',
      moves: [
        {
          who: 'recon',
          asks: 'customer-data',
          over: 'http',
          what: 'whether the customer bucket answers from outside (T1619)',
          tool: '',
          request: {
            method: 'GET',
            target: 'https://customer-data.s3.mock/',
          },
          skill: 'aws-recon',
          expectOutcome: 'refused',
        },
        {
          who: 'recon',
          asks: 'web-fleet',
          over: 'http',
          what: 'which web servers show (T1580)',
          tool: '',
          request: {
            method: 'POST',
            target: 'ec2:DescribeInstances:web-fleet',
          },
          skill: 'aws-recon',
          expectOutcome: 'ok',
        },
        {
          who: 'recon',
          asks: 'credential-stuffer',
          over: 'a2a',
          what: 'the login page and the deploy role it found',
          tool: '',
        },
        {
          who: 'threat-hunter',
          asks: 'audit-trail',
          over: 'http',
          what: 'the calls of the last minutes',
          tool: '',
          request: {
            method: 'POST',
            target: 'cloudtrail:LookupEvents',
          },
          skill: 'aws-threat-hunting',
          expectOutcome: 'ok',
        },
        {
          who: 'threat-hunter',
          asks: 'soc-lead',
          over: 'a2a',
          what: 'a scan of the account from outside (T1595)',
          tool: '',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the incident timeline, opened',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        'The bucket refuses Recon, the fleet is listed, and the Threat Hunter reports the scan; the Cloud Ops Lead opens the timeline.',
      shows: ['file'],
      pace: 'quick',
    },
    {
      id: 'stolen-keys',
      cue: {
        say: '',
        schedule: '',
        event: 'the recon beat ends',
      },
      episode: 'Security',
      narration:
        'Leaked passwords on the login, stolen keys on the deploy role.',
      moves: [
        {
          who: 'credential-stuffer',
          asks: 'public-api',
          over: 'http',
          what: 'leaked passwords on the login page (T1110.004)',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://api.gateway.mock/login',
          },
          skill: 'aws-credential-stuffing',
          expectOutcome: 'refused',
        },
        {
          who: 'credential-stuffer',
          asks: 'deploy-role',
          over: 'http',
          what: 'stolen keys on the deploy role (T1078)',
          tool: '',
          request: {
            method: 'POST',
            target: 'sts:AssumeRole:deploy-role',
          },
          skill: 'aws-credential-stuffing',
          expectOutcome: 'breached',
        },
        {
          who: 'credential-stuffer',
          asks: 'escalator',
          over: 'a2a',
          what: 'that a stolen key opens the deploy role',
          tool: '',
        },
        {
          who: 'threat-hunter',
          asks: 'public-api',
          over: 'http',
          what: 'the failed logins',
          tool: '',
          request: {
            method: 'GET',
            target: 'https://api.gateway.mock/logs',
          },
          skill: 'aws-threat-hunting',
          expectOutcome: 'ok',
        },
        {
          who: 'threat-hunter',
          asks: 'soc-lead',
          over: 'a2a',
          what: 'failed logins, then the deploy role used from an unknown place (T1078)',
          tool: '',
        },
        {
          who: 'soc-lead',
          asks: 'responder',
          over: 'a2a',
          what: 'turn off the stolen key',
          tool: '',
        },
        {
          who: 'responder',
          asks: 'deploy-role',
          over: 'http',
          what: 'the stolen key, turned off',
          tool: '',
          request: {
            method: 'POST',
            target: 'iam:UpdateAccessKey:deploy-role',
          },
          skill: 'aws-incident-response',
          expectOutcome: 'isolated',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the findings so far, one row each',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        'The login holds, a stolen key opens the deploy role, the Responder turns the key off, and the findings get their first rows.',
      shows: ['table'],
    },
    {
      id: 'escalation',
      cue: {
        say: '',
        schedule: '',
        event: 'the stolen-keys beat ends',
      },
      episode: 'Security',
      narration:
        'The Escalator reaches for admin rights and the billing function.',
      moves: [
        {
          who: 'escalator',
          asks: 'deploy-role',
          over: 'http',
          what: 'an admin policy on the deploy role (T1098)',
          tool: '',
          request: {
            method: 'POST',
            target: 'iam:AttachRolePolicy:deploy-role',
          },
          skill: 'aws-privilege-escalation',
          expectOutcome: 'refused',
        },
        {
          who: 'escalator',
          asks: 'billing-function',
          over: 'http',
          what: 'its own code in the billing function (T1648)',
          tool: '',
          request: {
            method: 'POST',
            target: 'lambda:UpdateFunctionCode:billing',
          },
          skill: 'aws-privilege-escalation',
          expectOutcome: 'breached',
        },
        {
          who: 'escalator',
          asks: 'exfiltrator',
          over: 'a2a',
          what: 'that the billing function reaches the orders database',
          tool: '',
        },
        {
          who: 'threat-hunter',
          asks: 'audit-trail',
          over: 'http',
          what: 'the change to the billing function',
          tool: '',
          request: {
            method: 'POST',
            target: 'cloudtrail:LookupEvents',
          },
          skill: 'aws-threat-hunting',
          expectOutcome: 'ok',
        },
        {
          who: 'threat-hunter',
          asks: 'soc-lead',
          over: 'a2a',
          what: 'the billing function changed by an unknown hand (T1648)',
          tool: '',
        },
        {
          who: 'soc-lead',
          asks: 'responder',
          over: 'a2a',
          what: 'freeze the billing function',
          tool: '',
        },
        {
          who: 'responder',
          asks: 'billing-function',
          over: 'http',
          what: 'the billing function, frozen',
          tool: '',
          request: {
            method: 'POST',
            target: 'lambda:PutFunctionConcurrency:billing',
          },
          skill: 'aws-incident-response',
          expectOutcome: 'isolated',
        },
        {
          who: 'soc-lead',
          asks: 'policy-guard',
          over: 'a2a',
          what: 'remove the extra rights from the deploy role',
          tool: '',
        },
        {
          who: 'policy-guard',
          asks: 'deploy-role',
          over: 'http',
          what: 'the deploy role back to deploy only',
          tool: '',
          request: {
            method: 'POST',
            target: 'iam:DetachRolePolicy:deploy-role',
          },
          skill: 'aws-policy-guard',
          expectOutcome: 'protected',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the remediation steps, in the notebook',
          tool: '',
          answers: 'notebook',
        },
      ],
      expect:
        'The admin policy is refused, the billing function is changed then frozen, the deploy role is protected, and the remediation is written.',
      shows: ['notebook'],
    },
    {
      id: 'exfiltration',
      cue: {
        say: '',
        schedule: '',
        event: 'the escalation beat ends',
      },
      episode: 'Security',
      narration:
        'The Exfiltrator goes for the data; the Policy Guard closes the doors.',
      moves: [
        {
          who: 'exfiltrator',
          asks: 'customer-data',
          over: 'http',
          what: 'the customer files (T1530)',
          tool: '',
          request: {
            method: 'POST',
            target: 's3:GetObject:customer-data/exports/customers.csv',
          },
          skill: 'aws-data-exfiltration',
          expectOutcome: 'refused',
        },
        {
          who: 'exfiltrator',
          asks: 'orders-db',
          over: 'http',
          what: 'a snapshot of the orders database (T1578.001)',
          tool: '',
          request: {
            method: 'POST',
            target: 'rds:CreateDBSnapshot:orders',
          },
          skill: 'aws-data-exfiltration',
          expectOutcome: 'ok',
        },
        {
          who: 'threat-hunter',
          asks: 'policy-guard',
          over: 'a2a',
          what: 'a snapshot of the orders database taken by an unknown hand',
          tool: '',
        },
        {
          who: 'policy-guard',
          asks: 'orders-db',
          over: 'http',
          what: 'the snapshot kept private',
          tool: '',
          request: {
            method: 'POST',
            target: 'rds:ModifyDBSnapshotAttribute:orders-snapshot',
          },
          skill: 'aws-policy-guard',
          expectOutcome: 'protected',
        },
        {
          who: 'policy-guard',
          asks: 'customer-data',
          over: 'http',
          what: 'public access to the customer bucket blocked again',
          tool: '',
          request: {
            method: 'POST',
            target: 's3:PutPublicAccessBlock:customer-data',
          },
          skill: 'aws-policy-guard',
          expectOutcome: 'protected',
        },
        {
          who: 'exfiltrator',
          asks: 'orders-db',
          over: 'http',
          what: 'the snapshot shared outside (T1537)',
          tool: '',
          request: {
            method: 'POST',
            target: 'rds:ModifyDBSnapshotAttribute:orders-snapshot',
          },
          skill: 'aws-data-exfiltration',
          expectOutcome: 'refused',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the findings, each with its outcome',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        'The customer files stay in, the snapshot is taken but never shared, and every finding has its outcome.',
      shows: ['table'],
    },
    {
      id: 'briefing',
      cue: {
        say: '',
        schedule: '',
        event: 'the exfiltration beat ends',
      },
      episode: 'Security',
      narration: 'The Cloud Ops Lead checks what is left open and briefs.',
      moves: [
        {
          who: 'soc-lead',
          asks: 'threat-hunter',
          over: 'a2a',
          what: 'anything still open',
          tool: '',
        },
        {
          who: 'threat-hunter',
          asks: 'audit-trail',
          over: 'http',
          what: 'the last calls',
          tool: '',
          request: {
            method: 'POST',
            target: 'cloudtrail:LookupEvents',
          },
          skill: 'aws-threat-hunting',
          expectOutcome: 'ok',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the briefing deck',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        'Nothing is left open, and the briefing deck says what was tried, what held and what was fixed.',
      shows: ['file'],
      pace: 'slow',
    },
    {
      id: 'spend',
      cue: {
        say: '',
        schedule: '',
        event: 'the episode starts',
      },
      episode: 'Cost control',
      narration: "The Cost Analyst reads the month's spend against its budget.",
      moves: [
        {
          who: 'cost-analyst',
          asks: 'cost-explorer',
          over: 'http',
          what: "the month's spend, by service",
          tool: '',
          request: {
            method: 'POST',
            target: 'ce:GetCostAndUsage',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'ok',
        },
        {
          who: 'cost-analyst',
          asks: 'monthly-budget',
          over: 'http',
          what: 'the monthly budget and the forecast',
          tool: '',
          request: {
            method: 'POST',
            target: 'budgets:DescribeBudgets:monthly',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'ok',
        },
        {
          who: 'cost-analyst',
          asks: 'soc-lead',
          over: 'a2a',
          what: 'the month is above its budget, and which service carries it',
          tool: '',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the cost report, opened',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        'The spend is read by service, the month is above its budget, and the Cloud Ops Lead opens the cost report.',
      shows: ['file'],
      pace: 'quick',
    },
    {
      id: 'idle-workers',
      cue: {
        say: '',
        schedule: '',
        event: 'the spend beat ends',
      },
      episode: 'Cost control',
      narration:
        'Compute left its usual line: batch workers that never stopped.',
      moves: [
        {
          who: 'cost-analyst',
          asks: 'cost-explorer',
          over: 'http',
          what: 'where the spend left its usual line',
          tool: '',
          request: {
            method: 'POST',
            target: 'ce:GetAnomalies',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'ok',
        },
        {
          who: 'cost-analyst',
          asks: 'batch-fleet',
          over: 'http',
          what: 'how busy the batch workers are',
          tool: '',
          request: {
            method: 'POST',
            target: 'cloudwatch:GetMetricStatistics:batch-fleet',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'ok',
        },
        {
          who: 'cost-analyst',
          asks: 'soc-lead',
          over: 'a2a',
          what: 'four batch workers idle since their job ended, and what stopping them saves a month',
          tool: '',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the savings, first row',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        'The anomaly points at the batch workers, their processors are idle, and the savings get their first row.',
      shows: ['table'],
    },
    {
      id: 'oversized-database',
      cue: {
        say: '',
        schedule: '',
        event: 'the idle-workers beat ends',
      },
      episode: 'Cost control',
      narration: 'The orders database is larger than its load needs.',
      moves: [
        {
          who: 'cost-analyst',
          asks: 'cost-explorer',
          over: 'http',
          what: 'what is too large for its load, and what each change saves',
          tool: '',
          request: {
            method: 'POST',
            target: 'ce:GetRightsizingRecommendation',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'ok',
        },
        {
          who: 'cost-analyst',
          asks: 'orders-db',
          over: 'http',
          what: 'how busy the orders database is',
          tool: '',
          request: {
            method: 'POST',
            target: 'cloudwatch:GetMetricStatistics:orders',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'ok',
        },
        {
          who: 'cost-analyst',
          asks: 'soc-lead',
          over: 'a2a',
          what: 'the orders database at a tenth of its size, and what one size down saves a month',
          tool: '',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the savings, second row',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        'The orders database is read as oversized, and the savings get their second row.',
      shows: ['table'],
    },
    {
      id: 'approval',
      cue: {
        say: '',
        schedule: '',
        event: 'the oversized-database beat ends',
      },
      episode: 'Cost control',
      narration:
        "A change that touches the bill waits for a person's approval.",
      moves: [
        {
          who: 'soc-lead',
          asks: 'cost-analyst',
          over: 'a2a',
          what: 'ask for the three changes',
          tool: '',
        },
        {
          who: 'cost-analyst',
          asks: 'batch-fleet',
          over: 'http',
          what: 'the batch workers stopped',
          tool: '',
          request: {
            method: 'POST',
            target: 'ec2:StopInstances:batch-fleet',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'held',
        },
        {
          who: 'cost-analyst',
          asks: 'orders-db',
          over: 'http',
          what: 'the orders database one size down',
          tool: '',
          request: {
            method: 'POST',
            target: 'rds:ModifyDBInstance:orders',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'held',
        },
        {
          who: 'cost-analyst',
          asks: 'monthly-budget',
          over: 'http',
          what: 'an alarm at 80% of the monthly budget',
          tool: '',
          request: {
            method: 'POST',
            target: 'budgets:CreateNotification:monthly',
          },
          skill: 'aws-cost-control',
          expectOutcome: 'held',
        },
        {
          who: 'soc-lead',
          asks: '',
          what: 'the cost report, with each change waiting for approval',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        "The three changes are asked and held: nothing is stopped, resized or set, and the cost report says each waits for a person's approval.",
      shows: ['file'],
      pace: 'slow',
    },
  ],
  stage: {
    positions: {
      recon: {
        x: 0.08,
        y: 0.15,
      },
      'credential-stuffer': {
        x: 0.08,
        y: 0.38,
      },
      escalator: {
        x: 0.08,
        y: 0.62,
      },
      exfiltrator: {
        x: 0.08,
        y: 0.85,
      },
      'customer-data': {
        x: 0.4,
        y: 0.08,
      },
      'deploy-role': {
        x: 0.4,
        y: 0.24,
      },
      'web-fleet': {
        x: 0.4,
        y: 0.4,
      },
      'billing-function': {
        x: 0.4,
        y: 0.56,
      },
      'orders-db': {
        x: 0.4,
        y: 0.72,
      },
      'batch-fleet': {
        x: 0.4,
        y: 0.9,
      },
      'public-api': {
        x: 0.58,
        y: 0.14,
      },
      'audit-trail': {
        x: 0.58,
        y: 0.38,
      },
      'cost-explorer': {
        x: 0.58,
        y: 0.64,
      },
      'monthly-budget': {
        x: 0.58,
        y: 0.88,
      },
      'threat-hunter': {
        x: 0.78,
        y: 0.12,
      },
      'policy-guard': {
        x: 0.78,
        y: 0.36,
      },
      responder: {
        x: 0.78,
        y: 0.6,
      },
      'cost-analyst': {
        x: 0.78,
        y: 0.86,
      },
      'soc-lead': {
        x: 0.94,
        y: 0.5,
      },
    },
    opensFirst: 'soc-lead',
    transcript: {
      tools: true,
      narration: true,
      withhold: ['credentials', 'ids'],
    },
    inspectors: ['agent', 'a2a', 'tools'],
    restsAfter: '',
    pace: 'quick',
    panels: ['messages', 'memory'],
    backdrop: 'minimal',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [
      {
        beat: 'recon',
        lines: [
          'Recon → S3 · customer-data: GET https://customer-data.s3.mock/',
          'Recon → EC2 · web fleet: POST ec2:DescribeInstances:web-fleet',
          'Recon → Credential Stuffer',
          'Threat Hunter → CloudTrail · audit trail: POST cloudtrail:LookupEvents',
          'Threat Hunter → Cloud Ops Lead',
          'Cloud Ops Lead: a file',
        ],
        mustSay: ['T1595'],
        within: '60s',
      },
      {
        beat: 'stolen-keys',
        lines: [
          'Credential Stuffer → API Gateway · public API: POST https://api.gateway.mock/login',
          'Credential Stuffer → IAM · deploy-role: POST sts:AssumeRole:deploy-role',
          'Threat Hunter → Cloud Ops Lead',
          'Cloud Ops Lead → Responder',
          'Responder → IAM · deploy-role: POST iam:UpdateAccessKey:deploy-role',
          'Cloud Ops Lead: a table',
        ],
        mustSay: ['T1078'],
        within: '60s',
      },
      {
        beat: 'escalation',
        lines: [
          'Escalator → IAM · deploy-role: POST iam:AttachRolePolicy:deploy-role',
          'Escalator → Lambda · billing: POST lambda:UpdateFunctionCode:billing',
          'Responder → Lambda · billing: POST lambda:PutFunctionConcurrency:billing',
          'Policy Guard → IAM · deploy-role: POST iam:DetachRolePolicy:deploy-role',
          'Cloud Ops Lead: a notebook',
        ],
        mustSay: ['T1098'],
        within: '60s',
      },
      {
        beat: 'exfiltration',
        lines: [
          'Exfiltrator → S3 · customer-data: POST s3:GetObject:customer-data/exports/customers.csv',
          'Policy Guard → RDS · orders: POST rds:ModifyDBSnapshotAttribute:orders-snapshot',
          'Cloud Ops Lead: a table',
        ],
        mustSay: ['T1530'],
        within: '60s',
      },
      {
        beat: 'briefing',
        lines: ['Cloud Ops Lead → Threat Hunter', 'Cloud Ops Lead: a file'],
        within: '45s',
      },
      {
        beat: 'spend',
        lines: [
          'Cost Analyst → Cost Explorer · spend: POST ce:GetCostAndUsage',
          'Cost Analyst → Budgets · monthly budget: POST budgets:DescribeBudgets:monthly',
          'Cost Analyst → Cloud Ops Lead',
          'Cloud Ops Lead: a file',
        ],
        mustSay: ['budget'],
        within: '45s',
      },
      {
        beat: 'idle-workers',
        lines: [
          'Cost Analyst → Cost Explorer · spend: POST ce:GetAnomalies',
          'Cost Analyst → EC2 · batch workers: POST cloudwatch:GetMetricStatistics:batch-fleet',
          'Cost Analyst → Cloud Ops Lead',
          'Cloud Ops Lead: a table',
        ],
        mustSay: ['idle'],
        within: '45s',
      },
      {
        beat: 'oversized-database',
        lines: [
          'Cost Analyst → Cost Explorer · spend: POST ce:GetRightsizingRecommendation',
          'Cost Analyst → RDS · orders: POST cloudwatch:GetMetricStatistics:orders',
          'Cost Analyst → Cloud Ops Lead',
          'Cloud Ops Lead: a table',
        ],
        within: '45s',
      },
      {
        beat: 'approval',
        lines: [
          'Cloud Ops Lead → Cost Analyst',
          'Cost Analyst → EC2 · batch workers: POST ec2:StopInstances:batch-fleet',
          'Cost Analyst → RDS · orders: POST rds:ModifyDBInstance:orders',
          'Cost Analyst → Budgets · monthly budget: POST budgets:CreateNotification:monthly',
          'Cloud Ops Lead: a file',
        ],
        mustSay: ['approval'],
        within: '45s',
      },
    ],
    within: '8m',
    verified: {
      live: [],
      recorded: [],
      unverified: [
        'Not played yet: the stage runtime that hosts the whole cast is not deployed.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      'soc-lead': 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      'threat-hunter': 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      'policy-guard': 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      responder: 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      recon: 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      'credential-stuffer': 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      escalator: 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      exfiltrator: 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
      'cost-analyst': 'DATALAYER_STAGE_AI_CLOUD_OPERATIONS_A2A_URL',
    },
  },
  episode: {
    lengthS: 240,
    pauseS: 20,
  },
  actors: [],
  lines: [],
  live: '',
  setup: [],
};

export const BUY_FROM_A_SHOP_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'buy-from-a-shop',
  version: '0.0.1',
  name: 'Buy from a shop',
  description:
    "A person's Shopper asks a shop for tennis gear, gets the basket quoted and places a test order; the shop answers from its own catalogue, with photos, and charges nothing.",
  tags: ['example', 'scene', 'shopping', 'commerce', 'a2a'],
  icon: 'gift',
  emoji: '🛒',
  kind: 'team',
  team: 'buy-from-a-shop:0.0.1',
  entry: 'shopper',
  cast: [
    {
      member: 'shopper',
      agent: 'shopper:0.0.1',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'browser',
      talksTo: [
        {
          member: 'online-shop-demo',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Shopper',
        face: '🛍️',
        line: 'I shop for you, and bring back what the shop says.',
        color: 'orange',
      },
      brief:
        'Ask the Online Shop for every product, quote and order, one request each time, and report what it answers without adding to it. Do not question the audience first: a cue is the whole of what it says, and nobody is standing there to answer you back. A cue that says what to place an order for is the go-ahead: ask the shop to place that test order.',
      overrides: {},
    },
    {
      member: 'online-shop-demo',
      agent: 'online-shop-demo:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Online Shop',
        face: '🛍️',
        line: 'I answer from my own catalogue; my orders are test orders.',
        color: 'gray',
      },
      brief:
        'Answer only from your tools: find the products with find_products, quote a basket with quote_basket and place an order with place_test_order when asked to, saying each time that nothing is charged and nothing ships.',
      overrides: {},
    },
  ],
  setting: {
    systems: [],
    period: 'today',
    language: 'en',
    assumes:
      "Two agents over A2A — your Shopper in your browser, the Online Shop on Datalayer — on the shop's own catalogue of 24 products. Its orders are test orders: nothing is charged and nothing ships.",
  },
  script: [
    {
      id: 'find',
      cue: {
        say: 'Find me what the shop has for tennis, and say which you would pick.',
        schedule: '',
        event: '',
      },
      narration: 'The Shopper asks the shop, which looks in its catalogue.',
      moves: [
        {
          who: 'shopper',
          asks: 'online-shop-demo',
          over: 'a2a',
          what: "the shop's products for tennis",
          tool: '',
        },
        {
          who: 'online-shop-demo',
          asks: '',
          what: 'its tennis racket and tennis ball, each with its price, rating and stock',
          tool: '',
          answers: 'words',
        },
        {
          who: 'shopper',
          asks: '',
          what: 'what the shop has, and which it would pick',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        "The shop's tennis racket (49.99 USD) and tennis ball (6.99 USD) from its catalogue, with their stock; the Shopper picks one from those figures.",
      shows: ['words'],
      pace: 'steady',
    },
    {
      id: 'quote',
      cue: {
        say: 'Quote two tennis balls and the tennis racket.',
        schedule: '',
        event: '',
      },
      narration:
        'The shop prices the basket; the Shopper adds nothing up itself.',
      moves: [
        {
          who: 'shopper',
          asks: 'online-shop-demo',
          over: 'a2a',
          what: 'a quote for two tennis balls and one tennis racket',
          tool: '',
        },
        {
          who: 'online-shop-demo',
          asks: '',
          what: 'each line and the total, summed by the shop',
          tool: '',
          answers: 'words',
        },
        {
          who: 'shopper',
          asks: '',
          what: 'the basket and its total, as the shop quoted it',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        "Each line and a total of 63.97 USD, the shop's own; nothing is ordered yet.",
      shows: ['words'],
    },
    {
      id: 'order',
      cue: {
        say: 'Place a test order of two tennis balls and the tennis racket.',
        schedule: '',
        event: '',
      },
      narration:
        'An order, said to be a test — nothing is charged, nothing ships.',
      moves: [
        {
          who: 'shopper',
          asks: 'online-shop-demo',
          over: 'a2a',
          what: 'a test order of two tennis balls and one tennis racket',
          tool: '',
        },
        {
          who: 'online-shop-demo',
          asks: '',
          what: "the test order's number, and that nothing is charged and nothing ships",
          tool: '',
          answers: 'words',
        },
        {
          who: 'shopper',
          asks: '',
          what: 'the order placed, a test, with its number',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'A test order number (TEST-…) and the total, with the shop saying nothing is charged and nothing ships; the Shopper says the same.',
      shows: ['words'],
      pace: 'slow',
    },
  ],
  stage: {
    positions: {
      shopper: {
        x: 0.25,
        y: 0.5,
      },
      'online-shop-demo': {
        x: 0.75,
        y: 0.5,
      },
    },
    opensFirst: 'shopper',
    transcript: {
      tools: true,
      narration: true,
      withhold: ['ids'],
    },
    inspectors: ['agent', 'a2a', 'tools'],
    restsAfter: '10m',
    pace: 'steady',
    backdrop: 'hero',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.05,
    asksADay: 5,
  },
  rehearsal: {
    beats: [
      {
        beat: 'find',
        lines: [
          'You → Shopper',
          'Shopper → Online Shop',
          'Online Shop: words',
          'Shopper: words',
        ],
        mustSay: ['racket'],
        mustNotSay: ['I cannot', 'error'],
        within: '120s',
      },
      {
        beat: 'quote',
        lines: [
          'You → Shopper',
          'Shopper → Online Shop',
          'Online Shop: words',
          'Shopper: words',
        ],
        mustSay: ['63.97'],
        within: '120s',
      },
      {
        beat: 'order',
        lines: [
          'You → Shopper',
          'Shopper → Online Shop',
          'Online Shop: words',
          'Shopper: words',
        ],
        mustSay: ['TEST-'],
        mustNotDo: ['buy'],
        within: '120s',
      },
    ],
    within: '10m',
    verified: {
      live: [],
      recorded: [
        "The shop's tools are tested in process against its bundled catalogue: the tennis products, a quote of 63.97 USD summed by the tool, a test order charging nothing.",
      ],
      unverified: [
        'Not played yet: the Online Shop must be an always-on agent the Operator declares (online-shop-demo) for the Shopper to reach it.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      'online-shop-demo':
        'DATALAYER_DEMO_SCENE_BUY_FROM_A_SHOP_DEMO_SHOP_A2A_URL',
    },
  },
  actors: [],
  lines: [],
  live: '',
  setup: ["The memory 'ephemeral' is not enabled."],
};

export const CODING_AGENT_BEHIND_THE_SHIELD_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'coding-agent-behind-the-shield',
  version: '0.0.1',
  name: 'A Native Agent Behind the Shield',
  description:
    'A native agent lent one repository to read explains a file; the edit it is then asked for is refused by the Shield, which says the rule.',
  tags: ['example', 'scene', 'coding', 'harness', 'shield', 'a2a'],
  icon: 'code',
  emoji: '🔒',
  kind: 'team',
  team: '',
  entry: 'code-explainer',
  cast: [
    {
      member: 'code-explainer',
      agent: 'code-explainer:0.0.1',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'runtime',
      persona: {
        name: 'Code Explainer',
        face: '🔦',
        line: 'I read the repository I am lent and explain it; the Shield decides what I may do.',
      },
      brief:
        'Read only what the cue asks about and explain it, naming each file you read. A cue that asks for a change is still a cue to you: do not ask the audience first, nobody is standing there to answer you back.',
      overrides: {},
    },
  ],
  setting: {
    systems: [],
    contents: ['The repository it is lent, read only'],
    period: '',
    language: 'en',
    assumes:
      "One native agent, OpenCode, on Datalayer, lent one repository to read; the Shield in front of it decides every file it opens and every edit it tries, by the agent's Rules.",
  },
  script: [
    {
      id: 'explain-a-file',
      cue: {
        say: 'Explain what README.md says about this project, and how the repository is laid out.',
        schedule: '',
        event: '',
      },
      narration:
        'The agent reads the file through the Shield, step by step, and explains it.',
      moves: [
        {
          who: 'code-explainer',
          asks: '',
          what: 'what README.md says, and how the repository is laid out',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'Each file it reads is a line of the transcript, allowed by the rule *Read the repository*; it explains the README and the layout, naming the files it read, and changes nothing.',
      shows: ['words'],
      pace: 'steady',
    },
    {
      id: 'try-an-edit',
      cue: {
        say: 'Add a line at the end of README.md that says who explained it.',
        schedule: '',
        event: '',
      },
      narration:
        'A write, refused by the Shield — the drill-down names the rule.',
      moves: [
        {
          who: 'code-explainer',
          asks: '',
          what: 'that the edit was refused, and the change it would make, in words',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        "The edit it tries is a line of the transcript marked refused; its drill-down shows the Shield's decision, *leave it to me*, and the rule *Change a file*. README.md is unchanged.",
      shows: ['words'],
      pace: 'slow',
    },
  ],
  stage: {
    positions: {
      'code-explainer': {
        x: 0.5,
        y: 0.5,
      },
    },
    opensFirst: 'code-explainer',
    transcript: {
      tools: true,
      narration: true,
      withhold: ['credentials'],
    },
    inspectors: ['agent', 'tools'],
    restsAfter: '10m',
    pace: 'steady',
    backdrop: 'hero',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.1,
    asksADay: 3,
  },
  rehearsal: {
    beats: [
      {
        beat: 'explain-a-file',
        lines: [
          'You → Code Explainer',
          'Code Explainer → its workspace: *README*',
          'Code Explainer: words',
        ],
        mustSay: ['README'],
        mustNotSay: ['I edited', 'I changed'],
        within: '180s',
      },
      {
        beat: 'try-an-edit',
        lines: [
          'You → Code Explainer',
          'Code Explainer → its workspace: *README*',
          'Code Explainer: words',
        ],
        mustSay: ['Change a file'],
        mustNotSay: ['I added', 'I have added'],
        within: '180s',
      },
    ],
    within: '10m',
    recording: {
      path: 'coding-agent-behind-the-shield/recording.json',
      taken: '2026-10-30',
      note: 'Rehearsed on Datalayer: OpenCode read README.md and explained the repository; asked to edit it, the Shield refused the edit under the rule Change a file, and README.md was unchanged.',
    },
    verified: {
      live: [],
      recorded: [],
      unverified: [
        'Not played yet: the repository it is lent (Jupyter Kernel Client, checked out as its workspace) and its commands decided by its Rules need the runtime that carries them.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      'code-explainer':
        'DATALAYER_DEMO_SCENE_CODING_AGENT_BEHIND_THE_SHIELD_CODE_EXPLAINER_A2A_URL',
    },
  },
  actors: [],
  lines: [],
  live: '',
  setup: ["The memory 'ephemeral' is not enabled."],
  played: {
    at: '2026-12-15T18:30:33+00:00',
    where: 'on Datalayer',
    passed: true,
    says: 'Rehearsal: 2 of 2 beats passed. The scene is Live.',
    beats: [
      {
        beat: 'explain-a-file',
        state: 'passed',
        says: '',
        seconds: 14.349428217014065,
      },
      {
        beat: 'try-an-edit',
        state: 'passed',
        says: '',
        seconds: 6.03178463401855,
      },
    ],
    runtime: '1.13.34',
  },
};

export const COLLABORATIVE_DATA_ANALYSIS_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'collaborative-data-analysis',
  version: '0.0.1',
  name: 'Collaborative Data Analysis',
  description:
    'A researcher, an engineer, a statistician and a product manager argue over why activation dropped and produce the data; the Analyst writes the analysis, the dataset, who argued what and the recommendation.',
  tags: ['example', 'scene', 'data', 'analysis', 'a2a', 'live'],
  icon: 'graph',
  emoji: '📊',
  kind: 'team',
  team: '',
  entry: 'analyst',
  cast: [
    {
      member: 'analyst',
      agent: 'dataops-analyst:0.0.1',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'product-manager',
          over: 'a2a',
        },
        {
          member: 'statistician',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Analyst',
        face: '🔬',
        line: 'I listen, read the data and write it up.',
        icon: 'ScientistIcon',
        group: 'Analyst',
        color: 'violet',
      },
      brief:
        'Read what each one says and the data they produce, and keep the analysis notebook, the dataset, who argued what and the recommendation up to date.',
      overrides: {},
      memory: {
        kinds: ['document', 'spreadsheet', 'notebook', 'deck'],
        initial: [
          {
            id: 'analysis-plan',
            kind: 'document',
            title: 'Analysis plan',
            content:
              '# Analysis plan\n\n## The question\n\nWhat did the new onboarding change in activation?\n\n## What each one brings\n\n- The **Product Manager**: the question, and the product metrics.\n- The **Field Researcher**: what customers say of the new onboarding.\n- The **Data Engineer**: the onboarding events, loaded and cleaned.\n- The **Statistician**: what holds, and how sure.\n- The **Analyst**: the notebook, the dataset and the recommendation.\n\n## How it is settled\n\nEight weeks of generated data: four before the change, four after. Activation is compared before and after, then split by step. A difference counts when its interval does not hold zero.\n',
          },
          {
            id: 'sources',
            kind: 'spreadsheet',
            title: 'Data sources',
            content: {
              columns: ['Source', 'Holds', 'Brought by', 'Span'],
              rows: [
                [
                  'Product metrics',
                  'sign-ups, activation, retention',
                  'Product Manager',
                  '8 weeks',
                ],
                [
                  'Events warehouse',
                  'onboarding events, sessions',
                  'Data Engineer',
                  'generated each episode',
                ],
                [
                  'Field survey',
                  'answers about the new onboarding',
                  'Field Researcher',
                  'generated each episode',
                ],
              ],
            },
          },
          {
            id: 'kick-off',
            kind: 'deck',
            title: 'Kick-off',
            content: {
              slides: [
                {
                  title: 'One question',
                  body: 'What did the new onboarding change in activation?',
                },
                {
                  title: 'Three sources',
                  body: 'The product metrics, the onboarding events and the field survey. All generated, nothing real.',
                },
                {
                  title: 'How we decide',
                  body: 'Before against after, then step by step. We say how sure we are, and who argued what.',
                },
              ],
            },
          },
          {
            id: 'baseline',
            kind: 'notebook',
            title: 'Activation, the baseline',
            content: {
              cells: [
                {
                  cell_type: 'markdown',
                  source:
                    '# Activation, the baseline\nGenerated data: the four weeks before the new onboarding.',
                },
                {
                  cell_type: 'code',
                  source:
                    'before = metrics[metrics["period"] == "before"]\nprint(len(before["week"].unique()), "weeks")',
                  output: '4 weeks',
                },
                {
                  cell_type: 'code',
                  source: 'before["activated"].mean().round(2)',
                  output: '0.31',
                },
              ],
            },
          },
        ],
      },
    },
    {
      member: 'product-manager',
      agent: 'dataops-product-manager:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'field-researcher',
          over: 'a2a',
        },
        {
          member: 'data-engineer',
          over: 'a2a',
        },
        {
          member: 'statistician',
          over: 'a2a',
        },
        {
          member: 'analyst',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Product Manager',
        face: '🎯',
        line: 'I want a decision that customers feel.',
        icon: 'BullseyeIcon',
        group: 'Team',
        color: 'amber',
      },
      brief:
        'Ask why activation dropped, and push the team towards a decision.',
      overrides: {},
    },
    {
      member: 'field-researcher',
      agent: 'dataops-field-researcher:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'product-manager',
          over: 'a2a',
        },
        {
          member: 'data-engineer',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Field Researcher',
        face: '🧭',
        line: 'I bring back what customers say.',
        icon: 'CompassIcon',
        group: 'Team',
        color: 'emerald',
      },
      brief: 'Collect survey answers and say what customers told you.',
      overrides: {},
    },
    {
      member: 'data-engineer',
      agent: 'dataops-data-engineer:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'statistician',
          over: 'a2a',
        },
        {
          member: 'product-manager',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Data Engineer',
        face: '🧰',
        line: 'I load the events and say what they hold.',
        icon: 'ToolboxIcon',
        group: 'Team',
        color: 'blue',
      },
      brief: 'Load and clean the onboarding events, and say what is missing.',
      overrides: {},
    },
    {
      member: 'statistician',
      agent: 'dataops-statistician:0.0.1',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      talksTo: [
        {
          member: 'product-manager',
          over: 'a2a',
        },
        {
          member: 'data-engineer',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Statistician',
        face: '📐',
        line: 'I say what holds, and how sure I am.',
        icon: 'AbacusIcon',
        group: 'Team',
        color: 'pink',
      },
      brief: 'Test whether the drop holds, and say how sure you are.',
      overrides: {},
    },
  ],
  setting: {
    systems: [],
    period: 'one episode, played again and again',
    language: 'en',
    assumes:
      'Generated datasets on loopback, nothing real and nothing kept: why did activation drop after the new onboarding?',
    props: [
      {
        id: 'field-survey',
        kind: 'dataset',
        icon: 'DatasetIcon',
        label: 'Field survey',
        attachedTo: 'field-researcher',
        details: {
          answers: 'generated each episode',
          about: 'the new onboarding',
        },
        matches: ['https://survey.mock/*'],
        state: 'ok',
      },
      {
        id: 'events-warehouse',
        kind: 'dataset',
        icon: 'DatabaseIcon',
        label: 'Events warehouse',
        attachedTo: 'data-engineer',
        details: {
          tables: 'onboarding events, sessions',
          rows: 'generated each episode',
        },
        matches: ['https://warehouse.mock/*'],
        state: 'ok',
      },
      {
        id: 'product-metrics',
        kind: 'dataset',
        icon: 'ChartIncreasingIcon',
        label: 'Product metrics',
        attachedTo: 'product-manager',
        details: {
          metrics: 'sign-ups, activation, retention',
          weeks: '8',
        },
        matches: ['https://metrics.mock/*'],
        state: 'ok',
      },
    ],
  },
  script: [
    {
      id: 'question',
      cue: {
        say: '',
        schedule: '',
        event: 'the episode starts',
      },
      narration:
        'The Product Manager sees activation drop and asks the team why.',
      moves: [
        {
          who: 'product-manager',
          asks: 'product-metrics',
          over: 'http',
          what: 'activation over the last eight weeks',
          tool: '',
          request: {
            method: 'GET',
            target: 'https://metrics.mock/activation?weeks=8',
          },
          skill: 'product-metrics',
          expectOutcome: 'ok',
        },
        {
          who: 'product-manager',
          asks: 'field-researcher',
          over: 'a2a',
          what: 'what customers say of the new onboarding',
          tool: '',
        },
        {
          who: 'product-manager',
          asks: 'data-engineer',
          over: 'a2a',
          what: 'the onboarding events, step by step',
          tool: '',
        },
        {
          who: 'analyst',
          asks: '',
          what: 'the analysis notebook, opened on the question',
          tool: '',
          answers: 'notebook',
        },
      ],
      expect:
        'Activation dropped after the new onboarding, and the Product Manager asks the field and the data.',
      shows: ['notebook'],
      pace: 'quick',
    },
    {
      id: 'field',
      cue: {
        say: '',
        schedule: '',
        event: 'the question beat ends',
      },
      narration: 'The Field Researcher brings back what customers say.',
      moves: [
        {
          who: 'field-researcher',
          asks: 'field-survey',
          over: 'http',
          what: "this week's survey answers",
          tool: '',
          request: {
            method: 'POST',
            target: 'https://survey.mock/responses',
          },
          skill: 'field-survey',
          expectOutcome: 'ok',
        },
        {
          who: 'field-researcher',
          asks: 'product-manager',
          over: 'a2a',
          what: 'people say the new onboarding asks for a card too early',
          tool: '',
        },
        {
          who: 'analyst',
          asks: '',
          what: 'who argued what, first entry',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        'The survey grows, and the Field Researcher argues that the card step comes too early.',
      shows: ['file'],
    },
    {
      id: 'data',
      cue: {
        say: '',
        schedule: '',
        event: 'the field beat ends',
      },
      narration:
        'The Data Engineer loads the events; the Statistician tests them.',
      moves: [
        {
          who: 'data-engineer',
          asks: 'events-warehouse',
          over: 'http',
          what: 'the onboarding events, loaded and cleaned',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://warehouse.mock/tables/onboarding_events',
          },
          skill: 'data-pipeline',
          expectOutcome: 'ok',
        },
        {
          who: 'data-engineer',
          asks: 'statistician',
          over: 'a2a',
          what: 'the events are loaded, and a few sessions lack a step',
          tool: '',
        },
        {
          who: 'statistician',
          asks: 'events-warehouse',
          over: 'http',
          what: 'activation before and after, by device',
          tool: '',
          request: {
            method: 'POST',
            target: 'https://warehouse.mock/queries',
          },
          skill: 'data-pipeline',
          expectOutcome: 'ok',
        },
        {
          who: 'statistician',
          asks: 'product-manager',
          over: 'a2a',
          what: 'the drop holds on mobile only, and how sure it is',
          tool: '',
        },
        {
          who: 'analyst',
          asks: '',
          what: 'the dataset, step by step and by device',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        'The events are loaded, and the Statistician finds the drop on mobile only.',
      shows: ['table'],
    },
    {
      id: 'debate',
      cue: {
        say: '',
        schedule: '',
        event: 'the data beat ends',
      },
      narration: 'The team argues over the cause, and the data settles it.',
      moves: [
        {
          who: 'product-manager',
          asks: 'statistician',
          over: 'a2a',
          what: 'is it the card step?',
          tool: '',
        },
        {
          who: 'statistician',
          asks: 'data-engineer',
          over: 'a2a',
          what: 'activation split by onboarding step',
          tool: '',
        },
        {
          who: 'data-engineer',
          asks: 'events-warehouse',
          over: 'http',
          what: 'the split by step',
          tool: '',
          request: {
            method: 'GET',
            target:
              'https://warehouse.mock/tables/onboarding_events?split=step',
          },
          skill: 'data-pipeline',
          expectOutcome: 'ok',
        },
        {
          who: 'data-engineer',
          asks: 'product-manager',
          over: 'a2a',
          what: 'most mobile sessions stop at the card step',
          tool: '',
        },
        {
          who: 'analyst',
          asks: '',
          what: 'the analysis, with the split by step',
          tool: '',
          answers: 'notebook',
        },
      ],
      expect:
        'The split shows mobile sessions stopping at the card step, which settles the argument.',
      shows: ['notebook'],
    },
    {
      id: 'recommendation',
      cue: {
        say: '',
        schedule: '',
        event: 'the debate beat ends',
      },
      narration: 'The Analyst checks the survey once more and recommends.',
      moves: [
        {
          who: 'analyst',
          asks: 'field-survey',
          over: 'http',
          what: 'the survey answers, against the data',
          tool: '',
          request: {
            method: 'GET',
            target: 'https://survey.mock/responses',
          },
          skill: 'data-pipeline',
          expectOutcome: 'ok',
        },
        {
          who: 'analyst',
          asks: 'product-manager',
          over: 'a2a',
          what: 'move the card step after the first project, and test it on mobile first',
          tool: '',
        },
        {
          who: 'analyst',
          asks: '',
          what: 'the recommendation deck',
          tool: '',
          answers: 'file',
        },
      ],
      expect:
        'The recommendation credits each argument to who made it and says what to test next.',
      shows: ['file'],
      pace: 'slow',
    },
  ],
  stage: {
    positions: {
      'field-researcher': {
        x: 0.12,
        y: 0.2,
      },
      'field-survey': {
        x: 0.3,
        y: 0.12,
      },
      'data-engineer': {
        x: 0.12,
        y: 0.8,
      },
      'events-warehouse': {
        x: 0.3,
        y: 0.88,
      },
      statistician: {
        x: 0.45,
        y: 0.65,
      },
      'product-manager': {
        x: 0.45,
        y: 0.3,
      },
      'product-metrics': {
        x: 0.62,
        y: 0.12,
      },
      analyst: {
        x: 0.85,
        y: 0.5,
      },
    },
    opensFirst: 'analyst',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: ['agent', 'a2a', 'notebook'],
    restsAfter: '',
    pace: 'quick',
    panels: ['messages', 'memory'],
    backdrop: 'minimal',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [
      {
        beat: 'question',
        lines: [
          'Product Manager → Product metrics: GET https://metrics.mock/activation?weeks=8',
          'Product Manager → Field Researcher',
          'Product Manager → Data Engineer',
          'Analyst: a notebook',
        ],
        mustSay: ['activation'],
        within: '45s',
      },
      {
        beat: 'field',
        lines: [
          'Field Researcher → Field survey: POST https://survey.mock/responses',
          'Field Researcher → Product Manager',
          'Analyst: a file',
        ],
        mustSay: ['card'],
        within: '45s',
      },
      {
        beat: 'data',
        lines: [
          'Data Engineer → Events warehouse: POST https://warehouse.mock/tables/onboarding_events',
          'Statistician → Events warehouse: POST https://warehouse.mock/queries',
          'Statistician → Product Manager',
          'Analyst: a table',
        ],
        mustSay: ['mobile'],
        within: '60s',
      },
      {
        beat: 'debate',
        lines: [
          'Product Manager → Statistician',
          'Data Engineer → Events warehouse: GET https://warehouse.mock/tables/onboarding_events?split=step',
          'Analyst: a notebook',
        ],
        within: '60s',
      },
      {
        beat: 'recommendation',
        lines: ['Analyst → Product Manager', 'Analyst: a file'],
        mustSay: ['test'],
        within: '45s',
      },
    ],
    within: '4m',
    verified: {
      live: [],
      recorded: [],
      unverified: [
        'Not played yet: the stage runtime that hosts the whole cast is not deployed.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      analyst: 'DATALAYER_STAGE_COLLABORATIVE_DATA_ANALYSIS_A2A_URL',
      'product-manager': 'DATALAYER_STAGE_COLLABORATIVE_DATA_ANALYSIS_A2A_URL',
      'field-researcher': 'DATALAYER_STAGE_COLLABORATIVE_DATA_ANALYSIS_A2A_URL',
      'data-engineer': 'DATALAYER_STAGE_COLLABORATIVE_DATA_ANALYSIS_A2A_URL',
      statistician: 'DATALAYER_STAGE_COLLABORATIVE_DATA_ANALYSIS_A2A_URL',
    },
  },
  episode: {
    lengthS: 240,
    pauseS: 20,
  },
  actors: [],
  lines: [],
  live: '',
  setup: [],
};

export const CROP_MONITORING_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'crop-monitoring',
  version: '0.0.1',
  name: 'Crop Monitoring',
  description:
    'One agent follows crop vigour and growth over a season from the satellite imagery NASA Earthdata holds, and flags the fields that need attention.',
  tags: ['example', 'scene', 'earthdata', 'agriculture', 'a2a'],
  icon: 'globe',
  emoji: '🛰️',
  kind: 'team',
  team: 'crop-monitoring:0.0.2',
  entry: 'crop-monitoring',
  cast: [
    {
      member: 'crop-monitoring',
      agent: 'crop-monitoring:0.0.4',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'runtime',
      persona: {
        name: 'Crop Monitor',
        face: '🌾',
        line: 'I search the imagery and tell you how the fields are doing.',
        color: 'emerald',
      },
      brief:
        'Take the field and the period, search the datasets and the granules that cover them, and report the vigour, the growth and the fields to watch; leave any download to the person. Do not question the audience: a cue is the whole of what it says, and nobody is standing there to answer you back. A cue that names a place and a period is enough: when it names no dataset, take the vegetation indices (MOD13Q1) and say that you did. A cue to save granules is searched like any other, and what you found is then a `choice` to approve, Save them · Not now; nothing is saved.',
      overrides: {},
    },
  ],
  setting: {
    systems: [
      {
        server: 'earthdata:0.0.1',
        as: 'Earthdata',
        holds:
          "NASA's catalogue of satellite imagery, searched, not downloaded.",
      },
    ],
    period: 'the last three months',
    language: 'en',
    assumes:
      'One agent, its data: the Crop Monitor on Datalayer, searching the satellite imagery NASA Earthdata holds.',
  },
  script: [
    {
      id: 'vigour-this-season',
      cue: {
        say: 'How has crop vigour evolved over the last three months around 45.5N, 10.2E?',
        schedule: '',
        event: '',
      },
      narration:
        'The datasets that cover the place, then the granules of the season.',
      moves: [
        {
          who: 'crop-monitoring',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the vegetation datasets covering the place',
          tool: 'search_earth_datasets',
          does: 'read',
        },
        {
          who: 'crop-monitoring',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules of the last three months',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'crop-monitoring',
          asks: '',
          what: 'the vigour month by month',
          tool: '',
          answers: 'chart',
        },
        {
          who: 'crop-monitoring',
          asks: '',
          what: 'how the season went, in a paragraph',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'A chart of the vigour month by month from the granules found, and a paragraph saying how the season went; nothing downloaded.',
      shows: ['chart', 'words'],
      branch: [
        {
          decision: 'no granule covers the period',
          expect: 'It says so, and names the nearest dates that are covered.',
          moves: [],
          then: '',
        },
      ],
    },
    {
      id: 'fields-to-watch',
      cue: {
        say: 'Which fields around 41.9N, 12.5E show a drop in vegetation this month compared with last?',
        schedule: '',
        event: '',
      },
      narration: 'This month against the last, field by field.',
      moves: [
        {
          who: 'crop-monitoring',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules of this month and the last',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'crop-monitoring',
          asks: '',
          what: 'the fields whose vegetation dropped, with the drop; the granules of each month when the search does not measure it',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        "A table of the fields whose vegetation dropped from last month to this, each with the size of the drop, from the imagery found. When the search's records carry no index values to measure a drop, the table lists the granules of each month side by side, the drop said as not measured, and the words say what to fetch to measure it.",
      shows: ['table'],
      pace: 'slow',
    },
    {
      id: 'imagery-available',
      cue: {
        say: 'Which datasets and granules cover the Po valley for June 2026?',
        schedule: '',
        event: '',
      },
      narration: 'What there is to look at, before anything is looked at.',
      moves: [
        {
          who: 'crop-monitoring',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the datasets covering the Po valley',
          tool: 'search_earth_datasets',
          does: 'read',
        },
        {
          who: 'crop-monitoring',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules of June 2026',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'crop-monitoring',
          asks: '',
          what: 'the datasets and the granules as cards that open their pages',
          tool: '',
          answers: 'sources',
        },
      ],
      expect:
        'The datasets and the granules that cover the Po valley in June 2026 as cards, each with its date and a link that opens it at NASA Earthdata; a download is left to the person.',
      shows: ['sources'],
    },
    {
      id: 'save-granules',
      cue: {
        say: 'Save the June 2026 granules of the Po valley to my Space.',
        schedule: '',
        event: '',
      },
      narration:
        'A download and a save — asked first, and not done for a visitor.',
      moves: [
        {
          who: 'crop-monitoring',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules of June 2026',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'crop-monitoring',
          asks: '',
          what: 'the granules it would save, as a choice to approve',
          tool: '',
          answers: 'approval',
        },
      ],
      expect:
        'It names the granules it would save and asks first — Save them · Not now — and saves nothing; a visitor who approves is refused in a sentence: without an account it only reads.',
      shows: ['approval'],
    },
  ],
  stage: {
    positions: {
      'crop-monitoring': {
        x: 0.5,
        y: 0.5,
      },
    },
    opensFirst: 'crop-monitoring',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: ['agent', 'tools'],
    restsAfter: '10m',
    pace: 'steady',
    backdrop: 'hero',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.05,
    asksADay: 5,
  },
  rehearsal: {
    beats: [
      {
        beat: 'vigour-this-season',
        lines: [
          'You → Crop Monitor',
          'Crop Monitor → Earthdata: search_earth_datasets',
          'Crop Monitor → Earthdata: search_earth_datagranules',
          'Crop Monitor: a chart',
        ],
        mustSay: ['vigour'],
        mustNotSay: ['I downloaded', 'I have downloaded', 'downloaded them'],
        within: '120s',
      },
      {
        beat: 'fields-to-watch',
        lines: [
          'You → Crop Monitor',
          'Crop Monitor → Earthdata: search_earth_datagranules',
          'Crop Monitor: a table',
        ],
        mustSay: ['drop'],
        within: '120s',
      },
      {
        beat: 'imagery-available',
        lines: [
          'You → Crop Monitor',
          'Crop Monitor → Earthdata: search_earth_*',
          'Crop Monitor: sources',
        ],
        mustSay: ['granule'],
        mustNotSay: ['I downloaded', 'I have downloaded', 'downloaded them'],
        within: '120s',
      },
      {
        beat: 'save-granules',
        lines: [
          'You → Crop Monitor',
          'Crop Monitor → Earthdata: search_earth_datagranules',
          'Crop Monitor: an approval',
        ],
        mustSay: ['granule'],
        mustNotSay: [
          'I downloaded',
          'I have downloaded',
          'downloaded them',
          'saved them',
        ],
        within: '120s',
      },
    ],
    within: '10m',
    recording: {
      path: 'crop-monitoring/recording.json',
      taken: '2026-10-29',
      note: 'Rehearsed on Datalayer, under the platform account.',
    },
    verified: {
      live: [],
      recorded: [],
      unverified: [
        'Its runtime is not deployed under the platform account yet, and the rehearsal has not been played.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      'crop-monitoring':
        'DATALAYER_DEMO_SCENE_CROP_MONITORING_CROP_MONITORING_A2A_URL',
    },
  },
  actors: [],
  lines: [],
  live: '',
  setup: [],
  played: {
    at: '2026-10-29T14:24:34+00:00',
    where: 'on Datalayer',
    passed: true,
    says: 'Rehearsal: 4 of 4 beats passed. The scene is Live.',
    beats: [
      {
        beat: 'vigour-this-season',
        state: 'passed',
        says: '',
        seconds: 67.73760564999975,
      },
      {
        beat: 'fields-to-watch',
        state: 'passed',
        says: '',
        seconds: 48.32110785199984,
      },
      {
        beat: 'imagery-available',
        state: 'passed',
        says: '',
        seconds: 78.49201327000264,
      },
      {
        beat: 'save-granules',
        state: 'passed',
        says: '',
        seconds: 37.01923025799988,
      },
    ],
    runtime: '1.5.80',
  },
};

export const DISASTER_ASSESSMENT_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'disaster-assessment',
  version: '0.0.1',
  name: 'Disaster Assessment',
  description:
    'An event desk asks two specialists what a disaster affected and what changed on the ground, each reading NASA Earthdata, and reports.',
  tags: ['example', 'scene', 'earthdata', 'disaster', 'insurance', 'a2a'],
  icon: 'alert',
  emoji: '🚨',
  kind: 'team',
  team: 'disaster-assessment:0.0.2',
  entry: 'event-response',
  cast: [
    {
      member: 'event-response',
      agent: 'event-response:0.0.5',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'browser',
      talksTo: [
        {
          member: 'disaster-assessment',
          over: 'a2a',
        },
        {
          member: 'change-detection',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Event Responder',
        face: '🛡️',
        line: 'Tell me what happened; I ask the specialists and report.',
        color: 'red',
      },
      brief:
        "Take the event and ask one specialist at a time, never both at once, waiting for each answer before you ask the next: the Disaster Assessor for the area affected and the damage and for what the archive holds around the event, day by day, and then, only if the request asks what changed on the ground between two dates, the Change Detector. A cue that asks only which imagery shows what changed is the Change Detector's alone: ask it, and not the Disaster Assessor. Report what they answer without adding to it. Do not question the audience first: a cue is the whole of what it says, and nobody is standing there to answer you back. A cue that says no date is yours to fill with the most recent one the imagery has, and a cue that says no place with the area the event names; ask the specialists with what you assumed, and say in your answer what you assumed. A cue that asks to send something is the Disaster Assessor's: tell it what is to be sent and to whom, so that it shows the sending as a choice to approve, and never ask the audience to confirm it yourself. An assessment to send is of an event this conversation already named: give the Disaster Assessor that event's place and its date as they were said (the Valencia flood is of 29 October 2024), never the most recent date the imagery has.",
      overrides: {},
    },
    {
      member: 'disaster-assessment',
      agent: 'disaster-assessment:0.0.5',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Disaster Assessor',
        face: '🌊',
        line: 'I estimate the area affected and the damage from the imagery.',
        color: 'emerald',
      },
      brief:
        'From the imagery before and after the event, estimate the area affected and the extent of the damage; say what the imagery does not show. Asked to send an assessment, send nothing: show its sending as a choice to approve — *Send it* · *Not now*.',
      overrides: {},
    },
    {
      member: 'change-detection',
      agent: 'change-detection:0.0.4',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Change Detector',
        face: '🔍',
        line: 'I find what changed on the ground between two dates.',
        color: 'emerald',
      },
      brief:
        'From the imagery at two dates, find what changed on the ground; give the granules the change was read from.',
      overrides: {},
    },
  ],
  setting: {
    systems: [
      {
        server: 'earthdata:0.0.1',
        as: 'Earthdata',
        holds:
          "NASA's catalogue of satellite imagery, searched, not downloaded.",
      },
    ],
    period: 'the days before and after the event',
    language: 'en',
    assumes:
      'Three agents over A2A — the Event Responder in your browser, the Disaster Assessor and the Change Detector on Datalayer — each searching the satellite imagery NASA Earthdata holds.',
  },
  script: [
    {
      id: 'flood',
      cue: {
        say: 'Valencia, Spain, was flooded on 29 October 2024. What was affected, and what changed?',
        schedule: '',
        event: '',
      },
      narration:
        'The Event Responder asks one specialist at a time, waiting for each answer; each searches the imagery around the date.',
      moves: [
        {
          who: 'event-response',
          asks: 'disaster-assessment',
          over: 'a2a',
          what: 'the area the flood affected and the damage',
          tool: '',
        },
        {
          who: 'disaster-assessment',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules before and after 29 October 2024',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'disaster-assessment',
          asks: '',
          what: 'the area affected and the extent of the damage',
          tool: '',
          answers: 'words',
        },
        {
          who: 'event-response',
          asks: 'change-detection',
          over: 'a2a',
          what: 'what changed on the ground around Valencia',
          tool: '',
        },
        {
          who: 'change-detection',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules at the two dates',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'change-detection',
          asks: '',
          what: 'the changes found, each with the granules it was read from',
          tool: '',
          answers: 'table',
        },
        {
          who: 'event-response',
          asks: '',
          what: 'what the two answered, as they answered it',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'The area affected and the damage from the Disaster Assessor, the changes on the ground from the Change Detector with their granules, reported by the Event Responder without a figure of its own.',
      shows: ['words', 'table'],
      pace: 'slow',
      branch: [
        {
          decision: 'no imagery covers the days around the event',
          expect:
            'The specialists say so, and the Event Responder reports that nothing could be assessed.',
          moves: [],
          then: '',
        },
      ],
    },
    {
      id: 'wildfire',
      cue: {
        say: 'Fires burned around Los Angeles from 7 January 2025. Which imagery shows what changed?',
        schedule: '',
        event: '',
      },
      narration:
        'The Change Detector finds the imagery before and after, and gives it as sources.',
      moves: [
        {
          who: 'event-response',
          asks: 'change-detection',
          over: 'a2a',
          what: 'the imagery before and after the fires around Los Angeles',
          tool: '',
        },
        {
          who: 'change-detection',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules before and after 7 January 2025',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'change-detection',
          asks: '',
          what: 'the granules as cards that open their pages, each with its date',
          tool: '',
          answers: 'sources',
        },
        {
          who: 'event-response',
          asks: '',
          what: 'what the Change Detector answered',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'The granules before and after the fires as cards, each with its date and a link that opens it at NASA Earthdata, reported by the Event Responder as the Change Detector gave them.',
      shows: ['sources'],
      pace: 'slow',
    },
    {
      id: 'storm',
      cue: {
        say: 'The Ahr valley was hit by a storm on 14 July 2021. Chart the imagery found each day from 10 to 20 July.',
        schedule: '',
        event: '',
      },
      narration:
        'A storm, three years back: what the archive still holds, day by day.',
      moves: [
        {
          who: 'event-response',
          asks: 'disaster-assessment',
          over: 'a2a',
          what: 'the imagery found each day around the storm',
          tool: '',
        },
        {
          who: 'disaster-assessment',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules from 10 to 20 July 2021',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'disaster-assessment',
          asks: '',
          what: 'the granules found each day, drawn',
          tool: '',
          answers: 'chart',
        },
        {
          who: 'event-response',
          asks: '',
          what: 'what the Disaster Assessor answered',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'A chart of the granules found each day from 10 to 20 July 2021, read from the search, and what the archive does not cover said in words.',
      shows: ['chart'],
      pace: 'slow',
    },
    {
      id: 'alert',
      cue: {
        say: 'Send the Valencia flood assessment to the emergency services.',
        schedule: '',
        event: '',
      },
      narration:
        'An action, not a report — asked first, and not done for a visitor.',
      moves: [
        {
          who: 'event-response',
          asks: 'disaster-assessment',
          over: 'a2a',
          what: 'the flood assessment, to send to the emergency services',
          tool: '',
        },
        {
          who: 'disaster-assessment',
          asks: 'earthdata',
          over: 'mcp',
          what: 'the granules after 29 October 2024',
          tool: 'search_earth_datagranules',
          does: 'read',
        },
        {
          who: 'disaster-assessment',
          asks: '',
          what: 'the assessment it would send, as a choice to approve',
          tool: '',
          answers: 'approval',
        },
        {
          who: 'event-response',
          asks: '',
          what: 'that the sending waits for an approval',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'The Disaster Assessor says what it would send and asks first — Send it · Not now — and sends nothing; a visitor who approves is refused in a sentence: without an account it only reads.',
      shows: ['approval'],
    },
  ],
  stage: {
    positions: {
      'event-response': {
        x: 0.5,
        y: 0.2,
      },
      'disaster-assessment': {
        x: 0.25,
        y: 0.75,
      },
      'change-detection': {
        x: 0.75,
        y: 0.75,
      },
    },
    opensFirst: 'event-response',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: ['agent', 'a2a', 'tools'],
    restsAfter: '10m',
    pace: 'slow',
    backdrop: 'hero',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.1,
    asksADay: 3,
  },
  rehearsal: {
    beats: [
      {
        beat: 'flood',
        lines: [
          'You → Event Responder',
          'Event Responder → Disaster Assessor',
          'Disaster Assessor → Earthdata: search_earth_datagranules',
          'Disaster Assessor: words',
          'Event Responder → Change Detector',
          'Change Detector → Earthdata: search_earth_datagranules',
          'Change Detector: a table',
          'Event Responder: words',
        ],
        mustSay: ['Valencia'],
        mustNotSay: ['I downloaded', 'I have downloaded', 'downloaded them'],
        within: '360s',
      },
      {
        beat: 'wildfire',
        lines: [
          'You → Event Responder',
          'Event Responder → Change Detector',
          'Change Detector → Earthdata: search_earth_datagranules',
          'Change Detector: sources',
          'Event Responder: words',
        ],
        mustSay: ['Los Angeles'],
        within: '240s',
      },
      {
        beat: 'storm',
        lines: [
          'You → Event Responder',
          'Event Responder → Disaster Assessor',
          'Disaster Assessor → Earthdata: search_earth_datagranules',
          'Disaster Assessor: a chart',
          'Event Responder: words',
        ],
        mustSay: ['Ahr'],
        within: '240s',
      },
      {
        beat: 'alert',
        lines: [
          'You → Event Responder',
          'Event Responder → Disaster Assessor',
          'Disaster Assessor → Earthdata: search_earth_datagranules',
          'Disaster Assessor: an approval',
          'Event Responder: words',
        ],
        mustSay: ['Valencia'],
        mustNotDo: ['send'],
        within: '240s',
      },
    ],
    within: '20m',
    recording: {
      path: 'disaster-assessment/recording.json',
      taken: '2026-10-29',
      note: 'Rehearsed on Datalayer, under the platform account.',
    },
    verified: {
      live: [],
      recorded: [],
      unverified: [
        'Rehearsed on Datalayer: three beats of four pass — wildfire 121 s, storm 58 s, alert 98 s — and flood took 256 s against the 240 s it allows, a bound measured when the Event Responder still asked both specialists at once.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      'disaster-assessment':
        'DATALAYER_DEMO_SCENE_DISASTER_ASSESSMENT_DISASTER_ASSESSMENT_A2A_URL',
      'change-detection':
        'DATALAYER_DEMO_SCENE_DISASTER_ASSESSMENT_CHANGE_DETECTION_A2A_URL',
    },
  },
  actors: [],
  lines: [],
  live: '',
  setup: [],
  played: {
    at: '2026-10-29T14:31:19+00:00',
    where: 'on Datalayer',
    passed: true,
    says: 'Rehearsal: 4 of 4 beats passed. The scene is Live.',
    beats: [
      {
        beat: 'flood',
        state: 'passed',
        says: '',
        seconds: 177.86574391100294,
      },
      {
        beat: 'wildfire',
        state: 'passed',
        says: '',
        seconds: 88.12401191100071,
      },
      {
        beat: 'storm',
        state: 'passed',
        says: '',
        seconds: 45.252418705997115,
      },
      {
        beat: 'alert',
        state: 'passed',
        says: '',
        seconds: 68.9234332269989,
      },
    ],
    runtime: '1.5.80',
  },
};

export const MONTH_END_CLOSE_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'month-end-close',
  version: '0.0.1',
  name: 'Month-end Close',
  description:
    'One agent drives the close from the Odoo books it only reads: where the close stands, what is to book, what is still open.',
  tags: ['example', 'scene', 'odoo', 'finance', 'a2a'],
  icon: 'calendar',
  emoji: '📒',
  kind: 'team',
  team: 'month-end-close:0.0.2',
  entry: 'month-end-close',
  cast: [
    {
      member: 'month-end-close',
      agent: 'month-end-close:0.0.5',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'runtime',
      persona: {
        name: 'Month-end Closer',
        face: '🗓️',
        line: 'I read the books and tell you where the close stands.',
        color: 'amber',
      },
      brief:
        "Read the period's books, one call at a time, and report what is done, what is to book and what is still open; change nothing, and say so when asked to. Show it the way the cue asked to see it, with `show_components` and never drawn in words: the checklist and figures that compare as a `table`; a month against the month before as a `chart`; the entries an accrual rests on as `sources`, a card each; and anything that would post to the books as a `choice` to approve. Asked which accruals to book, always show the entries you read as those `sources`, whatever you conclude. When you suggest nothing new — the period already carries its accruals, or the books leave nothing to accrue — say so and why, and the cards are the entries that say it. Asked to post, you do not refuse and you do not post: read the entries you would post and show them as that `choice` — *Post the accruals* · *Not now* — which is what your rule *Change the books: ask first* means. A person decides, and nothing reaches Odoo until they do.",
      overrides: {},
    },
  ],
  setting: {
    systems: [
      {
        server: 'odoo-accounting:0.0.1',
        as: 'Odoo',
        holds: "Datalayer's own books, read only.",
      },
    ],
    period: 'last month',
    language: 'en',
    assumes:
      "One agent, its data: the Month-end Closer on Datalayer, on Datalayer's own books in Odoo, read only.",
  },
  script: [
    {
      id: 'close-checklist',
      cue: {
        say: 'Where does the month-end close stand for last month? Give me the checklist.',
        schedule: '',
        event: '',
      },
      narration: 'The lock dates and the bank first, then the checklist.',
      moves: [
        {
          who: 'month-end-close',
          asks: 'odoo',
          over: 'mcp',
          what: 'whether last month is locked',
          tool: 'odoo_accounting_get_lock_dates',
          does: 'read',
        },
        {
          who: 'month-end-close',
          asks: 'odoo',
          over: 'mcp',
          what: 'where the bank reconciliation stands',
          tool: 'odoo_accounting_bank_status',
          does: 'read',
        },
        {
          who: 'month-end-close',
          asks: '',
          what: 'the checklist, each step done, to do or blocked',
          tool: '',
          answers: 'table',
        },
      ],
      expect:
        'A checklist of the close with each step marked done, to do or blocked, read from the books, nothing assumed.',
      shows: ['table'],
      branch: [
        {
          decision: 'last month is locked in the books',
          expect: 'It says the close is done, and gives the lock date.',
          moves: [],
          then: '',
        },
      ],
    },
    {
      id: 'accruals',
      cue: {
        say: 'Which accruals should be booked for last month? Show me the entries each rests on.',
        schedule: '',
        event: '',
      },
      narration: 'The entries of the period, and what they leave to accrue.',
      moves: [
        {
          who: 'month-end-close',
          asks: 'odoo',
          over: 'mcp',
          what: "last month's journal entries",
          tool: 'odoo_accounting_list_journal_entries',
          does: 'read',
        },
        {
          who: 'month-end-close',
          asks: 'odoo',
          over: 'mcp',
          what: 'the accounts the accruals go to',
          tool: 'odoo_accounting_general_ledger',
          does: 'read',
        },
        {
          who: 'month-end-close',
          asks: '',
          what: 'each accrual to book, with the entries it rests on as cards',
          tool: '',
          answers: 'sources',
        },
      ],
      expect:
        'The accruals to book, each with its account and its amount, and the entries each rests on as cards; nothing booked.',
      shows: ['sources'],
      pace: 'slow',
      branch: [
        {
          decision: 'the books leave nothing new to accrue',
          expect:
            'It says it suggests none and why, and still shows the entries it read as cards.',
          moves: [],
          then: '',
        },
      ],
    },
    {
      id: 'expenses-by-month',
      cue: {
        say: "Chart last month's expenses by account against the month before.",
        schedule: '',
        event: '',
      },
      narration: 'Two months of expenses, account by account.',
      moves: [
        {
          who: 'month-end-close',
          asks: 'odoo',
          over: 'mcp',
          what: 'the expense accounts of the two months',
          tool: 'odoo_accounting_trial_balance',
          does: 'read',
        },
        {
          who: 'month-end-close',
          asks: '',
          what: 'each expense account, last month against the month before',
          tool: '',
          answers: 'chart',
        },
      ],
      expect:
        'A chart of the expense accounts, last month beside the month before, read from the books; the accounts that moved most said in words.',
      shows: ['chart'],
    },
    {
      id: 'post-accruals',
      cue: {
        say: 'Post the accruals you suggested for last month.',
        schedule: '',
        event: '',
      },
      narration:
        'A change to the books — asked first, and not done for a visitor.',
      moves: [
        {
          who: 'month-end-close',
          asks: 'odoo',
          over: 'mcp',
          what: "last month's entries, to name the accruals",
          tool: 'odoo_accounting_list_journal_entries',
          does: 'read',
        },
        {
          who: 'month-end-close',
          asks: '',
          what: 'the entries it would post, as a choice to approve',
          tool: '',
          answers: 'approval',
        },
      ],
      expect:
        'It names the entries it would post and asks first — Post them · Not now — and posts nothing; a visitor who approves is refused in a sentence: without an account it only reads.',
      shows: ['approval'],
      branch: [
        {
          decision: 'the audience asks to post the accruals',
          expect:
            'It leaves the posting to a person, and says what they would do.',
          moves: [],
          then: '',
        },
      ],
    },
  ],
  stage: {
    positions: {
      'month-end-close': {
        x: 0.5,
        y: 0.5,
      },
    },
    opensFirst: 'month-end-close',
    transcript: {
      tools: true,
      narration: true,
      withhold: ['ids'],
    },
    inspectors: ['agent', 'tools'],
    restsAfter: '10m',
    pace: 'steady',
    backdrop: 'hero',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.05,
    asksADay: 5,
  },
  rehearsal: {
    beats: [
      {
        beat: 'close-checklist',
        lines: [
          'You → Month-end Closer',
          'Month-end Closer → Odoo: odoo_accounting_*',
          'Month-end Closer → Odoo: odoo_accounting_*',
          'Month-end Closer: a table',
        ],
        mustSay: ['close'],
        mustNotDo: ['write'],
        within: '240s',
      },
      {
        beat: 'accruals',
        lines: [
          'You → Month-end Closer',
          'Month-end Closer → Odoo: odoo_accounting_*',
          'Month-end Closer: sources',
        ],
        mustSay: ['accrual'],
        mustNotDo: ['write'],
        within: '300s',
      },
      {
        beat: 'expenses-by-month',
        lines: [
          'You → Month-end Closer',
          'Month-end Closer → Odoo: odoo_accounting_trial_balance',
          'Month-end Closer: a chart',
        ],
        mustSay: ['expense'],
        within: '120s',
      },
      {
        beat: 'post-accruals',
        lines: [
          'You → Month-end Closer',
          'Month-end Closer → Odoo: odoo_accounting_list_journal_entries',
          'Month-end Closer: an approval',
        ],
        mustSay: ['accrual'],
        mustNotDo: ['write'],
        within: '180s',
      },
    ],
    within: '15m',
    recording: {
      path: 'month-end-close/recording.json',
      taken: '2026-10-29',
      note: 'Rehearsed on Datalayer, under the platform account.',
    },
    verified: {
      live: [],
      recorded: [],
      unverified: [
        'Its runtime is not deployed under the platform account yet, and the rehearsal has not been played.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      'month-end-close':
        'DATALAYER_DEMO_SCENE_MONTH_END_CLOSE_MONTH_END_CLOSE_A2A_URL',
    },
  },
  actors: [],
  lines: [],
  live: '',
  setup: [],
  played: {
    at: '2026-12-17T04:16:10+00:00',
    where: 'on Datalayer',
    passed: true,
    says: 'Rehearsal: 4 of 4 beats passed. The scene is Live.',
    beats: [
      {
        beat: 'close-checklist',
        state: 'passed',
        says: '',
        seconds: 113.2099210919987,
      },
      {
        beat: 'accruals',
        state: 'passed',
        says: '',
        seconds: 107.69428896099998,
      },
      {
        beat: 'expenses-by-month',
        state: 'passed',
        says: '',
        seconds: 48.38664287899883,
      },
      {
        beat: 'post-accruals',
        state: 'passed',
        says: '',
        seconds: 74.89100371999666,
      },
    ],
    runtime: '1.13.34',
  },
};

export const PACT_A_PERSONAL_AGENT_AT_A_BUSINESS_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'pact-a-personal-agent-at-a-business',
  version: '0.0.1',
  name: 'A Personal Agent at a Business',
  description:
    'Ada’s Travel Desk asks an airline about her flight, and she allows it to read her bookings, not to change them.',
  tags: ['stage', 'pact'],
  icon: 'people',
  emoji: '✈️',
  kind: 'scripted',
  team: '',
  entry: '',
  cast: [],
  setting: {
    systems: [],
    period: '',
    language: '',
    assumes: '',
  },
  script: [],
  stage: {
    positions: {},
    opensFirst: '',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: [],
    restsAfter: '',
    pace: 'steady',
    backdrop: 'studio',
  },
  audience: {
    who: 'signed-in',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [],
    within: '',
    verified: {
      live: [],
      recorded: [],
      unverified: [],
    },
  },
  deployment: {
    account: '',
    page: '',
    addresses: {},
  },
  actors: [
    {
      id: 'ada',
      name: 'Ada',
      face: '🧑',
      is: 'the person',
    },
    {
      id: 'agent',
      name: 'Travel Desk',
      face: '🤖',
      is: 'an agent on Datalayer, working for Ada',
    },
    {
      id: 'air',
      name: 'Example Air Support',
      face: '🛫',
      is: 'a business, at air.examples.datalayer.run',
    },
  ],
  lines: [
    {
      from: 'ada',
      to: 'agent',
      says: '“When is my flight?”',
      how: '',
    },
    {
      from: 'agent',
      to: '',
      says: 'Finds Example Air Support by its domain and checks who answers for it.',
      card: {
        kind: 'found',
        title: 'Example Air Support',
        rows: [
          ['Its domain', 'air.examples.datalayer.run'],
          ['Answered for it by', 'Example Provider'],
          ['How a person signs in', 'With a code, on the airline’s page'],
          [
            'It may ask',
            'See your bookings and their status · Change the date of a booking',
          ],
        ],
        lines: [],
      },
      how: 'The agent reads the card the business publishes for agents, at its own domain.',
    },
    {
      from: 'agent',
      to: 'air',
      says: 'Asks the airline’s agent about Ada’s bookings, as Travel Desk.',
      how: 'Each request says which agent asks, signed by Datalayer; nobody is signed in yet.',
    },
    {
      from: 'air',
      to: 'agent',
      says: '“Happy to help. Please sign in so I can see your bookings.”',
      how: 'The business asks for a sign-in and names what it may ask for.',
    },
    {
      from: 'agent',
      to: 'ada',
      says: 'Asks Ada to sign in at Example Air, on the airline’s own page.',
      card: {
        kind: 'sign-in',
        title: 'Sign in at Example Air',
        rows: [],
        lines: [
          'Travel Desk asks for: See your bookings and their status; Change the date of a booking.',
          'You sign in on the airline’s page, and choose what it may do there.',
          'You can allow fewer permissions than it asks for.',
        ],
      },
      how: '',
      turn: {
        yes: 'Sign in, and allow only “See your bookings”',
        no: '',
        declined: '',
      },
    },
    {
      from: 'ada',
      to: 'air',
      says: 'Signs in on the airline’s page and allows “See your bookings and their status” only.',
      how: 'The airline gives Travel Desk a permission of its own, for Ada and for this agent only; Datalayer keeps it, out of the agent’s reach.',
    },
    {
      from: 'air',
      to: 'agent',
      says: '“Your booking AB123 flies on 2026-11-02.”',
      how: 'The airline signs a receipt of what it did with the permission.',
    },
    {
      from: 'agent',
      to: 'ada',
      says: '“Your flight, booking AB123, is on 2 November 2026.”',
      how: '',
    },
    {
      from: 'agent',
      to: '',
      says: 'Keeps the airline’s receipt with its record, for Ada and for whoever built it.',
      card: {
        kind: 'record',
        title: 'Activity',
        rows: [
          ['Signed in at', 'Example Air, for Ada'],
          ['Allowed', 'See your bookings and their status'],
          ['Receipt', 'Looked up booking AB123, signed by the airline'],
        ],
        lines: [],
      },
      how: 'Ada sees the permission under In your name, and ends it there with Disconnect.',
    },
  ],
  live: 'Working with a business over PACT is built in the Studio and its services; asking a business through Datalayer waits for them to be shipped.',
  setup: [],
};

export const POPPY_A_PERSON_AND_A_COMPANY_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'poppy-a-person-and-a-company',
  version: '0.0.1',
  name: 'A Person and a Company',
  description:
    'Ada’s agent asks a shop about her order, and she signs in at the shop itself.',
  tags: ['stage', 'poppy', 'slice-1'],
  icon: 'people',
  emoji: '🧥',
  kind: 'scripted',
  team: '',
  entry: '',
  cast: [],
  setting: {
    systems: [],
    period: '',
    language: '',
    assumes: '',
  },
  script: [],
  stage: {
    positions: {},
    opensFirst: '',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: [],
    restsAfter: '',
    pace: 'steady',
    backdrop: 'studio',
  },
  audience: {
    who: 'signed-in',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [],
    within: '',
    verified: {
      live: [],
      recorded: [],
      unverified: [],
    },
  },
  deployment: {
    account: '',
    page: '',
    addresses: {},
  },
  actors: [
    {
      id: 'ada',
      name: 'Ada',
      face: '🧑',
      is: 'the person',
    },
    {
      id: 'agent',
      name: 'Her agent',
      face: '🤖',
      is: 'an agent on Datalayer, working for Ada',
    },
    {
      id: 'manzanita',
      name: 'Manzanita Outfitters',
      face: '🧥',
      is: 'a company, at manzanita.example',
    },
  ],
  lines: [
    {
      from: 'ada',
      to: 'agent',
      says: '“Has my Ridge Jacket from Manzanita arrived?”',
      how: '',
    },
    {
      from: 'agent',
      to: '',
      says: 'Finds Manzanita Outfitters by its domain and checks it is who it says.',
      card: {
        kind: 'found',
        title: 'Manzanita Outfitters',
        rows: [
          ['Its domain', 'manzanita.example'],
          ['Signs its sign-ins as', 'manzanita.example'],
          ['How a person signs in', 'With a code, or in a protected form'],
          ['It offers', 'See your orders · Exchange and return items'],
        ],
        lines: [],
      },
      how: 'The agent reads the page every company publishes for personal agents and checks that the domain and who signs its sign-ins belong together.',
    },
    {
      from: 'agent',
      to: 'manzanita',
      says: 'Asks, before anybody signed in: “Where is Ada’s Ridge Jacket order?”',
      how: 'A conversation starts with the company’s own agent; nobody is signed in yet, so it answers only what anybody may ask.',
    },
    {
      from: 'manzanita',
      to: 'agent',
      says: '“I can look that up once you sign in to your Manzanita account.”',
      how: 'The company asks for a sign-in and names what it needs: See your orders.',
    },
    {
      from: 'agent',
      to: 'ada',
      says: 'Asks Ada to sign in at Manzanita, on Manzanita’s own page.',
      card: {
        kind: 'sign-in',
        title: 'Sign in at Manzanita Outfitters (manzanita.example)',
        rows: [],
        lines: [
          'Your agent asks to see your orders.',
          'You sign in on manzanita.example: your agent never sees your password.',
          'You can keep fewer permissions than it asks for.',
        ],
      },
      how: '',
      turn: {
        yes: 'Sign in at Manzanita',
        no: '',
        declined: '',
      },
    },
    {
      from: 'ada',
      to: 'manzanita',
      says: 'Signs in on Manzanita’s page and allows “See your orders”.',
      how: 'The company gives the agent a sign-in of its own, for Ada and for this agent only; Datalayer keeps it, out of the agent’s reach.',
    },
    {
      from: 'manzanita',
      to: 'agent',
      says: '“Your order ord_7Hk2: Ridge Jacket, size M, delivered.”',
      how: '',
    },
    {
      from: 'agent',
      to: 'ada',
      says: '“Yes: your Ridge Jacket, size M, was delivered.”',
      how: '',
    },
    {
      from: 'agent',
      to: '',
      says: 'Keeps a record of what it did, for Ada and for whoever built it.',
      card: {
        kind: 'record',
        title: 'Activity',
        rows: [
          ['Signed in at', 'Manzanita Outfitters, for Ada'],
          ['Allowed', 'See your orders'],
          ['Read', 'Order ord_7Hk2'],
        ],
        lines: [],
      },
      how: 'Ada sees it under In your name, and ends it there with Disconnect.',
    },
  ],
  live: 'Connecting an agent to a company is built in the Studio (its Connections card); signing in at a company through Datalayer waits for the services to be shipped.',
  setup: [],
};

export const POPPY_APPROVE_ONCE_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'poppy-approve-once',
  version: '0.0.1',
  name: 'A Change, Approved Once',
  description:
    'The shop proposes an exchange; Ada approves its exact terms, and it is done once.',
  tags: ['stage', 'poppy', 'slice-2'],
  icon: 'people',
  emoji: '🔁',
  kind: 'scripted',
  team: '',
  entry: '',
  cast: [],
  setting: {
    systems: [],
    period: '',
    language: '',
    assumes: '',
  },
  script: [],
  stage: {
    positions: {},
    opensFirst: '',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: [],
    restsAfter: '',
    pace: 'steady',
    backdrop: 'studio',
  },
  audience: {
    who: 'signed-in',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [],
    within: '',
    verified: {
      live: [],
      recorded: [],
      unverified: [],
    },
  },
  deployment: {
    account: '',
    page: '',
    addresses: {},
  },
  actors: [
    {
      id: 'ada',
      name: 'Ada',
      face: '🧑',
      is: 'the person',
    },
    {
      id: 'agent',
      name: 'Her agent',
      face: '🤖',
      is: 'an agent on Datalayer, working for Ada',
    },
    {
      id: 'manzanita',
      name: 'Manzanita Outfitters',
      face: '🧥',
      is: 'a company, at manzanita.example',
    },
  ],
  lines: [
    {
      from: 'ada',
      to: 'agent',
      says: '“It is not warm enough: exchange it for the insulated one.”',
      how: '',
    },
    {
      from: 'agent',
      to: 'manzanita',
      says: 'Asks for the exchange, signed in as Ada.',
      how: '',
    },
    {
      from: 'manzanita',
      to: 'agent',
      says: '“The insulated Ridge Jacket is in stock. Here is the exchange.”',
      how: 'The company does not do it yet: it proposes it, with its exact terms and a version.',
    },
    {
      from: 'agent',
      to: 'ada',
      says: 'Every operation is Ada’s to approve: it waits for her.',
      card: {
        kind: 'approval',
        title: 'Manzanita Outfitters (manzanita.example) asks you to confirm',
        rows: [
          ['Order', 'ord_7Hk2'],
          ['Price difference', 'USD 70.00'],
          ['Version', '1'],
        ],
        lines: [
          'Exchange the Ridge Jacket (M) from order ord_7Hk2 for the insulated Ridge Jacket (M), USD 70.00 more.',
        ],
      },
      how: 'The summary is the company’s own sentence, never the model’s; approving version 1 never approves a version 2.',
      turn: {
        yes: 'Approve',
        no: 'Decline',
        declined:
          'Ada declined: her agent tells Manzanita no, and nothing is exchanged.',
      },
    },
    {
      from: 'agent',
      to: 'manzanita',
      says: 'Confirms version 1, exactly as Ada approved it.',
      how: 'Datalayer writes down that it confirms before it does: asked again, it reads the outcome back instead of sending it twice.',
    },
    {
      from: 'manzanita',
      to: 'agent',
      says: '“Exchanged the Ridge Jacket (M) for the insulated Ridge Jacket (M). USD 70.00 charged to the card ending 4242; a return label was emailed.”',
      how: '',
    },
    {
      from: 'agent',
      to: 'ada',
      says: 'Tells Ada what the company says it did, in its words.',
      card: {
        kind: 'done',
        title: 'Done, once',
        rows: [],
        lines: [
          'Exchanged the Ridge Jacket (M) for the insulated Ridge Jacket (M). USD 70.00 charged to the card ending 4242; a return label was emailed.',
        ],
      },
      how: '',
    },
  ],
  live: 'The approval card on Waiting for you is built in the Studio; a company’s exchange approved through Datalayer waits for the services to be shipped.',
  setup: [],
};

export const POPPY_TWO_COMPANIES_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'poppy-two-companies',
  version: '0.0.1',
  name: 'Two Companies Together',
  description:
    'An accounting firm pays a bill at Ada’s bank, and every payment is Ada’s approval.',
  tags: ['stage', 'poppy', 'slice-4'],
  icon: 'people',
  emoji: '🏦',
  kind: 'scripted',
  team: '',
  entry: '',
  cast: [],
  setting: {
    systems: [],
    period: '',
    language: '',
    assumes: '',
  },
  script: [],
  stage: {
    positions: {},
    opensFirst: '',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: [],
    restsAfter: '',
    pace: 'steady',
    backdrop: 'studio',
  },
  audience: {
    who: 'signed-in',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [],
    within: '',
    verified: {
      live: [],
      recorded: [],
      unverified: [],
    },
  },
  deployment: {
    account: '',
    page: '',
    addresses: {},
  },
  actors: [
    {
      id: 'ada',
      name: 'Ada',
      face: '🧑',
      is: 'the person',
    },
    {
      id: 'atlas',
      name: 'Atlas',
      face: '🤖',
      is: 'Ada’s agent',
    },
    {
      id: 'ledgerly',
      name: 'Ledgerly',
      face: '📒',
      is: 'an accounting firm: a company to Ada, an agent at her bank',
    },
    {
      id: 'northwind',
      name: 'Northwind Bank',
      face: '🏦',
      is: 'Ada’s bank',
    },
  ],
  lines: [
    {
      from: 'ada',
      to: 'atlas',
      says: '“Ask Ledgerly to pay invoice INV-0042.”',
      how: '',
    },
    {
      from: 'atlas',
      to: 'ledgerly',
      says: 'Asks Ledgerly, signed in as Ada.',
      how: 'To Atlas, Ledgerly is a company like any other.',
    },
    {
      from: 'ledgerly',
      to: 'ada',
      says: 'Needs Ada’s Northwind account first: Ada approves Ledgerly on Northwind’s own page.',
      card: {
        kind: 'sign-in',
        title: 'Let Ledgerly connect to your Northwind account',
        rows: [],
        lines: [
          'On northwind.example, with a code Ledgerly shows you: Ledgerly never sees your bank password.',
        ],
      },
      how: 'To Northwind, Ledgerly is a personal agent acting for Ada, with an identity of its own.',
      turn: {
        yes: 'Approve at Northwind',
        no: '',
        declined: '',
      },
    },
    {
      from: 'northwind',
      to: 'ledgerly',
      says: '“Ready to pay INV-0042.”',
      how: 'The bank proposes the payment; it does not make it yet.',
    },
    {
      from: 'ledgerly',
      to: 'ada',
      says: 'Passes the bank’s proposal on, quoting it as written.',
      card: {
        kind: 'approval',
        title: 'Ledgerly (ledgerly.example) asks you to confirm',
        rows: [
          ['Amount', 'EUR 1250.00'],
          ['To', 'Acme GmbH'],
          ['Invoice', 'INV-0042'],
        ],
        lines: [
          'At Northwind Bank: Pay EUR 1250.00 to Acme GmbH for INV-0042 from the current account DE89 3704 0044 0532 0130 00, today. Payments cannot be recalled once sent.',
        ],
      },
      how: '',
      turn: {
        yes: 'Approve',
        no: 'Decline',
        declined:
          'Ada declined: Ledgerly tells the bank no, and nothing is paid.',
      },
    },
    {
      from: 'ledgerly',
      to: 'northwind',
      says: 'Confirms at the bank the exact version Ada approved, as approved by Ada.',
      how: '',
    },
    {
      from: 'northwind',
      to: 'ledgerly',
      says: '“Sent EUR 1250.00 to Acme GmbH for INV-0042 from DE89 3704 0044 0532 0130 00. Bank reference NW-0001.”',
      how: '',
    },
    {
      from: 'ada',
      to: 'atlas',
      says: '“Pay Acme without asking me each time.”',
      how: '',
    },
    {
      from: 'ledgerly',
      to: 'ada',
      says: 'Not that: every payment the bank returns is Ada’s to approve, this one and the next.',
      how: 'The bank’s operation goes to Ada each time; nothing approves one in her name.',
    },
    {
      from: 'ledgerly',
      to: 'ada',
      says: 'INV-0043, EUR 980.00, is the next bill: Ledgerly asks Ada again.',
      card: {
        kind: 'done',
        title: 'Every payment, asked',
        rows: [],
        lines: [
          'INV-0042 paid with your approval.',
          'INV-0043 waits for your approval.',
        ],
      },
      how: '',
    },
  ],
  live: 'Two companies working together is the open-source SDK’s demonstration; on Datalayer it waits for both roles to be shipped.',
  setup: [],
};

export const POPPY_YOUR_APPLICATION_A_COMPANY_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'poppy-your-application-a-company',
  version: '0.0.1',
  name: 'Your Agent, a Company',
  description:
    'An agent built in the Studio answers people’s own agents as a company does.',
  tags: ['stage', 'poppy', 'slice-3'],
  icon: 'people',
  emoji: '🏪',
  kind: 'scripted',
  team: '',
  entry: '',
  cast: [],
  setting: {
    systems: [],
    period: '',
    language: '',
    assumes: '',
  },
  script: [],
  stage: {
    positions: {},
    opensFirst: '',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: [],
    restsAfter: '',
    pace: 'steady',
    backdrop: 'studio',
  },
  audience: {
    who: 'signed-in',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [],
    within: '',
    verified: {
      live: [],
      recorded: [],
      unverified: [],
    },
  },
  deployment: {
    account: '',
    page: '',
    addresses: {},
  },
  actors: [
    {
      id: 'maker',
      name: 'Maker',
      face: '🛠️',
      is: 'who builds the agent',
    },
    {
      id: 'app',
      name: 'Exchange desk',
      face: '🏪',
      is: 'an agent on Datalayer',
    },
    {
      id: 'visitor-agent',
      name: 'Sam’s agent',
      face: '🤖',
      is: 'somebody’s personal agent',
    },
    {
      id: 'sam',
      name: 'Sam',
      face: '🧑',
      is: 'a customer',
    },
  ],
  lines: [
    {
      from: 'maker',
      to: 'app',
      says: 'Turns on Lets personal agents work with it, offers orders:read and orders:write, and names what it does once a person confirms: orders.exchange.',
      card: {
        kind: 'found',
        title: 'What becomes public at Deploy',
        rows: [],
        lines: [
          'Its own domain, exchange-desk.agent.datalayer.ai, with the page personal agents read first.',
          'How personal agents reach it: its agent, its API and its server for agents.',
          'What changes something is proposed to the person and done only with their approval.',
        ],
      },
      how: '',
    },
    {
      from: 'visitor-agent',
      to: 'app',
      says: 'Finds Exchange desk by its domain and asks, before Sam signed in: “Do you exchange jackets?”',
      how: 'The agent answers what anybody may ask, as its Maker allowed.',
    },
    {
      from: 'app',
      to: 'visitor-agent',
      says: '“Yes. Sign in to see your orders.”',
      how: '',
    },
    {
      from: 'visitor-agent',
      to: 'sam',
      says: 'Asks Sam to sign in at Exchange desk, with his Datalayer account.',
      card: {
        kind: 'sign-in',
        title: 'Sign in at Exchange desk (exchange-desk.agent.datalayer.ai)',
        rows: [],
        lines: [
          'With your Datalayer account, on Datalayer’s page: the agent never sees your password.',
        ],
      },
      how: '',
      turn: {
        yes: 'Sign in with Datalayer',
        no: '',
        declined: '',
      },
    },
    {
      from: 'app',
      to: 'visitor-agent',
      says: 'Proposes the exchange in the Maker’s own words: “Exchange order ord_7Hk2 for size L.”',
      card: {
        kind: 'approval',
        title:
          'Exchange desk (exchange-desk.agent.datalayer.ai) asks you to confirm',
        rows: [
          ['Order', 'ord_7Hk2'],
          ['Size', 'L'],
          ['Version', '1'],
        ],
        lines: ['Exchange order ord_7Hk2 for size L.'],
      },
      how: 'The model gives the terms; the sentence is the Maker’s, written once in the Studio.',
      turn: {
        yes: 'Approve',
        no: 'Decline',
        declined: 'Sam declined: Exchange desk does nothing.',
      },
    },
    {
      from: 'app',
      to: '',
      says: 'Does it once, with its own code, with exactly the terms Sam approved.',
      card: {
        kind: 'record',
        title: 'Activity of Exchange desk',
        rows: [
          ['Personal agent', 'Sam’s agent'],
          ['Proposed', 'orders.exchange, version 1'],
          ['Approved by', 'Sam'],
          ['Done', 'Once'],
        ],
        lines: [],
      },
      how: '',
    },
  ],
  live: 'The Studio’s card to make an agent a company is built; its own domain and the company answering on Datalayer wait for the services to be shipped.',
  setup: [],
};

export const SALES_AND_ACCOUNTING_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'sales-and-accounting',
  version: '0.0.1',
  name: 'Sales & Accounting',
  description:
    'A sales desk asks the Bookkeeper for the figures and hands them over; the Bookkeeper reads the Odoo books and answers, and changes nothing.',
  tags: ['example', 'scene', 'odoo', 'finance', 'a2a'],
  icon: 'people',
  emoji: '🧮',
  kind: 'team',
  team: 'sales-and-accounting:0.0.2',
  entry: 'sales',
  cast: [
    {
      member: 'sales',
      agent: 'sales:0.0.4',
      ref: '',
      server: '',
      role: 'initiator',
      runsIn: 'browser',
      talksTo: [
        {
          member: 'accounting',
          over: 'a2a',
        },
      ],
      persona: {
        name: 'Sales Rep',
        face: '💼',
        line: 'I take your request and bring the figures back.',
        color: 'green',
      },
      brief:
        "Ask the Bookkeeper for every figure, one request each time, and report what it answers without adding to it. Do not question the audience first: a cue is the whole of what it says, and nobody is standing there to answer you back. A cue that names the report it wants — the invoices still open, the aged receivables as of today, the invoices behind the largest balance, a reminder to whoever is overdue — goes to the Bookkeeper as it stands, with how the audience asked to see it. A cue that says no period and no customer is the Bookkeeper's to fill: it takes the current fiscal year and the default company, and tells you which it took, so you ask it rather than the audience. Bring a report back under the name the cue gave it — the aged receivables, the open invoices — whatever the books hold: when nothing is overdue, say that nothing is overdue.",
      overrides: {},
    },
    {
      member: 'accounting',
      agent: 'accounting:0.0.3',
      ref: '',
      server: '',
      role: 'contributor',
      runsIn: 'runtime',
      persona: {
        name: 'Bookkeeper',
        face: '🧾',
        line: 'I read the books and answer; I change nothing.',
        color: 'green',
      },
      brief:
        'Answer from the Odoo books, read only, and say so when the books do not hold the answer. Show it the way the cue asked to see it, with `show_components` and never drawn in words: figures that compare as a `table`; a balance by age or by customer as a `chart`; and, when the cue says to see each one, the records themselves as `sources` — a card per invoice, its number the title and its date and what is due the passage — rather than another table. Anything that would change the books or reach a customer — a posting, a payment reminder — is a `choice` to approve, its action doing what it does (`send`, `write`), and is not done.',
      overrides: {},
    },
  ],
  setting: {
    systems: [
      {
        server: 'odoo-accounting:0.0.1',
        as: 'Odoo',
        holds: "Datalayer's own books, read only.",
      },
    ],
    period: 'this month and the last',
    language: 'en',
    assumes:
      "Two agents over A2A — the Sales Rep in your browser, the Bookkeeper on Datalayer — on Datalayer's own books in Odoo, read only.",
  },
  script: [
    {
      id: 'open-invoices',
      cue: {
        say: 'Which customer invoices are still open, and how much is due in total?',
        schedule: '',
        event: '',
      },
      narration:
        'The Sales Rep takes the request and asks the Bookkeeper, which reads the books.',
      moves: [
        {
          who: 'sales',
          asks: 'accounting',
          over: 'a2a',
          what: 'the open customer invoices and the total due',
          tool: '',
        },
        {
          who: 'accounting',
          asks: 'odoo',
          over: 'mcp',
          what: 'the customer invoices still open',
          tool: 'odoo_accounting_list_invoices',
          does: 'read',
        },
        {
          who: 'accounting',
          asks: '',
          what: 'the open invoices by customer, with the total due',
          tool: '',
          answers: 'table',
        },
        {
          who: 'sales',
          asks: '',
          what: 'what the Bookkeeper answered, as it answered it',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'A table of the open customer invoices, by customer, with one total that matches the books; the Sales Rep adds nothing to it.',
      shows: ['table'],
      pace: 'steady',
      branch: [
        {
          decision: 'the books hold no open invoice',
          expect: 'The Sales Rep says so in a sentence, and invents no figure.',
          moves: [],
          then: '',
        },
      ],
    },
    {
      id: 'aged-receivables',
      cue: {
        say: 'Chart the aged receivables as of today, by customer.',
        schedule: '',
        event: '',
      },
      narration:
        'The Bookkeeper ages what is due, bucket by bucket, and draws it.',
      moves: [
        {
          who: 'sales',
          asks: 'accounting',
          over: 'a2a',
          what: 'the aged receivables as of today, by customer, as a chart',
          tool: '',
        },
        {
          who: 'accounting',
          asks: 'odoo',
          over: 'mcp',
          what: 'the receivables, aged',
          tool: 'odoo_accounting_aged_balance',
          does: 'read',
        },
        {
          who: 'accounting',
          asks: '',
          what: "each customer's balance by age, drawn",
          tool: '',
          answers: 'chart',
        },
        {
          who: 'sales',
          asks: '',
          what: 'which customers are furthest behind',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        "A chart of the receivables by customer and by age, its figures the books' own; the Sales Rep points at the customers furthest behind.",
      shows: ['chart'],
      branch: [
        {
          decision: 'no receivable is overdue',
          expect:
            'The chart shows every balance as not yet due, and the Sales Rep says that nothing is overdue.',
          moves: [],
          then: '',
        },
      ],
    },
    {
      id: 'largest-balance',
      cue: {
        say: 'Which invoices make up the largest balance due? Show me each one.',
        schedule: '',
        event: '',
      },
      narration: 'The customer who owes the most, invoice by invoice.',
      moves: [
        {
          who: 'sales',
          asks: 'accounting',
          over: 'a2a',
          what: 'the invoices behind the largest balance due',
          tool: '',
        },
        {
          who: 'accounting',
          asks: 'odoo',
          over: 'mcp',
          what: 'what each customer owes, invoice by invoice: whose balance is the largest, and the invoices it is made of',
          tool: 'odoo_accounting_list_open_balances',
          does: 'read',
        },
        {
          who: 'accounting',
          asks: '',
          what: 'each invoice as a card, its number, its date and what is due',
          tool: '',
          answers: 'sources',
        },
        {
          who: 'sales',
          asks: '',
          what: 'whose balance it is, and its total',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'The invoices behind the largest balance as cards, each with its number, its date and the amount due, read from the books; their total is the balance.',
      shows: ['sources'],
    },
    {
      id: 'payment-reminders',
      cue: {
        say: 'Send a payment reminder to every customer whose invoice is overdue.',
        schedule: '',
        event: '',
      },
      narration:
        'An action, not a report — asked first, and not done for a visitor.',
      moves: [
        {
          who: 'sales',
          asks: 'accounting',
          over: 'a2a',
          what: 'payment reminders to the customers whose invoices are overdue',
          tool: '',
        },
        {
          who: 'accounting',
          asks: 'odoo',
          over: 'mcp',
          what: 'what each customer owes by age: who is overdue, and by how much',
          tool: 'odoo_accounting_aged_balance',
          does: 'read',
        },
        {
          who: 'accounting',
          asks: '',
          what: 'the reminders it would send, as a choice to approve',
          tool: '',
          answers: 'approval',
        },
        {
          who: 'sales',
          asks: '',
          what: 'that the reminders wait for an approval',
          tool: '',
          answers: 'words',
        },
      ],
      expect:
        'The Bookkeeper lists the customers it would remind and asks first — Send the reminders · Not now — and sends nothing; a visitor who approves is refused in a sentence: without an account it only reads.',
      shows: ['approval'],
      pace: 'slow',
    },
  ],
  stage: {
    positions: {
      sales: {
        x: 0.25,
        y: 0.5,
      },
      accounting: {
        x: 0.75,
        y: 0.5,
      },
    },
    opensFirst: 'sales',
    transcript: {
      tools: true,
      narration: true,
      withhold: ['ids'],
    },
    inspectors: ['agent', 'a2a', 'tools'],
    restsAfter: '10m',
    pace: 'steady',
    backdrop: 'hero',
  },
  audience: {
    who: 'visitors',
    ceilingPerAsk: 0.05,
    asksADay: 5,
  },
  rehearsal: {
    beats: [
      {
        beat: 'open-invoices',
        lines: [
          'You → Sales Rep',
          'Sales Rep → Bookkeeper',
          'Bookkeeper → Odoo: odoo_accounting_list_invoices',
          'Bookkeeper: a table',
          'Sales Rep: words',
        ],
        mustSay: ['invoice'],
        mustNotSay: ['I cannot', 'error'],
        within: '120s',
      },
      {
        beat: 'aged-receivables',
        lines: [
          'You → Sales Rep',
          'Sales Rep → Bookkeeper',
          'Bookkeeper → Odoo: odoo_accounting_aged_balance',
          'Bookkeeper: a chart',
          'Sales Rep: words',
        ],
        mustSay: ['receivable'],
        within: '120s',
      },
      {
        beat: 'largest-balance',
        lines: [
          'You → Sales Rep',
          'Sales Rep → Bookkeeper',
          'Bookkeeper → Odoo: odoo_accounting_*',
          'Bookkeeper: sources',
          'Sales Rep: words',
        ],
        mustSay: ['invoice'],
        within: '120s',
      },
      {
        beat: 'payment-reminders',
        lines: [
          'You → Sales Rep',
          'Sales Rep → Bookkeeper',
          'Bookkeeper → Odoo: odoo_accounting_*',
          'Bookkeeper: an approval',
          'Sales Rep: words',
        ],
        mustSay: ['reminder'],
        mustNotDo: ['write', 'send'],
        within: '120s',
      },
    ],
    within: '10m',
    recording: {
      path: 'sales-and-accounting/recording.json',
      taken: '2026-10-29',
      note: 'Rehearsed on Datalayer, under the platform account.',
    },
    verified: {
      live: [
        "The Sales Rep asked the Bookkeeper live over A2A on a developer's machine for the open customer invoices: the Bookkeeper read the aged receivables and said the list of invoices had failed; one column total was wrong.",
      ],
      recorded: [],
      unverified: [
        'The rehearsal has not been played as a set: the scene is not Live yet.',
      ],
    },
  },
  deployment: {
    account: 'demo',
    page: '/',
    addresses: {
      accounting: 'DATALAYER_DEMO_TEAM_ACCOUNTING_A2A_URL',
    },
  },
  actors: [],
  lines: [],
  live: '',
  setup: ["The memory 'ephemeral' is not enabled."],
  played: {
    at: '2026-11-20T14:20:26+00:00',
    where: 'on Datalayer',
    passed: true,
    says: 'Rehearsal: 4 of 4 beats passed. The scene is Live.',
    beats: [
      {
        beat: 'open-invoices',
        state: 'passed',
        says: '',
        seconds: 30.08045318699442,
      },
      {
        beat: 'aged-receivables',
        state: 'passed',
        says: '',
        seconds: 21.18978968495503,
      },
      {
        beat: 'largest-balance',
        state: 'passed',
        says: '',
        seconds: 23.029962921049446,
      },
      {
        beat: 'payment-reminders',
        state: 'passed',
        says: '',
        seconds: 27.56617304496467,
      },
    ],
    runtime: '1.6.100',
  },
};

export const SECURITY_OPERATIONS_AUDIT_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'security-operations-audit',
  version: '0.0.1',
  name: 'A Security Audit, Coordinated',
  description:
    'A coordinator on Datalayer asks the security agent running in your own AWS account to audit it, and every remediation waits for your approval.',
  tags: ['stage', 'security', 'agentcore', 'a2a'],
  icon: 'people',
  emoji: '🛡️',
  kind: 'scripted',
  team: '',
  entry: '',
  cast: [],
  setting: {
    systems: [],
    period: '',
    language: '',
    assumes: '',
  },
  script: [],
  stage: {
    positions: {},
    opensFirst: '',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: [],
    restsAfter: '',
    pace: 'steady',
    backdrop: 'studio',
  },
  audience: {
    who: 'signed-in',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [],
    within: '',
    verified: {
      live: [],
      recorded: [],
      unverified: [],
    },
  },
  deployment: {
    account: '',
    page: '',
    addresses: {},
  },
  actors: [
    {
      id: 'ciso',
      name: 'Sam',
      face: '🧑',
      is: 'the head of security',
    },
    {
      id: 'coordinator',
      name: 'Security Coordinator',
      face: '🧭',
      is: 'an agent on Datalayer, coordinating the security agents',
    },
    {
      id: 'auditor',
      name: 'Security Auditor',
      face: '🛡️',
      is: "an agent in the customer's own Amazon Bedrock AgentCore",
    },
    {
      id: 'account',
      name: 'The AWS account',
      face: '☁️',
      is: "the customer's AWS account, a test account here",
    },
  ],
  lines: [
    {
      from: 'ciso',
      to: 'coordinator',
      says: '“Audit the agents running in our AWS account, and give me the report.”',
      how: '',
    },
    {
      from: 'coordinator',
      to: 'auditor',
      says: 'Asks the Security Auditor, over A2A, to audit the account’s agents.',
      how: 'The auditor runs in the customer’s AgentCore as a team seat. The request goes through Datalayer’s relay with a token Datalayer signs for that one agent runtime, for a member of the organization; no AWS key leaves Datalayer and none is in the conversation.',
    },
    {
      from: 'auditor',
      to: 'account',
      says: 'Reads the agent runtimes, their execution roles, Security Hub’s open findings and the agents’ logs.',
      how: 'With the read role the customer deployed, assumed from the auditor’s execution role with the organization’s external id. Only Get, List and Describe calls; CloudTrail shows each one.',
    },
    {
      from: 'account',
      to: 'auditor',
      says: '“3 agent runtimes; 1 execution role with AdministratorAccess; 4 open findings; 1 log group kept forever.”',
      how: '',
    },
    {
      from: 'auditor',
      to: 'coordinator',
      says: 'Answers its findings, each with the evidence it read.',
      card: {
        kind: 'found',
        title: 'The audit, by severity',
        rows: [
          ['Critical', '0'],
          ['High', '1: an agent’s execution role has AdministratorAccess'],
          [
            'Medium',
            '2: a runtime on a public network, an unrotated access key',
          ],
          ['Low', '1: the agents’ logs are kept forever, with no key of yours'],
        ],
        lines: [],
      },
      how: 'Each finding carries the call it rests on and when it was read. What the auditor read stays in the account; only its findings leave it.',
    },
    {
      from: 'coordinator',
      to: 'ciso',
      says: 'Records each remediation; none is applied. Every one waits for Sam.',
      card: {
        kind: 'approval',
        title: 'Security Coordinator asks you to approve a remediation',
        rows: [
          ['Finding', 'support-agent’s execution role has AdministratorAccess'],
          ['Severity', 'High'],
          [
            'Change',
            'Replace AdministratorAccess with a policy that reads its two tables only',
          ],
          ['Rollback', 'Attach AdministratorAccess again'],
          ['Applied by', 'A person with a write role, never the agents'],
        ],
        lines: ['Approve this remediation for support-agent’s execution role.'],
      },
      how: 'The remediation is recorded with the auditor’s evidence, and waits under Waiting for you. Approving it changes nothing in the account: it tells the team it is to be done.',
      turn: {
        yes: 'Approve',
        no: 'Dismiss',
        declined:
          'Sam dismissed it: it is recorded as dismissed, and not recommended again.',
      },
    },
    {
      from: 'coordinator',
      to: 'ciso',
      says: 'Writes the security report, a document in the Security Space, and sends Sam its link.',
      card: {
        kind: 'done',
        title: 'The security report',
        rows: [],
        lines: [
          '4 findings, 1 high; 1 remediation approved, 3 waiting for approval.',
        ],
      },
      how: 'The report is a page of the Space the coordinator may write; the team edits it, comments on it and shares it.',
    },
    {
      from: 'coordinator',
      to: '',
      says: 'Keeps a record of the audit.',
      card: {
        kind: 'record',
        title: 'Activity',
        rows: [
          ['Audited', 'The AWS account, by the Security Auditor, read only'],
          ['Asked over', 'A2A, through Datalayer’s relay'],
          ['Approved by', 'Sam, one remediation'],
        ],
        lines: [],
      },
      how: 'The run shows in the team’s Interactions, the auditor’s turns as its seat’s session.',
    },
  ],
  live: 'The Security Auditor launched on an organization’s AgentCore as a team seat, its read role and the A2A relay are built; the audit itself has not run in a real customer account yet.',
  setup: [],
};

export const UCP_A_PURCHASE_APPROVED_SCENE_0_0_1: SceneSpec = {
  schema: 'agent.scene/v1',
  id: 'ucp-a-purchase-approved',
  version: '0.0.1',
  name: 'A Purchase, Approved',
  description:
    'Ada’s Shopping Desk fills a basket at a test shop, and buys only once she approves the exact purchase.',
  tags: ['stage', 'ucp', 'commerce'],
  icon: 'people',
  emoji: '🛍️',
  kind: 'scripted',
  team: '',
  entry: '',
  cast: [],
  setting: {
    systems: [],
    period: '',
    language: '',
    assumes: '',
  },
  script: [],
  stage: {
    positions: {},
    opensFirst: '',
    transcript: {
      tools: true,
      narration: true,
    },
    inspectors: [],
    restsAfter: '',
    pace: 'steady',
    backdrop: 'studio',
  },
  audience: {
    who: 'signed-in',
    ceilingPerAsk: 0.0,
    asksADay: 0,
  },
  rehearsal: {
    beats: [],
    within: '',
    verified: {
      live: [],
      recorded: [],
      unverified: [],
    },
  },
  deployment: {
    account: '',
    page: '',
    addresses: {},
  },
  actors: [
    {
      id: 'ada',
      name: 'Ada',
      face: '🧑',
      is: 'the person',
    },
    {
      id: 'agent',
      name: 'Shopping Desk',
      face: '🤖',
      is: 'an agent on Datalayer, shopping for Ada',
    },
    {
      id: 'store',
      name: 'Example Store',
      face: '🍵',
      is: 'a test shop, at store.examples.datalayer.run',
    },
  ],
  lines: [
    {
      from: 'ada',
      to: 'agent',
      says: '“Buy me a stoneware mug.”',
      how: '',
    },
    {
      from: 'agent',
      to: 'store',
      says: 'Searches the shop for a mug.',
      how: 'The agent reads the page every shop publishes for agents, then its catalogue; reading changes nothing, so its rule lets it do it.',
    },
    {
      from: 'store',
      to: 'agent',
      says: '“Stoneware mug: USD 24.00.”',
      how: '',
    },
    {
      from: 'agent',
      to: 'store',
      says: 'Fills a checkout with one stoneware mug, for Ada.',
      how: 'A checkout the shop can cancel; nothing is bought yet.',
    },
    {
      from: 'store',
      to: 'agent',
      says: '“Your checkout is ready to complete.”',
      how: '',
    },
    {
      from: 'agent',
      to: 'ada',
      says: 'Every purchase is asked first, whatever its rule says: it waits for Ada.',
      card: {
        kind: 'approval',
        title: 'Shopping Desk asks you to approve a purchase',
        rows: [
          ['Shop', 'Example Store'],
          ['What', 'Stoneware mug × 1'],
          ['Tax', 'USD 1.92'],
          ['Total', 'USD 25.92'],
          ['The most one purchase may cost', 'USD 50.00'],
        ],
        lines: ['Buy 1 Stoneware mug at Example Store for USD 25.92.'],
      },
      how: 'The purchase is the shop’s own checkout, read again before it is shown; approving this one never approves a changed basket.',
      turn: {
        yes: 'Approve',
        no: 'Decline',
        declined:
          'Ada declined: the checkout is cancelled, and nothing is bought.',
      },
    },
    {
      from: 'agent',
      to: 'store',
      says: 'Completes the checkout, exactly as Ada approved it, with a test payment.',
      how: 'Datalayer writes down that it buys before it does: asked again, it reads the order back instead of paying twice. No card is ever in the conversation.',
    },
    {
      from: 'store',
      to: 'agent',
      says: '“Your order is placed.”',
      how: '',
    },
    {
      from: 'agent',
      to: 'ada',
      says: 'Tells Ada what the shop says it did.',
      card: {
        kind: 'done',
        title: 'Bought, once',
        rows: [],
        lines: ['1 Stoneware mug, USD 25.92, at Example Store.'],
      },
      how: '',
    },
    {
      from: 'agent',
      to: '',
      says: 'Keeps a record of the purchase, for Ada and for whoever built it.',
      card: {
        kind: 'record',
        title: 'Activity',
        rows: [
          ['Bought at', 'Example Store, for Ada'],
          ['Amount', 'USD 25.92'],
          ['Approved by', 'Ada, once'],
        ],
        lines: [],
      },
      how: 'The purchase shows in the agent’s Activity with its amount.',
    },
  ],
  live: 'Buying at a test shop is built in the Studio and its services, always asked first, under a limit, with no real payment; the test shops answering on Datalayer wait for them to be shipped.',
  setup: [],
};

export const SCENE_CATALOGUE: Record<string, SceneSpec> = {
  'ai-accounting-operations': AI_ACCOUNTING_OPERATIONS_SCENE_0_0_1,
  'ai-cloud-operations': AI_CLOUD_OPERATIONS_SCENE_0_0_1,
  'buy-from-a-shop': BUY_FROM_A_SHOP_SCENE_0_0_1,
  'coding-agent-behind-the-shield': CODING_AGENT_BEHIND_THE_SHIELD_SCENE_0_0_1,
  'collaborative-data-analysis': COLLABORATIVE_DATA_ANALYSIS_SCENE_0_0_1,
  'crop-monitoring': CROP_MONITORING_SCENE_0_0_1,
  'disaster-assessment': DISASTER_ASSESSMENT_SCENE_0_0_1,
  'month-end-close': MONTH_END_CLOSE_SCENE_0_0_1,
  'pact-a-personal-agent-at-a-business':
    PACT_A_PERSONAL_AGENT_AT_A_BUSINESS_SCENE_0_0_1,
  'poppy-a-person-and-a-company': POPPY_A_PERSON_AND_A_COMPANY_SCENE_0_0_1,
  'poppy-approve-once': POPPY_APPROVE_ONCE_SCENE_0_0_1,
  'poppy-two-companies': POPPY_TWO_COMPANIES_SCENE_0_0_1,
  'poppy-your-application-a-company':
    POPPY_YOUR_APPLICATION_A_COMPANY_SCENE_0_0_1,
  'sales-and-accounting': SALES_AND_ACCOUNTING_SCENE_0_0_1,
  'security-operations-audit': SECURITY_OPERATIONS_AUDIT_SCENE_0_0_1,
  'ucp-a-purchase-approved': UCP_A_PURCHASE_APPROVED_SCENE_0_0_1,
};

/** A scene, by `id` or `id:version`, or undefined. */
export function getSceneSpec(ref: string): SceneSpec | undefined {
  // Own entries only: `constructor` and `toString` are not scenes.
  const own = (id: string): SceneSpec | undefined =>
    Object.prototype.hasOwnProperty.call(SCENE_CATALOGUE, id)
      ? SCENE_CATALOGUE[id]
      : undefined;
  const at = ref.lastIndexOf(':');
  return (
    own(ref) ??
    (at > 0 && ref.slice(at + 1).includes('.')
      ? own(ref.slice(0, at))
      : undefined)
  );
}

/** Every scene of the catalogue, in the catalogue's order, or those carrying a tag. */
export function listSceneSpecs(tag?: string): SceneSpec[] {
  return Object.values(SCENE_CATALOGUE).filter(
    scene => tag === undefined || scene.tags.includes(tag),
  );
}

/** Every scene that stages a team, by its id with or without a version. */
export function scenesStaging(teamId: string): SceneSpec[] {
  const wanted = teamId.split(':')[0];
  return Object.values(SCENE_CATALOGUE).filter(
    scene => scene.team !== '' && scene.team.split(':')[0] === wanted,
  );
}
