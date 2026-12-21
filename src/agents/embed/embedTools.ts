/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Which frontend tools an embedded agent offers, as its owner decided.
 *
 * Under *Deploy → Embedded*, an agent's owner says for each of its frontend
 * tools whether it is available when embedded and whether it is exposed
 * through WebMCP. ai-agents keeps that with the embedded deployment and
 * serves it as the embed's configuration; the element reads it before it
 * draws, and the chat offers its agent, and registers with the browser,
 * only what it lists. The page cannot grant itself more: nothing here
 * reads an attribute or a property of the element.
 *
 * Embedding an agent is embedding a Reactor application: the policy, how
 * it is read (without credentials, failing closed) and how it is applied
 * are Reactor's (`@datalayer/reactor/embed`). What is here is the agent's
 * own: where its configuration is (ai-agents), and how the chat is handed
 * it (a chat-extras contribution).
 *
 * @module agents/embed/embedTools
 */

import {
  contribution,
  definePlugin,
  signal,
  type PluginRef,
} from '@datalayer/reactor';
import {
  NO_EMBED_TOOLS,
  applyEmbedToolPolicy,
  readEmbedConfiguration,
  type EmbedToolPolicy,
} from '@datalayer/reactor/embed';
import { AgentChatExtras, type AgentChatExtrasValue } from '../core';
import { HOST_CONTEXT_TOOL } from '../agents/hostTools';

export type { EmbedToolPolicy };
export { NO_EMBED_TOOLS };

/** Where an embedded agent's configuration is read: ai-agents, by the agent's id, with no credentials. */
export function embedConfigurationSourceOf(api: string, agent: string): string {
  return `${api.replace(/\/+$/, '')}/api/ai-agents/v1/agents/embedded/${encodeURIComponent(agent)}/config`;
}

/**
 * The tools an embedded agent offers, as ai-agents says them. Not read
 * (the agent is not embedded, this page's site is not allowed, the server
 * is out of reach), it offers none, and the console says why, once.
 */
export async function readAgentEmbedTools({
  api,
  agent,
  fetcher,
}: {
  api: string;
  agent: string;
  fetcher?: typeof fetch;
}): Promise<EmbedToolPolicy> {
  const read = await readEmbedConfiguration(
    embedConfigurationSourceOf(api, agent),
    fetcher ? { fetcher } : {},
  );
  if (!read.ok) {
    console.warn(
      `datalayer-agent: its embedded tools could not be read (${read.reason}), so it offers none.`,
    );
    return NO_EMBED_TOOLS;
  }
  return read.configuration.tools;
}

/** Whether a tool hands the agent text the host page wrote: what it passes, what its functions answer. */
export const isHostTool = (name: string): boolean =>
  name === HOST_CONTEXT_TOOL || name.startsWith('host_');

/**
 * The tools of a list an embedded agent offers under its policy, each
 * saying whether it is exposed through WebMCP; the host page's tools say
 * their answers are untrusted content.
 */
export function embedPolicedTools<T extends { name: string; webmcp?: boolean }>(
  tools: readonly T[],
  policy: EmbedToolPolicy,
): T[] {
  return applyEmbedToolPolicy(tools, policy, { untrusted: isHostTool });
}

/** The plugin that hands a chat its embed's policy. */
export function embedToolsPlugin(
  agent: string,
  policy: EmbedToolPolicy,
): PluginRef {
  const extras = {
    id: `embed-tools-${agent}`,
    extras: signal<AgentChatExtrasValue>({ toolPolicy: policy }),
  };
  return definePlugin({
    name: `agent-embed-tools-${agent}`,
    displayName: 'Embedded tools',
    description:
      'The frontend tools its owner offers when it is embedded, and those exposed through WebMCP.',
    octicon: 'tools',
    emoji: '\u{1F9F0}',
    contributes: [contribution(AgentChatExtras, extras, { id: extras.id })],
  }) as PluginRef;
}
