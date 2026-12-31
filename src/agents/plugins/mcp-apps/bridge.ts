/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The host's side of an MCP App: an `AppBridge` wired to one server's relay.
 *
 * The bridge is made with no MCP client: nothing of the app is forwarded by
 * itself. Each thing an app may ask is a handler set here, and the handlers
 * that reach a server are given the relay of the server the app came from
 * (`relayOf`), which names no other:
 *
 * - `tools/call` and `resources/read` go to that server, through the runtime;
 * - `ui/message` is said in the conversation as the person in front of the
 *   app, who sees it;
 * - `ui/open-link` opens an `http(s)` address in a new tab, with no opener.
 *
 * Nothing else is answered: listing the server's resources or prompts,
 * sampling, downloads and the model's context are not offered, and the
 * host's capabilities say so.
 *
 * @module agents/plugins/mcp-apps/bridge
 */

import type { CallToolResult } from '@modelcontextprotocol/client';
import {
  AppBridge,
  type McpUiDisplayMode,
  type McpUiHostCapabilities,
  type McpUiHostContext,
} from '@modelcontextprotocol/ext-apps/app-bridge';
import type { McpAppRelay } from './relay';

/** Who the apps talk to. */
export const MCP_APPS_HOST = { name: 'Datalayer', version: '1.0.0' };

/** The display modes the chat draws an app in. */
export const DISPLAY_MODES: McpUiDisplayMode[] = ['inline'];

/** The tallest an app is drawn in the conversation, in pixels. */
export const MAX_APP_HEIGHT = 900;

/** What the host does for an app, and nothing more. */
export const HOST_CAPABILITIES: McpUiHostCapabilities = {
  openLinks: {},
  serverTools: {},
  serverResources: {},
  logging: {},
  message: { text: {} },
};

/** What the page does for an app besides relaying to its server. */
export type AppHostActions = {
  /** Say `text` in the conversation as the person; `false` when the chat cannot take it. */
  say: (text: string) => boolean;
  /** Open an address the app asks for; `false` when it is refused. */
  openLink: (url: string) => boolean;
  /** The size the app says its content has. */
  resized?: (size: { width?: number; height?: number }) => void;
};

/** What the app is told of where it is drawn. */
export function hostContextOf(options: {
  theme: 'light' | 'dark';
  maxWidth?: number;
}): McpUiHostContext {
  return {
    theme: options.theme,
    displayMode: 'inline',
    availableDisplayModes: DISPLAY_MODES,
    containerDimensions: {
      maxHeight: MAX_APP_HEIGHT,
      ...(options.maxWidth ? { maxWidth: options.maxWidth } : {}),
    },
    platform: 'web',
    ...(typeof navigator !== 'undefined'
      ? { locale: navigator.language, userAgent: navigator.userAgent }
      : {}),
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  };
}

/**
 * The bridge of an app that came from `relay`'s server.
 *
 * Connect it to the app's frame (`PostMessageTransport`), then send the
 * page, the tool's input and its result.
 */
export function appBridgeOf(
  relay: McpAppRelay,
  actions: AppHostActions,
  hostContext: McpUiHostContext,
): AppBridge {
  const bridge = new AppBridge(null, MCP_APPS_HOST, HOST_CAPABILITIES, {
    hostContext,
  });
  bridge.oncalltool = (params, extra) =>
    relay.callTool(params.name, params.arguments, extra.mcpReq.signal);
  bridge.onreadresource = (params, extra) =>
    relay.readResource(params.uri, extra.mcpReq.signal);
  bridge.onmessage = async ({ content }) => {
    const text = content
      .map(block => (block.type === 'text' ? block.text : ''))
      .filter(Boolean)
      .join('\n\n');
    // Words only: what the person would have typed. The app is not told
    // what the conversation answers.
    return text && actions.say(text) ? {} : { isError: true };
  };
  bridge.onopenlink = async ({ url }) =>
    actions.openLink(url) ? {} : { isError: true };
  bridge.onloggingmessage = ({ level, data }) => {
    const said = ['error', 'critical', 'alert', 'emergency'].includes(level)
      ? console.error
      : console.debug;
    said(`[MCP App of ${relay.serverId}]`, data);
  };
  bridge.onsizechange = size => actions.resized?.(size);
  return bridge;
}

/** A tool's result as the app is sent it, from what the runtime kept of it. */
export function toolResultOf(result: unknown): CallToolResult {
  if (
    result &&
    typeof result === 'object' &&
    Array.isArray((result as { content?: unknown }).content)
  ) {
    return result as CallToolResult;
  }
  return { content: [] };
}
