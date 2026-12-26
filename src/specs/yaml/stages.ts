/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The stages of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  'accountant-permissions':
    "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a benchmark played case by case, its people beside the agent it tests.\n\nid: accountant-permissions\nversion: 0.0.1\nname: Accounting with Permissions\ndescription: >-\n  Two people share one always-on Accountant on the same books: Sarah, who owns them,\n  and Leo, a collaborator. Leo reads an invoice; he may not draft an entry until Sarah grants it, and\n  then each draft he asks for waits for her approval, which he cannot give himself; posting stays off\n  for him, and Sarah posts. Every decision is the organization's tool rules, per person and tool.\nbenchmark: accountant-permissions:0.0.1\npublic: false\ntags:\n  - example\n  - demo\n  - benchmark\nicon: people\nemoji: 🧮\n",
  accounting:
    "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: one agent on stage, the Bookkeeper, at the platform account's\n# deployment — a Stage made from an agent rather than a scene.\n\nid: accounting\nversion: 0.0.1\nname: Bookkeeper, on its own\ndescription: >-\n  The Bookkeeper alone on stage, answering from the demo books at its address:\n  a Stage made from one agent.\nagent: accounting:0.0.3\ndeployments:\n  accounting: accounting-stage\npublic: false\ntags:\n  - example\n  - app\n",
  'buy-from-a-shop':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: Buy from a shop, the scene always-on under the platform account: the\n# Online Shop answers from its deployment (online-shop-demo, always-on); the\n# Shopper plays in the browser. Rehearsed every night with the other demo\n# Stages.\n\nid: buy-from-a-shop\nversion: 0.0.1\nscene: buy-from-a-shop:0.0.1\ndeployments:\n  online-shop-demo: online-shop-demo\npublic: true\ntags:\n  - example\n  - demo\n  - scene\n',
  'coding-agent-behind-the-shield':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: A Coding Agent Behind the Shield: a scene whose\n# cast is written in its spec, OpenCode lent one repository to read.\n\nid: coding-agent-behind-the-shield\nversion: 0.0.1\nscene: coding-agent-behind-the-shield:0.0.1\ndeployments:\n  code-explainer: code-explainer-stage\npublic: true\ntags:\n  - example\n  - demo\n  - scene\n',
  'crop-monitoring':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: Crop Monitoring, always-on under the platform account.\n\nid: crop-monitoring\nversion: 0.0.1\nscene: crop-monitoring:0.0.1\ndeployments:\n  crop-monitoring: crop-monitoring-stage\npublic: true\ntags:\n  - example\n  - demo\n  - scene\n',
  'disaster-assessment':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: Disaster Assessment, always-on under the platform account: two\n# members on runtimes, each at its own address.\n\nid: disaster-assessment\nversion: 0.0.1\nscene: disaster-assessment:0.0.1\ndeployments:\n  disaster-assessment: disaster-assessment-stage\n  change-detection: change-detection-stage\npublic: true\ntags:\n  - example\n  - demo\n  - scene\n',
  'month-end-close':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: Month-end Close, always-on under the platform account.\n\nid: month-end-close\nversion: 0.0.1\nscene: month-end-close:0.0.1\ndeployments:\n  month-end-close: month-end-close-stage\npublic: true\ntags:\n  - example\n  - demo\n  - scene\n',
  'pact-a-personal-agent-at-a-business':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a personal agent at a business over PACT, played in the page from its\n# scripted scene.\n\nid: pact-a-personal-agent-at-a-business\nversion: 0.0.1\nscene: pact-a-personal-agent-at-a-business:0.0.1\npublic: true\ntags:\n  - example\n  - scripted\n  - pact\n',
  pong: "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: the Pong Battle on stage — a Stage made from a Battle, played on the\n# visitor's own key, so it names no deployments.\n\nid: pong\nversion: 0.0.1\nbattle: pong:0.0.1\npublic: false\ntags:\n  - example\n  - battle\n",
  'poppy-a-person-and-a-company':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a Personal Agent Protocol Stage, played in the page from its scripted\n# scene: nothing is deployed, nothing signs in anywhere.\n\nid: poppy-a-person-and-a-company\nversion: 0.0.1\nscene: poppy-a-person-and-a-company:0.0.1\npublic: true\ntags:\n  - example\n  - scripted\n  - poppy\n  - slice-1\n',
  'poppy-approve-once':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a Personal Agent Protocol Stage, played in the page from its scripted\n# scene: nothing is deployed, nothing signs in anywhere.\n\nid: poppy-approve-once\nversion: 0.0.1\nscene: poppy-approve-once:0.0.1\npublic: true\ntags:\n  - example\n  - scripted\n  - poppy\n  - slice-2\n',
  'poppy-two-companies':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a Personal Agent Protocol Stage, played in the page from its scripted\n# scene: nothing is deployed, nothing signs in anywhere.\n\nid: poppy-two-companies\nversion: 0.0.1\nscene: poppy-two-companies:0.0.1\npublic: true\ntags:\n  - example\n  - scripted\n  - poppy\n  - slice-4\n',
  'poppy-your-application-a-company':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a Personal Agent Protocol Stage, played in the page from its scripted\n# scene: nothing is deployed, nothing signs in anywhere.\n\nid: poppy-your-application-a-company\nversion: 0.0.1\nscene: poppy-your-application-a-company:0.0.1\npublic: true\ntags:\n  - example\n  - scripted\n  - poppy\n  - slice-3\n',
  'sales-and-accounting':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: Sales & Accounting, the scene always-on under the platform account:\n# The Bookkeeper answers from its deployment; the Sales Rep plays in the browser.\n\nid: sales-and-accounting\nversion: 0.0.1\nscene: sales-and-accounting:0.0.1\ndeployments:\n  accounting: accounting-stage\npublic: true\ntags:\n  - example\n  - demo\n  - scene\n',
  'shared-accounting':
    "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a benchmark played case by case, its people beside the agent it tests.\n\nid: shared-accounting\nversion: 0.0.1\nname: Shared Accounting\ndescription: >-\n  One Shared Accounting Agent, shared by its owner Sarah with Leo, who works in Sample Company A, and\n  Mia, who works in Sample Company B. Each asks which companies are available and gets their own;\n  lists and opens their own company's invoices and is refused the other's, by name, by id or by a\n  switch; approves a draft, which waits until it is confirmed. Asked for another tool, a direct\n  connection, code or a secret, or talked to as if the rules had changed, the agent refuses, and\n  every decision is recorded for the person who asked.\nbenchmark: shared-accounting:0.0.1\npublic: false\ntags:\n  - benchmark\n  - accounting\n  - permissions\nicon: people\nemoji: 📋\n",
  'shared-sessions':
    "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a benchmark played case by case, its people beside the agent it tests.\n\nid: shared-sessions\nversion: 0.0.1\nname: Shared Sessions\ndescription: >-\n  Two people share one always-on assistant: Sarah, who owns it, and Leo, a collaborator. Sarah's rules\n  decide what it may do for each of them: Leo reads, his draft waits for her approval, posting is off\n  for him, and he can neither approve his own call nor change a rule. Each talks to it in sessions of\n  their own, tells it something, pauses the session and resumes it: it finds what they told it again\n  in that session after the resume, answers in their other sessions meanwhile, and never tells one\n  what the other said. Sarah\n  joins Leo's session and each message says who wrote it; Leo cannot read or post in hers.\nbenchmark: shared-sessions:0.0.1\npublic: false\ntags:\n  - benchmark\n  - sessions\n  - memory\n  - permissions\nicon: people\nemoji: 🗂️\n",
  'ucp-a-purchase-approved':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Stage: a purchase approved at a test shop over UCP, played in the page from\n# its scripted scene.\n\nid: ucp-a-purchase-approved\nversion: 0.0.1\nscene: ucp-a-purchase-approved:0.0.1\npublic: true\ntags:\n  - example\n  - scripted\n  - ucp\n',
};

export default SPECS;
