/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-agent-codemode` — codemode, as a capacity.
 *
 * Two plugins from one mould, because codemode is best understood as a
 * comparison. Both mount the `web-investigator` agent, the launch saying the
 * side: {@link AgentCodemodePlugin} launches it in codemode, its MCP tools
 * converted into programmatic tools the model composes in code;
 * {@link AgentNoCodemodePlugin} launches it with the same tools raw. The
 * codemode example mounts both side by side and hands each pane the same task.
 *
 * The openers are the same on both sides, so the example's two panes compare
 * like with like: the first one is a task of several searches, which codemode
 * runs in one sandbox step.
 *
 * @module agents/plugins/agent-codemode
 */

import { defineAgentCapacityPlugin } from '../agent-capacity';

/** The same openers on both sides of the comparison. */
const COMPARISON_SUGGESTIONS = [
  {
    text: 'Three searches',
    message:
      'Run three web searches (Datalayer notebooks, Datalayer runtimes, Datalayer AI agents), extract the top result of each, and store the key points of all three in a variable named about_datalayer in the sandbox.',
  },
  {
    text: 'Three-source report',
    message:
      'Research current best practices for AI agents across three sources and return a concise report.',
  },
  {
    text: 'Compare two sources',
    message:
      'Compare what two web sources say about the Model Context Protocol and summarize the differences.',
  },
];

export const AGENT_CODEMODE_PLUGIN_NAME =
  '@datalayer/agent-plugin-agent-codemode';
export const AGENT_NO_CODEMODE_PLUGIN_NAME =
  '@datalayer/agent-plugin-agent-no-codemode';

export const AgentCodemodePlugin = defineAgentCapacityPlugin({
  key: 'codemode',
  displayName: 'Agent Codemode',
  description: 'MCP tools converted into programmatic tools.',
  specId: 'web-investigator',
  octicon: 'code-square',
  emoji: '🧑‍💻',
  codemode: true,
  suggestions: COMPARISON_SUGGESTIONS,
});

export const AgentNoCodemodePlugin = defineAgentCapacityPlugin({
  key: 'no-codemode',
  displayName: 'Agent MCP Tools (No Codemode)',
  description: 'Raw MCP tools without codemode conversion.',
  specId: 'web-investigator',
  octicon: 'tools',
  emoji: '🔧',
  codemode: false,
  suggestions: COMPARISON_SUGGESTIONS,
});

export default AgentCodemodePlugin;
