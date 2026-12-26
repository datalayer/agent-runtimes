/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An MCP server the chat's host holds itself, for an agent with no runtime
 * (`hostMcpServers`): it is in the footer's MCP menu with its state and its
 * tools, a tool switched off there is not offered to the model with the next
 * message, and the Tools menu lists the agent's other tools only. A chat
 * whose host holds none is as it was.
 */

import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ThemeProvider } from '@primer/react';
import { simulateReadableStream } from 'ai';
import { MockLanguageModelV4 } from 'ai/test';
import { ChatBase } from '../ChatBase';
import type { ChatBaseProps, HostMcpServer } from '../../../types/chat';
import type { FrontendToolDefinition } from '../../../types/tools';
import {
  hostMcpToolsOff,
  withHostMcpApproved,
  withHostMcpStatus,
} from '../hostMcp';

// The setup's stand-in lacks what the chat's notebook parts import.
vi.mock('@jupyter/ydoc', async importOriginal => await importOriginal());
// The setup's jupyter-react stand-in has no notebook tool definitions.
vi.mock('../../../tools/adapters/agent-runtimes/notebookHooks', () => ({
  useNotebookTools: () => [],
}));

(
  globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

// jsdom does not scroll.
Element.prototype.scrollTo = () => {};

const FINISH = {
  type: 'finish',
  finishReason: { unified: 'stop', raw: 'stop' },
  usage: {
    inputTokens: { total: 7, noCache: 7, cacheRead: 0, cacheWrite: 0 },
    outputTokens: { total: 3 },
    totalTokens: 10,
  },
};

/** A model that answers nothing, and keeps the tools each call offered it. */
function model(offered: string[][]) {
  const mock = new MockLanguageModelV4({
    doStream: async options => {
      offered.push((options.tools ?? []).map(each => each.name));
      return {
        stream: simulateReadableStream({ chunks: [FINISH] as never[] }),
      };
    },
  });
  // The chat keys its adapter on the protocol as JSON: the same model, the
  // same adapter, whatever it has been asked since.
  return Object.assign(mock, { toJSON: () => 'model' });
}

const tool = (name: string): FrontendToolDefinition => ({
  name,
  description: `What ${name} does.`,
  parameters: { type: 'object', properties: {} },
  handler: async () => 'done',
});

const FILE_TOOLS = ['list_files', 'read_file', 'write_file'];

const server = (more: Partial<HostMcpServer> = {}): HostMcpServer => ({
  id: 'datalayer-decks',
  name: 'datalayer-decks',
  url: '/mcp',
  enabled: true,
  state: 'started',
  tools: FILE_TOOLS.map(name => ({
    name,
    description: `What ${name} does.`,
    enabled: true,
  })),
  asks: ['write_file'],
  approvalLocked: 'Its server decides what asks you first.',
  ...more,
});

type Sender = { send: (message: string) => void };

let root: Root | undefined;
let offered: string[][] = [];
let sender: Sender | null = null;
let languageModel = model(offered);
const realFetch = globalThis.fetch;

beforeEach(() => {
  offered = [];
  sender = null;
  languageModel = model(offered);
  globalThis.fetch = (async () =>
    new Response('{}', { status: 404 })) as typeof fetch;
});
afterEach(async () => {
  await act(async () => root?.unmount());
  root = undefined;
  globalThis.fetch = realFetch;
  vi.unstubAllGlobals();
  document.body.innerHTML = '';
});

async function settle(): Promise<void> {
  for (let i = 0; i < 10; i++) {
    await act(async () => {
      await new Promise(resolve => setTimeout(resolve, 10));
    });
  }
}

/** The chat of an in-page agent with a page command and the file tools. */
async function draw(more: Partial<ChatBaseProps> = {}): Promise<void> {
  if (!root) {
    const container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  }
  await act(async () => {
    root!.render(
      <ThemeProvider>
        <ChatBase
          protocol={{
            type: 'browser-vercel-ai',
            endpoint: '',
            agentId: 'page-agent',
            enableConfigQuery: false,
            options: {
              languageModel,
              frontendTools: ['notes_add', ...FILE_TOOLS].map(tool),
            },
          }}
          useStore={false}
          onSendReady={(ready: Sender | null) => {
            sender = ready;
          }}
          {...more}
        />
      </ThemeProvider>,
    );
  });
  await settle();
}

async function say(message: string): Promise<string[]> {
  const before = offered.length;
  await act(async () => sender!.send(message));
  await vi.waitFor(() => expect(offered.length).toBe(before + 1));
  await settle();
  return offered[before];
}

const click = async (element: Element | null): Promise<void> => {
  expect(element).not.toBeNull();
  await act(async () => {
    (element as HTMLElement).click();
  });
};

const serversMenu = (): HTMLElement | null =>
  document.querySelector('[data-equipment-menu="servers"]');

/** Open the footer's MCP menu, and its server's tools when it lists some. */
async function openServers(): Promise<HTMLElement> {
  await click(serversMenu());
  const tools = document.querySelector('[data-equipment-tools-toggle]');
  if (tools && tools.getAttribute('aria-expanded') !== 'true') {
    await click(tools);
  }
  return document.querySelector(
    '[data-equipment-row="datalayer-decks"]',
  ) as HTMLElement;
}

const toolSwitch = (name: string): Element | null =>
  document.querySelector(
    `[data-equipment-switch="tool:datalayer-decks:${name}"]`,
  );

describe('an MCP server the chat’s host holds', () => {
  it('is in the footer’s MCP menu once connected, with its tools, each on', async () => {
    await draw({ hostMcpServers: [server()], showMcpMenu: true });
    expect(serversMenu()?.getAttribute('aria-label')).toBe(
      'MCP servers — 1 of 1 on',
    );
    const row = await openServers();
    expect(row.getAttribute('aria-label')).toBe(
      'datalayer-decks, Running, 3/3 tools on',
    );
    for (const name of FILE_TOOLS) {
      expect(toolSwitch(name)?.getAttribute('data-equipment-checked')).toBe(
        'true',
      );
    }
    expect(row.textContent).toContain('What read_file does.');
    // What asks is the server's decision: said, and not switched here.
    const approval = (name: string) =>
      document.querySelector(
        `[data-equipment-switch="tool-approval:datalayer-decks:${name}"]`,
      );
    expect(approval('read_file')?.getAttribute('data-equipment-checked')).toBe(
      'true',
    );
    expect(approval('write_file')?.getAttribute('data-equipment-checked')).toBe(
      'false',
    );
    expect(approval('write_file')?.getAttribute('title')).toBe(
      'Its server decides what asks you first.',
    );
    expect(approval('write_file')?.getAttribute('data-equipment-locked')).toBe(
      'true',
    );
    expect(
      toolSwitch('write_file')?.getAttribute('data-equipment-locked'),
    ).toBe('false');
  });

  it('says it is connecting, then why it failed', async () => {
    await draw({
      hostMcpServers: [server({ state: 'starting', tools: [], asks: [] })],
      showMcpMenu: true,
    });
    expect(serversMenu()?.getAttribute('aria-label')).toBe(
      'MCP servers — 0 of 1 on',
    );
    let row = await openServers();
    expect(row.getAttribute('aria-label')).toContain(
      'datalayer-decks, Starting',
    );
    const reason =
      'The agent’s MCP server (datalayer-decks, at /mcp) could not be reached: 403';
    await draw({
      hostMcpServers: [
        server({ state: 'failed', reason, tools: [], asks: [] }),
      ],
      showMcpMenu: true,
    });
    row = document.querySelector(
      '[data-equipment-row="datalayer-decks"]',
    ) as HTMLElement;
    expect(row.getAttribute('aria-label')).toBe(
      `datalayer-decks, Failed, ${reason}`,
    );
    expect(row.textContent).toContain(reason);
    // Nothing to switch on a server that is not there.
    expect(
      row
        .querySelector('[data-equipment-switch="server:datalayer-decks"]')
        ?.getAttribute('data-equipment-locked'),
    ).toBe('true');
  });

  it('does not offer the model a tool switched off, and offers it again once switched on', async () => {
    await draw({ hostMcpServers: [server()], showMcpMenu: true });
    expect(await say('one')).toEqual(['notes_add', ...FILE_TOOLS]);

    await openServers();
    await click(toolSwitch('write_file')!.querySelector('button'));
    expect(
      toolSwitch('write_file')?.getAttribute('data-equipment-checked'),
    ).toBe('false');
    expect(
      toolSwitch('read_file')?.getAttribute('data-equipment-checked'),
    ).toBe('true');
    expect(await say('two')).toEqual(['notes_add', 'list_files', 'read_file']);

    await click(toolSwitch('write_file')!.querySelector('button'));
    expect(await say('three')).toEqual(['notes_add', ...FILE_TOOLS]);
  });

  it('switches the whole server off, and on again', async () => {
    await draw({ hostMcpServers: [server()], showMcpMenu: true });
    await openServers();
    const whole = () =>
      document.querySelector(
        '[data-equipment-switch="server:datalayer-decks"]',
      );
    await click(whole()!.querySelector('button'));
    expect(whole()?.getAttribute('data-equipment-checked')).toBe('false');
    expect(serversMenu()?.getAttribute('aria-label')).toBe(
      'MCP servers — 0 of 1 on',
    );
    expect(await say('one')).toEqual(['notes_add']);
    await click(whole()!.querySelector('button'));
    expect(await say('two')).toEqual(['notes_add', ...FILE_TOOLS]);
  });

  it('leaves its tools to the MCP menu: the Tools menu lists the agent’s others', async () => {
    await draw({ hostMcpServers: [server()], showMcpMenu: true });
    expect(
      document.querySelector('button[aria-label^="Tools — "]'),
    ).not.toBeNull();
    expect(
      document
        .querySelector('button[aria-label^="Tools — "]')
        ?.getAttribute('aria-label'),
    ).toBe('Tools — 0 tools · 1 frontend tool');
  });

  it('still asks, in the chat’s tool approvals, what one of its tools asks', async () => {
    // jsdom has none, and the review dialog measures itself.
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe(): void {}
        unobserve(): void {}
        disconnect(): void {}
      },
    );
    const approved: string[] = [];
    await draw({
      hostMcpServers: [server()],
      showMcpMenu: true,
      showToolApprovalBanner: true,
      pendingApprovals: [
        {
          id: 'page-agent-approval-1',
          toolName: 'write_file',
          toolDescription: 'Replace tea.md, a file that already exists.',
          args: { path: 'tea.md' },
          agentId: '',
          requestedAt: '2026-12-23T10:00:00.000Z',
        },
      ],
      onApproveApproval: async (id: string) => {
        approved.push(id);
      },
    });
    expect(document.body.textContent).toContain('write_file');
    const button = (words: string) =>
      [...document.querySelectorAll('button')].find(
        each => each.textContent?.trim() === words,
      ) ?? null;
    await click(button('Review'));
    expect(document.body.textContent).toContain('tea.md');
    await click(button('Approve'));
    expect(approved).toEqual(['page-agent-approval-1']);
  });
});

describe('a chat whose host holds no MCP server', () => {
  it('is as before: every tool in the Tools menu, every one offered, an MCP menu that says none', async () => {
    await draw();
    expect(
      document
        .querySelector('button[aria-label^="Tools — "]')
        ?.getAttribute('aria-label'),
    ).toBe('Tools — 0 tools · 4 frontend tools');
    expect(serversMenu()?.getAttribute('aria-label')).toBe(
      'MCP servers — none',
    );
    expect(await say('one')).toEqual(['notes_add', ...FILE_TOOLS]);
  });

  it('has no MCP menu where its host says so', async () => {
    await draw({ showMcpMenu: false });
    expect(serversMenu()).toBeNull();
    expect(
      document.querySelector('button[aria-label^="Tools — "]'),
    ).not.toBeNull();
  });
});

describe('what the chat reads of its host’s servers', () => {
  it('answers what it was given when there is none', () => {
    const approved = new Map([['tavily', new Set(['search'])]]);
    expect(withHostMcpStatus(null, undefined)).toBeNull();
    expect(withHostMcpStatus(undefined, [])).toBeUndefined();
    expect(withHostMcpApproved(approved, undefined)).toBe(approved);
    expect(hostMcpToolsOff(undefined, new Map())).toEqual([]);
  });

  it('adds them to the runtime’s status, after its own', () => {
    const status = withHostMcpStatus(
      {
        initialized: true,
        ready_count: 1,
        failed_count: 0,
        ready_servers: ['tavily'],
        failed_servers: {},
        servers: [{ id: 'tavily', status: 'started' }],
      },
      [server({ state: 'failed', reason: 'No answer.' })],
    );
    expect(status?.servers.map(each => [each.id, each.status])).toEqual([
      ['tavily', 'started'],
      ['datalayer-decks', 'failed'],
    ]);
    expect(status?.failed_count).toBe(1);
    expect(status?.failed_servers).toEqual({ 'datalayer-decks': 'No answer.' });
  });

  it('has every tool on until one is switched', () => {
    expect(hostMcpToolsOff([server()], new Map())).toEqual([]);
    expect(
      hostMcpToolsOff(
        [server()],
        new Map([['datalayer-decks', new Set(['read_file'])]]),
      ),
    ).toEqual(['list_files', 'write_file']);
  });
});
