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
} from '@datalayer/reactor';
import { ReactorSlot, useReactor } from '@datalayer/reactor/react';

const seen = vi.hoisted(() => ({
  chat: [] as Array<Record<string, any>>,
  signIn: [] as Array<Record<string, any>>,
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
import { PageAgentPlugin } from '..';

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

async function mount(config: Record<string, unknown> = {}) {
  const reactor = buildReactorFromPlugins([
    NotesPlugin,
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
