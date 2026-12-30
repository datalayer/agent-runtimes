/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who is in a session now, and from where: as the runtime says it (its
 * presence routes, and a `meta` op of id `presence` on the session's ui
 * socket), and as the web says it.
 */

import { describe, expect, it } from 'vitest';
import { emptyUiModel, type UiOp } from '@datalayer/reactor/ui';
import {
  agentPresenceOf,
  connectedSaid,
  DEFAULT_EMOJI,
  emojiOf,
  presentPersonSaid,
  presentSinceSaid,
  sessionPresenceOf,
  uiSocketWithChannel,
} from '../sessionPresence';
import { presenceOf, routeUiOp } from '../../chat/base/uiOps';

const SINCE = '2027-01-01T00:00:00+00:00';
const AT = Date.parse(SINCE) + 12 * 60 * 1000;

const ADA = {
  uid: 'ada',
  name: 'Ada',
  handle: 'ada',
  emoji: '🦊',
  role: 'owner',
  channels: ['cli', 'web'],
  places: [],
  since: SINCE,
  last_seen: SINCE,
  connections: 2,
};
const ANN = {
  uid: 'channel:1f',
  name: 'Ann',
  handle: null,
  emoji: '',
  role: 'collaborator',
  channels: ['slack'],
  places: ['Slack channel #general'],
  since: SINCE,
  last_seen: SINCE,
  connections: 1,
};

describe('a session presence', () => {
  it('reads the runtime answer, each person with their role and channels', () => {
    const said = sessionPresenceOf({
      address: '01A:01S',
      held: true,
      connected: 2,
      people: [ADA, ANN, { name: 'no uid' }],
    });
    expect(said.held).toBe(true);
    expect(said.connected).toBe(2);
    expect(said.people.map(p => [p.uid, p.role, p.channels])).toEqual([
      ['ada', 'owner', ['cli', 'web']],
      ['channel:1f', 'collaborator', ['slack']],
    ]);
    expect(said.people[0].lastSeen).toBe(SINCE);
    expect(sessionPresenceOf(null)).toEqual({
      address: '',
      held: false,
      connected: 0,
      people: [],
      away: [],
    });
  });

  it('reads the attached agents that are away, apart from who is here', () => {
    const codex = {
      uid: 'codex-1',
      name: 'Codex',
      handle: null,
      emoji: '',
      role: 'collaborator',
      kind: 'agent',
      client: 'codex',
      sponsor: { uid: 'bob', name: 'Bob' },
      last_seen: SINCE,
      away: true,
    };
    const said = sessionPresenceOf({
      held: true,
      people: [ADA],
      away: [codex, { name: 'no uid' }],
    });
    expect(said.connected).toBe(1);
    expect(said.away.map(a => [a.uid, a.kind, a.client, a.lastSeen])).toEqual([
      ['codex-1', 'agent', 'codex', SINCE],
    ]);
    // The same two lists on the socket: the last one told is the truth.
    const op: UiOp = {
      v: 1,
      op: 'meta',
      scope: 'S1',
      id: 'presence',
      body: { presence: [ADA], away: [codex] },
    } as UiOp;
    const { routed } = routeUiOp(op, emptyUiModel(), new Set());
    expect(routed).toMatchObject({ to: 'presence' });
    expect(
      routed.to === 'presence' ? routed.away.map(a => a.uid) : null,
    ).toEqual(['codex-1']);
    const none = routeUiOp(
      { ...op, body: { presence: [ADA] } } as UiOp,
      emptyUiModel(),
      new Set(),
    ).routed;
    expect(none.to === 'presence' ? none.away : null).toEqual([]);
  });

  it('reads every session of an agent, leaving out those nobody is in', () => {
    expect(
      Object.keys(
        agentPresenceOf({
          sessions: { S1: { people: [ADA] }, S2: { people: [] } },
        }),
      ),
    ).toEqual(['S1']);
    expect(agentPresenceOf({})).toEqual({});
  });

  it("leads with the profile's emoji, else one per principal kind", () => {
    expect(emojiOf('user', '🦊')).toBe('🦊');
    expect(emojiOf('user', '')).toBe('👤');
    expect(emojiOf('team', undefined)).toBe('👥');
    expect(emojiOf('organization', null)).toBe('🏢');
    expect(emojiOf('team', '💶')).toBe('💶');
    expect(DEFAULT_EMOJI).toEqual({
      user: '👤',
      team: '👥',
      organization: '🏢',
    });
  });

  it('says who, their role, their channels and since when', () => {
    const [ada, ann] = sessionPresenceOf({ people: [ADA, ANN] }).people;
    expect(presentPersonSaid(ada, AT)).toBe(
      '@ada · Owner · Terminal, Web · since 12m',
    );
    expect(presentPersonSaid(ann, AT)).toBe(
      'Ann (Slack channel #general) · Collaborator · Slack · since 12m',
    );
    expect(presentSinceSaid(SINCE, Date.parse(SINCE) + 5000)).toBe('now');
    expect(presentSinceSaid('never')).toBe('');
    expect(connectedSaid(1)).toBe('1 connected');
    expect(connectedSaid(3)).toBe('3 connected');
  });

  it('the page says it is the web on the socket, once', () => {
    expect(uiSocketWithChannel('wss://rt/api/v1/agents/ui')).toBe(
      'wss://rt/api/v1/agents/ui?channel=web',
    );
    expect(uiSocketWithChannel('ws://rt/ui?x=1', 'vscode')).toBe(
      'ws://rt/ui?x=1&channel=vscode',
    );
    expect(uiSocketWithChannel('ws://rt/ui?channel=cli')).toBe(
      'ws://rt/ui?channel=cli',
    );
  });

  it('a presence op goes to the page presence, never to a message', () => {
    const op: UiOp = {
      v: 1,
      op: 'meta',
      scope: 'S1',
      id: 'presence',
      body: { presence: [ADA] },
    } as UiOp;
    expect(presenceOf(op)?.map(p => p.uid)).toEqual(['ada']);
    const { routed } = routeUiOp(op, emptyUiModel(), new Set());
    expect(routed.to).toBe('presence');
    const author: UiOp = {
      v: 1,
      op: 'meta',
      scope: 'S1',
      id: 'm1',
      body: { author: 'Researcher' },
    } as UiOp;
    expect(presenceOf(author)).toBeNull();
    expect(routeUiOp(author, emptyUiModel(), new Set()).routed.to).toBe(
      'messages',
    );
  });
});
