/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-agent-mcp` — the capacity, as a plugin.
 *
 * Mounts the `web-investigator` agent and offers what it is worth asking. Cast
 * from the shared capacity mould; see `agents/plugins/agent-capacity`.
 *
 * The openers are the spec's own.
 *
 * @module agents/plugins/agent-mcp
 */

import { defineAgentCapacityPlugin } from '../agent-capacity';

export const AGENT_MCP_PLUGIN_NAME = '@datalayer/agent-plugin-agent-mcp';

export const AgentMcpPlugin = defineAgentCapacityPlugin({
  key: 'mcp',
  displayName: 'Agent MCP',
  description: 'Agent MCP',
  specId: 'web-investigator',
  octicon: 'plug',
  emoji: '🔌',
});

export default AgentMcpPlugin;
