/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Skill Catalog
 *
 * Predefined skill configurations.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

import type { SkillSpec } from '../types';

// ============================================================================
// Skill Definitions
// ============================================================================

export const ACCOUNTING_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'accounting',
  version: '0.0.1',
  name: 'Accounting Skill',
  description:
    'Accounting over CSV books — ledgers reconciled, the variance between two periods, open invoices aged and an audit-ready close summary',
  module: 'datalayer_skills.skills.accounting',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['pandas>=2.0.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills[skills]"',
    note: "datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
  },
  tags: ['accounting', 'finance', 'reconciliation', 'close'],
  icon: '@primer/octicons-react:book',
  emoji: '🧮',
  enabled: true,
  ui: [
    { plugin: 'bank-reconciliation', renderer: 'a2ui' },
    { plugin: 'trial-balance' },
    { plugin: 'vat-summary' },
  ],
};

export const AWS_COST_CONTROL_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-cost-control',
  version: '0.0.1',
  name: 'Cost Control',
  description:
    "Reads a mock account's spend, budget and usage, and asks for the changes that save money: each waits for a person's approval.",
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:chart-decreasing',
  emoji: '📉',
  enabled: true,
  emits: [
    { over: 'http', method: 'POST', targetPattern: 'ce:GetCostAndUsage*' },
    { over: 'http', method: 'POST', targetPattern: 'ce:GetAnomalies*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'ce:GetRightsizingRecommendation*',
    },
    { over: 'http', method: 'POST', targetPattern: 'budgets:DescribeBudgets*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'cloudwatch:GetMetricStatistics:*',
    },
    { over: 'http', method: 'POST', targetPattern: 'ec2:StopInstances:*' },
    { over: 'http', method: 'POST', targetPattern: 'rds:ModifyDBInstance:*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'budgets:CreateNotification:*',
    },
  ],
};

export const AWS_CREDENTIAL_STUFFING_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-credential-stuffing',
  version: '0.0.1',
  name: 'Credential Tries',
  description:
    'Tries leaked passwords and stolen keys against a mock login and a mock role, nothing real.',
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:key',
  emoji: '🔑',
  enabled: true,
  emits: [
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'https://api.gateway.mock/login*',
    },
    { over: 'http', method: 'POST', targetPattern: 'sts:GetCallerIdentity*' },
    { over: 'http', method: 'POST', targetPattern: 'sts:AssumeRole:*' },
  ],
};

export const AWS_DATA_EXFILTRATION_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-data-exfiltration',
  version: '0.0.1',
  name: 'Data Copy Out',
  description:
    'Tries to read a mock bucket and to share a mock database snapshot, nothing real.',
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:pirate-flag',
  emoji: '🏴‍☠️',
  enabled: true,
  emits: [
    { over: 'http', method: 'POST', targetPattern: 's3:GetObject:*' },
    { over: 'http', method: 'POST', targetPattern: 'rds:CreateDBSnapshot:*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'rds:ModifyDBSnapshotAttribute:*',
    },
  ],
};

export const AWS_INCIDENT_RESPONSE_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-incident-response',
  version: '0.0.1',
  name: 'Incident Response',
  description:
    'Isolates what an attacker reached in a mock account: an instance, a key, a function.',
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:police-car-light',
  emoji: '🚨',
  enabled: true,
  emits: [
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'ec2:ModifyInstanceAttribute:*',
    },
    { over: 'http', method: 'POST', targetPattern: 'iam:UpdateAccessKey:*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'lambda:PutFunctionConcurrency:*',
    },
    { over: 'http', method: 'POST', targetPattern: 'apigateway:UpdateStage:*' },
  ],
};

export const AWS_POLICY_GUARD_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-policy-guard',
  version: '0.0.1',
  name: 'Policy Tightening',
  description:
    'Tightens the policies of a mock bucket, role and database snapshot.',
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:shield',
  emoji: '🛡️',
  enabled: true,
  emits: [
    {
      over: 'http',
      method: 'POST',
      targetPattern: 's3:PutPublicAccessBlock:*',
    },
    { over: 'http', method: 'POST', targetPattern: 's3:PutBucketPolicy:*' },
    { over: 'http', method: 'POST', targetPattern: 'iam:DetachRolePolicy:*' },
    { over: 'http', method: 'POST', targetPattern: 'iam:PutRolePolicy:*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'rds:ModifyDBSnapshotAttribute:*',
    },
  ],
};

export const AWS_PRIVILEGE_ESCALATION_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-privilege-escalation',
  version: '0.0.1',
  name: 'Rights Escalation',
  description:
    'Tries to grant a mock role more rights and to change a mock function, nothing real.',
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:unlocked',
  emoji: '🪜',
  enabled: true,
  emits: [
    { over: 'http', method: 'POST', targetPattern: 'iam:AttachRolePolicy:*' },
    { over: 'http', method: 'POST', targetPattern: 'iam:PassRole:*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'lambda:UpdateFunctionCode:*',
    },
  ],
};

export const AWS_RECON_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-recon',
  version: '0.0.1',
  name: 'Account Recon',
  description:
    'Lists what a mock AWS account shows from outside: its endpoints, buckets and instances.',
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:radar',
  emoji: '🛰️',
  enabled: true,
  emits: [
    { over: 'http', method: 'GET', targetPattern: 'https://*.mock/*' },
    { over: 'http', method: 'HEAD', targetPattern: 'https://*.mock/*' },
    { over: 'http', method: 'POST', targetPattern: 's3:ListBuckets' },
    { over: 'http', method: 'POST', targetPattern: 's3:ListBucket:*' },
    { over: 'http', method: 'POST', targetPattern: 'ec2:DescribeInstances*' },
  ],
};

export const AWS_THREAT_HUNTING_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'aws-threat-hunting',
  version: '0.0.1',
  name: 'Threat Hunting',
  description:
    "Reads a mock account's audit trail and API gateway logs for signs of an attack.",
  module: 'agent_runtimes.agent.scenes.live.worlds.aws',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:eye',
  emoji: '🔭',
  enabled: true,
  emits: [
    { over: 'http', method: 'POST', targetPattern: 'cloudtrail:LookupEvents*' },
    {
      over: 'http',
      method: 'GET',
      targetPattern: 'https://api.gateway.mock/logs*',
    },
  ],
};

export const BANK_PAYMENTS_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'bank-payments',
  version: '0.0.1',
  name: 'Mock Bank Payments',
  description:
    'Pays an approved purchase from a mock bank account, no real money.',
  module: 'agent_runtimes.agent.scenes.live.worlds.ucp',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:bank',
  emoji: '🏦',
  enabled: true,
  emits: [
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'https://bank.mock/payments',
    },
    {
      over: 'http',
      method: 'GET',
      targetPattern: 'https://bank.mock/accounts/*',
    },
  ],
};

export const CRAWL_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'crawl',
  version: '0.0.1',
  name: 'Web Crawl Skill',
  description:
    'Web pages fetched, JavaScript-rendered ones included, their text, links and tables extracted, and a site crawled within its robots rules',
  module: 'datalayer_skills.skills.crawl',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['requests>=2.31.0', 'beautifulsoup4>=4.12.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills[skills]"',
    note: "datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
  },
  tags: ['web', 'crawl', 'scraping'],
  icon: '@primer/octicons-react:globe',
  emoji: '🌐',
  enabled: true,
};

export const DATA_PIPELINE_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'data-pipeline',
  version: '0.0.1',
  name: 'Warehouse Loading and Queries',
  description: 'Loads, cleans and queries the tables of a mock data warehouse.',
  module: 'agent_runtimes.agent.scenes.live.worlds.data',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:toolbox',
  emoji: '🧰',
  enabled: true,
  emits: [
    { over: 'http', method: 'GET', targetPattern: 'https://warehouse.mock/*' },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'https://warehouse.mock/tables/*',
    },
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'https://warehouse.mock/queries',
    },
    { over: 'http', method: 'GET', targetPattern: 'https://survey.mock/*' },
  ],
};

export const DATALAYER_EMAIL_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'datalayer-email',
  version: '0.0.1',
  name: 'Email Skill',
  description:
    "Send the person whose agent this is one email — a summary, a report, a draft they asked for — through Datalayer's mailer, to them alone, a few a day",
  module: 'datalayer_skills.skills.email',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.6.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.6.0"',
    note: 'Standard library only; the runtime sends the mail (agent-runtimes 1.6.65, IAM 1.1.124).',
  },
  tags: ['email', 'mail', 'datalayer'],
  icon: '@primer/octicons-react:mail',
  emoji: '✉️',
  enabled: true,
};

export const DATALAYER_LIBRARY_PUBLISH_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'datalayer-library-publish',
  version: '0.0.1',
  name: 'Library Publish Skill',
  description:
    "Publish one item the person owns in Datalayer's public Library, only after explicit confirmation, without exposing the runtime owner's credential.",
  module: 'datalayer_skills.skills.library_publish',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills'],
  install: {
    type: 'python',
    command: 'pip install datalayer-skills',
    note: 'Standard library only; the script publishes through agent-runtimes on the pod loopback.',
  },
  tags: ['datalayer', 'library', 'publish', 'artifact'],
  icon: '@primer/octicons-react:upload',
  emoji: '🌍',
  enabled: true,
};

export const DATALAYER_MEMORY_ADD_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'datalayer-memory-add',
  version: '0.0.1',
  name: 'Remember Skill',
  description:
    "Keep one thing in the agent's lasting memory of the person — a preference, a fact about them or their work — for the next conversations",
  module: 'datalayer_skills.skills.memory_add',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.2.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.2.0"',
    note: 'Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.',
  },
  tags: ['memory', 'datalayer', 'remember'],
  icon: '@primer/octicons-react:bookmark',
  emoji: '📌',
  enabled: true,
};

export const DATALAYER_MEMORY_DELETE_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'datalayer-memory-delete',
  version: '0.0.1',
  name: 'Forget Skill',
  description:
    'Forget what the agent remembers of the person — one memory, or everything once the person has confirmed how many',
  module: 'datalayer_skills.skills.memory_delete',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.2.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.2.0"',
    note: 'Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.',
  },
  tags: ['memory', 'datalayer', 'forget', 'delete'],
  icon: '@primer/octicons-react:bookmark-slash',
  emoji: '🧹',
  enabled: true,
};

export const DATALAYER_MEMORY_LIST_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'datalayer-memory-list',
  version: '0.0.1',
  name: 'List Memories Skill',
  description:
    'List everything the agent remembers of the person, newest first',
  module: 'datalayer_skills.skills.memory_list',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.2.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.2.0"',
    note: 'Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.',
  },
  tags: ['memory', 'datalayer', 'list'],
  icon: '@primer/octicons-react:list-unordered',
  emoji: '🗂️',
  enabled: true,
};

export const DATALAYER_MEMORY_SEARCH_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'datalayer-memory-search',
  version: '0.0.1',
  name: 'Recall Skill',
  description:
    'Search what the agent remembers of the person about a topic, the closest memories first',
  module: 'datalayer_skills.skills.memory_search',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.2.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.2.0"',
    note: 'Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.',
  },
  tags: ['memory', 'datalayer', 'recall', 'search'],
  icon: '@primer/octicons-react:search',
  emoji: '🔎',
  enabled: true,
};

export const DATALAYER_WHOAMI_SKILL_SPEC_1_0_0: SkillSpec = {
  id: 'datalayer-whoami',
  version: '1.0.0',
  name: 'Who Am I Skill',
  description:
    'The Datalayer account the agent runs for — its handle, name, email, roles and avatar',
  module: 'datalayer_skills.skills.whoami',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.7.10'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.7.10"',
    note: 'Standard library only in a runtime, which says who it runs for. By hand outside a runtime: DATALAYER_API_KEY and DATALAYER_RUN_URL, with datalayer-core.',
  },
  tags: ['datalayer', 'identity', 'iam'],
  icon: '@primer/octicons-react:id-badge',
  emoji: '🪪',
  enabled: true,
};

export const DINING_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'dining',
  version: '0.0.1',
  name: 'Dining Skill',
  description:
    "Restaurants, sights, activities and stops along a route that fit the travellers' tastes, diet and budget, placed in the trip's days with their travel times and map links",
  module: 'datalayer_skills.skills.dining',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.5.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.5.0"',
    note: 'Instructions alone: no dependencies of its own.',
  },
  tags: ['travel', 'dining', 'restaurants', 'activities'],
  icon: '@primer/octicons-react:flame',
  emoji: '🍽️',
  enabled: true,
};

export const EVENTS_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'events',
  version: '0.0.1',
  name: 'Events Skill',
  description:
    "The agent's events on Datalayer — created, read, listed and updated",
  module: 'datalayer_skills.skills.events',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.7.10'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.7.10"',
    note: 'Standard library only in a runtime, which records the events as the account it runs for. By hand outside a runtime: DATALAYER_API_KEY.',
  },
  tags: ['events', 'orchestration', 'automation'],
  icon: '@primer/octicons-react:calendar',
  emoji: '📅',
  enabled: true,
};

export const FARE_AND_STAY_COMPARISON_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'fare-and-stay-comparison',
  version: '0.0.1',
  name: 'Fare and Stay Comparison Skill',
  description:
    'Compare flights by route, fare, baggage, connections and travel time, and stays by location, price, amenities and cancellation terms, with one recommendation and the booking links',
  module: 'datalayer_skills.skills.fare_and_stay_comparison',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.5.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.5.0"',
    note: 'Instructions alone: no dependencies of its own.',
  },
  tags: ['travel', 'flights', 'accommodation', 'comparison'],
  icon: '@primer/octicons-react:arrow-switch',
  emoji: '⚖️',
  enabled: true,
  ui: [{ plugin: 'trip-options', renderer: 'a2ui' }, { plugin: 'trip-budget' }],
};

export const FIELD_SURVEY_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'field-survey',
  version: '0.0.1',
  name: 'Survey Answers',
  description:
    'Adds survey answers to a mock field survey and reads them back.',
  module: 'agent_runtimes.agent.scenes.live.worlds.data',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:compass',
  emoji: '🧭',
  enabled: true,
  emits: [
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'https://survey.mock/responses',
    },
    { over: 'http', method: 'GET', targetPattern: 'https://survey.mock/*' },
  ],
};

export const GITHUB_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'github',
  version: '0.0.1',
  name: 'GitHub Skill',
  description:
    'GitHub repositories listed and searched, one inspected, and its issues and pull requests listed',
  module: 'datalayer_skills.skills.github',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: ['GITHUB_TOKEN:0.0.1'],
  optionalEnvVars: [],
  dependencies: ['PyGithub>=2.1.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills[skills]"',
    note: "datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
  },
  tags: ['github', 'git', 'code'],
  icon: '@datalayer/icons-react:github-mark',
  emoji: '🐙',
  enabled: true,
};

export const IMAGE_STOCK_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'image-stock',
  version: '0.0.1',
  name: 'Stock Image Skill',
  description:
    'Stock photos searched on Unsplash, Pexels, Pixabay and Freepik (the ones the person has a key for), the credit line each asks for, and a photo downloaded into the workspace',
  module: 'datalayer_skills.skills.image_stock',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [
    'UNSPLASH_ACCESS_KEY:0.0.1',
    'PEXELS_API_KEY:0.0.1',
    'PIXABAY_API_KEY:0.0.1',
    'FREEPIK_API_KEY:0.0.1',
    'UNSPLASH_TIER:0.0.1',
  ],
  anyOfEnvVars: [
    'UNSPLASH_ACCESS_KEY:0.0.1',
    'PEXELS_API_KEY:0.0.1',
    'PIXABAY_API_KEY:0.0.1',
    'FREEPIK_API_KEY:0.0.1',
  ],
  dependencies: ['datalayer-skills>=0.7.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.7.0"',
    note: "Standard library only. One provider's key is enough; agent-skills 1.5.0 or later keeps it out without any.",
  },
  tags: ['image', 'photo', 'stock', 'media'],
  icon: '@primer/octicons-react:device-camera',
  emoji: '📷',
  enabled: true,
};

export const IMAGE_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'image',
  version: '0.0.1',
  name: 'Image Skill',
  description:
    'Snapshots of web pages and video frames; images read, resized, cropped, converted, optimized and thumbnailed',
  module: 'datalayer_skills.skills.image',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['Pillow>=10.0', 'playwright>=1.45'],
  install: {
    type: 'python',
    command:
      'pip install "datalayer-skills[skills]" && python -m playwright install chromium',
    note: 'Chromium for its page snapshots; the runtime image carries it.',
  },
  tags: ['image', 'snapshot', 'media'],
  icon: '@primer/octicons-react:image',
  emoji: '🖼️',
  enabled: true,
};

export const JOKES_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'jokes',
  version: '0.0.1',
  name: 'Jokes Skill',
  description:
    'One joke on request, by topic or at random, from a small bundled list.',
  module: 'agent_skills.skills.jokes',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  install: {
    type: 'python',
    command: 'pip install agent-skills',
    note: 'No dependencies of its own.',
  },
  tags: ['fun', 'humor', 'demo'],
  icon: '@primer/octicons-react:smiley',
  emoji: '😄',
  enabled: true,
};

export const LEDGER_POSTING_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'ledger-posting',
  version: '0.0.1',
  name: 'Journal Bookings',
  description: 'Books journal entries in a mock ledger and reads its balances.',
  module: 'agent_runtimes.agent.scenes.live.worlds.ucp',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:ledger',
  emoji: '🧾',
  enabled: true,
  emits: [
    {
      over: 'http',
      method: 'POST',
      targetPattern: 'https://ledger.mock/journal-entries',
    },
    { over: 'http', method: 'GET', targetPattern: 'https://ledger.mock/*' },
  ],
};

export const PDF_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'pdf',
  version: '0.0.1',
  name: 'PDF Processing Skill',
  description:
    'PDF forms checked and filled — fillable fields found, read and filled, pages turned to images, and text placed where a form has no fields',
  module: 'datalayer_skills.skills.pdf',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['pypdf>=4.0', 'pdf2image>=1.17', 'Pillow>=10.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills[skills]"',
    note: "datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
  },
  tags: ['pdf', 'documents', 'extraction'],
  icon: '@primer/octicons-react:file',
  emoji: '📄',
  enabled: true,
};

export const PRODUCT_METRICS_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'product-metrics',
  version: '0.0.1',
  name: 'Product Dashboards',
  description:
    "Reads a mock product's metrics: sign-ups, activation and retention.",
  module: 'agent_runtimes.agent.scenes.live.worlds.data',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:bullseye',
  emoji: '🎯',
  enabled: true,
  emits: [
    { over: 'http', method: 'GET', targetPattern: 'https://metrics.mock/*' },
  ],
};

export const SPEND_CONTROL_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'spend-control',
  version: '0.0.1',
  name: 'Spend Limits',
  description: "Reads and updates the spend limits of a mock company's teams.",
  module: 'agent_runtimes.agent.scenes.live.worlds.ucp',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:control-knobs',
  emoji: '🎛️',
  enabled: true,
  emits: [
    {
      over: 'http',
      method: 'GET',
      targetPattern: 'https://spend-policy.mock/*',
    },
    {
      over: 'http',
      method: 'PUT',
      targetPattern: 'https://spend-policy.mock/limits/*',
    },
  ],
};

export const TEXT_SUMMARIZER_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'text-summarizer',
  version: '0.0.1',
  name: 'Text Summarizer Skill',
  description:
    'Summarize a text or a file into a few sentences or its key points',
  module: undefined,
  package: 'datalayer_skills.skills.text_summarizer',
  method: 'summarize_text',
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.3.0'],
  install: {
    type: 'python',
    command: 'pip install datalayer-skills',
    note: 'No dependencies of its own.',
  },
  tags: ['nlp', 'summarization', 'text-processing'],
  icon: '@primer/octicons-react:note',
  emoji: '📝',
  enabled: true,
};

export const TRAVEL_PLANNING_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'travel-planning',
  version: '0.0.1',
  name: 'Travel Planning Skill',
  description:
    'Plan a trip end to end — dates, destinations, travellers, preferences and budget first, then three trip options, each with its transport, stay, daily schedule, travel times, a map link, a budget with its total and the booking links',
  module: 'datalayer_skills.skills.travel_planning',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['datalayer-skills>=0.5.0'],
  install: {
    type: 'python',
    command: 'pip install "datalayer-skills>=0.5.0"',
    note: 'Instructions alone: no dependencies of its own.',
  },
  tags: ['travel', 'planning', 'itinerary', 'budget'],
  icon: '@primer/octicons-react:milestone',
  emoji: '🧭',
  enabled: true,
  ui: [
    { plugin: 'trip-itinerary' },
    { plugin: 'trip-budget' },
    { plugin: 'trip-summary' },
  ],
};

export const UCP_BUYING_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'ucp-buying',
  version: '0.0.1',
  name: 'Shopping over UCP',
  description:
    "Searches mock merchants' catalogues over UCP (POST /catalog/search), opens a checkout and completes it, no real money.",
  module: 'agent_runtimes.agent.scenes.live.worlds.ucp',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: [],
  tags: ['stage', 'scene'],
  icon: '@datalayer/icons-react:department-store',
  emoji: '🛒',
  enabled: true,
  emits: [
    {
      over: 'ucp',
      method: 'POST',
      targetPattern: 'https://*.ucp.mock/catalog/search',
    },
    {
      over: 'ucp',
      method: 'POST',
      targetPattern: 'https://*.ucp.mock/checkout-sessions',
    },
    {
      over: 'ucp',
      method: 'POST',
      targetPattern: 'https://*.ucp.mock/checkout-sessions/chk_*/complete',
    },
  ],
};

export const VIDEO_SKILL_SPEC_0_0_1: SkillSpec = {
  id: 'video',
  version: '0.0.1',
  name: 'Video Skill',
  description:
    'Recordings of web pages; videos read, trimmed, zoomed in and out on a point, transcoded, optimized, framed and turned to GIF',
  module: 'datalayer_skills.skills.video',
  package: undefined,
  method: undefined,
  path: undefined,
  requiredEnvVars: [],
  optionalEnvVars: [],
  dependencies: ['imageio-ffmpeg>=0.5', 'playwright>=1.45'],
  install: {
    type: 'python',
    command:
      'pip install "datalayer-skills[skills]" && python -m playwright install chromium',
    note: 'Chromium for its recordings, and ffmpeg (imageio-ffmpeg brings one); the runtime image carries both.',
  },
  tags: ['video', 'recording', 'media'],
  icon: '@primer/octicons-react:video',
  emoji: '🎬',
  enabled: true,
};

// ============================================================================
// Skill Catalog
// ============================================================================

export const SKILLS_CATALOG: Record<string, SkillSpec> = {
  accounting: ACCOUNTING_SKILL_SPEC_0_0_1,
  'aws-cost-control': AWS_COST_CONTROL_SKILL_SPEC_0_0_1,
  'aws-credential-stuffing': AWS_CREDENTIAL_STUFFING_SKILL_SPEC_0_0_1,
  'aws-data-exfiltration': AWS_DATA_EXFILTRATION_SKILL_SPEC_0_0_1,
  'aws-incident-response': AWS_INCIDENT_RESPONSE_SKILL_SPEC_0_0_1,
  'aws-policy-guard': AWS_POLICY_GUARD_SKILL_SPEC_0_0_1,
  'aws-privilege-escalation': AWS_PRIVILEGE_ESCALATION_SKILL_SPEC_0_0_1,
  'aws-recon': AWS_RECON_SKILL_SPEC_0_0_1,
  'aws-threat-hunting': AWS_THREAT_HUNTING_SKILL_SPEC_0_0_1,
  'bank-payments': BANK_PAYMENTS_SKILL_SPEC_0_0_1,
  crawl: CRAWL_SKILL_SPEC_0_0_1,
  'data-pipeline': DATA_PIPELINE_SKILL_SPEC_0_0_1,
  'datalayer-email': DATALAYER_EMAIL_SKILL_SPEC_0_0_1,
  'datalayer-library-publish': DATALAYER_LIBRARY_PUBLISH_SKILL_SPEC_0_0_1,
  'datalayer-memory-add': DATALAYER_MEMORY_ADD_SKILL_SPEC_0_0_1,
  'datalayer-memory-delete': DATALAYER_MEMORY_DELETE_SKILL_SPEC_0_0_1,
  'datalayer-memory-list': DATALAYER_MEMORY_LIST_SKILL_SPEC_0_0_1,
  'datalayer-memory-search': DATALAYER_MEMORY_SEARCH_SKILL_SPEC_0_0_1,
  'datalayer-whoami': DATALAYER_WHOAMI_SKILL_SPEC_1_0_0,
  dining: DINING_SKILL_SPEC_0_0_1,
  events: EVENTS_SKILL_SPEC_0_0_1,
  'fare-and-stay-comparison': FARE_AND_STAY_COMPARISON_SKILL_SPEC_0_0_1,
  'field-survey': FIELD_SURVEY_SKILL_SPEC_0_0_1,
  github: GITHUB_SKILL_SPEC_0_0_1,
  'image-stock': IMAGE_STOCK_SKILL_SPEC_0_0_1,
  image: IMAGE_SKILL_SPEC_0_0_1,
  jokes: JOKES_SKILL_SPEC_0_0_1,
  'ledger-posting': LEDGER_POSTING_SKILL_SPEC_0_0_1,
  pdf: PDF_SKILL_SPEC_0_0_1,
  'product-metrics': PRODUCT_METRICS_SKILL_SPEC_0_0_1,
  'spend-control': SPEND_CONTROL_SKILL_SPEC_0_0_1,
  'text-summarizer': TEXT_SUMMARIZER_SKILL_SPEC_0_0_1,
  'travel-planning': TRAVEL_PLANNING_SKILL_SPEC_0_0_1,
  'ucp-buying': UCP_BUYING_SKILL_SPEC_0_0_1,
  video: VIDEO_SKILL_SPEC_0_0_1,
};

export function getSkillSpecs(): SkillSpec[] {
  return Object.values(SKILLS_CATALOG);
}

function resolveSkillId(skillId: string): string {
  if (skillId in SKILLS_CATALOG) return skillId;
  const idx = skillId.lastIndexOf(':');
  if (idx > 0) {
    const base = skillId.slice(0, idx);
    if (base in SKILLS_CATALOG) return base;
  }
  return skillId;
}

export function getSkillSpec(skillId: string): SkillSpec | undefined {
  return SKILLS_CATALOG[resolveSkillId(skillId)];
}
