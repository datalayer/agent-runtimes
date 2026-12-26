/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The ui-renderers of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  a2ui: '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# UI Renderer Specification: A2UI\n#\n# How a UI plugin\'s interface reaches a host that is not Datalayer\'s own page\n# (R8). Not an interface: a UI plugin (`agentspecs/ui`) says the\n# renderers it may be exposed through, and an application names, per plugin,\n# the one it uses.\n\nid: "a2ui"\nversion: 0.0.1\nname: A2UI\ndescription: >-\n  An agent describes an interface — a form, a table, a card — as a tree of components from a catalogue the host allows, and the host renders it; what the user does in it comes back to the agent as an action.\ndocs_url: "https://a2ui.org/"\n# Whether an application may be exposed through it today.\nenabled: true\n',
  'mcp-apps':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# UI Renderer Specification: MCP Apps\n#\n# How a UI plugin\'s interface reaches a host that is not Datalayer\'s own page\n# (R8). Not an interface: a UI plugin (`agentspecs/ui`) says the\n# renderers it may be exposed through, and an application names, per plugin,\n# the one it uses.\n\nid: "mcp-apps"\nversion: 0.0.1\nname: MCP Apps\ndescription: >-\n  An MCP server ships an interactive app with a tool: the host renders it in a sandboxed frame beside the conversation, and the app calls the server\'s tools through the host.\ndocs_url: "https://modelcontextprotocol.io/docs/extensions/apps"\n# Whether an application may be exposed through it today.\nenabled: false\n',
  'mcp-ui':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# UI Renderer Specification: MCP UI\n#\n# How a UI plugin\'s interface reaches a host that is not Datalayer\'s own page\n# (R8). Not an interface: a UI plugin (`agentspecs/ui`) says the\n# renderers it may be exposed through, and an application names, per plugin,\n# the one it uses.\n\nid: "mcp-ui"\nversion: 0.0.1\nname: MCP UI\ndescription: >-\n  An MCP tool answers with a UI resource — HTML, a remote page or a component — that the host renders in place of plain text.\ndocs_url: "https://mcpui.dev/"\n# Whether an application may be exposed through it today.\nenabled: false\n',
};

export default SPECS;
