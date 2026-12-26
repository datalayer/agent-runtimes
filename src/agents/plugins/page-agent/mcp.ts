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
 * A tool may ask the person before it acts: it says so in its `_meta`
 * ({@link APPROVAL_META}: the argument that carries an approval), and when
 * the server refuses a call for want of one — `write_file` over a file that
 * exists — the refusal's `_meta` holds what to ask and a one-time approval.
 * The chat shows the ask with its tool approvals ({@link PageAgentApprovals});
 * on a yes the same call is made again with the approval, on a no the model
 * is told the person declined. The model never sees the approval, nor the
 * argument that carries it: the server decides what needs asking, and the
 * person answers.
 *
 * Pure: no React. The chat connects (`PageAgent`).
 *
 * @module agents/plugins/page-agent/mcp
 */

import type { CallToolResult, Tool } from '@modelcontextprotocol/sdk/types.js';
import type { PendingApproval } from '../../../chat/tools/ToolApprovalBanner';
import {
  callReading,
  McpClient,
  type McpServerAddress,
} from '../../../protocols/mcp/client';
import type { HostMcpServer } from '../../../types/chat';
import type { FrontendToolDefinition } from '../../../types/tools';
import type { PageAgentMcpServer } from './spec';

/**
 * Where a tool says it may ask a person (its `_meta`: `{argument}`), and
 * where a refusal holds what to ask (the result's `_meta`): reactor MCP
 * server's `APPROVAL_META`.
 */
export const APPROVAL_META = 'datalayer.ai/approval';

/** What a server's refusal asks the person, read from its `_meta`. */
export type PageAgentApprovalAsk = {
  /** The one-time approval to repeat the call with, once they say yes. */
  token: string;
  /** The file, from the folder's root. */
  path: string;
  /** Its size now, in bytes. */
  size: number;
  /** When it last changed, as the server says it (ISO 8601). */
  modified: string;
  /** The size of what would replace it, in bytes. */
  replacementSize: number;
};

/**
 * The asks of the host's MCP server waiting for the person, as the chat's
 * pending tool approvals: each call that asks waits until they answer.
 */
export class PageAgentApprovals {
  private waiting = new Map<
    string,
    { approval: PendingApproval; decide: (approved: boolean) => void }
  >();
  private listeners = new Set<() => void>();
  private snapshot: PendingApproval[] = [];
  private count = 0;
  private closed = false;

  /**
   * Shown to the person until they answer: `true` on their yes. Once the
   * chat is gone ({@link close}) nobody can answer, and it is a no at once.
   */
  ask(approval: Omit<PendingApproval, 'id'>): Promise<boolean> {
    if (this.closed) {
      return Promise.resolve(false);
    }
    this.count += 1;
    const id = `page-agent-approval-${this.count}`;
    return new Promise<boolean>(resolve => {
      this.waiting.set(id, {
        approval: { ...approval, id },
        decide: resolve,
      });
      this.changed();
    });
  }

  /** The person's answer; `false` when nothing waits under that id. */
  decide(id: string, approved: boolean): boolean {
    const held = this.waiting.get(id);
    if (!held) {
      return false;
    }
    this.waiting.delete(id);
    this.changed();
    held.decide(approved);
    return true;
  }

  /** Every ask declined: the chat is gone, and nobody can answer. */
  declineAll(): void {
    for (const id of [...this.waiting.keys()]) {
      this.decide(id, false);
    }
  }

  /**
   * The chat is gone: what waits is declined, and so is whatever is asked
   * from now on — a call still on its way to the server when the chat
   * closed would wait for an answer nobody can give.
   */
  close(): void {
    this.closed = true;
    this.declineAll();
  }

  /** What waits, in the order asked; the same array until it changes. */
  pending = (): PendingApproval[] => this.snapshot;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  private changed(): void {
    this.snapshot = [...this.waiting.values()].map(held => held.approval);
    for (const listener of this.listeners) {
      listener();
    }
  }
}

/** The argument a tool says carries an approval, if it may ask. */
export function approvalArgumentOf(tool: Tool): string | undefined {
  const said = tool._meta?.[APPROVAL_META] as
    { argument?: unknown } | undefined;
  return typeof said?.argument === 'string' ? said.argument : undefined;
}

/** What a refusal asks the person, if it asks: read strictly, never guessed. */
export function approvalAskOf(
  result: CallToolResult,
): PageAgentApprovalAsk | undefined {
  const said = result._meta?.[APPROVAL_META] as
    Record<string, unknown> | undefined;
  if (!result.isError || !said) {
    return undefined;
  }
  const { token, path, size, modified } = said;
  const replacementSize = said.replacement_size;
  if (
    typeof token !== 'string' ||
    typeof path !== 'string' ||
    typeof size !== 'number' ||
    typeof modified !== 'string' ||
    typeof replacementSize !== 'number'
  ) {
    throw new Error(
      `The MCP server asked for an approval in a shape this page does not read.`,
    );
  }
  return { token, path, size, modified, replacementSize };
}

/** A tool's input schema without the argument the person fills in. */
function withoutArgument(
  schema: Tool['inputSchema'],
  argument: string,
): Record<string, unknown> {
  const properties = { ...(schema.properties ?? {}) };
  delete properties[argument];
  return {
    ...schema,
    properties,
    ...(schema.required
      ? { required: schema.required.filter(name => name !== argument) }
      : {}),
  };
}

/** The ask, in the chat's tool approvals: what it replaces, in words and figures. */
function approvalOf(
  tool: Tool,
  ask: PageAgentApprovalAsk,
): Omit<PendingApproval, 'id'> {
  return {
    toolName: tool.name,
    toolDescription: `Replace ${ask.path}, a file that already exists (${ask.size} bytes now, ${ask.replacementSize} bytes after).`,
    args: {
      path: ask.path,
      replaces: 'an existing file',
      currentSize: ask.size,
      newSize: ask.replacementSize,
      lastModified: ask.modified,
    },
    agentId: '',
    requestedAt: new Date().toISOString(),
  };
}

/** What the chat holds of the host's MCP server once connected. */
export type PageAgentMcpConnection = {
  /** The server's tools, as the agent's. */
  tools: FrontendToolDefinition[];
  /** Those that may ask the person before they act, by name. */
  asks: string[];
  /** What the server tells the model, after the agent's prompt. */
  instructions?: string;
  /** Its tools' asks, waiting for the person. */
  approvals: PageAgentApprovals;
  /** Close the session; an ask still waiting is declined. */
  close: () => Promise<void>;
};

/** Where the client connects: the host's own origin, at the path it says. */
export function pageAgentMcpUrl(
  server: PageAgentMcpServer,
  origin: string = window.location.origin,
): string {
  return new URL(server.url, origin).toString();
}

/**
 * One tool the server lists, as a tool of the agent: called on the server.
 * A tool that may ask the person ({@link approvalArgumentOf}) is offered to
 * the model without the argument that carries the approval, and its asks
 * wait in `approvals`.
 */
export function pageAgentMcpTool(
  client: Pick<McpClient, 'callToolResult'>,
  tool: Tool,
  approvals: PageAgentApprovals,
): FrontendToolDefinition {
  const argument = approvalArgumentOf(tool);
  return {
    name: tool.name,
    description: tool.description ?? tool.title ?? tool.name,
    parameters: argument
      ? withoutArgument(tool.inputSchema, argument)
      : (tool.inputSchema as Record<string, unknown>),
    handler: async (args: Record<string, unknown>) => {
      const call = { ...(args ?? {}) };
      if (argument) {
        // Only the person's yes fills it in.
        delete call[argument];
      }
      let result = await client.callToolResult(tool.name, call);
      const ask = argument ? approvalAskOf(result) : undefined;
      if (argument && ask) {
        const approved = await approvals.ask(approvalOf(tool, ask));
        if (!approved) {
          return {
            success: false,
            error: `The person declined replacing ${ask.path}: it is unchanged. Do not write it again unless they ask.`,
          };
        }
        result = await client.callToolResult(tool.name, {
          ...call,
          [argument]: ask.token,
        });
      }
      const answer = callReading(result);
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
  const approvals = new PageAgentApprovals();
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
      tools: listed.map(tool => pageAgentMcpTool(client, tool, approvals)),
      asks: listed
        .filter(tool => approvalArgumentOf(tool) !== undefined)
        .map(tool => tool.name),
      instructions: client.instructions,
      approvals,
      close: () => {
        approvals.close();
        return client.close();
      },
    };
  } catch (error) {
    await client.close();
    throw error;
  }
}

/** What the chat holds of the host's MCP server: connecting, connected, or why not. */
export type McpState =
  | { status: 'none' }
  | { status: 'connecting' }
  | { status: 'connected'; connection: PageAgentMcpConnection }
  | { status: 'failed'; problem: string };

/** Why the menu's approval switches are not the person's to set. */
export const PAGE_AGENT_MCP_APPROVAL =
  'Its server decides what asks you first: replacing a file that exists.';

/**
 * The host's MCP server as the chat's footer shows it, in its MCP menu:
 * its name, its connection, and once connected its tools.
 */
export function pageAgentHostMcpServer(
  server: PageAgentMcpServer,
  mcp: McpState,
): HostMcpServer {
  const connection = mcp.status === 'connected' ? mcp.connection : undefined;
  return {
    id: server.name,
    name: server.name,
    url: server.url,
    transport: 'http',
    enabled: true,
    isConfig: false,
    isAvailable: connection !== undefined,
    isRunning: connection !== undefined,
    state:
      mcp.status === 'connected'
        ? 'started'
        : mcp.status === 'failed'
          ? 'failed'
          : 'starting',
    ...(mcp.status === 'failed' ? { reason: mcp.problem } : {}),
    tools: (connection?.tools ?? []).map(tool => ({
      name: tool.name,
      description: tool.description ?? '',
      enabled: true,
    })),
    asks: connection?.asks ?? [],
    approvalLocked: PAGE_AGENT_MCP_APPROVAL,
  };
}
