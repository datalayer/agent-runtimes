/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a host says of the agent it puts on its page.
 *
 * @module agents/plugins/page-agent/spec
 */

import type { Agentspec } from '../../../types/agentspecs';

/**
 * An agentspec a host holds in memory: the part of one an agent whose loop
 * runs in the page reads. A spec of the catalogue is one too.
 */
export type PageAgentSpec = Pick<Agentspec, 'id' | 'name' | 'description'> &
  Partial<
    Pick<
      Agentspec,
      | 'systemPrompt'
      | 'model'
      | 'suggestions'
      | 'welcomeMessage'
      // The code sandbox it computes in, as a runtime's agent says it: the
      // page's host has to serve one of that variant (`PageAgentSandbox`).
      | 'sandboxVariant'
    >
  >;

/**
 * What somebody who is not signed in gets: the sign-in form (`sign-in`), or
 * the temporary key the inference service grants a visitor (`trial`).
 */
export type PageAgentVisitors = 'sign-in' | 'trial';

/** What a host says of the code sandbox it serves its page's agent. */
export type PageAgentSandbox = {
  /** Where the host serves it: `POST {url}/execute` runs code. */
  url: string;
  /** Its variant, as code-sandboxes names them: `jupyter-server`. */
  variant: string;
  /** The folder its kernel works in, on the host's machine. */
  root: string;
  /** The tools it gives the agent, as an agent runtime names them. */
  tools: string[];
};

/** Read a host's `/config` answer for its sandbox: `undefined` when it serves none. */
export function readPageAgentSandbox(
  value: unknown,
): PageAgentSandbox | undefined {
  if (!value || typeof value !== 'object') {
    return undefined;
  }
  const { url, variant, root, tools } = value as Record<string, unknown>;
  if (
    typeof url !== 'string' ||
    typeof variant !== 'string' ||
    typeof root !== 'string' ||
    !Array.isArray(tools)
  ) {
    throw new Error(
      'The host described its code sandbox in a shape this page does not read.',
    );
  }
  return { url, variant, root, tools: tools.map(String) };
}

/**
 * What a host says of the MCP server it serves its page's agent: a reactor
 * MCP server (`reactor_mcp_server`) at `url` of the host's own origin —
 * `docs server`, `decks server`, `cells server` and `jupyter-react server`
 * serve one with the file tools of their folder. The agent connects to it
 * and calls its tools as its own.
 */
export type PageAgentMcpServer = {
  /** Where the host serves it, on its own origin: `/mcp`. */
  url: string;
  /** The name it says it has. */
  name: string;
  /** Its toolsets, as the URL selects them. */
  toolsets: string[];
  /** Its tools, by name. */
  tools: string[];
};

/** Read a host's `/config` answer for its MCP server: `undefined` when it serves none. */
export function readPageAgentMcpServer(
  value: unknown,
): PageAgentMcpServer | undefined {
  if (value === null || value === undefined) {
    return undefined;
  }
  const { url, name, toolsets, tools } = (
    typeof value === 'object' ? value : {}
  ) as Record<string, unknown>;
  if (
    typeof url !== 'string' ||
    typeof name !== 'string' ||
    !Array.isArray(toolsets) ||
    !Array.isArray(tools)
  ) {
    throw new Error(
      'The host described its MCP server in a shape this page does not read.',
    );
  }
  return {
    url,
    name,
    toolsets: toolsets.map(String),
    tools: tools.map(String),
  };
}

/**
 * The attribute a host's layout puts on the element the chat docks into when
 * "Sidebar panel" is picked in its header: a flex item at the end of the row
 * that holds the page's main area, so the page makes room for the chat.
 * A host that marks no element keeps the floating modes; the sidebar option
 * is then greyed out.
 */
export const PAGE_AGENT_SIDEBAR_ATTRIBUTE = 'data-page-agent-sidebar';

/** The selector of that element. */
export const PAGE_AGENT_SIDEBAR_SELECTOR = `[${PAGE_AGENT_SIDEBAR_ATTRIBUTE}]`;

/** Where the browser keeps the floating mode a person chose for the page's agent. */
export const PAGE_AGENT_VIEW_MODE_KEY = 'datalayer:page-agent:view-mode';
