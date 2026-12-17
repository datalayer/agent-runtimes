/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The tools of an agent whose harness runs in the page are in its protocol's
 * options, not in the list the chat runs: the browser's agent is offered
 * them all the same, once each.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ThemeProvider } from '@primer/react';
import { ChatBase } from '../ChatBase';
import type { FrontendToolDefinition } from '../../../types/tools';

// The setup's stand-in lacks what the chat's notebook parts import.
vi.mock('@jupyter/ydoc', async importOriginal => await importOriginal());
// The setup's jupyter-react stand-in has no notebook tool definitions.
vi.mock('../../../tools/adapters/agent-runtimes/notebookHooks', () => ({
  useNotebookTools: () => [],
}));

// jsdom does not scroll.
Element.prototype.scrollTo = () => {};

const scope = document as unknown as { modelContext?: unknown };
const realFetch = globalThis.fetch;
let registered: string[] = [];

beforeEach(() => {
  registered = [];
  scope.modelContext = {
    registerTool: (tool: { name: string }) => {
      registered.push(tool.name);
    },
  };
  globalThis.fetch = (async () =>
    new Response('{}', { status: 404 })) as typeof fetch;
});
afterEach(() => {
  delete scope.modelContext;
  globalThis.fetch = realFetch;
  document.body.innerHTML = '';
});

const tool = (
  name: string,
  more: Partial<FrontendToolDefinition> = {},
): FrontendToolDefinition => ({
  name,
  description: `What ${name} does.`,
  parameters: [],
  handler: async () => 'done',
  webmcp: true,
  ...more,
});

it('offers an in-page agent’s tools to the browser’s agent, once each', async () => {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(
      <ThemeProvider>
        <ChatBase
          protocol={{
            type: 'browser-vercel-ai',
            endpoint: '',
            agentId: 'page-agent',
            enableConfigQuery: false,
            options: {
              frontendTools: [
                tool('pageRead'),
                tool('pageShared'),
                tool('pageAsks', { requiresApproval: true }),
              ],
            },
          }}
          frontendTools={[tool('pageShared')]}
          useStore={false}
        />
      </ThemeProvider>,
    );
  });
  expect([...registered].sort()).toEqual(['pageRead', 'pageShared']);
  await act(async () => root.unmount());
});
