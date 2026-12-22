/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The notifications of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  'api-push':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: api-push\nversion: 0.0.1\nname: API Push\ndescription: >-\n  Push results to an external API endpoint via HTTP POST.\n  Useful for integrating with downstream services, data warehouses,\n  or event-driven architectures.\nicon: upload\navailable: false\ncoming_soon: true\nfields:\n  - name: url\n    label: Endpoint URL\n    type: string\n    required: true\n    placeholder: "https://api.example.com/agent-results"\n  - name: secret\n    label: Signing Secret\n    type: string\n    required: false\n    placeholder: "Optional HMAC secret for payload signing"\n  - name: include_output\n    label: Include Output\n    type: boolean\n    required: false\n    default: true\n',
  email:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: email\nversion: 0.0.1\nname: Email\ndescription: >-\n  Send notifications via email when agent events occur.\n  Supports completion alerts, failure reports, and summary digests.\nicon: mail\navailable: true\nfields:\n  - name: recipients\n    label: Recipients\n    type: string\n    required: true\n    placeholder: "ops@company.com, team-lead@company.com"\n  - name: subject_template\n    label: Subject Template\n    type: string\n    required: false\n    placeholder: "[Agent] {{agent_name}} — {{event_type}}"\n  - name: include_output\n    label: Include Output\n    type: boolean\n    required: false\n    default: true\n',
  slack:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: slack\nversion: 0.0.1\nname: Slack\ndescription: >-\n  Post notifications to a Slack channel or direct message when\n  agent events occur. Supports rich message formatting with blocks.\nicon: bell\navailable: true\nfields:\n  - name: channel\n    label: Channel\n    type: string\n    required: true\n    placeholder: "#sales-analytics"\n  - name: mention_on_failure\n    label: Mention on Failure\n    type: string\n    required: false\n    placeholder: "@oncall-team"\n  - name: include_output\n    label: Include Output\n    type: boolean\n    required: false\n    default: false\n',
  teams:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: teams\nversion: 0.0.1\nname: Teams\ndescription: >-\n  Post notifications to a Microsoft Teams channel via incoming\n  webhook connector when agent events occur.\nicon: bell\navailable: false\ncoming_soon: true\nfields:\n  - name: webhook_url\n    label: Webhook URL\n    type: string\n    required: true\n    placeholder: "https://outlook.office.com/webhook/..."\n  - name: include_output\n    label: Include Output\n    type: boolean\n    required: false\n    default: false\n',
  webhook:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: webhook\nversion: 0.0.1\nname: Webhook\ndescription: >-\n  Send notifications to a custom HTTP endpoint via POST request.\n  Payload includes event type, agent metadata, and optional output.\nicon: bell\navailable: false\ncoming_soon: true\nfields:\n  - name: url\n    label: Webhook URL\n    type: string\n    required: true\n    placeholder: "https://api.example.com/agent-events"\n  - name: secret\n    label: Signing Secret\n    type: string\n    required: false\n    placeholder: "Optional HMAC secret for payload signing"\n  - name: include_output\n    label: Include Output\n    type: boolean\n    required: false\n    default: true\n',
};

export default SPECS;
