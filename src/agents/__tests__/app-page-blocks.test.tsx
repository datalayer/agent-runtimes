/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Datalayer's own blocks on an agent's page (C-18, R-01, E-01):
 * a Chat block draws the conversation the agent runs as and sends
 * through it, and a File upload on a widget's page hands its agent the file.
 * The page is the plugin's own `AgentInterfacePage`, fed by the chat's turn feed, its
 * messages going out through the chat's own send.
 */

import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ThemeProvider } from '@primer/react';
import {
  buildReactorFromPlugins,
  contribution,
  definePlugin,
} from '@datalayer/reactor';
import { useReactor } from '@datalayer/reactor/react';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import type { AgentSpec } from '../../types/agentspecs';
import { AgentChatTurn, type AgentWorkspaceContext } from '../core';
import { emptyAgentspec } from '../agents/agentspec';
import { createTurnFeed } from '../plugins/chat/turnState';
import {
  AgentInterfacePage,
  blocksMissing,
  componentsOnPage,
} from '../plugins/app-page/AgentInterfacePage';
import { agentPageMessages } from '../plugins/app-page';
import { catalogOfBlocks } from '../../components/a2ui';
import { AgentCanvasBlock } from '../core';
import { COMPONENT_CATALOGUE } from '../../specs/ui';
import { CANVAS_BLOCK_PLUGINS } from '../plugins/canvas-blocks';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

type Node = { id: string; component: string; [key: string]: unknown };

const surfaceOf = (components: Node[]) => ({
  protocol: 'a2ui/v0.9' as const,
  components,
  composedBy: 'developer' as const,
  composedAt: '',
});

/** A page drawn as AgentRenderer draws it: the chat's turn feed, its controls. */
async function drawPage(
  app: AgentSpec,
  blocks: Parameters<typeof buildReactorFromPlugins>[0] = CANVAS_BLOCK_PLUGINS,
) {
  const feed = createTurnFeed();
  const send = vi.fn();
  const plugin = definePlugin({
    name: 'test-chat-turn',
    contributes: [
      contribution(
        AgentChatTurn,
        { id: 'turn', turn: feed.turn, conversation: feed.conversation },
        { id: 'turn' },
      ),
    ],
  });
  const workspace = {
    sandbox: { state: 'running' },
    viewControls: { send },
    prompts: { submit: vi.fn() },
  } as unknown as AgentWorkspaceContext;
  function Harness() {
    const reactor = React.useMemo(
      () => buildReactorFromPlugins([plugin, ...blocks]),
      [],
    );
    useReactor(reactor);
    return (
      <ThemeProvider>
        <AgentInterfacePage app={app} workspace={workspace} />
      </ThemeProvider>
    );
  }
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  mounted.push({ root, container });
  await act(async () => root.render(<Harness />));
  // The surface's first render shows its loading state; content follows.
  await act(async () => undefined);
  return { container, feed, send };
}

const mounted: Array<{ root: Root; container: HTMLElement }> = [];

afterEach(async () => {
  for (const { root, container } of mounted.splice(0)) {
    await act(async () => root.unmount());
    container.remove();
  }
});

/** Types into a React-controlled field as a person would. */
async function type(element: HTMLTextAreaElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(
    Object.getPrototypeOf(element),
    'value',
  )!.set!;
  await act(async () => {
    setter.call(element, value);
    element.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

describe('a Chat block on a chat agent’s page', () => {
  const app: AgentSpec = {
    ...emptyAgentspec('chat'),
    id: 'support',
    name: 'Support',
    extends: 'conversationalist:0.0.1',
    interface: {
      ...emptyAgentspec('chat').interface,
      layout: 'page',
      surface: surfaceOf([
        { id: 'root', component: 'Column', children: ['chat'] },
        {
          id: 'chat',
          component: 'Chat',
          welcome: 'Ask about your account.',
          messages: { path: '/messages' },
          message: { path: '/draft' },
          action: { event: { name: 'send' } },
        },
      ]),
    },
  };

  it('draws the conversation the agent runs as, and sends through it', async () => {
    const { container, feed, send } = await drawPage(app);
    expect(container.textContent).toContain('Ask about your account.');
    const at = new Date(0);
    await act(async () =>
      feed.items([
        {
          id: 'u',
          role: 'user',
          content: 'Where is my invoice?',
          createdAt: at,
        },
        {
          id: 'a',
          role: 'assistant',
          content: 'Under Billing, in Settings.',
          createdAt: at,
        },
      ]),
    );
    expect(container.textContent).toContain('Where is my invoice?');
    expect(container.textContent).toContain('Under Billing, in Settings.');
    expect(container.textContent).not.toContain('Ask about your account.');

    const composer = container.querySelector(
      '[data-testid="a2ui-chat"] textarea',
    ) as HTMLTextAreaElement;
    await type(composer, 'And last month’s?');
    await act(async () => {
      composer.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }),
      );
    });
    // The chat's own send: the conversation the page shows, not a second one.
    expect(send).toHaveBeenCalledWith('And last month’s?', {
      agent: { settings: {} },
    });
    expect(send).toHaveBeenCalledTimes(1);

    // Started over: the welcome again.
    await act(async () => feed.items([]));
    expect(container.textContent).toContain('Ask about your account.');
  });
});

describe('a File upload on a widget’s page', () => {
  const report = AGENT_CATALOGUE['report-from-a-file'];
  const app: AgentSpec = {
    ...report,
    interface: {
      ...report.interface,
      surface: surfaceOf([
        ...report.interface.surface!.components.map(node =>
          node.id === 'inputs-body'
            ? { ...node, children: ['file', 'report', 'question'] }
            : (node as Node),
        ),
        {
          id: 'file',
          component: 'FileUpload',
          label: 'The CSV',
          accept: ['.csv'],
          files: { path: '/files' },
        },
      ]),
    },
  };

  it('hands the agent a CSV chosen, with the inputs, when it is run', async () => {
    const { container, send } = await drawPage(app);
    const input = container.querySelector(
      '[data-testid="a2ui-fileupload"] input[type="file"]',
    ) as HTMLInputElement;
    expect(input.accept).toBe('.csv');
    Object.defineProperty(input, 'files', {
      value: [
        new File(['region,orders\nNorth,12\n'], 'orders.csv', {
          type: 'text/csv',
        }),
      ],
      configurable: true,
    });
    await act(async () => {
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    // FileReader reports on a later task.
    await act(async () => new Promise(resolve => setTimeout(resolve, 20)));
    expect(container.textContent).toContain('Given: orders.csv');
    expect(send).not.toHaveBeenCalled();

    const run = [...container.querySelectorAll('button')].find(
      button => button.textContent?.trim() === 'Run',
    )!;
    await act(async () => run.click());
    // The file goes to the agent's session with the run (R-04), which
    // puts it where the agent reads it.
    expect(send).toHaveBeenCalledTimes(1);
    const [said, forwarded] = send.mock.calls[0];
    expect(said).toBe('Report: Summary');
    // A block sends a message, never an action of its own (RU-5).
    expect(forwarded.agent.action).toBeUndefined();
    expect(forwarded.agent.settings).toEqual({
      report: 'Summary',
      question: '',
    });
    expect(forwarded.agent.files).toMatchObject([
      { name: 'orders.csv', type: 'text/csv', size: 23 },
    ]);
    expect(atob(forwarded.agent.files[0].data_url.split(',')[1])).toBe(
      'region,orders\nNorth,12\n',
    );
  });

  it('runs at once on the file when its action is upload', async () => {
    const onUpload: AgentSpec = {
      ...app,
      interface: {
        ...app.interface,
        surface: surfaceOf(
          app.interface.surface!.components.map(node =>
            node.id === 'file'
              ? {
                  ...(node as Node),
                  action: {
                    event: {
                      name: 'upload',
                      context: { files: { path: '/files' } },
                    },
                  },
                }
              : (node as Node),
          ),
        ),
      },
    };
    const { container, send } = await drawPage(onUpload);
    const input = container.querySelector(
      '[data-testid="a2ui-fileupload"] input[type="file"]',
    ) as HTMLInputElement;
    Object.defineProperty(input, 'files', {
      value: [new File(['a,b\n1,2\n'], 'tiny.csv', { type: 'text/csv' })],
      configurable: true,
    });
    await act(async () => {
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await act(async () => new Promise(resolve => setTimeout(resolve, 20)));
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0][1].agent).toMatchObject({
      files: [{ name: 'tiny.csv', type: 'text/csv' }],
    });
    expect(send.mock.calls[0][1].agent.action).toBeUndefined();
  });
});

describe('what the page draws is what the Canvas can place (R-01b)', () => {
  const table: AgentSpec = {
    ...emptyAgentspec('widget'),
    id: 'rows',
    name: 'Rows',
    extends: 'conversationalist:0.0.1',
    interface: {
      ...emptyAgentspec('widget').interface,
      layout: 'page',
      surface: surfaceOf([
        { id: 'root', component: 'Column', children: ['title'] },
        { id: 'title', component: 'Text', text: 'The rows' },
      ]),
    },
  };

  it('reads what a page places from its messages', () => {
    expect(componentsOnPage(agentPageMessages(table, 'c'))).toEqual([
      'Column',
      'Text',
    ]);
  });

  it('says which placed blocks no plugin contributes, and nothing when all are', () => {
    expect(blocksMissing(['Column', 'Text'], ['Column', 'Text'])).toBeNull();
    expect(blocksMissing(['Column', 'Chart'], ['Column'])).toMatch(
      /places Chart, which no enabled plugin contributes/,
    );
  });

  it('narrows the catalog to the blocks contributed, and refuses one nothing draws', () => {
    const catalog = catalogOfBlocks(['Column', 'Text']);
    expect([...catalog.components.keys()]).toEqual(['Column', 'Text']);
    expect(() => catalogOfBlocks(['Nope'])).toThrow(/No renderer draws Nope/);
  });

  it('draws every block the catalogue’s plugins contribute', () => {
    // One list: every component of the enabled UI specs has its renderer.
    expect(() =>
      catalogOfBlocks(Object.keys(COMPONENT_CATALOGUE)),
    ).not.toThrow();
  });

  it('draws the page with the blocks the workspace’s plugins contribute', async () => {
    const { container } = await drawPage(table);
    expect(container.textContent).toContain('The rows');
  });

  it('says so in place of the page when a block it places is not contributed', async () => {
    const onlyColumn = definePlugin({
      name: 'only-column',
      contributes: [
        contribution(
          AgentCanvasBlock,
          {
            id: 'Column',
            ui: 'a2ui',
            component: COMPONENT_CATALOGUE.Column,
          },
          { id: 'Column' },
        ),
      ],
    });
    const { container } = await drawPage(table, [onlyColumn]);
    expect(container.textContent).not.toContain('The rows');
    expect(container.textContent).toContain(
      'This page places Text, which no enabled plugin contributes',
    );
  });
});
