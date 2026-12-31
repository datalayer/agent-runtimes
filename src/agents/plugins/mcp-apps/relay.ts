/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What an MCP App asks of its server, relayed through the agent's runtime.
 *
 * An app is a page of an MCP server, drawn in a sandboxed frame. The frame
 * reaches nothing: its `tools/call` and `resources/read` come to the host,
 * and the host posts them to the runtime with the server the app came from.
 * The runtime makes them on that server, the agent's own, and decides a tool
 * call as any tool call of the agent (`agent_runtimes.mcp.apps`).
 *
 * A relay is made for one server ({@link relayOf}) and has no way to name
 * another: an app reaches the server it came from, and nothing else.
 *
 * @module agents/plugins/mcp-apps/relay
 */

import type {
  CallToolResult,
  ReadResourceResult,
} from '@modelcontextprotocol/client';
import type {
  McpUiResourceCsp,
  McpUiResourcePermissions,
} from '@modelcontextprotocol/ext-apps/app-bridge';
import { sessionsPathOf } from '../../../portable/sessions';

/** The MIME type of an app's page. */
export const APP_MIME_TYPE = 'text/html;profile=mcp-app';

/** The scheme of an app's page. */
export const UI_SCHEME = 'ui://';

/** Where the host reaches the agent's runtime, and as whom. */
export type McpAppsRuntime = {
  /** The agent-runtimes server that runs the agent. */
  serverUrl: string;
  /** The agent, by its name on that runtime. */
  agentId: string;
  /**
   * The session the app is drawn in, with the agent's ULID its sessions are
   * addressed under: what the app asks is then decided in the session.
   * Without them the runtime's own routes are asked, which answer its owner.
   */
  session?: { agentUid: string; sessionUid: string };
  /** The person's token; none on the machine itself. */
  token?: string;
  fetcher?: typeof fetch;
};

/**
 * The runtime, or what finds it when an app is first drawn: the agent's ULID
 * is asked of its runtime then, never for a conversation that draws no app.
 */
export type McpAppsRuntimeSource =
  McpAppsRuntime | (() => Promise<McpAppsRuntime>);

/** What a relay asks the runtime: MCP's own method names. */
export type RelayMethod = 'tools/call' | 'resources/read';

/** An app's page, as the frame is given it. */
export type McpAppPage = {
  html: string;
  /** The page's content security policy domains (`_meta.ui.csp`). */
  csp?: McpUiResourceCsp;
  /** The permissions the page asks of its frame (`_meta.ui.permissions`). */
  permissions?: McpUiResourcePermissions;
  /** Whether the page asks for a border around it (`_meta.ui.prefersBorder`). */
  prefersBorder?: boolean;
};

/** What an app may ask, of the one server it came from. */
export type McpAppRelay = {
  /** The server the relay is bound to. */
  readonly serverId: string;
  callTool: (
    name: string,
    args?: Record<string, unknown>,
    signal?: AbortSignal,
  ) => Promise<CallToolResult>;
  readResource: (
    uri: string,
    signal?: AbortSignal,
  ) => Promise<ReadResourceResult>;
  /** The app's page, read once for the server and the address. */
  readPage: (uri: string) => Promise<McpAppPage>;
};

/** The runtime's address for what an app of `serverId` asks. */
export function relayUrlOf(
  runtime: McpAppsRuntime,
  serverId: string,
  method: RelayMethod,
): string {
  const root = runtime.serverUrl.replace(/\/+$/, '');
  const server = encodeURIComponent(serverId);
  if (runtime.session) {
    const sessions = sessionsPathOf(runtime.session.agentUid);
    const session = encodeURIComponent(runtime.session.sessionUid);
    return `${root}${sessions}/${session}/mcp-apps/${server}/${method}`;
  }
  const agent = encodeURIComponent(runtime.agentId);
  return `${root}/api/v1/mcp/apps/${agent}/${server}/${method}`;
}

/** What the runtime answered instead of making what an app asked: its status and its sentence. */
export class RelayRefusal extends Error {
  constructor(
    readonly status: number,
    reason: string,
  ) {
    super(reason);
    this.name = 'RelayRefusal';
  }
}

async function ask<T>(
  source: McpAppsRuntimeSource,
  serverId: string,
  method: RelayMethod,
  params: Record<string, unknown>,
  signal?: AbortSignal,
): Promise<T> {
  const runtime = typeof source === 'function' ? await source() : source;
  const fetcher = runtime.fetcher ?? fetch;
  const response = await fetcher(relayUrlOf(runtime, serverId, method), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(runtime.token ? { Authorization: `Bearer ${runtime.token}` } : {}),
    },
    body: JSON.stringify(params),
    signal,
  });
  if (!response.ok) {
    let reason = `${response.status} ${response.statusText}`.trim();
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === 'string' && body.detail) {
        reason = body.detail;
      }
    } catch {
      // No sentence in the answer: its status says it.
    }
    throw new RelayRefusal(response.status, reason);
  }
  return (await response.json()) as T;
}

/** The page in a `resources/read` answer, or why it is none. */
export function pageOf(uri: string, read: ReadResourceResult): McpAppPage {
  if (read.contents.length !== 1) {
    throw new Error(
      `${uri} is not one page: its server answered ${read.contents.length} contents.`,
    );
  }
  const content = read.contents[0] as (typeof read.contents)[number] & {
    _meta?: { ui?: Record<string, unknown> };
  };
  if (content.mimeType !== APP_MIME_TYPE) {
    throw new Error(
      `${uri} is not an MCP App's page: its type is ${content.mimeType ?? 'unsaid'}.`,
    );
  }
  const html =
    'blob' in content && typeof content.blob === 'string'
      ? new TextDecoder().decode(
          Uint8Array.from(atob(content.blob), c => c.charCodeAt(0)),
        )
      : String((content as { text?: unknown }).text ?? '');
  const ui = content._meta?.ui ?? {};
  return {
    html,
    ...(ui.csp ? { csp: ui.csp as McpUiResourceCsp } : {}),
    ...(ui.permissions
      ? { permissions: ui.permissions as McpUiResourcePermissions }
      : {}),
    ...(typeof ui.prefersBorder === 'boolean'
      ? { prefersBorder: ui.prefersBorder }
      : {}),
  };
}

/**
 * Pages already read, by runtime, agent, session, person (their token),
 * server and address: an app drawn by several calls of its tool, or drawn
 * again when a conversation is reloaded, is fetched once. Another person or
 * another session reads its own: a page is given only to who the runtime
 * answered it to. A page that could not be read is asked again.
 */
const pagesByCaller = new Map<string, Map<string, Promise<McpAppPage>>>();

/**
 * The pages one caller read. A caller is its token, which is the map's key
 * and is in no string made here: the key of a page names no secret.
 */
function pagesOf(token: string | undefined): Map<string, Promise<McpAppPage>> {
  const caller = token ?? '';
  let pages = pagesByCaller.get(caller);
  if (!pages) {
    pages = new Map();
    pagesByCaller.set(caller, pages);
  }
  return pages;
}

/** Forget the pages read: when the person signs out or another signs in, and for tests. */
export function forgetAppPages(): void {
  pagesByCaller.clear();
}

/**
 * The relay of one server's apps.
 *
 * Every request it makes names `serverId` and no other: the handlers of an
 * app's bridge are given this, never the runtime.
 */
export function relayOf(
  runtime: McpAppsRuntimeSource,
  serverId: string,
): McpAppRelay {
  const readResource = (
    uri: string,
    signal?: AbortSignal,
    of: McpAppsRuntimeSource = runtime,
  ): Promise<ReadResourceResult> =>
    ask<ReadResourceResult>(of, serverId, 'resources/read', { uri }, signal);
  return {
    serverId,
    callTool: (name, args, signal) =>
      ask<CallToolResult>(
        runtime,
        serverId,
        'tools/call',
        { name, arguments: args ?? {} },
        signal,
      ),
    readResource: (uri, signal) => readResource(uri, signal),
    readPage: async uri => {
      if (!uri.startsWith(UI_SCHEME)) {
        throw new Error(
          `${uri} is not an MCP App's page: it is no ui:// address.`,
        );
      }
      const resolved =
        typeof runtime === 'function' ? await runtime() : runtime;
      const key = [
        resolved.serverUrl,
        resolved.agentId,
        resolved.session?.agentUid ?? '',
        resolved.session?.sessionUid ?? '',
        serverId,
        uri,
      ].join('\n');
      const pages = pagesOf(resolved.token);
      let page = pages.get(key);
      if (!page) {
        // Asked of the runtime the key was made from, and no other.
        page = readResource(uri, undefined, resolved).then(read =>
          pageOf(uri, read),
        );
        pages.set(key, page);
        page.catch(() => {
          if (pages.get(key) === page) {
            pages.delete(key);
          }
        });
      }
      return page;
    },
  };
}

/** Whether an address an app asks to open is one a person can be sent to. */
export function opensAsLink(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:';
  } catch {
    return false;
  }
}

/** Open `url` in a new tab that cannot reach this page. */
export function openInNewTab(url: string): boolean {
  if (!opensAsLink(url) || typeof window === 'undefined') {
    return false;
  }
  window.open(url, '_blank', 'noopener,noreferrer');
  return true;
}
