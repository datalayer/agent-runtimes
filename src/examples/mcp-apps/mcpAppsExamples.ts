/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/// <reference types="vite/client" />

/**
 * What the MCP Apps examples share: where their sandbox proxy is served, the
 * example MCP servers of `examples/protocols/mcp-apps`, and the agent an
 * example is created from.
 *
 * An example's agent gets its server the way any agent gets an MCP server
 * that is in no catalogue: the create request forwards a spec whose
 * `mcpServers` names a command, the runtime registers it and starts it over
 * stdio, and the toolset it makes takes the server's id. That id is the
 * `serverId` of the apps the server ships.
 *
 * @module examples/mcp-apps/mcpAppsExamples
 */

import {
  contribution,
  definePlugin,
  type ReactorPlugin,
} from '@datalayer/reactor';
import { AgentBlueprint, AgentChatSuggestion } from '../../agents/core';
import {
  configureMcpAppsSandbox,
  mcpAppsSandboxConfigured,
} from '../../agents/plugins/mcp-apps';

/** Where `npm run server:mcp-apps-sandbox` serves the sandbox proxy page. */
export const DEFAULT_MCP_APPS_SANDBOX_URL =
  'http://127.0.0.1:8770/sandbox.html';

/**
 * Tell the host where its sandbox proxy is served, once for the page.
 *
 * The examples' page runs on `localhost`; the proxy is on `127.0.0.1`,
 * another origin, as the MCP Apps specification asks.
 */
export function ensureMcpAppsSandbox(): void {
  if (mcpAppsSandboxConfigured()) {
    return;
  }
  configureMcpAppsSandbox(
    (import.meta.env.VITE_MCP_APPS_SANDBOX_URL as string | undefined) ??
      DEFAULT_MCP_APPS_SANDBOX_URL,
  );
}

/**
 * The folder of the example servers, as the runtime that starts them reads
 * it: relative to where the runtime was started (the repository's root under
 * `npm run examples`), or an absolute path.
 */
const SERVERS_DIR = (
  (import.meta.env.VITE_MCP_APPS_EXAMPLES_DIR as string | undefined) ??
  'examples/protocols/mcp-apps'
).replace(/\/+$/, '');

/** The Python the runtime starts the servers with: its own, found on its PATH. */
const PYTHON =
  (import.meta.env.VITE_MCP_APPS_PYTHON as string | undefined) ?? 'python';

/** One example MCP server and what its example says of it. */
export type McpAppsExampleServer = {
  /** The server's id on the runtime: its toolset's, and its apps' `serverId`. */
  id: string;
  name: string;
  /** What the server shows, in a sentence. */
  description: string;
  emoji: string;
  /** The command the runtime starts it with, over stdio. */
  command: string;
  args: string[];
  /** The first thing worth asking its agent. */
  suggestion: string;
};

const pythonServer = (
  file: string,
): Pick<McpAppsExampleServer, 'command' | 'args'> => ({
  command: PYTHON,
  args: [`${SERVERS_DIR}/${file}`],
});

export const MCP_APPS_SERVERS = {
  basic: {
    id: 'mcp-apps-basic',
    name: 'Basic MCP App',
    description:
      'A tool that tells the server time in an app that calls the tool again, says something in the conversation and opens a link, each through its host.',
    emoji: '🕒',
    ...pythonServer('basic_server.py'),
    suggestion: 'What time is it on the server?',
  },
  qr: {
    id: 'mcp-apps-qr',
    name: 'QR Code',
    description:
      'A tool that turns a text or a link into a QR code, drawn in an app.',
    emoji: '🔳',
    ...pythonServer('qr_server.py'),
    suggestion: 'Make a QR code for https://datalayer.ai',
  },
  systemMonitor: {
    id: 'mcp-apps-system-monitor',
    name: 'System Monitor',
    description:
      'A tool for the model that describes the machine, and a tool for the app alone that the app polls to draw the processors and the memory live.',
    emoji: '📈',
    ...pythonServer('system_monitor_server.py'),
    suggestion: 'Show me the system monitor of the machine you run on.',
  },
  map: {
    id: 'mcp-apps-map',
    name: 'Map',
    description:
      'A tool that shows a place on a map: an app whose page loads a library and map tiles from the origins it declares, and searches through its server.',
    emoji: '🗺️',
    ...pythonServer('map_server.py'),
    suggestion: 'Show me Brussels on a map.',
  },
  budget: {
    id: 'mcp-apps-budget',
    name: 'Budget Allocator',
    description:
      'A TypeScript server whose tool returns a budget, its history and benchmarks, allocated with sliders in an app.',
    emoji: '💰',
    command: 'npx',
    args: ['tsx', `${SERVERS_DIR}/budget_server.ts`],
    suggestion: 'Open the budget allocator.',
  },
} satisfies Record<string, McpAppsExampleServer>;

export type McpAppsExampleKey = keyof typeof MCP_APPS_SERVERS;

/** Every example server: what the host example's agent is given. */
export const ALL_MCP_APPS_SERVERS: McpAppsExampleServer[] =
  Object.values(MCP_APPS_SERVERS);

const SYSTEM_PROMPT =
  'You are a helpful assistant with tools that come with an interactive app. ' +
  'When a tool answers what is asked, call it: its app is drawn in the ' +
  'conversation for the person, so say in a sentence what it shows and do ' +
  'not repeat its content.';

/**
 * The create-agent payload of an agent with the given example servers.
 *
 * The servers ride in the forwarded spec's `mcpServers`, each with the
 * command that starts it: the runtime registers them and makes each a
 * toolset under the server's id.
 */
export function mcpAppsAgentPayload(
  servers: McpAppsExampleServer[],
  description: string,
): Record<string, unknown> {
  return {
    description,
    agent_library: 'pydantic-ai',
    enable_codemode: false,
    system_prompt: SYSTEM_PROMPT,
    agent_spec: {
      description,
      mcpServers: servers.map(server => ({
        id: server.id,
        name: server.name,
        description: server.description,
        emoji: server.emoji,
        command: server.command,
        args: server.args,
        transport: 'stdio',
      })),
    },
  };
}

/**
 * The plugin of one example: the agent the workspace creates, with the
 * example's server, and the first prompt the empty chat offers.
 */
export function mcpAppsExamplePlugin(
  server: McpAppsExampleServer,
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  return definePlugin({
    name: `@datalayer/agent-example-${server.id}`,
    displayName: server.name,
    description: server.description,
    octicon: 'apps',
    emoji: server.emoji,
    contributes: [
      contribution(
        AgentBlueprint,
        {
          id: server.id,
          createPayload: mcpAppsAgentPayload([server], server.description),
        },
        { id: server.id },
      ),
      contribution(
        AgentChatSuggestion,
        {
          id: server.id,
          suggestions: [{ text: server.suggestion, emoji: server.emoji }],
        },
        { id: server.id },
      ),
    ],
  });
}
