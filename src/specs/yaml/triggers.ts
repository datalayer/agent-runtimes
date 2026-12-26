/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The triggers of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  event:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: event\nversion: 0.0.1\nname: Event-Based\ndescription: >-\n  Trigger on specific events such as a webhook call, API request,\n  database change, file upload, or email arrival.\ntype: event\nfields:\n  - name: event_source\n    label: Event Source URL\n    type: string\n    required: false\n    placeholder: "https://helpdesk.example.com/webhooks"\n    help: "Allowed event source URL (leave empty to allow any source)"\n  - name: event\n    label: Event Name\n    type: string\n    required: false\n    placeholder: "email_received"\n  - name: description\n    label: Description\n    type: string\n    required: false\n    placeholder: "Description (e.g. \'Triggered on incoming email\')"\n  - name: prompt\n    label: Trigger Prompt\n    type: string\n    required: false\n    placeholder: "Handle the incoming event and execute the agent end-to-end."\n',
  once: '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: once\nversion: 0.0.1\nname: Run Once\ndescription: Execute agent immediately after deployment.\ntype: once\nfields:\n  - name: prompt\n    label: Trigger Prompt\n    type: string\n    required: false\n    placeholder: "Start when requested by a user and complete the agent once."\n',
  schedule:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: schedule\nversion: 0.0.1\nname: Schedule\ndescription: >-\n  Run on a recurring schedule using a cron expression\n  (e.g. daily at 9 AM, every Monday, monthly on the 1st).\ntype: schedule\nfields:\n  - name: cron\n    label: Cron Expression\n    type: string\n    required: true\n    placeholder: "0 9 * * * (every day at 9 AM)"\n    font: mono\n  - name: description\n    label: Description\n    type: string\n    required: false\n    placeholder: "Description (e.g. \'Monthly sales report\')"\n  - name: prompt\n    label: Trigger Prompt\n    type: string\n    required: false\n    placeholder: "Run the scheduled agent and produce the configured deliverable."\n',
};

export default SPECS;
