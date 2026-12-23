/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The page agent's MCP server: a reactor MCP server its host serves, beside
 * the page.
 *
 * A host that serves one says so in its configuration
 * ({@link PageAgentMcpServer}): `docs server`, `cells server`, `decks server`
 * and `jupyter-react server` serve the file tools of their folder at `/mcp`
 * of their own origin. The chat connects to it with agent-runtimes' MCP
 * client ({@link McpClient}) and each tool the server lists becomes a tool
 * of the agent, called on the server; the server's instructions follow the
 * agent's prompt.
 *
 * Pure: no React. The chat connects (`PageAgent`).
 *
 * @module agents/plugins/page-agent/mcp
 */

import type { Tool } from '@modelcontextprotocol/sdk/types.js';
import {
  McpClient,
  type McpServerAddress,
} from '../../../protocols/mcp/client';
import type { FrontendToolDefinition } from '../../../types/tools';
import type { PageAgentMcpServer } from './spec';

/** What the chat holds of the host's MCP server once connected. */
export type PageAgentMcpConnection = {
  /** The server's tools, as the agent's. */
  tools: FrontendToolDefinition[];
  /** What the server tells the model, after the agent's prompt. */
  instructions?: string;
  /** Close the session. */
  close: () => Promise<void>;
};

/** Where the client connects: the host's own origin, at the path it says. */
export function pageAgentMcpUrl(
  server: PageAgentMcpServer,
  origin: string = window.location.origin,
): string {
  return new URL(server.url, origin).toString();
}

/** One tool the server lists, as a tool of the agent: called on the server. */
export function pageAgentMcpTool(
  client: Pick<McpClient, 'callTool'>,
  tool: Tool,
): FrontendToolDefinition {
  return {
    name: tool.name,
    description: tool.description ?? tool.title ?? tool.name,
    parameters: tool.inputSchema as Record<string, unknown>,
    handler: async (args: Record<string, unknown>) => {
      const answer = await client.callTool(tool.name, args ?? {});
      if (answer.isError) {
        // Said to the model, which can read why and try another path.
        return { success: false, error: answer.text || `${tool.name} failed.` };
      }
      return answer.structured ?? answer.text;
    },
  };
}

/**
 * Connect to the host's MCP server and read its tools.
 *
 * A server that lists other tools than the host said is refused, never
 * served in part: the page would offer the agent tools its host did not
 * describe.
 */
export async function connectPageAgentMcp(
  server: PageAgentMcpServer,
  connect: (address: McpServerAddress) => Promise<McpClient> = address =>
    McpClient.connect(address, 'page-agent'),
  origin?: string,
): Promise<PageAgentMcpConnection> {
  const client = await connect({ url: pageAgentMcpUrl(server, origin) });
  try {
    const listed = await client.listToolDefinitions();
    const names = listed.map(tool => tool.name).sort();
    const said = [...server.tools].sort();
    if (JSON.stringify(names) !== JSON.stringify(said)) {
      throw new Error(
        `The MCP server ${server.name} lists ${names.join(', ') || 'no tool'}, and its host said ${said.join(', ') || 'none'}.`,
      );
    }
    return {
      tools: listed.map(tool => pageAgentMcpTool(client, tool)),
      instructions: client.instructions,
      close: () => client.close(),
    };
  } catch (error) {
    await client.close();
    throw error;
  }
}
