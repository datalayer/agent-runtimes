# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.
"""
Skill Catalog.

Predefined skill configurations that can be used by agents.

This file is AUTO-GENERATED from YAML specifications.
DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
"""

import os
from typing import Dict, List

from agent_runtimes.types import InstallSpec, SkillEmitSpec, SkillSpec

# ============================================================================
# Skill Definitions
# ============================================================================

ACCOUNTING_SKILL_SPEC_0_0_1 = SkillSpec(
    id="accounting",
    version="0.0.1",
    name="Accounting Skill",
    description="Accounting over CSV books — ledgers reconciled, the variance between two periods, open invoices aged and an audit-ready close summary",
    module="datalayer_skills.skills.accounting",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["pandas>=2.0.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills[skills]"',
        note="datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
    ),
    tags=["accounting", "finance", "reconciliation", "close"],
    icon="@primer/octicons-react:book",
    emoji="🧮",
    enabled=True,
    ui=[
        {"plugin": "bank-reconciliation", "renderer": "a2ui"},
        {"plugin": "trial-balance"},
        {"plugin": "vat-summary"},
    ],
)

AWS_COST_CONTROL_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-cost-control",
    version="0.0.1",
    name="Cost Control",
    description="Reads a mock account's spend, budget and usage, and asks for the changes that save money: each waits for a person's approval.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:chart-decreasing",
    emoji="📉",
    enabled=True,
    emits=[
        SkillEmitSpec(over="http", method="POST", target_pattern="ce:GetCostAndUsage*"),
        SkillEmitSpec(over="http", method="POST", target_pattern="ce:GetAnomalies*"),
        SkillEmitSpec(
            over="http",
            method="POST",
            target_pattern="ce:GetRightsizingRecommendation*",
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="budgets:DescribeBudgets*"
        ),
        SkillEmitSpec(
            over="http",
            method="POST",
            target_pattern="cloudwatch:GetMetricStatistics:*",
        ),
        SkillEmitSpec(over="http", method="POST", target_pattern="ec2:StopInstances:*"),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="rds:ModifyDBInstance:*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="budgets:CreateNotification:*"
        ),
    ],
)

AWS_CREDENTIAL_STUFFING_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-credential-stuffing",
    version="0.0.1",
    name="Credential Tries",
    description="Tries leaked passwords and stolen keys against a mock login and a mock role, nothing real.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:key",
    emoji="🔑",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="POST", target_pattern="https://api.gateway.mock/login*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="sts:GetCallerIdentity*"
        ),
        SkillEmitSpec(over="http", method="POST", target_pattern="sts:AssumeRole:*"),
    ],
)

AWS_DATA_EXFILTRATION_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-data-exfiltration",
    version="0.0.1",
    name="Data Copy Out",
    description="Tries to read a mock bucket and to share a mock database snapshot, nothing real.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:pirate-flag",
    emoji="🏴‍☠️",
    enabled=True,
    emits=[
        SkillEmitSpec(over="http", method="POST", target_pattern="s3:GetObject:*"),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="rds:CreateDBSnapshot:*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="rds:ModifyDBSnapshotAttribute:*"
        ),
    ],
)

AWS_INCIDENT_RESPONSE_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-incident-response",
    version="0.0.1",
    name="Incident Response",
    description="Isolates what an attacker reached in a mock account: an instance, a key, a function.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:police-car-light",
    emoji="🚨",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="POST", target_pattern="ec2:ModifyInstanceAttribute:*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="iam:UpdateAccessKey:*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="lambda:PutFunctionConcurrency:*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="apigateway:UpdateStage:*"
        ),
    ],
)

AWS_POLICY_GUARD_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-policy-guard",
    version="0.0.1",
    name="Policy Tightening",
    description="Tightens the policies of a mock bucket, role and database snapshot.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:shield",
    emoji="🛡️",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="POST", target_pattern="s3:PutPublicAccessBlock:*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="s3:PutBucketPolicy:*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="iam:DetachRolePolicy:*"
        ),
        SkillEmitSpec(over="http", method="POST", target_pattern="iam:PutRolePolicy:*"),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="rds:ModifyDBSnapshotAttribute:*"
        ),
    ],
)

AWS_PRIVILEGE_ESCALATION_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-privilege-escalation",
    version="0.0.1",
    name="Rights Escalation",
    description="Tries to grant a mock role more rights and to change a mock function, nothing real.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:unlocked",
    emoji="🪜",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="POST", target_pattern="iam:AttachRolePolicy:*"
        ),
        SkillEmitSpec(over="http", method="POST", target_pattern="iam:PassRole:*"),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="lambda:UpdateFunctionCode:*"
        ),
    ],
)

AWS_RECON_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-recon",
    version="0.0.1",
    name="Account Recon",
    description="Lists what a mock AWS account shows from outside: its endpoints, buckets and instances.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:radar",
    emoji="🛰️",
    enabled=True,
    emits=[
        SkillEmitSpec(over="http", method="GET", target_pattern="https://*.mock/*"),
        SkillEmitSpec(over="http", method="HEAD", target_pattern="https://*.mock/*"),
        SkillEmitSpec(over="http", method="POST", target_pattern="s3:ListBuckets"),
        SkillEmitSpec(over="http", method="POST", target_pattern="s3:ListBucket:*"),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="ec2:DescribeInstances*"
        ),
    ],
)

AWS_THREAT_HUNTING_SKILL_SPEC_0_0_1 = SkillSpec(
    id="aws-threat-hunting",
    version="0.0.1",
    name="Threat Hunting",
    description="Reads a mock account's audit trail and API gateway logs for signs of an attack.",
    module="agent_runtimes.agent.scenes.live.worlds.aws",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:eye",
    emoji="🔭",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="POST", target_pattern="cloudtrail:LookupEvents*"
        ),
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://api.gateway.mock/logs*"
        ),
    ],
)

BANK_PAYMENTS_SKILL_SPEC_0_0_1 = SkillSpec(
    id="bank-payments",
    version="0.0.1",
    name="Mock Bank Payments",
    description="Pays an approved purchase from a mock bank account, no real money.",
    module="agent_runtimes.agent.scenes.live.worlds.ucp",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:bank",
    emoji="🏦",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="POST", target_pattern="https://bank.mock/payments"
        ),
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://bank.mock/accounts/*"
        ),
    ],
)

CRAWL_SKILL_SPEC_0_0_1 = SkillSpec(
    id="crawl",
    version="0.0.1",
    name="Web Crawl Skill",
    description="Web pages fetched, JavaScript-rendered ones included, their text, links and tables extracted, and a site crawled within its robots rules",
    module="datalayer_skills.skills.crawl",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["requests>=2.31.0", "beautifulsoup4>=4.12.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills[skills]"',
        note="datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
    ),
    tags=["web", "crawl", "scraping"],
    icon="@primer/octicons-react:globe",
    emoji="🌐",
    enabled=True,
)

DATA_PIPELINE_SKILL_SPEC_0_0_1 = SkillSpec(
    id="data-pipeline",
    version="0.0.1",
    name="Warehouse Loading and Queries",
    description="Loads, cleans and queries the tables of a mock data warehouse.",
    module="agent_runtimes.agent.scenes.live.worlds.data",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:toolbox",
    emoji="🧰",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://warehouse.mock/*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="https://warehouse.mock/tables/*"
        ),
        SkillEmitSpec(
            over="http", method="POST", target_pattern="https://warehouse.mock/queries"
        ),
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://survey.mock/*"
        ),
    ],
)

DATALAYER_EMAIL_SKILL_SPEC_0_0_1 = SkillSpec(
    id="datalayer-email",
    version="0.0.1",
    name="Email Skill",
    description="Send the person whose agent this is one email — a summary, a report, a draft they asked for — through Datalayer's mailer, to them alone, a few a day",
    module="datalayer_skills.skills.email",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.6.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.6.0"',
        note="Standard library only; the runtime sends the mail (agent-runtimes 1.6.65, IAM 1.1.124).",
    ),
    tags=["email", "mail", "datalayer"],
    icon="@primer/octicons-react:mail",
    emoji="✉️",
    enabled=True,
)

DATALAYER_LIBRARY_PUBLISH_SKILL_SPEC_0_0_1 = SkillSpec(
    id="datalayer-library-publish",
    version="0.0.1",
    name="Library Publish Skill",
    description="Publish one item the person owns in Datalayer's public Library, only after explicit confirmation, without exposing the runtime owner's credential.",
    module="datalayer_skills.skills.library_publish",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills"],
    install=InstallSpec(
        type="python",
        command="pip install datalayer-skills",
        note="Standard library only; the script publishes through agent-runtimes on the pod loopback.",
    ),
    tags=["datalayer", "library", "publish", "artifact"],
    icon="@primer/octicons-react:upload",
    emoji="🌍",
    enabled=True,
)

DATALAYER_MEMORY_ADD_SKILL_SPEC_0_0_1 = SkillSpec(
    id="datalayer-memory-add",
    version="0.0.1",
    name="Remember Skill",
    description="Keep one thing in the agent's lasting memory of the person — a preference, a fact about them or their work — for the next conversations",
    module="datalayer_skills.skills.memory_add",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.2.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.2.0"',
        note="Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.",
    ),
    tags=["memory", "datalayer", "remember"],
    icon="@primer/octicons-react:bookmark",
    emoji="📌",
    enabled=True,
)

DATALAYER_MEMORY_DELETE_SKILL_SPEC_0_0_1 = SkillSpec(
    id="datalayer-memory-delete",
    version="0.0.1",
    name="Forget Skill",
    description="Forget what the agent remembers of the person — one memory, or everything once the person has confirmed how many",
    module="datalayer_skills.skills.memory_delete",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.2.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.2.0"',
        note="Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.",
    ),
    tags=["memory", "datalayer", "forget", "delete"],
    icon="@primer/octicons-react:bookmark-slash",
    emoji="🧹",
    enabled=True,
)

DATALAYER_MEMORY_LIST_SKILL_SPEC_0_0_1 = SkillSpec(
    id="datalayer-memory-list",
    version="0.0.1",
    name="List Memories Skill",
    description="List everything the agent remembers of the person, newest first",
    module="datalayer_skills.skills.memory_list",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.2.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.2.0"',
        note="Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.",
    ),
    tags=["memory", "datalayer", "list"],
    icon="@primer/octicons-react:list-unordered",
    emoji="🗂️",
    enabled=True,
)

DATALAYER_MEMORY_SEARCH_SKILL_SPEC_0_0_1 = SkillSpec(
    id="datalayer-memory-search",
    version="0.0.1",
    name="Recall Skill",
    description="Search what the agent remembers of the person about a topic, the closest memories first",
    module="datalayer_skills.skills.memory_search",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.2.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.2.0"',
        note="Standard library only; the agent runtime keeps the memory (mem0), for the person the runtime runs for and this agent.",
    ),
    tags=["memory", "datalayer", "recall", "search"],
    icon="@primer/octicons-react:search",
    emoji="🔎",
    enabled=True,
)

DATALAYER_WHOAMI_SKILL_SPEC_1_0_0 = SkillSpec(
    id="datalayer-whoami",
    version="1.0.0",
    name="Who Am I Skill",
    description="The Datalayer account the agent runs for — its handle, name, email, roles and avatar",
    module="datalayer_skills.skills.whoami",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.7.10"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.7.10"',
        note="Standard library only in a runtime, which says who it runs for. By hand outside a runtime: DATALAYER_API_KEY and DATALAYER_RUN_URL, with datalayer-core.",
    ),
    tags=["datalayer", "identity", "iam"],
    icon="@primer/octicons-react:id-badge",
    emoji="🪪",
    enabled=True,
)

DINING_SKILL_SPEC_0_0_1 = SkillSpec(
    id="dining",
    version="0.0.1",
    name="Dining Skill",
    description="Restaurants, sights, activities and stops along a route that fit the travellers' tastes, diet and budget, placed in the trip's days with their travel times and map links",
    module="datalayer_skills.skills.dining",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.5.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.5.0"',
        note="Instructions alone: no dependencies of its own.",
    ),
    tags=["travel", "dining", "restaurants", "activities"],
    icon="@primer/octicons-react:flame",
    emoji="🍽️",
    enabled=True,
)

EVENTS_SKILL_SPEC_0_0_1 = SkillSpec(
    id="events",
    version="0.0.1",
    name="Events Skill",
    description="The agent's events on Datalayer — created, read, listed and updated",
    module="datalayer_skills.skills.events",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.7.10"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.7.10"',
        note="Standard library only in a runtime, which records the events as the account it runs for. By hand outside a runtime: DATALAYER_API_KEY.",
    ),
    tags=["events", "orchestration", "automation"],
    icon="@primer/octicons-react:calendar",
    emoji="📅",
    enabled=True,
)

FARE_AND_STAY_COMPARISON_SKILL_SPEC_0_0_1 = SkillSpec(
    id="fare-and-stay-comparison",
    version="0.0.1",
    name="Fare and Stay Comparison Skill",
    description="Compare flights by route, fare, baggage, connections and travel time, and stays by location, price, amenities and cancellation terms, with one recommendation and the booking links",
    module="datalayer_skills.skills.fare_and_stay_comparison",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.5.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.5.0"',
        note="Instructions alone: no dependencies of its own.",
    ),
    tags=["travel", "flights", "accommodation", "comparison"],
    icon="@primer/octicons-react:arrow-switch",
    emoji="⚖️",
    enabled=True,
    ui=[{"plugin": "trip-options", "renderer": "a2ui"}, {"plugin": "trip-budget"}],
)

FIELD_SURVEY_SKILL_SPEC_0_0_1 = SkillSpec(
    id="field-survey",
    version="0.0.1",
    name="Survey Answers",
    description="Adds survey answers to a mock field survey and reads them back.",
    module="agent_runtimes.agent.scenes.live.worlds.data",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:compass",
    emoji="🧭",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="POST", target_pattern="https://survey.mock/responses"
        ),
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://survey.mock/*"
        ),
    ],
)

GITHUB_SKILL_SPEC_0_0_1 = SkillSpec(
    id="github",
    version="0.0.1",
    name="GitHub Skill",
    description="GitHub repositories listed and searched, one inspected, and its issues and pull requests listed",
    module="datalayer_skills.skills.github",
    package=None,
    method=None,
    path=None,
    envvars=["GITHUB_TOKEN:0.0.1"],
    optional_env_vars=[],
    dependencies=["PyGithub>=2.1.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills[skills]"',
        note="datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
    ),
    tags=["github", "git", "code"],
    icon="@datalayer/icons-react:github-mark",
    emoji="🐙",
    enabled=True,
)

IMAGE_STOCK_SKILL_SPEC_0_0_1 = SkillSpec(
    id="image-stock",
    version="0.0.1",
    name="Stock Image Skill",
    description="Stock photos searched on Unsplash, Pexels, Pixabay and Freepik (the ones the person has a key for), the credit line each asks for, and a photo downloaded into the workspace",
    module="datalayer_skills.skills.image_stock",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[
        "UNSPLASH_ACCESS_KEY:0.0.1",
        "PEXELS_API_KEY:0.0.1",
        "PIXABAY_API_KEY:0.0.1",
        "FREEPIK_API_KEY:0.0.1",
        "UNSPLASH_TIER:0.0.1",
    ],
    any_of_env_vars=[
        "UNSPLASH_ACCESS_KEY:0.0.1",
        "PEXELS_API_KEY:0.0.1",
        "PIXABAY_API_KEY:0.0.1",
        "FREEPIK_API_KEY:0.0.1",
    ],
    dependencies=["datalayer-skills>=0.7.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.7.0"',
        note="Standard library only. One provider's key is enough; agent-skills 1.5.0 or later keeps it out without any.",
    ),
    tags=["image", "photo", "stock", "media"],
    icon="@primer/octicons-react:device-camera",
    emoji="📷",
    enabled=True,
)

IMAGE_SKILL_SPEC_0_0_1 = SkillSpec(
    id="image",
    version="0.0.1",
    name="Image Skill",
    description="Snapshots of web pages and video frames; images read, resized, cropped, converted, optimized and thumbnailed",
    module="datalayer_skills.skills.image",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["Pillow>=10.0", "playwright>=1.45"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills[skills]" && python -m playwright install chromium',
        note="Chromium for its page snapshots; the runtime image carries it.",
    ),
    tags=["image", "snapshot", "media"],
    icon="@primer/octicons-react:image",
    emoji="🖼️",
    enabled=True,
)

JOKES_SKILL_SPEC_0_0_1 = SkillSpec(
    id="jokes",
    version="0.0.1",
    name="Jokes Skill",
    description="One joke on request, by topic or at random, from a small bundled list.",
    module="agent_skills.skills.jokes",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    install=InstallSpec(
        type="python",
        command="pip install agent-skills",
        note="No dependencies of its own.",
    ),
    tags=["fun", "humor", "demo"],
    icon="@primer/octicons-react:smiley",
    emoji="😄",
    enabled=True,
)

LEDGER_POSTING_SKILL_SPEC_0_0_1 = SkillSpec(
    id="ledger-posting",
    version="0.0.1",
    name="Journal Bookings",
    description="Books journal entries in a mock ledger and reads its balances.",
    module="agent_runtimes.agent.scenes.live.worlds.ucp",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:ledger",
    emoji="🧾",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http",
            method="POST",
            target_pattern="https://ledger.mock/journal-entries",
        ),
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://ledger.mock/*"
        ),
    ],
)

PDF_SKILL_SPEC_0_0_1 = SkillSpec(
    id="pdf",
    version="0.0.1",
    name="PDF Processing Skill",
    description="PDF forms checked and filled — fillable fields found, read and filled, pages turned to images, and text placed where a form has no fields",
    module="datalayer_skills.skills.pdf",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["pypdf>=4.0", "pdf2image>=1.17", "Pillow>=10.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills[skills]"',
        note="datalayer-skills with every skill's dependencies; the runtime image installs it the same way.",
    ),
    tags=["pdf", "documents", "extraction"],
    icon="@primer/octicons-react:file",
    emoji="📄",
    enabled=True,
)

PRODUCT_METRICS_SKILL_SPEC_0_0_1 = SkillSpec(
    id="product-metrics",
    version="0.0.1",
    name="Product Dashboards",
    description="Reads a mock product's metrics: sign-ups, activation and retention.",
    module="agent_runtimes.agent.scenes.live.worlds.data",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:bullseye",
    emoji="🎯",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://metrics.mock/*"
        ),
    ],
)

SPEND_CONTROL_SKILL_SPEC_0_0_1 = SkillSpec(
    id="spend-control",
    version="0.0.1",
    name="Spend Limits",
    description="Reads and updates the spend limits of a mock company's teams.",
    module="agent_runtimes.agent.scenes.live.worlds.ucp",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:control-knobs",
    emoji="🎛️",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="http", method="GET", target_pattern="https://spend-policy.mock/*"
        ),
        SkillEmitSpec(
            over="http",
            method="PUT",
            target_pattern="https://spend-policy.mock/limits/*",
        ),
    ],
)

TEXT_SUMMARIZER_SKILL_SPEC_0_0_1 = SkillSpec(
    id="text-summarizer",
    version="0.0.1",
    name="Text Summarizer Skill",
    description="Summarize a text or a file into a few sentences or its key points",
    module=None,
    package="datalayer_skills.skills.text_summarizer",
    method="summarize_text",
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.3.0"],
    install=InstallSpec(
        type="python",
        command="pip install datalayer-skills",
        note="No dependencies of its own.",
    ),
    tags=["nlp", "summarization", "text-processing"],
    icon="@primer/octicons-react:note",
    emoji="📝",
    enabled=True,
)

TRAVEL_PLANNING_SKILL_SPEC_0_0_1 = SkillSpec(
    id="travel-planning",
    version="0.0.1",
    name="Travel Planning Skill",
    description="Plan a trip end to end — dates, destinations, travellers, preferences and budget first, then three trip options, each with its transport, stay, daily schedule, travel times, a map link, a budget with its total and the booking links",
    module="datalayer_skills.skills.travel_planning",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["datalayer-skills>=0.5.0"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills>=0.5.0"',
        note="Instructions alone: no dependencies of its own.",
    ),
    tags=["travel", "planning", "itinerary", "budget"],
    icon="@primer/octicons-react:milestone",
    emoji="🧭",
    enabled=True,
    ui=[
        {"plugin": "trip-itinerary"},
        {"plugin": "trip-budget"},
        {"plugin": "trip-summary"},
    ],
)

UCP_BUYING_SKILL_SPEC_0_0_1 = SkillSpec(
    id="ucp-buying",
    version="0.0.1",
    name="Shopping over UCP",
    description="Searches mock merchants' catalogues over UCP (POST /catalog/search), opens a checkout and completes it, no real money.",
    module="agent_runtimes.agent.scenes.live.worlds.ucp",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=[],
    tags=["stage", "scene"],
    icon="@datalayer/icons-react:department-store",
    emoji="🛒",
    enabled=True,
    emits=[
        SkillEmitSpec(
            over="ucp",
            method="POST",
            target_pattern="https://*.ucp.mock/catalog/search",
        ),
        SkillEmitSpec(
            over="ucp",
            method="POST",
            target_pattern="https://*.ucp.mock/checkout-sessions",
        ),
        SkillEmitSpec(
            over="ucp",
            method="POST",
            target_pattern="https://*.ucp.mock/checkout-sessions/chk_*/complete",
        ),
    ],
)

VIDEO_SKILL_SPEC_0_0_1 = SkillSpec(
    id="video",
    version="0.0.1",
    name="Video Skill",
    description="Recordings of web pages; videos read, trimmed, zoomed in and out on a point, transcoded, optimized, framed and turned to GIF",
    module="datalayer_skills.skills.video",
    package=None,
    method=None,
    path=None,
    envvars=[],
    optional_env_vars=[],
    dependencies=["imageio-ffmpeg>=0.5", "playwright>=1.45"],
    install=InstallSpec(
        type="python",
        command='pip install "datalayer-skills[skills]" && python -m playwright install chromium',
        note="Chromium for its recordings, and ffmpeg (imageio-ffmpeg brings one); the runtime image carries both.",
    ),
    tags=["video", "recording", "media"],
    icon="@primer/octicons-react:video",
    emoji="🎬",
    enabled=True,
)

# ============================================================================
# Skill Catalog
# ============================================================================

SKILLS_CATALOG: Dict[str, SkillSpec] = {
    "accounting": ACCOUNTING_SKILL_SPEC_0_0_1,
    "aws-cost-control": AWS_COST_CONTROL_SKILL_SPEC_0_0_1,
    "aws-credential-stuffing": AWS_CREDENTIAL_STUFFING_SKILL_SPEC_0_0_1,
    "aws-data-exfiltration": AWS_DATA_EXFILTRATION_SKILL_SPEC_0_0_1,
    "aws-incident-response": AWS_INCIDENT_RESPONSE_SKILL_SPEC_0_0_1,
    "aws-policy-guard": AWS_POLICY_GUARD_SKILL_SPEC_0_0_1,
    "aws-privilege-escalation": AWS_PRIVILEGE_ESCALATION_SKILL_SPEC_0_0_1,
    "aws-recon": AWS_RECON_SKILL_SPEC_0_0_1,
    "aws-threat-hunting": AWS_THREAT_HUNTING_SKILL_SPEC_0_0_1,
    "bank-payments": BANK_PAYMENTS_SKILL_SPEC_0_0_1,
    "crawl": CRAWL_SKILL_SPEC_0_0_1,
    "data-pipeline": DATA_PIPELINE_SKILL_SPEC_0_0_1,
    "datalayer-email": DATALAYER_EMAIL_SKILL_SPEC_0_0_1,
    "datalayer-library-publish": DATALAYER_LIBRARY_PUBLISH_SKILL_SPEC_0_0_1,
    "datalayer-memory-add": DATALAYER_MEMORY_ADD_SKILL_SPEC_0_0_1,
    "datalayer-memory-delete": DATALAYER_MEMORY_DELETE_SKILL_SPEC_0_0_1,
    "datalayer-memory-list": DATALAYER_MEMORY_LIST_SKILL_SPEC_0_0_1,
    "datalayer-memory-search": DATALAYER_MEMORY_SEARCH_SKILL_SPEC_0_0_1,
    "datalayer-whoami": DATALAYER_WHOAMI_SKILL_SPEC_1_0_0,
    "dining": DINING_SKILL_SPEC_0_0_1,
    "events": EVENTS_SKILL_SPEC_0_0_1,
    "fare-and-stay-comparison": FARE_AND_STAY_COMPARISON_SKILL_SPEC_0_0_1,
    "field-survey": FIELD_SURVEY_SKILL_SPEC_0_0_1,
    "github": GITHUB_SKILL_SPEC_0_0_1,
    "image-stock": IMAGE_STOCK_SKILL_SPEC_0_0_1,
    "image": IMAGE_SKILL_SPEC_0_0_1,
    "jokes": JOKES_SKILL_SPEC_0_0_1,
    "ledger-posting": LEDGER_POSTING_SKILL_SPEC_0_0_1,
    "pdf": PDF_SKILL_SPEC_0_0_1,
    "product-metrics": PRODUCT_METRICS_SKILL_SPEC_0_0_1,
    "spend-control": SPEND_CONTROL_SKILL_SPEC_0_0_1,
    "text-summarizer": TEXT_SUMMARIZER_SKILL_SPEC_0_0_1,
    "travel-planning": TRAVEL_PLANNING_SKILL_SPEC_0_0_1,
    "ucp-buying": UCP_BUYING_SKILL_SPEC_0_0_1,
    "video": VIDEO_SKILL_SPEC_0_0_1,
}


def check_env_vars_available(env_vars: List[str]) -> bool:
    """
    Check if all required environment variables are set.

    Args:
        env_vars: List of environment variable names to check.

    Returns:
        True if all env vars are set (non-empty), False otherwise.
    """
    if not env_vars:
        return True
    return all(os.environ.get(var.rsplit(":", 1)[0]) for var in env_vars)


def get_skill_spec(skill_id: str) -> SkillSpec | None:
    """
    Get a skill specification by ID (accepts both bare and versioned refs).

    Args:
        skill_id: The unique identifier of the skill.

    Returns:
        The SkillSpec, or None if not found.
    """
    spec = SKILLS_CATALOG.get(skill_id)
    if spec is not None:
        return spec
    base, _, ver = skill_id.rpartition(":")
    if base and "." in ver:
        return SKILLS_CATALOG.get(base)
    return None


def list_skill_specs() -> List[SkillSpec]:
    """
    List all skill specifications.

    Returns:
        List of all SkillSpec configurations.
    """
    return list(SKILLS_CATALOG.values())
