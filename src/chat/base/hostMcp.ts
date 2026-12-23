/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The MCP servers a chat's host holds itself (`HostMcpServer`), for an agent
 * with no runtime: what the chat's footer menu and its conversation's
 * switches read of them. Each answers as it did before for a chat whose
 * host holds none.
 *
 * Pure: no React. `ChatBase` calls them.
 *
 * @module chat/base/hostMcp
 */

import type { HostMcpServer } from '../../types/chat';
import type {
  McpServerStatus,
  McpToolsetsStatusResponse,
} from '../../types/mcp';

const NO_NAMES: string[] = [];

const namesOf = (server: HostMcpServer): string[] =>
  server.tools.map(tool => tool.name);

/** A host's server as the live status the menu's rows read. */
function statusOf(server: HostMcpServer): McpServerStatus {
  return {
    id: server.id,
    status: server.state,
    ...(server.reason ? { reason: server.reason } : {}),
    tools_count: server.tools.length,
  };
}

/** The runtime's status, with the host's servers after its own. */
export function withHostMcpStatus(
  status: McpToolsetsStatusResponse | null | undefined,
  servers: HostMcpServer[] | undefined,
): McpToolsetsStatusResponse | null | undefined {
  if (!servers?.length) {
    return status;
  }
  const started = servers.filter(server => server.state === 'started');
  const failed = servers.filter(server => server.state === 'failed');
  return {
    initialized: status?.initialized ?? true,
    ...status,
    ready_count: (status?.ready_count ?? 0) + started.length,
    failed_count: (status?.failed_count ?? 0) + failed.length,
    ready_servers: [
      ...(status?.ready_servers ?? []),
      ...started.map(server => server.id),
    ],
    failed_servers: {
      ...(status?.failed_servers ?? {}),
      ...Object.fromEntries(
        failed.map(server => [server.id, server.reason ?? '']),
      ),
    },
    servers: [...(status?.servers ?? []), ...servers.map(statusOf)],
  };
}

/**
 * The approved tools, with the host's servers': those their server does not
 * say may ask the person run without asking.
 */
export function withHostMcpApproved(
  approved: Map<string, Set<string>>,
  servers: HostMcpServer[] | undefined,
): Map<string, Set<string>> {
  if (!servers?.length) {
    return approved;
  }
  const next = new Map(approved);
  for (const server of servers) {
    next.set(
      server.id,
      new Set(namesOf(server).filter(name => !server.asks.includes(name))),
    );
  }
  return next;
}

/** Every tool the host's servers bring, by name. */
export function hostMcpToolNames(
  servers: HostMcpServer[] | undefined,
): Set<string> {
  return new Set((servers ?? []).flatMap(namesOf));
}

/**
 * The tools of the host's servers the conversation has off: all of a server
 * are on until one is switched.
 */
export function hostMcpToolsOff(
  servers: HostMcpServer[] | undefined,
  enabled: Map<string, Set<string>>,
): string[] {
  if (!servers?.length) {
    return NO_NAMES;
  }
  const off = servers.flatMap(server => {
    const on = enabled.get(server.id);
    return on ? namesOf(server).filter(name => !on.has(name)) : [];
  });
  return off.length > 0 ? off : NO_NAMES;
}

/**
 * The conversation's switches after one tool of a host's server is
 * switched: all of the server's tools were on until then.
 */
export function hostMcpToolSwitched(
  enabled: Map<string, Set<string>>,
  server: HostMcpServer,
  toolName: string,
): Map<string, Set<string>> {
  const tools = new Set(enabled.get(server.id) ?? namesOf(server));
  if (tools.has(toolName)) {
    tools.delete(toolName);
  } else {
    tools.add(toolName);
  }
  return new Map(enabled).set(server.id, tools);
}
