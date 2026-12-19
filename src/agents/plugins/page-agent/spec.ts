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
 * The attribute a host's layout puts on the element the chat docks into when
 * "Sidebar panel" is picked in its header: a flex item at the end of the row
 * that holds the page's main area, so the page makes room for the chat.
 * A host that marks no element keeps the floating modes; the sidebar option
 * is then greyed out.
 */
export const PAGE_AGENT_SIDEBAR_ATTRIBUTE = 'data-page-agent-sidebar';

/** The selector of that element. */
export const PAGE_AGENT_SIDEBAR_SELECTOR = `[${PAGE_AGENT_SIDEBAR_ATTRIBUTE}]`;
