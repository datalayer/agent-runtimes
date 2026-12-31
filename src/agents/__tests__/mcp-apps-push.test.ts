/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An app is told, it does not ask again: the reads the host makes for the
 * apps it draws, counted. Fake changes, a relay that counts what it is
 * asked, and the clock in hand.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  createAppPusher,
  PUSH_WINDOW_MS,
  TEAM_APP_RULES,
  type DrawnApp,
} from '../plugins/mcp-apps/push';
import { RelayRefusal, type McpAppRelay } from '../plugins/mcp-apps/relay';
import type { McpAppData } from '../plugins/mcp-apps/McpAppFrame';
import {
  createSessionChangeChannel,
  presenceSignatureOf,
  sessionChangesOfRoute,
  sessionChangesOfTool,
} from '../../chat/base/sessionChanges';

const SESSION = '01AGENT:01SESSION';

type Asked = { name: string; args: Record<string, unknown> | undefined };

/** A relay that counts, and answers what the test says next. */
function countedRelay(answer: () => unknown = () => ({ members: [] })) {
  const asked: Asked[] = [];
  const relay: McpAppRelay = {
    serverId: 'datalayer',
    callTool: vi.fn(async (name, args) => {
      asked.push({ name, args });
      const said = answer();
      if (said instanceof Error) {
        throw said;
      }
      return said as never;
    }),
    readResource: vi.fn(),
    readPage: vi.fn(),
  };
  return { relay, asked };
}

const result = (data: unknown, isError = false) => ({
  content: [{ type: 'text', text: JSON.stringify(data) }],
  structuredContent: data,
  isError,
});

const membersApp = (members: unknown[] = []): McpAppData => ({
  serverId: 'datalayer',
  resourceUri: 'ui://team/members.html',
  toolName: 'team_members',
  toolInput: { session: SESSION },
  result: result({ session: SESSION, members }),
});

const boardApp = (): McpAppData => ({
  serverId: 'datalayer',
  resourceUri: 'ui://team/board.html',
  toolName: 'team_board_add',
  toolInput: { session: SESSION, title: 'Write the report' },
  result: result({ item_id: 'i1', seq: 1, state: 'ready' }),
});

const chainApp = (): McpAppData => ({
  serverId: 'datalayer',
  resourceUri: 'ui://team/chain.html',
  toolName: 'team_ask',
  toolInput: { session: SESSION, to: '@researcher', text: 'Find it' },
  result: result({ request_id: 'r1', state: 'delivered' }),
});

function drawnOf(app: McpAppData, relay: McpAppRelay, visible = true) {
  const sent: unknown[] = [];
  const drawn: DrawnApp = {
    app,
    relay,
    visible,
    send: said => {
      sent.push(said);
    },
  };
  return { drawn, sent };
}

/** The window closes, and what was asked is answered. */
const settle = async (ms = PUSH_WINDOW_MS): Promise<void> => {
  await vi.advanceTimersByTimeAsync(ms);
};

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('what an event changes of a session', () => {
  it('names a team tool’s change, with or without its server before it', () => {
    expect(sessionChangesOfTool('team_status')).toEqual(['members']);
    expect(sessionChangesOfTool('datalayer__team_ask')).toEqual(['requests']);
    expect(sessionChangesOfTool('datalayer-team_board_take')).toEqual([
      'board',
    ]);
    expect(sessionChangesOfTool('datalayer.team_board_finish')).toEqual([
      'board',
    ]);
  });

  it('says nothing for a read, and nothing for another tool', () => {
    expect(sessionChangesOfTool('team_board_list')).toEqual([]);
    expect(sessionChangesOfTool('team_members')).toEqual([]);
    expect(sessionChangesOfTool('team_read')).toEqual([]);
    expect(sessionChangesOfTool('team_request_status')).toEqual([]);
    expect(sessionChangesOfTool('web_search')).toEqual([]);
    expect(sessionChangesOfTool('steam_ask')).toEqual([]);
  });

  it('reads the ui socket’s ops', () => {
    expect(
      sessionChangesOfRoute({ to: 'presence', people: [], away: [] }),
    ).toEqual(['members']);
    expect(
      sessionChangesOfRoute({ to: 'working', change: { done: 'x' } }),
    ).toEqual(['members', 'requests']);
    expect(sessionChangesOfRoute({ to: 'window', data: {} })).toEqual([]);
  });

  it('takes a presence told again, with only its heartbeat moved, for no change', () => {
    const person = (lastSeen: string, channels = ['web']) =>
      ({
        uid: 'u1',
        name: 'Ada',
        handle: null,
        emoji: '',
        role: 'owner',
        channels,
        places: [],
        since: '2026-01-01T00:00:00Z',
        lastSeen,
        connections: 1,
      }) as never;
    expect(presenceSignatureOf([person('a')], [])).toBe(
      presenceSignatureOf([person('b')], []),
    );
    expect(presenceSignatureOf([person('a')], [])).not.toBe(
      presenceSignatureOf([person('a', ['web', 'cli'])], []),
    );
    expect(presenceSignatureOf([person('a')], [])).not.toBe(
      presenceSignatureOf([], [person('a')]),
    );
  });

  it('hands a change to who listens, and to nobody after', () => {
    const channel = createSessionChangeChannel();
    const heard: string[] = [];
    const stop = channel.subscribe(change => heard.push(change));
    channel.publish('board');
    stop();
    channel.publish('members');
    expect(heard).toEqual(['board']);
  });
});

describe('the reads the host makes for the apps it draws', () => {
  it('asks nothing, and holds no timer, when nothing changed', async () => {
    const { relay, asked } = countedRelay();
    const pusher = createAppPusher();
    pusher.drawn(drawnOf(membersApp(), relay).drawn);
    await settle(60_000);
    expect(asked).toEqual([]);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('makes one read for a change and hands the app its new result', async () => {
    const next = result({ session: SESSION, members: [{ name: 'Ada' }] });
    const { relay, asked } = countedRelay(() => next);
    const pusher = createAppPusher();
    const { drawn, sent } = drawnOf(membersApp(), relay);
    pusher.drawn(drawn);
    pusher.changed('members');
    expect(asked).toEqual([]);
    await settle();
    expect(asked).toEqual([
      { name: 'team_members', args: { session: SESSION } },
    ]);
    expect(sent).toEqual([next]);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('makes one read for the changes that come together', async () => {
    const { relay, asked } = countedRelay(() =>
      result({ session: SESSION, members: [{ name: 'Ada' }] }),
    );
    const pusher = createAppPusher();
    pusher.drawn(drawnOf(membersApp(), relay).drawn);
    for (let i = 0; i < 25; i += 1) {
      pusher.changed('members');
      pusher.changed('requests');
    }
    expect(vi.getTimerCount()).toBe(1);
    await settle();
    expect(asked).toHaveLength(1);
  });

  it('hands nothing when the read says what the app shows already', async () => {
    const { relay, asked } = countedRelay(() =>
      result({ session: SESSION, members: [] }),
    );
    const pusher = createAppPusher();
    const { drawn, sent } = drawnOf(membersApp(), relay);
    pusher.drawn(drawn);
    pusher.changed('members');
    await settle();
    expect(asked).toHaveLength(1);
    expect(sent).toEqual([]);
  });

  it('reads only the apps that show what changed', async () => {
    const { relay, asked } = countedRelay(() => result({ items: [] }));
    const pusher = createAppPusher();
    pusher.drawn(drawnOf(membersApp(), relay).drawn);
    pusher.drawn(drawnOf(boardApp(), relay).drawn);
    pusher.drawn(drawnOf(chainApp(), relay).drawn);
    pusher.changed('board');
    await settle();
    expect(asked).toEqual([
      { name: 'team_board_list', args: { session: SESSION } },
    ]);
  });

  it('never calls again the tool an app was opened by when that tool acts', async () => {
    const { relay, asked } = countedRelay(() =>
      result({ request_id: 'r1', state: 'answered', answer: 'Here.' }),
    );
    const pusher = createAppPusher();
    const { drawn, sent } = drawnOf(chainApp(), relay);
    pusher.drawn(drawn);
    pusher.changed('requests');
    await settle();
    expect(asked).toEqual([
      {
        name: 'team_request_status',
        args: { session: SESSION, request_id: 'r1' },
      },
    ]);
    expect(sent).toHaveLength(1);
    for (const rule of Object.values(TEAM_APP_RULES)) {
      const read = rule.read(chainApp());
      expect([
        'team_members',
        'team_request_status',
        'team_board_list',
      ]).toContain(read?.name);
    }
  });

  it('shares one request between two apps drawn from the same call', async () => {
    const next = result({ session: SESSION, members: [{ name: 'Ada' }] });
    const { relay, asked } = countedRelay(() => next);
    const pusher = createAppPusher();
    const one = drawnOf(membersApp(), relay);
    const two = drawnOf(membersApp(), relay);
    pusher.drawn(one.drawn);
    pusher.drawn(two.drawn);
    pusher.changed('members');
    await settle();
    expect(asked).toHaveLength(1);
    expect(one.sent).toEqual([next]);
    expect(two.sent).toEqual([next]);
  });

  it('asks nothing for an app that is no longer drawn', async () => {
    const { relay, asked } = countedRelay();
    const pusher = createAppPusher();
    const handle = pusher.drawn(drawnOf(membersApp(), relay).drawn);
    pusher.changed('members');
    handle.remove();
    expect(vi.getTimerCount()).toBe(0);
    pusher.changed('members');
    await settle();
    expect(asked).toEqual([]);
  });

  it('asks nothing for an app that is not seen, and once when it is seen again', async () => {
    const next = result({ session: SESSION, members: [{ name: 'Ada' }] });
    const { relay, asked } = countedRelay(() => next);
    const pusher = createAppPusher();
    const { drawn, sent } = drawnOf(membersApp(), relay, false);
    const handle = pusher.drawn(drawn);
    pusher.changed('members');
    pusher.changed('members');
    pusher.changed('members');
    await settle(60_000);
    expect(asked).toEqual([]);
    expect(vi.getTimerCount()).toBe(0);
    handle.setVisible(true);
    await settle();
    expect(asked).toHaveLength(1);
    expect(sent).toEqual([next]);
    // Seen, with nothing changed since: nothing more.
    handle.setVisible(false);
    handle.setVisible(true);
    await settle();
    expect(asked).toHaveLength(1);
  });

  it('asks nothing when an unseen app is seen with nothing changed', async () => {
    const { relay, asked } = countedRelay();
    const pusher = createAppPusher();
    const handle = pusher.drawn(drawnOf(membersApp(), relay, false).drawn);
    handle.setVisible(true);
    await settle();
    expect(asked).toEqual([]);
  });

  it('makes one more read, not several, for changes during a read in flight', async () => {
    let release: ((value: unknown) => void) | undefined;
    const asked: string[] = [];
    const relay: McpAppRelay = {
      serverId: 'datalayer',
      callTool: vi.fn((name: string) => {
        asked.push(name);
        return new Promise(resolve => {
          release = resolve;
        }) as never;
      }),
      readResource: vi.fn(),
      readPage: vi.fn(),
    };
    const pusher = createAppPusher();
    const { drawn, sent } = drawnOf(membersApp(), relay);
    pusher.drawn(drawn);
    pusher.changed('members');
    await settle();
    expect(asked).toHaveLength(1);
    for (let i = 0; i < 10; i += 1) {
      pusher.changed('members');
      await settle();
    }
    // Still the one in flight.
    expect(asked).toHaveLength(1);
    release?.(result({ session: SESSION, members: [{ name: 'Ada' }] }));
    await settle();
    expect(asked).toHaveLength(2);
    release?.(result({ session: SESSION, members: [{ name: 'Grace' }] }));
    await settle();
    expect(asked).toHaveLength(2);
    expect(sent).toHaveLength(2);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('does not ask a tool again once the runtime refused it, until another conversation', async () => {
    const { relay, asked } = countedRelay(() =>
      result('This call needs your approval, which was declined.', true),
    );
    const pusher = createAppPusher();
    const { drawn, sent } = drawnOf(membersApp(), relay);
    pusher.drawn(drawn);
    for (let i = 0; i < 5; i += 1) {
      pusher.changed('members');
      await settle();
    }
    expect(asked).toHaveLength(1);
    expect(sent).toEqual([]);
    expect(vi.getTimerCount()).toBe(0);
    pusher.forget();
    pusher.changed('members');
    await settle();
    expect(asked).toHaveLength(2);
  });

  it('keeps a refusal by its status, and asks again after a request that did not arrive', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    let said: Error = new Error('Failed to fetch');
    const { relay, asked } = countedRelay(() => said);
    const pusher = createAppPusher();
    pusher.drawn(drawnOf(membersApp(), relay).drawn);
    pusher.changed('members');
    await settle();
    // Not asked again by itself: no retry, no timer.
    await settle(60_000);
    expect(asked).toHaveLength(1);
    expect(vi.getTimerCount()).toBe(0);
    said = new RelayRefusal(403, 'The agent’s rules do not know the server.');
    pusher.changed('members');
    await settle();
    expect(asked).toHaveLength(2);
    pusher.changed('members');
    await settle();
    expect(asked).toHaveLength(2);
  });

  it('holds nothing for an app of a page it has no rule for', async () => {
    const { relay, asked } = countedRelay();
    const pusher = createAppPusher();
    pusher.drawn(
      drawnOf({ ...membersApp(), resourceUri: 'ui://clock/app.html' }, relay)
        .drawn,
    );
    pusher.changed('members');
    await settle();
    expect(asked).toEqual([]);
    expect(vi.getTimerCount()).toBe(0);
  });
});
