/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The page agent: an agent beside any Reactor page, on a spec the host holds
 * in memory. Signed out, the chat's window holds the sign-in form and no
 * trial key is asked for; signed in, the chat runs in the page as that
 * person, with the page's commands as its tools.
 *
 * `ChatFloating` and core's sign-in form are stood in for: what is tested is
 * what the plugin hands them.
 */

import React, { act, type ReactElement } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  AgentTools,
  buildReactorFromPlugins,
  configurePlugin,
  contribution,
  defineAgentTools,
  definePlugin,
  signal,
} from '@datalayer/reactor';
import { ReactorSlot, useReactor } from '@datalayer/reactor/react';

const seen = vi.hoisted(() => ({
  chat: [] as Array<Record<string, any>>,
  signIn: [] as Array<Record<string, any>>,
  // What the host's MCP server answers the chat's connection with.
  mcp: {
    connect: undefined as undefined | ((server: unknown) => Promise<unknown>),
  },
}));

vi.mock('../mcp', async original => ({
  ...(await original<typeof import('../mcp')>()),
  connectPageAgentMcp: (server: unknown) => seen.mcp.connect!(server),
}));

vi.mock('../../../../chat/ChatFloating', () => ({
  ChatFloating: (props: Record<string, any>) => {
    seen.chat.push(props);
    return <div data-testid="chat">{props.conversation?.body}</div>;
  },
}));
vi.mock('@datalayer/core/lib/views/iam', () => ({
  SignInSimple: (props: Record<string, any>) => {
    seen.signIn.push(props);
    return <div data-testid="sign-in">{props.name}</div>;
  },
}));

import { iamStore } from '../../../../state';
import { AgentChatExtras } from '../../../core';
import { PageAgentPlugin, pageAgentModels } from '..';
import { PageAgentApprovals, PAGE_AGENT_MCP_APPROVAL } from '../mcp';

const AGENT = {
  id: 'notes',
  name: 'Notes agent',
  description: 'Writes notes.',
  systemPrompt: 'You write notes.',
  model: 'bedrock:us.anthropic.claude-sonnet-5-5',
  suggestions: [{ text: 'Write a note about tea', summary: 'A note' }],
};

const ran: unknown[] = [];
const NotesPlugin = definePlugin({
  name: 'notes',
  commands: [
    {
      id: 'notes.add',
      name: 'Add a note',
      execute: (argument: unknown) => {
        ran.push(argument);
        return { ok: true };
      },
    },
  ],
  contributes: [
    contribution(
      AgentTools,
      defineAgentTools({
        id: 'notes',
        version: '0.0.1',
        name: 'Notes',
        description: 'Notes.',
        plugin: 'notes',
        commands: [
          { name: 'notes_add', command: 'notes.add', description: 'Add one.' },
        ],
      }),
      { id: 'notes' },
    ),
  ],
});

const unmounts: Array<() => void> = [];
const fetched = vi.fn(async () => new Response('{}', { status: 200 }));

beforeEach(() => {
  vi.stubGlobal('fetch', fetched);
  iamStore.setState({ token: undefined, user: undefined });
});
afterEach(() => {
  unmounts.splice(0).forEach(unmount => unmount());
  document.body.innerHTML = '';
  seen.chat.length = 0;
  seen.signIn.length = 0;
  ran.length = 0;
  fetched.mockClear();
  vi.unstubAllGlobals();
});

async function mount(
  config: Record<string, unknown> = {},
  others: Parameters<typeof buildReactorFromPlugins>[0] = [],
) {
  const reactor = buildReactorFromPlugins([
    NotesPlugin,
    ...others,
    configurePlugin(PageAgentPlugin, { agent: AGENT, ...config }),
  ]);
  const Page = (): ReactElement => {
    useReactor(reactor);
    return <ReactorSlot slot="root" />;
  };
  const host = document.createElement('div');
  document.body.appendChild(host);
  const root = createRoot(host);
  unmounts.push(() => act(() => root.unmount()));
  await act(async () => root.render(<Page />));
  // The chat is loaded lazily.
  await vi.waitFor(() =>
    expect(host.querySelector('[data-testid="chat"]')).not.toBeNull(),
  );
  return { host, reactor };
}

const latest = (): Record<string, any> => seen.chat[seen.chat.length - 1];

describe('the page agent', () => {
  it('signed out, holds the sign-in form, and asks for no trial key', async () => {
    const { host } = await mount();
    expect(host.textContent).toContain('Sign in to talk to the Notes agent');
    expect(seen.signIn[0].loginUrl).toMatch(
      /^https:\/\/.*\/api\/iam\/v1\/login$/,
    );
    expect(seen.signIn[0].apiKey).toBe(true);
    expect(fetched).not.toHaveBeenCalled();
  });

  it('signs in through the IAM store', async () => {
    const login = vi.fn(async () => undefined);
    const before = iamStore.getState().login;
    iamStore.setState({ login });
    await mount();
    await act(async () => seen.signIn[0].onApiKeySignIn(' a-key '));
    expect(login).toHaveBeenCalledWith('a-key');
    iamStore.setState({ login: before });
  });

  it('says why a sign-in failed', async () => {
    const before = iamStore.getState().login;
    iamStore.setState({
      login: async () => {
        throw new Error('Invalid Token.');
      },
    });
    const { host } = await mount();
    await act(async () => seen.signIn[0].onApiKeySignIn('a-key'));
    expect(host.textContent).toContain('Unable to sign in: Invalid Token.');
    iamStore.setState({ login: before });
  });

  it('signed in, runs the in-memory agent as that person, on the page’s commands', async () => {
    iamStore.setState({ token: 'a-token' });
    await mount();
    const { protocol, conversation, title, suggestions } = latest();
    expect(conversation).toBeUndefined();
    expect(title).toBe('Notes agent');
    expect(protocol.type).toBe('browser-vercel-ai');
    expect(protocol.endpoint).toBe('');
    expect(protocol.options.instructions).toBe('You write notes.');
    expect(protocol.options.model).toBe(AGENT.model);
    expect(protocol.options.inference.token).toBe('a-token');
    expect(suggestions).toEqual([
      { title: 'A note', message: 'Write a note about tea' },
    ]);
    const tools = protocol.options.frontendTools;
    expect(tools.map((tool: { name: string }) => tool.name)).toEqual([
      'notes_add',
    ]);
    await tools[0].handler({ text: 'tea' });
    expect(ran).toEqual([{ text: 'tea' }]);
  });

  it('has the frontend tools plugins hand a chat with its extras', async () => {
    iamStore.setState({ token: 'a-token' });
    const handled: unknown[] = [];
    const ExtrasPlugin = definePlugin({
      name: 'extras',
      contributes: [
        contribution(
          AgentChatExtras,
          {
            id: 'extras-tools',
            extras: signal({
              frontendTools: [
                {
                  name: 'listShelves',
                  description: 'The shelves.',
                  parameters: { type: 'object', properties: {} },
                  handler: async (args: unknown) => {
                    handled.push(args);
                    return { shelves: [] };
                  },
                },
              ],
            }),
          },
          { id: 'extras-tools' },
        ),
      ],
    });
    await mount({}, [ExtrasPlugin]);
    const tools = latest().protocol.options.frontendTools;
    expect(tools.map((tool: { name: string }) => tool.name)).toEqual([
      'notes_add',
      'listShelves',
    ]);
    await tools[1].handler({});
    expect(handled).toEqual([{}]);
  });

  it('computes in the host’s sandbox when its spec asks for one', async () => {
    iamStore.setState({ token: 'a-token' });
    const sandbox = {
      url: '/sandbox',
      variant: 'jupyter-server',
      root: '/home/me/talks',
      tools: ['execute_code'],
    };
    await mount({
      agent: { ...AGENT, sandboxVariant: 'jupyter-server' },
      sandbox,
    });
    const { protocol } = latest();
    const tools = protocol.options.frontendTools;
    expect(tools.map((tool: { name: string }) => tool.name)).toEqual([
      'notes_add',
      'execute_code',
    ]);
    expect(protocol.options.instructions).toContain('/home/me/talks');
    fetched.mockImplementationOnce(
      async () =>
        new Response(
          JSON.stringify({
            code: 'print(1)',
            success: true,
            stdout: '1\n',
            startedAt: 0,
            finishedAt: 1,
          }),
          { status: 200 },
        ),
    );
    expect(await tools[1].handler({ code: 'print(1)' })).toEqual({
      success: true,
      stdout: '1\n',
    });
    expect(fetched).toHaveBeenLastCalledWith(
      '/sandbox/execute',
      expect.objectContaining({ method: 'POST', body: '{"code":"print(1)"}' }),
    );
  });

  it('says so, in the chat’s place, when the host serves no sandbox its spec asks for', async () => {
    const reactor = buildReactorFromPlugins([
      NotesPlugin,
      configurePlugin(PageAgentPlugin, {
        agent: { ...AGENT, sandboxVariant: 'jupyter-server' },
      }),
    ]);
    const Page = (): ReactElement => {
      useReactor(reactor);
      return <ReactorSlot slot="root" />;
    };
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    unmounts.push(() => act(() => root.unmount()));
    await act(async () => root.render(<Page />));
    await vi.waitFor(() =>
      expect(
        host.querySelector('[data-page-agent-sandbox-problem]'),
      ).not.toBeNull(),
    );
    expect(host.textContent).toContain(
      'The Notes agent computes in a code sandbox (jupyter-server), and this page’s host serves none.',
    );
    expect(host.querySelector('[data-testid="chat"]')).toBeNull();
  });

  it('leaves a sandbox that is not the host’s to its own spec, as before', async () => {
    iamStore.setState({ token: 'a-token' });
    await mount({ agent: { ...AGENT, sandboxVariant: 'browser' } });
    const tools = latest().protocol.options.frontendTools;
    expect(tools.map((tool: { name: string }) => tool.name)).toEqual([
      'notes_add',
    ]);
  });

  it('offers the models AI inference routes in the footer, opening on the agent’s', async () => {
    iamStore.setState({ token: 'a-token' });
    await mount();
    const { showModelSelector, availableModels, panelProps } = latest();
    expect(showModelSelector).toBe(true);
    expect(availableModels).toEqual(pageAgentModels());
    expect(availableModels.map((model: { id: string }) => model.id)).toContain(
      AGENT.model,
    );
    // The chat opens on it; what is picked is sent with the next message,
    // which the browser adapter asks the inference service for
    // (runtimes/__tests__/browserAdapter.test.ts).
    expect(panelProps.initialModel).toBe(AGENT.model);
  });

  it('calls the tools of the MCP server its host serves', async () => {
    iamStore.setState({ token: 'a-token' });
    const server = {
      url: '/mcp',
      name: 'datalayer-docs',
      toolsets: ['files'],
      tools: ['read_file'],
    };
    const asked: unknown[] = [];
    const called: unknown[] = [];
    seen.mcp.connect = async described => {
      asked.push(described);
      return {
        tools: [
          {
            name: 'read_file',
            description: 'Read a text file.',
            parameters: { type: 'object', properties: {} },
            handler: async (args: unknown) => {
              called.push(args);
              return { content: 'tea' };
            },
          },
        ],
        instructions: 'The file tools work in /home/me/notes.',
        asks: [],
        approvals: new PageAgentApprovals(),
        close: async () => undefined,
      };
    };
    await mount({ mcpServer: server });
    expect(asked).toEqual([server]);
    await vi.waitFor(() =>
      expect(
        latest().protocol.options.frontendTools.map(
          (tool: { name: string }) => tool.name,
        ),
      ).toEqual(['notes_add', 'read_file']),
    );
    const { protocol } = latest();
    expect(protocol.options.instructions).toBe(
      'You write notes.\n\nThe file tools work in /home/me/notes.',
    );
    expect(
      await protocol.options.frontendTools[1].handler({ path: 'a' }),
    ).toEqual({ content: 'tea' });
    expect(called).toEqual([{ path: 'a' }]);
  });

  it('shows what the MCP server asks with the chat’s tool approvals, and answers with the person', async () => {
    iamStore.setState({ token: 'a-token' });
    const approvals = new PageAgentApprovals();
    seen.mcp.connect = async () => ({
      tools: [],
      asks: [],
      approvals,
      close: async () => undefined,
    });
    await mount({
      mcpServer: {
        url: '/mcp',
        name: 'datalayer-docs',
        toolsets: ['files'],
        tools: [],
      },
    });
    await vi.waitFor(() => expect(latest().pendingApprovals).toEqual([]));
    expect(latest().showToolApprovalBanner).toBe(true);
    let answer!: Promise<boolean>;
    act(() => {
      answer = approvals.ask({
        toolName: 'write_file',
        toolDescription: 'Replace tea.md, a file that already exists.',
        args: { path: 'tea.md' },
        agentId: '',
        requestedAt: '2026-12-23T10:00:00.000Z',
      });
    });
    const [pending] = latest().pendingApprovals;
    expect(pending).toMatchObject({
      toolName: 'write_file',
      args: { path: 'tea.md' },
    });
    act(() => {
      latest().onApproveApproval(pending.id);
    });
    expect(await answer).toBe(true);
    expect(latest().pendingApprovals).toEqual([]);

    let declined!: Promise<boolean>;
    act(() => {
      declined = approvals.ask({
        toolName: 'write_file',
        args: { path: 'tea.md' },
        agentId: '',
        requestedAt: '2026-12-23T10:00:00.000Z',
      });
    });
    act(() => {
      latest().onRejectApproval(latest().pendingApprovals[0].id);
    });
    expect(await declined).toBe(false);
  });

  it('has the host’s MCP server in the footer’s MCP menu: connecting, then connected with its tools', async () => {
    iamStore.setState({ token: 'a-token' });
    const server = {
      url: '/mcp',
      name: 'datalayer-decks',
      toolsets: ['files'],
      tools: ['read_file', 'write_file'],
    };
    let connect!: (connection: unknown) => void;
    seen.mcp.connect = () =>
      new Promise(resolve => {
        connect = resolve;
      });
    await mount({ mcpServer: server });
    // Until it answers: said in the menu, and over the chat.
    expect(latest().launching).toBe(true);
    expect(latest().panelProps.showMcpMenu).toBe(true);
    expect(latest().panelProps.hostMcpServers).toMatchObject([
      { id: 'datalayer-decks', state: 'starting', tools: [] },
    ]);
    const fileTool = (name: string) => ({
      name,
      description: `What ${name} does.`,
      parameters: { type: 'object', properties: {} },
      handler: async () => 'done',
    });
    await act(async () =>
      connect({
        tools: [fileTool('read_file'), fileTool('write_file')],
        asks: ['write_file'],
        approvals: new PageAgentApprovals(),
        close: async () => undefined,
      }),
    );
    const { panelProps, protocol, launching, showToolsMenu } = latest();
    expect(launching).toBe(false);
    expect(panelProps.hostMcpServers).toEqual([
      {
        id: 'datalayer-decks',
        name: 'datalayer-decks',
        url: '/mcp',
        transport: 'http',
        enabled: true,
        isConfig: false,
        isAvailable: true,
        isRunning: true,
        state: 'started',
        tools: [
          {
            name: 'read_file',
            description: 'What read_file does.',
            enabled: true,
          },
          {
            name: 'write_file',
            description: 'What write_file does.',
            enabled: true,
          },
        ],
        asks: ['write_file'],
        approvalLocked: PAGE_AGENT_MCP_APPROVAL,
      },
    ]);
    // Its tools are the agent's, all of them: what is switched off in the
    // menu the chat leaves out of a message
    // (chat/base/__tests__/hostMcpServers.test.tsx).
    expect(
      protocol.options.frontendTools.map((tool: { name: string }) => tool.name),
    ).toEqual(['notes_add', 'read_file', 'write_file']);
    // The Tools menu is for the page's own.
    expect(showToolsMenu).toBe(true);
  });

  it('keeps the chat, and says why in the MCP menu, when the host’s MCP server cannot be reached', async () => {
    iamStore.setState({ token: 'a-token' });
    seen.mcp.connect = async () => {
      throw new Error('403 The MCP server answers this host’s own page only.');
    };
    const { host } = await mount({
      mcpServer: {
        url: '/mcp',
        name: 'datalayer-docs',
        toolsets: [],
        tools: [],
      },
    });
    await vi.waitFor(() =>
      expect(latest().panelProps.hostMcpServers[0].state).toBe('failed'),
    );
    const { panelProps, protocol, launching } = latest();
    expect(panelProps.hostMcpServers[0].reason).toBe(
      "The agent's MCP server (datalayer-docs, at /mcp) could not be reached: 403 The MCP server answers this host’s own page only.",
    );
    expect(panelProps.hostMcpServers[0].tools).toEqual([]);
    expect(launching).toBe(false);
    // The agent is told of no tool it cannot call.
    expect(
      protocol.options.frontendTools.map((tool: { name: string }) => tool.name),
    ).toEqual(['notes_add']);
    expect(protocol.options.instructions).toBe('You write notes.');
    expect(host.querySelector('[data-testid="chat"]')).not.toBeNull();
  });

  it('has no MCP menu on a host that serves no MCP server', async () => {
    iamStore.setState({ token: 'a-token' });
    await mount();
    const { panelProps, showToolsMenu } = latest();
    expect(panelProps.showMcpMenu).toBe(false);
    expect(panelProps.hostMcpServers).toBeUndefined();
    expect(showToolsMenu).toBe(true);
  });

  it('goes with its plugin, as the manager switches it', async () => {
    const { host, reactor } = await mount();
    await act(async () => {
      await reactor.disable('@datalayer/agent-plugin-page-agent');
    });
    expect(host.querySelector('[data-testid="chat"]')).toBeNull();
  });

  it('refuses a page that names no agent', () => {
    expect(() => buildReactorFromPlugins([PageAgentPlugin]).start?.()).toThrow(
      /say which agent/,
    );
  });
});
