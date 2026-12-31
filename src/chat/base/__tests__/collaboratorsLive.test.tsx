/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Several people in one session — its opener, the agent's owner who joined
 * it: what one of them posts, and the agent's answer, reach the others'
 * chats live, on the session's ui socket, as the turn ends (`meta` ops
 * `{said, by}`). Each person's message is drawn with its author, the emoji
 * they chose leading it. The viewer's own turns came on their run and are
 * not drawn twice; nor is a message the thread drew already.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ThemeProvider } from '@primer/react';
import { iamStore } from '@datalayer/core/lib/state';
import { ChatBase } from '../ChatBase';

// The setup's stand-in lacks what the chat's notebook parts import.
vi.mock('@jupyter/ydoc', async importOriginal => await importOriginal());
// The setup's jupyter-react stand-in has no notebook tool definitions.
vi.mock('../../../tools/adapters/agent-runtimes/notebookHooks', () => ({
  useNotebookTools: () => [],
}));

// jsdom does not scroll.
Element.prototype.scrollTo = () => {};

const SERVER = 'http://127.0.0.1:1';
const SCOPE = 'msg_shared';

/** The session's ui socket: welcomes the hello, then sends what a test says. */
class SessionSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  /** The session's ui socket, the last opened. */
  static last: SessionSocket | null = null;
  readyState = 0;
  seq = 0;
  hellos: Array<Record<string, unknown>> = [];
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number; reason: string }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  constructor(readonly url: string) {
    if (new URL(url).pathname === '/api/v1/agents/ui') {
      SessionSocket.last = this;
    }
    setTimeout(() => {
      this.readyState = 1;
      this.onopen?.({});
    }, 0);
  }
  send(data: string): void {
    const frame = JSON.parse(data);
    if (frame.t === 'hello') {
      this.hellos.push(frame);
      this.down({ t: 'welcome', v: 1, scope: frame.scope, seq: 0 });
    }
  }
  down(frame: Record<string, unknown>): void {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }
  /** A message a turn added, as the runtime tells it. */
  said(id: string, message: Record<string, unknown>, by: string): void {
    this.seq += 1;
    this.down({
      t: 'op',
      seq: this.seq,
      op: {
        v: 1,
        op: 'meta',
        scope: SCOPE,
        id,
        body: { said: { id, ...message }, by },
      },
    });
  }
  /** Who is in the session now, as the runtime tells it. */
  presence(people: Array<Record<string, unknown>>): void {
    this.seq += 1;
    this.down({
      t: 'op',
      seq: this.seq,
      op: {
        v: 1,
        op: 'meta',
        scope: SCOPE,
        id: 'presence',
        body: { presence: people },
      },
    });
  }
  close(): void {
    this.readyState = 3;
  }
  addEventListener(): void {}
  removeEventListener(): void {}
}

const ADA = {
  kind: 'person',
  uid: 'ada',
  name: 'Ada Lovelace',
  handle: 'ada',
  emoji: '🦊',
};

const realFetch = globalThis.fetch;
const realSocket = globalThis.WebSocket;
beforeEach(() => {
  SessionSocket.last = null;
  globalThis.WebSocket = SessionSocket as unknown as typeof WebSocket;
  globalThis.fetch = (async () =>
    new Response('{}', { status: 404 })) as typeof fetch;
  // Bob, the session's opener, is the viewer.
  iamStore.setState({
    user: {
      id: 'bob',
      uid: 'bob',
      handle: 'bob',
      displayName: 'Bob Smith',
      emoji: '🐢',
    } as never,
  });
});
afterEach(() => {
  globalThis.fetch = realFetch;
  globalThis.WebSocket = realSocket;
  iamStore.setState({ user: undefined });
  document.body.innerHTML = '';
});

async function settle(): Promise<void> {
  for (let i = 0; i < 10; i++) {
    await act(async () => {
      await new Promise(resolve => setTimeout(resolve, 10));
    });
  }
}

async function mount(onSessionChange?: (change: string) => void) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(
      <ThemeProvider>
        <ChatBase
          protocol={{
            type: 'ag-ui',
            endpoint: `${SERVER}/api/v1/agents/agents/shared/ag-ui/`,
            agentId: 'shared',
            authToken: 'tok',
            uiSocket: `${SERVER.replace(/^http/, 'ws')}/api/v1/agents/ui`,
          }}
          useStore={false}
          onSessionChange={onSessionChange}
          thread={{
            id: SCOPE,
            messages: [
              {
                id: 'u1',
                role: 'user',
                content: 'Is the invoice paid?',
                createdAt: new Date(),
              },
              {
                id: 'a1',
                role: 'assistant',
                content: 'Not yet.',
                createdAt: new Date(),
              },
            ],
          }}
        />
      </ThemeProvider>,
    );
  });
  await settle();
  return { container, unmount: () => act(async () => root.unmount()) };
}

describe('a collaborator’s message in a shared session', () => {
  it('reaches the chat live, led by its author’s emoji, with the agent’s answer', async () => {
    const chat = await mount();
    const socket = SessionSocket.last;
    expect(socket?.hellos.map(hello => hello.scope)).toEqual([SCOPE]);
    await act(async () => {
      socket?.said(
        'u2',
        { role: 'user', content: 'Ada joins in', author: ADA },
        'ada',
      );
      socket?.said(
        'a2',
        { role: 'assistant', content: 'Hello Ada, it is paid now.' },
        'ada',
      );
    });
    await settle();
    const text = chat.container.textContent ?? '';
    expect(text).toContain('Ada joins in');
    expect(text).toContain('Hello Ada, it is paid now.');
    expect(text.indexOf('Ada joins in')).toBeLessThan(
      text.indexOf('Hello Ada, it is paid now.'),
    );
    const face = chat.container.querySelector(
      '[data-message-author-avatar="ada"]',
    );
    expect(face?.getAttribute('data-message-author-emoji')).toBe('🦊');
    expect(face?.textContent).toBe('🦊');
    await chat.unmount();
  });

  it('draws neither the viewer’s own turn again nor a message drawn already', async () => {
    const chat = await mount();
    const socket = SessionSocket.last;
    expect(socket?.hellos).toHaveLength(1);
    await act(async () => {
      // Bob's own turn: his run brought it.
      socket?.said(
        'u9',
        {
          role: 'user',
          content: 'Echo of my own',
          author: { ...ADA, uid: 'bob', name: 'Bob Smith', emoji: '🐢' },
        },
        'bob',
      );
      socket?.said('a9', { role: 'assistant', content: 'Answer to me' }, 'bob');
      // What the thread drew already, told again by the hub's replay.
      socket?.said('a1', { role: 'assistant', content: 'Not yet.' }, 'carol');
    });
    await settle();
    const text = chat.container.textContent ?? '';
    expect(text).not.toContain('Echo of my own');
    expect(text).not.toContain('Answer to me');
    expect(text.split('Not yet.').length - 1).toBe(1);
    await chat.unmount();
  });

  it('says who is in the session now, and from where, when anybody else is', async () => {
    const chat = await mount();
    const socket = SessionSocket.last;
    // The page says it is the web: what the others see it connected from.
    expect(new URL(socket?.url ?? '').searchParams.get('channel')).toBe('web');
    const present = (uid: string, role: string, channels: string[]) => ({
      uid,
      name: uid,
      handle: uid,
      emoji: '',
      role,
      channels,
      places: [],
      since: new Date().toISOString(),
      last_seen: new Date().toISOString(),
      connections: 1,
    });
    // Bob alone: nothing to show.
    await act(async () => {
      socket?.presence([present('bob', 'collaborator', ['web'])]);
    });
    await settle();
    expect(chat.container.querySelector('[data-session-presence]')).toBeNull();
    await act(async () => {
      socket?.presence([
        present('ada', 'owner', ['cli']),
        present('bob', 'collaborator', ['web']),
      ]);
    });
    await settle();
    const strip = chat.container.querySelector('[data-session-presence]');
    expect(strip?.getAttribute('data-session-presence')).toBe('2');
    const ada = chat.container.querySelector('[data-present="ada"]');
    expect(ada?.getAttribute('data-present-role')).toBe('owner');
    expect(ada?.getAttribute('data-present-channels')).toBe('cli');
    expect(ada?.getAttribute('title')).toContain('@ada · Owner · Terminal');
    // No emoji on Ada's profile: a person's default one.
    expect(
      ada
        ?.querySelector('[data-message-author-emoji]')
        ?.getAttribute('data-message-author-emoji'),
    ).toBe('👤');
    expect(
      chat.container
        .querySelector('[data-present="bob"]')
        ?.getAttribute('title'),
    ).toContain('(you)');
    expect(strip?.textContent).toContain('2 here');
    // A presence is no message.
    expect(chat.container.textContent).not.toContain('presence');
    await chat.unmount();
  });

  it('says what changed in the session once, and nothing for a presence told again', async () => {
    const changes: string[] = [];
    const chat = await mount(change => changes.push(change));
    const socket = SessionSocket.last;
    const present = (uid: string, lastSeen: string) => ({
      uid,
      name: uid,
      handle: uid,
      emoji: '',
      role: 'collaborator',
      channels: ['web'],
      places: [],
      since: '2026-01-01T00:00:00Z',
      last_seen: lastSeen,
      connections: 1,
    });
    // The first presence is what the session is, not a change of it.
    await act(async () => {
      socket?.presence([present('bob', 'a')]);
    });
    expect(changes).toEqual([]);
    // Told again, with only when Bob was last heard moved: no change.
    await act(async () => {
      socket?.presence([present('bob', 'b')]);
      socket?.presence([present('bob', 'c')]);
    });
    expect(changes).toEqual([]);
    await act(async () => {
      socket?.presence([present('ada', 'c'), present('bob', 'c')]);
    });
    expect(changes).toEqual(['members']);
    // What another member posted: a message sent to somebody moved on.
    await act(async () => {
      socket?.said(
        'u2',
        { role: 'user', content: 'Ada joins in', author: ADA },
        'ada',
      );
    });
    expect(changes).toEqual(['members', 'requests']);
    await chat.unmount();
  });
});
