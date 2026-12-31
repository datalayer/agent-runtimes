/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The examples' groups, in the menu's order, and the group of each example
 * by its id: a module of its own so the order can be tested without the
 * examples shell.
 *
 * @module examples/exampleGroups
 */

export const EXAMPLE_GROUP_ORDER = [
  'Agent',
  'Agents',
  'Avatar',
  'A2UI',
  'A2A',
  'Personal Agent Protocol',
  'Web Bot Auth',
  'UCP',
  'MCP Apps',
  'Shield',
  'AG-UI',
  'Chat',
  'Document',
  'Notebook',
  'Capabilities',
  'Cell',
  'CopilotKit',
  'Navigation',
] as const;

/** The Agent group: the shells, the workspace, an agent beside its computer, the Agent Agent, the strategy. */
const AGENT_EXAMPLES = new Set([
  'AgentShellExample',
  'AgentWorkspaceExample',
  'AgentComputerExample',
  'AgentUiExample',
  'AgentStrategyExample',
]);

export const getExampleGroup = (id: string): string => {
  // The Agent examples together, first: the
  // shells, the workspace, an agent beside its computer, the Agent
  // Agent, the strategy.
  if (AGENT_EXAMPLES.has(id)) return 'Agent';
  // The library of specs, the scenes of the catalogue and the decks: the
  // Agents group.
  if (
    id === 'AgentspecsExample' ||
    id === 'ScenesExample' ||
    id === 'AgentDecksExample'
  ) {
    return 'Agents';
  }
  if (id.startsWith('A2Ui')) return 'A2UI';
  // Agents reached over the A2A protocol: their own category, after A2UI.
  if (id.startsWith('AgentA2A')) return 'A2A';
  if (id.startsWith('Poppy')) return 'Personal Agent Protocol';
  // The other agent protocols' examples, a group per protocol: signed requests, a UCP checkout.
  if (id === 'ProtocolSignedRequestsExample') return 'Web Bot Auth';
  if (id === 'ProtocolUcpCheckoutExample') return 'UCP';
  // The apps an MCP server ships with its tools: a host of them, and a chat
  // per example server.
  if (id.startsWith('McpApps')) return 'MCP Apps';
  // The Shield: a native agent behind it, and its policy.
  if (id.startsWith('Shield')) return 'Shield';
  if (id.startsWith('AgUi')) return 'AG-UI';
  if (id.startsWith('CopilotKit')) return 'CopilotKit';
  // Each remaining Agent* example demonstrates one capability of the
  // runtime: checkpoints, hooks, memory, guardrails…
  if (id.startsWith('Agent')) return 'Capabilities';
  // The floating assistant's avatar, and its gallery: before the chat they wrap.
  if (id.startsWith('Avatar')) return 'Avatar';
  if (id.startsWith('Chat') || id === 'VoiceChatExample') return 'Chat';
  // The document examples: the ones on the Lexical editor, and the page
  // with a document on it.
  if (id.startsWith('Lexical') || id.startsWith('Document')) return 'Document';
  if (id.startsWith('Notebook') || id === 'DatalayerNotebookExample')
    return 'Notebook';
  // Core's navigation hooks, with a router and without one.
  if (id === 'ReactRouterExample' || id === 'NativeNavigationExample')
    return 'Navigation';
  return 'Cell';
};
