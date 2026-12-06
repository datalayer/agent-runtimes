/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-agent-codemode` — codemode, as a capacity.
 *
 * Two plugins from one mould, because codemode is best understood as a
 * comparison: {@link AgentCodemodePlugin} mounts the `web-researcher-codemode-demo`
 * agent, whose MCP tools are converted into programmatic tools the model
 * composes in code; {@link AgentNoCodemodePlugin} mounts
 * `web-researcher`, the same tools raw. The codemode example mounts
 * both side by side and hands each pane the same task.
 *
 * The openers are the specs' own — the same first task on both sides, so
 * the example's two panes compare like with like.
 *
 * @module agents/plugins/agent-codemode
 */

import { defineAgentCapacityPlugin } from '../agent-capacity';

export const AGENT_CODEMODE_PLUGIN_NAME =
  '@datalayer/agent-plugin-agent-codemode';
export const AGENT_NO_CODEMODE_PLUGIN_NAME =
  '@datalayer/agent-plugin-agent-no-codemode';

export const AgentCodemodePlugin = defineAgentCapacityPlugin({
  key: 'codemode',
  displayName: 'Agent Codemode',
  description: 'MCP tools converted into programmatic tools.',
  specId: 'web-researcher-codemode-demo',
  octicon: 'code-square',
  emoji: '🧑‍💻',
  codemode: true,
});

export const AgentNoCodemodePlugin = defineAgentCapacityPlugin({
  key: 'no-codemode',
  displayName: 'Agent MCP Tools (No Codemode)',
  description: 'Raw MCP tools without codemode conversion.',
  specId: 'web-researcher',
  octicon: 'tools',
  emoji: '🔧',
  codemode: false,
});

export default AgentCodemodePlugin;
