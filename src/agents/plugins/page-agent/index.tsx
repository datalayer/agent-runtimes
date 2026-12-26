/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-page-agent` — an agent beside any Reactor page.
 *
 * A page whose plugins contribute to the reactor's `AgentTools` point (the
 * decks, the documents, the spreadsheets) gets an agent that works on it by
 * adding this one plugin and saying who the agent is: a floating chat in the
 * host's root slot, its loop in the page, its tools the page's own commands.
 * It needs no runtime and no server of the host's, only AI inference, as the
 * person signed in. It is a plugin like the others: the plugins manager
 * switches it off and on.
 *
 * The agent is a spec in memory (`agent`), not an id: a page that ships its
 * own agent has nothing to add to the catalogue.
 *
 * A spec that computes in code says so (`sandboxVariant`), and then the
 * host has to serve that sandbox (`sandbox`): the agent's `execute_code`
 * runs there. Without it the chat says why it cannot start.
 *
 * A host that serves an MCP server says where (`mcpServer`): the chat
 * connects to it and the agent calls its tools — the file tools of the
 * folder a `server` command serves. A tool that asks the person first —
 * `write_file` over a file that already exists — is shown with the chat's
 * tool approvals (*Replace notes.md, a file that already exists*, Approve or
 * Deny) and waits: on Approve the page repeats the call with the one-time
 * approval the server issued, on Deny the agent is told the person declined.
 * The server decides what needs asking, and the model never sees the
 * approval. The footer's model menu offers what AI inference routes; the
 * choice runs the next turn.
 *
 * @module agents/plugins/page-agent
 */

import type { JSX } from 'react';
import { lazy, Suspense } from 'react';
import { definePlugin } from '@datalayer/reactor';
import type { ReactorReactOutput } from '@datalayer/reactor/react';
import { coreStore } from '../../../state';
import type {
  PageAgentMcpServer,
  PageAgentSandbox,
  PageAgentSpec,
  PageAgentVisitors,
} from './spec';

// The chat and the harness are the heavy half of the page: they arrive when
// the plugin is on, not with the host's first bytes.
const PageAgent = lazy(() => import('./PageAgent'));

export const PAGE_AGENT_PLUGIN_NAME = '@datalayer/agent-plugin-page-agent';

export type PageAgentPluginConfig = {
  /** Where the chat renders; a slot the host renders once, at the root. */
  slot: string;
  /** The agent: its prompt, model, name and suggestions. Required. */
  agent?: PageAgentSpec;
  /** What somebody who is not signed in gets; the sign-in form by default. */
  visitors: PageAgentVisitors;
  /** The inference service; core's own address for it when unsaid. */
  inferenceUrl?: string;
  /** What the host adds to the agent's prompt: the page it is on. */
  instructions?: string;
  /**
   * The code sandbox the host serves (its `/config`), for an agent whose spec
   * computes in one: `docs serve`, `cells serve` and `decks serve` run a
   * Jupyter kernel in the folder they were started in.
   */
  sandbox?: PageAgentSandbox;
  /**
   * The MCP server the host serves (its `/config`): `docs server`,
   * `cells server`, `decks server` and `jupyter-react server` serve one at
   * `/mcp` with the file tools of their folder. The agent calls its tools.
   */
  mcpServer?: PageAgentMcpServer;
};

export const PageAgentPlugin = definePlugin<
  PageAgentPluginConfig,
  unknown,
  ReactorReactOutput
>({
  name: PAGE_AGENT_PLUGIN_NAME,
  version: '1.0.0',
  displayName: 'AI Agent',
  description:
    'A chat beside the page: an agent that reads and changes what is on it, once you sign in to Datalayer.',
  octicon: 'agent',
  emoji: '\u{1F916}',
  config: {
    slot: 'root',
    agent: undefined,
    visitors: 'sign-in',
    inferenceUrl: undefined,
    instructions: undefined,
    sandbox: undefined,
    mcpServer: undefined,
  },
  build: ({ config }) => {
    const { agent, visitors, instructions, inferenceUrl, sandbox, mcpServer } =
      config;
    if (!agent) {
      throw new Error(
        `${PAGE_AGENT_PLUGIN_NAME}: say which agent, as \`agent\` in its configuration.`,
      );
    }
    if (inferenceUrl) {
      // Before the first render: the harness reads the store as the chat mounts.
      coreStore.getState().setConfiguration({ aiInferenceUrl: inferenceUrl });
    }
    const Chat = (): JSX.Element => (
      <Suspense fallback={null}>
        <PageAgent
          agent={agent}
          visitors={visitors}
          instructions={instructions}
          sandbox={sandbox}
          mcpServer={mcpServer}
        />
      </Suspense>
    );
    return {
      components: [{ slot: config.slot, id: 'page-agent', Component: Chat }],
    };
  },
});

export type {
  PageAgentMcpServer,
  PageAgentSandbox,
  PageAgentSpec,
  PageAgentVisitors,
} from './spec';
export {
  PAGE_AGENT_SIDEBAR_ATTRIBUTE,
  PAGE_AGENT_SIDEBAR_SELECTOR,
  readPageAgentMcpServer,
  readPageAgentSandbox,
} from './spec';
export { pageAgentModels, PAGE_AGENT_MODEL_PROVIDERS } from './models';

export default PageAgentPlugin;
