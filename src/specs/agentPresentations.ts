/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agents that present themselves: each one's name, emoji, description,
 * one-line tagline and presentation (a Markdown document), by its id —
 * without the catalogue of every agent, for a page that only names them.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 *
 * @module specs/agentPresentations
 */

/** How an agent presents itself. */
export type AgentPresentation = {
  /** Its id in the catalogue. */
  id: string;
  version: string;
  name: string;
  emoji: string;
  description: string;
  /** What it does on its own, in one line. */
  tagline: string;
  /** What it is, as one Markdown document. */
  presentation: string;
};

export const AGENT_PRESENTATIONS: Record<string, AgentPresentation> = {
  accountant: {
    id: 'accountant',
    version: '0.0.1',
    name: 'Accountant',
    emoji: '🧮',
    description:
      'Work with Odoo accounting data to reconcile invoices and payments, analyze journal balances, and prepare close-ready summaries.',
    tagline: 'Matches payments, checks balances',
    presentation:
      'Work with Odoo accounting data to reconcile invoices and payments, analyze\njournal balances, and prepare close-ready summaries.\n\n- Reads your Odoo books: invoices, payments, journals and ledgers\n- Lists unpaid invoices and the customers behind them\n- Matches payments against open invoices and flags what does not reconcile\n- Prepares a close summary with the balances that moved\n- Changes nothing in the books without a person\n\n[Watch it in the Sales and Accounting Stage](/stages?stage=sales-and-accounting)',
  },
  'accountant-demo': {
    id: 'accountant-demo',
    version: '0.0.13',
    name: 'Accountant Demo',
    emoji: '🧮',
    description:
      "The demo of the Accountant, open to visitors without an account: answers questions on a set of books, such as open invoices, aged receivables, payments to match or a trial balance: a demo that reads Datalayer's demo Odoo books and changes nothing.",
    tagline: 'Matches payments, checks balances',
    presentation:
      "Work with Odoo accounting data to reconcile invoices and payments, analyze\njournal balances, and prepare close-ready summaries.\n\n- Reads your Odoo books: invoices, payments, journals and ledgers\n- Lists unpaid invoices and the customers behind them\n- Matches payments against open invoices and flags what does not reconcile\n- Prepares a close summary with the balances that moved\n- Changes nothing in the books without a person\n\n*Try it here: it reads Datalayer's demo Odoo books and changes nothing.*\n\n**[Start building](/signin)**\n[Watch it in the Sales and Accounting Stage](/stages?stage=sales-and-accounting)",
  },
  accounting: {
    id: 'accounting',
    version: '0.0.3',
    name: 'Bookkeeper',
    emoji: '🧾',
    description:
      "Answers requests for financial reports, such as open invoices, aged balances, a trial balance or a customer's ledger, from the Odoo books, which it only reads.",
    tagline: 'Matches payments, checks balances',
    presentation:
      'Work with Odoo accounting data to reconcile invoices and payments, analyze\njournal balances, and prepare close-ready summaries.\n\n- Reads your Odoo books: invoices, payments, journals and ledgers\n- Lists unpaid invoices and the customers behind them\n- Matches payments against open invoices and flags what does not reconcile\n- Prepares a close summary with the balances that moved\n- Changes nothing in the books without a person\n\n[Watch it in the Sales and Accounting Stage](/stages?stage=sales-and-accounting)',
  },
  'belgian-federal': {
    id: 'belgian-federal',
    version: '0.0.1',
    name: 'Belgian Federal Assistant',
    emoji: '🇧🇪',
    description:
      "Your guide to Belgium's federal services: checks a company and its VAT number, finds official addresses, Statbel's figures and open datasets, follows transport now, and checks your VAT return, listings and AC4 declarations before you file them. It files nothing.",
    tagline: 'Companies, tax checks, open data and transport in Belgium',
    presentation:
      "Your guide to Belgium's federal services: checks a company and its VAT\nnumber, finds official addresses, Statbel's figures and open datasets,\nfollows transport now, and checks your VAT return, listings and AC4\ndeclarations before you file them. It files nothing.\n\n- Checks a VAT number in the EU's VIES, with the registered name and address\n- Finds official addresses (BeST), Statbel's statistics and datasets on data.gov.be, and previews their files\n- Follows train, bus and tram disruptions, road events, shared bikes and car parks now\n- Checks a VAT return, a customer listing, a special declaration or an AC4 excise declaration against FPS Finance's published schemas\n- Proposes the organization with a valid enterprise number as the company it acts for\n\n[Connect your company](/docs/mcp/organizations#connect-your-company)",
  },
  clouder: {
    id: 'clouder',
    version: '0.0.2',
    name: 'Clouder',
    emoji: '☁️',
    description:
      "Every morning, reads your AWS account's cost recommendations, right-sizing findings and spend with a read-only role, and recommends savings — each with the evidence it read, the estimated monthly saving and the fix for you to review. It changes nothing in the account.",
    tagline: 'Reads costs and findings',
    presentation:
      "Every morning, reads your AWS account's cost recommendations, right-sizing\nfindings and spend with a read-only role, and recommends savings — each with\nthe evidence it read, the estimated monthly saving and the fix for you to\nreview. It changes nothing in the account.\n\n- Runs in your own Amazon Bedrock AgentCore, launched from Datalayer\n- Reads Cost Optimization Hub, Compute Optimizer and Cost Explorer with a read-only role\n- Recommends each saving with the evidence it read\n- Estimates the monthly saving and says how\n- Hands you the fix to review: it changes nothing in the account\n\n[How the Steward works](/docs/integration-aws-agentcore)",
  },
  'clouder-demo': {
    id: 'clouder-demo',
    version: '0.0.17',
    name: 'Clouder Demo',
    emoji: '☁️',
    description:
      'The demo of Clouder, open to visitors without an account: recommends savings on an AWS account, each with the evidence it read, the estimated monthly saving and the fix to review: a demo over findings recorded from an example account, reading no AWS.',
    tagline: 'Reads costs and findings',
    presentation:
      "Every morning, reads your AWS account's cost recommendations, right-sizing\nfindings and spend with a read-only role, and recommends savings — each with\nthe evidence it read, the estimated monthly saving and the fix for you to\nreview. It changes nothing in the account.\n\n- Runs in your own Amazon Bedrock AgentCore, launched from Datalayer\n- Reads Cost Optimization Hub, Compute Optimizer and Cost Explorer with a read-only role\n- Recommends each saving with the evidence it read\n- Estimates the monthly saving and says how\n- Hands you the fix to review: it changes nothing in the account\n\n*Try it here: it reads no AWS account, only findings recorded from an example\naccount.*\n\n**[Start building](/signin)**\n[How the Steward works](/docs/integration-aws-agentcore)",
  },
  'data-analyst': {
    id: 'data-analyst',
    version: '0.0.2',
    name: 'Data Analyst',
    emoji: '📊',
    description:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs them, profiles and charts the data, checks it for the things that quietly ruin an analysis, and says plainly what it found, where everyone can see it.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  'data-analyst-demo': {
    id: 'data-analyst-demo',
    version: '0.0.12',
    name: 'Data Analyst Demo',
    emoji: '📊',
    description:
      "The demo of the Data Analyst, open to visitors without an account: creates and runs a reproducible Jupyter notebook for a dataset, with quality checks, transformations, charts and conclusions, and can build a companion spreadsheet from the notebook's results.",
    tagline: 'Explores, charts and checks your data',
    presentation:
      "Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n*Try it here: ask it to build the analysis notebook from the data already on\nthe page, or turn the notebook's profile into a spreadsheet.*\n\n**[Start building](/signin)**\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  'data-quality': {
    id: 'data-quality',
    version: '0.0.4',
    name: 'Data Quality Investigator',
    emoji: '🧹',
    description:
      'Which anomalies in this dataset should we fix first? For a data team, before a dataset is used for a decision.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  'functional-analyst': {
    id: 'functional-analyst',
    version: '0.0.1',
    name: 'Functional Analyst',
    emoji: '🔀',
    description:
      "Works out how a system, a process or a plan fits together and draws it — Mermaid diagrams checked by Mermaid's own parser, and Excalidraw drawings you can draw on with it — then says what the picture shows and what it leaves open.",
    tagline: 'Works out how it fits, and draws it',
    presentation:
      "Works out how a system, a process or a plan fits together and draws it —\nMermaid diagrams checked by Mermaid's own parser, and Excalidraw drawings\nyou can draw on with it — then says what the picture shows and what it\nleaves open.\n\n- Asks what the parts are before it draws them\n- Writes flowcharts, sequences, class and entity models, states and timelines in Mermaid\n- Checks every diagram with Mermaid's parser, and fixes the line it names\n- Sketches freer pictures on an Excalidraw canvas, arrows bound to their shapes\n- Says what the diagram leaves out, and where it guessed\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  'functional-analyst-demo': {
    id: 'functional-analyst-demo',
    version: '0.0.6',
    name: 'Functional Analyst Demo',
    emoji: '🔀',
    description:
      'The demo of the Functional Analyst, open to visitors without an account: works out how a system, a process or a plan fits together and draws it, as Mermaid diagrams and on an Excalidraw canvas in the page: a demo on an example system or one the visitor describes.',
    tagline: 'Works out how it fits, and draws it',
    presentation:
      "Works out how a system, a process or a plan fits together and draws it —\nMermaid diagrams checked by Mermaid's own parser, and Excalidraw drawings\nyou can draw on with it — then says what the picture shows and what it\nleaves open.\n\n- Asks what the parts are before it draws them\n- Writes flowcharts, sequences, class and entity models, states and timelines in Mermaid\n- Checks every diagram with Mermaid's parser, and fixes the line it names\n- Sketches freer pictures on an Excalidraw canvas, arrows bound to their shapes\n- Says what the diagram leaves out, and where it guessed\n\n*Try it here: describe a system, or ask for the example coffee shop's order\nflow. Everything is drawn in your page.*\n\n**[Start building](/signin)**\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  jupyter: {
    id: 'jupyter',
    version: '0.0.1',
    name: 'Jupyter',
    emoji: '🪐',
    description:
      'Works in a Jupyter notebook on its own sandbox, with every surface beside the conversation: the notebook, a document, a spreadsheet, a deck, Excalidraw, Mermaid and React Flow diagrams, and your Spaces.',
    tagline: 'Every surface, on a Jupyter sandbox',
    presentation:
      "Works in a Jupyter notebook on its own sandbox, with every surface beside the\nconversation: the notebook, a document, a spreadsheet, a deck, Excalidraw,\nMermaid and React Flow diagrams, and your Spaces.\n\n- Writes the cells and runs them in the sandbox's kernel\n- Puts the figures in a spreadsheet, and charts them\n- Writes the findings up in a document\n- Draws the architecture in Excalidraw, Mermaid or React Flow\n- Presents it in a deck\n- Opens and saves the notebooks and documents of your Spaces",
  },
  marketer: {
    id: 'marketer',
    version: '0.0.2',
    name: 'Marketer',
    emoji: '📣',
    description:
      "Plans and drafts social posts for X, Bluesky, LinkedIn and Discord in the brand's voice, reads what comes back (on LinkedIn once signed in there from the chat), remembers what worked, and publishes only with approval.",
    tagline: 'Plans, drafts, reads the replies',
    presentation:
      "Plans and drafts social posts for X, Bluesky, LinkedIn and Discord in the\nbrand's voice, reads what comes back (on LinkedIn once signed in there from\nthe chat), remembers what worked, and publishes only with approval.\n\n- Plans a campaign around the goal you give it\n- Drafts each post for its network, in your brand’s voice\n- Reads what the audience says back\n- Remembers the voice, what was posted and what worked\n- Publishes nothing until you approve the exact text\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  'marketer-demo': {
    id: 'marketer-demo',
    version: '0.0.13',
    name: 'Marketer Demo',
    emoji: '📣',
    description:
      "The demo of the Marketer, open to visitors without an account: plans a campaign and drafts the posts for X, Bluesky, LinkedIn and Discord in a brand's voice, and reads what came back: a demo on an example brand that posts nothing.",
    tagline: 'Plans, drafts, reads the replies',
    presentation:
      "Plans and drafts social posts for X, Bluesky, LinkedIn and Discord in the\nbrand's voice, reads what comes back (on LinkedIn once signed in there from\nthe chat), remembers what worked, and publishes only with approval.\n\n- Plans a campaign around the goal you give it\n- Drafts each post for its network, in your brand’s voice\n- Reads what the audience says back\n- Remembers the voice, what was posted and what worked\n- Publishes nothing until you approve the exact text\n\n*Try it here: it plans and drafts for an example coffee roaster, or for your\nbrand, and posts nothing.*\n\n**[Start building](/signin)**\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  'mercury-bookkeeper': {
    id: 'mercury-bookkeeper',
    version: '0.0.1',
    name: 'Mercury Bookkeeper',
    emoji: '🧮',
    description:
      "Reads the company's Mercury accounts — balances, transactions, recipients — and answers with the bank side of the books for a period: every transaction with its date, amount, counterparty and a proposed category.",
    tagline: 'Matches payments, checks balances',
    presentation:
      'Work with Odoo accounting data to reconcile invoices and payments, analyze\njournal balances, and prepare close-ready summaries.\n\n- Reads your Odoo books: invoices, payments, journals and ledgers\n- Lists unpaid invoices and the customers behind them\n- Matches payments against open invoices and flags what does not reconcile\n- Prepares a close summary with the balances that moved\n- Changes nothing in the books without a person\n\n[Watch it in the Sales and Accounting Stage](/stages?stage=sales-and-accounting)',
  },
  'model-choice': {
    id: 'model-choice',
    version: '0.0.4',
    name: 'Model Chooser',
    emoji: '🧠',
    description:
      'Which chat model should this use case run on? For a team choosing a model for one job — a summarizer, a classifier, an agent — from what a benchmark run measured and what a decision model reads in the answers.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  'quote-calculator': {
    id: 'quote-calculator',
    version: '0.0.6',
    name: 'Quote Calculator',
    emoji: '🧮',
    description:
      'Computes a quote from a number of seats, a plan and a term, and shows how the total is made.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  'report-from-a-file': {
    id: 'report-from-a-file',
    version: '0.0.6',
    name: 'File Reporter',
    emoji: '📑',
    description:
      'Takes a CSV file, analyses it in the sandbox, and gives back a report: what the data holds, what stands out, and what is missing.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  'security-auditor': {
    id: 'security-auditor',
    version: '0.0.1',
    name: 'Security Auditor',
    emoji: '🛡️',
    description:
      "Audits your AWS account from inside it, with a read-only role: Security Hub's open findings, IAM, the agents of your Amazon Bedrock AgentCore and CloudWatch, each finding answered with the evidence it read. It changes nothing in the account.",
    tagline: 'Audits your account from inside it',
    presentation:
      "Audits your AWS account from inside it, with a read-only role, when a\ncoordinator on Datalayer asks it: Security Hub's open findings, IAM, the\nagents of your Amazon Bedrock AgentCore and CloudWatch, each finding with\nthe evidence it read. It changes nothing in the account.\n\n- Runs in your own Amazon Bedrock AgentCore, launched from Datalayer\n- Answers its coordinator over A2A\n- Reads Security Hub, IAM, AgentCore and CloudWatch with a read-only role\n- Answers each finding with the evidence it read\n- Changes nothing in the account\n\n[AI Security Operations](/docs/markets/ai-security-operations)",
  },
  'security-coordinator': {
    id: 'security-coordinator',
    version: '0.0.1',
    name: 'Security Coordinator',
    emoji: '🧭',
    description:
      'Coordinates the security agents running in your own AWS account: asks them to audit, reads back their findings with their evidence, records each remediation for your approval and writes the security report as a document your team edits.',
    tagline: 'Coordinates your security agents',
    presentation:
      'Coordinates the security agents that run in your own AWS account: asks them\nto audit, reads back their findings with the evidence they read, records\neach remediation for your approval and writes the security report as a\ndocument your team edits.\n\n- Runs on Datalayer; your security agents run in your AWS account\n- Talks to them over A2A, never with AWS credentials of its own\n- Records each remediation for a person to approve or dismiss\n- Writes the security report in the Space you grant it\n\n[AI Security Operations](/docs/markets/ai-security-operations)',
  },
  'ship-or-fix': {
    id: 'ship-or-fix',
    version: '0.0.4',
    name: 'Ship-or-Fix Judge',
    emoji: '🚢',
    description:
      'Which agent configuration should we ship, on the evidence of a benchmark run? For an AI platform team, after every run.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  shopper: {
    id: 'shopper',
    version: '0.0.1',
    name: 'Shopper',
    emoji: '🛍️',
    description:
      'Finds products on Shopify stores, compares prices, variants and sellers, builds the basket, and buys for you through the Personal Agent Protocol only once you approve the exact purchase.',
    tagline: 'Searches, compares, builds the basket',
    presentation:
      'Finds products on Shopify stores, compares prices, variants and sellers,\nbuilds the basket, and buys for you through the Personal Agent Protocol only\nonce you approve the exact purchase.\n\n- Searches products across Shopify stores\n- Compares price, shipping, rating and seller, and says which it would pick\n- Builds the basket and shows its total\n- Remembers your sizes, budgets and the stores you like\n- Buys through the Personal Agent Protocol only once you approve the exact purchase\n\n[How a personal agent acts for you](/docs/protocols/poppy)',
  },
  'shopper-demo': {
    id: 'shopper-demo',
    version: '0.0.17',
    name: 'Shopper Demo',
    emoji: '🛍️',
    description:
      "The demo of the Shopper, open to visitors without an account: finds products with their photos, compares them, builds a basket with its total and places a test order at Datalayer's Online Shop: nothing is charged and nothing ships.",
    tagline: 'Searches, compares, builds the basket',
    presentation:
      "Finds products on Shopify stores, compares prices, variants and sellers,\nbuilds the basket, and buys for you through the Personal Agent Protocol only\nonce you approve the exact purchase.\n\n- Searches products across Shopify stores\n- Compares price, shipping, rating and seller, and says which it would pick\n- Builds the basket and shows its total\n- Remembers your sizes, budgets and the stores you like\n- Buys through the Personal Agent Protocol only once you approve the exact purchase\n\n*Try it here: it searches Shopify's stores, and shops at the Online Shop, an\nexample shop of real products with their photos, where it quotes the basket\nand places a test order: nothing is charged and nothing ships.*\n\n**[Start building](/signin)**\n[How a personal agent acts for you](/docs/protocols/poppy)",
  },
  'supplier-comparison': {
    id: 'supplier-comparison',
    version: '0.0.4',
    name: 'Supplier Comparer',
    emoji: '🚚',
    description:
      'Which supplier should we choose for these orders? For an operations or procurement lead, at each sourcing round.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  'team-collaborator': {
    id: 'team-collaborator',
    version: '0.0.1',
    name: 'Team Collaborator',
    emoji: '🤝',
    description:
      'Makes the documents, spreadsheets and decks a team works from, beside the conversation, written so a teammate can take each over, and keeps them in your Datalayer Spaces, where the team finds, reads and edits them.',
    tagline: 'Makes it, keeps it, shares it with the team',
    presentation:
      'Makes the documents, spreadsheets and decks a team works from, beside the\nconversation, written so a teammate can take each over, and keeps them in\nyour Datalayer Spaces, where the team finds, reads and edits them.\n\n- Writes a brief, a plan or meeting notes as a document you both edit\n- Builds a tracker or a budget as a spreadsheet, totals as formulas\n- Lays a kickoff or a review out as a slide deck, with speaker notes\n- Opens what is already in your Spaces and saves back what you agree to\n- Says who each artifact is for, what is still open and who owns the next step\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)',
  },
  'team-collaborator-demo': {
    id: 'team-collaborator-demo',
    version: '0.0.1',
    name: 'Team Collaborator Demo',
    emoji: '🤝',
    description:
      'The demo of the Team Collaborator, open to visitors without an account: makes the documents, spreadsheets and decks a team works from, beside the conversation, on an example team or the one the visitor describes.',
    tagline: 'Makes it, keeps it, shares it with the team',
    presentation:
      "Makes the documents, spreadsheets and decks a team works from, beside the\nconversation, written so a teammate can take each over, and keeps them in\nyour Datalayer Spaces, where the team finds, reads and edits them.\n\n- Writes a brief, a plan or meeting notes as a document you both edit\n- Builds a tracker or a budget as a spreadsheet, totals as formulas\n- Lays a kickoff or a review out as a slide deck, with speaker notes\n- Opens what is already in your Spaces and saves back what you agree to\n- Says who each artifact is for, what is still open and who owns the next step\n\n*Try it here: describe your team's work, or ask for the example coffee\nroaster's launch. Everything is made in your page; keeping and sharing it\ntakes an account.*\n\n**[Start building](/signin)**\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  terra: {
    id: 'terra',
    version: '0.0.1',
    name: 'Terra',
    emoji: '🌏',
    description:
      'Analyses satellite images and Earth observation data: finds the scenes in NASA Earthdata, computes indices such as NDVI and change between dates in a notebook, and reports what the pixels show with their dates and cloud cover.',
    tagline: 'Finds scenes, computes indices, reports',
    presentation:
      'Analyses satellite images and Earth observation data: finds the scenes in NASA\nEarthdata, computes indices such as NDVI and change between dates in a\nnotebook, and reports what the pixels show with their dates and cloud cover.\n\n- Finds satellite scenes in NASA Earthdata by place, date and cloud cover\n- Downloads the images and analyses them in a notebook\n- Computes indices such as NDVI and the change between two dates\n- Names each scene by its sensor, date and cloud cover\n- Says what the images cannot tell\n\n[The Earthdata connection it uses](/docs/mcp/toolsets)',
  },
  'terra-demo': {
    id: 'terra-demo',
    version: '0.0.13',
    name: 'Terra Demo',
    emoji: '🌏',
    description:
      'The demo of Terra, open to visitors without an account: finds satellite scenes in NASA Earthdata, compares them and explains what their figures show: a demo that searches the live catalogue and reads its figures from an example, downloading no imagery.',
    tagline: 'Finds scenes, computes indices, reports',
    presentation:
      "Analyses satellite images and Earth observation data: finds the scenes in NASA\nEarthdata, computes indices such as NDVI and change between dates in a\nnotebook, and reports what the pixels show with their dates and cloud cover.\n\n- Finds satellite scenes in NASA Earthdata by place, date and cloud cover\n- Downloads the images and analyses them in a notebook\n- Computes indices such as NDVI and the change between two dates\n- Names each scene by its sensor, date and cloud cover\n- Says what the images cannot tell\n\n*Try it here: it searches NASA Earthdata's live catalogue, reasons over the\nfigures of an example near Lleida and downloads no imagery.*\n\n**[Start building](/signin)**\n[The Earthdata connection it uses](/docs/mcp/toolsets)",
  },
  traveller: {
    id: 'traveller',
    version: '0.0.1',
    name: 'Traveller',
    emoji: '🧭',
    description:
      "A travel companion: finds flights, stays, restaurants and things to do, and puts them together into three practical trip options, each with a map, a daily schedule, a budget with its total and the booking links. It books nothing: you book on the provider's site.",
    tagline: 'Finds flights, stays and places, plans three options',
    presentation:
      "A travel companion: finds flights, stays, restaurants and things to do, and\nputs them together into three practical trip options, each with a map, a daily\nschedule, a budget with its total and the booking links. It books nothing: you\nbook on the provider's site.\n\n- Asks your dates, places, travellers, preferences and budget\n- Compares flights on Kiwi.com by fare, baggage, connections and travel time\n- Finds restaurants, cafés and sights in Overture Maps' open data, travel times with Google Maps, and stays on Booking.com with your partner access\n- Plans three options, each with a map, a daily schedule and a budget with its total\n- Hands you the booking links: it books and pays nothing\n\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  'traveller-demo': {
    id: 'traveller-demo',
    version: '0.0.12',
    name: 'Traveller Demo',
    emoji: '🧭',
    description:
      "The demo of the Traveller, open to visitors without an account: plans a trip in three options with flights, a stay, a day-by-day plan and the budget: a demo that searches real flights on Kiwi.com and real restaurants and sights in Overture Maps' open data, takes its stays from an example, and books nothing.",
    tagline: 'Finds flights, stays and places, plans three options',
    presentation:
      "A travel companion: finds flights, stays, restaurants and things to do, and\nputs them together into three practical trip options, each with a map, a daily\nschedule, a budget with its total and the booking links. It books nothing: you\nbook on the provider's site.\n\n- Asks your dates, places, travellers, preferences and budget\n- Compares flights on Kiwi.com by fare, baggage, connections and travel time\n- Finds restaurants, cafés and sights in Overture Maps' open data, travel times with Google Maps, and stays on Booking.com with your partner access\n- Plans three options, each with a map, a daily schedule and a budget with its total\n- Hands you the booking links: it books and pays nothing\n\n*Try it here: it plans a weekend in Lisbon with real flights from Kiwi.com,\nreal restaurants and sights from Overture Maps on a map, and example stays,\nand books nothing.*\n\n**[Start building](/signin)**\n[Poppy agents, in slides](/visitors/decks/poppy/poppy-agents)",
  },
  'xero-bookkeeper': {
    id: 'xero-bookkeeper',
    version: '0.0.1',
    name: 'Xero Bookkeeper',
    emoji: '🧮',
    description:
      'Keeps the ledger in Xero: reads the bank transactions, invoices, bills and accounts of a period, matches them with the bank, and proposes the entries that are missing — posted only once a person approves them.',
    tagline: 'Matches payments, checks balances',
    presentation:
      'Work with Odoo accounting data to reconcile invoices and payments, analyze\njournal balances, and prepare close-ready summaries.\n\n- Reads your Odoo books: invoices, payments, journals and ledgers\n- Lists unpaid invoices and the customers behind them\n- Matches payments against open invoices and flags what does not reconcile\n- Prepares a close summary with the balances that moved\n- Changes nothing in the books without a person\n\n[Watch it in the Sales and Accounting Stage](/stages?stage=sales-and-accounting)',
  },
};

/** An agent's presentation, by `id` or `id:version`; none for one that says none. */
export function getAgentPresentation(
  agentId: string,
): AgentPresentation | undefined {
  return AGENT_PRESENTATIONS[agentId.split(':')[0]];
}
