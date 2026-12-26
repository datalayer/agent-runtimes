/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The outputs of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  components:
    "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: components\nversion: 0.0.1\nname: Components\ndescription: >-\n  Deliver results as components of the catalog drawn under the answer: the\n  sources as cards that open, a comparison as a table, a series as a chart,\n  a choice as buttons that answer the application. Over A2A, one A2UI surface\n  per artifact (`application/json+a2ui`, A2UI's media type).\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: browser\nsupports_template: false\nsupports_storage: false\nmime_types:\n  - application/json+a2ui\n",
  csv: '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: csv\nversion: 0.0.1\nname: CSV\ndescription: >-\n  Deliver results as a CSV file for easy import into spreadsheets,\n  data pipelines, or other analysis tools.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: true\n\nicon: table\nsupports_template: false\nsupports_storage: true\nmime_types:\n  - text/csv\n',
  dashboard:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: dashboard\nversion: 0.0.1\nname: Dashboard\ndescription: >-\n  Deliver results as an interactive dashboard with charts,\n  tables, and filter controls rendered in the browser.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: graph\nsupports_template: true\nsupports_storage: true\nmime_types:\n  - text/html\n  - application/json\n',
  database:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: database\nversion: 0.0.1\nname: Database\ndescription: >-\n  Write results back to a SQL or NoSQL store, where the rest of the\n  business already reads from rather than into a file somebody must find.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: database\nsupports_template: false\nsupports_storage: true\nmime_types:\n  - application/sql\n  - application/json\n',
  document:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: document\nversion: 0.0.1\nname: Document\ndescription: >-\n  Deliver results as a structured document (PDF, DOCX, or Markdown)\n  suitable for sharing, archiving, or regulatory compliance.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: file\nsupports_template: true\nsupports_storage: true\nmime_types:\n  - application/pdf\n  - application/vnd.openxmlformats-officedocument.wordprocessingml.document\n  - text/markdown\n',
  email:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: email\nversion: 0.0.1\nname: Email\ndescription: >-\n  Send results as an email attachment or inline HTML body.\n  Supports rich formatting with embedded tables and charts.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: mail\nsupports_template: true\nsupports_storage: false\nmime_types:\n  - text/html\n  - application/pdf\n',
  json: '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: json\nversion: 0.0.1\nname: JSON\ndescription: >-\n  Deliver results as structured JSON data, suitable for\n  programmatic consumption by APIs, pipelines, or dashboards.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: true\n\nicon: code\nsupports_template: false\nsupports_storage: true\nmime_types:\n  - application/json\n',
  notebook:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: notebook\nversion: 0.0.1\nname: Notebook\ndescription: >-\n  Deliver results as a Jupyter notebook with executable cells,\n  inline visualizations, and rich markdown narrative.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: file-code\nsupports_template: true\nsupports_storage: true\nmime_types:\n  - application/x-ipynb+json\n',
  spreadsheet:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: spreadsheet\nversion: 0.0.1\nname: Spreadsheet\ndescription: >-\n  Deliver results as an Excel spreadsheet with formatted tables,\n  charts, and multiple sheets for structured analysis.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: table\nsupports_template: true\nsupports_storage: true\nmime_types:\n  - application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\n',
  webhook:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: webhook\nversion: 0.0.1\nname: Webhook\ndescription: >-\n  Push results to any HTTP endpoint as they are produced, so a run\n  can hand its answer straight to whatever is waiting for it.\n# Not offered on the platform yet: the integrations page lists it as not available.\nenabled: false\n\nicon: globe\nsupports_template: true\nsupports_storage: false\nmime_types:\n  - application/json\n  - text/plain\n',
};

export default SPECS;
