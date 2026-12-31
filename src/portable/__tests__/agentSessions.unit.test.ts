/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's sessions over the Session API, under the agent's ULID
 * (`portable/sessions`): the addresses, the routes each verb calls with
 * the token, what the runtime answers read as sessions and exports, a
 * refusal said in the runtime's sentence, and the platform's ended
 * sessions through ai-agents.
 */

import { describe, expect, it, vi } from 'vitest';
import {
  addressOf,
  agentSessionInfoOf,
  agentSessionsClient,
  conversationExportOf,
  DETACH_NONE,
  endedSessionOf,
  endedSessionsClient,
  isAddress,
  parseAddress,
  RuntimeRefusal,
  sessionIsWritable,
  sessionSharedLevelOf,
  sessionsPathOf,
} from '../sessions';
import { messagesOfExport } from '../thread';

const AGENT = '01M8TC4K0Q6V0Z3S7F6YQ4W1AH';
const SESSION = '01M8TD0Z8QW5R2N7K4P1V9B3HM';
const FORKED = '01M8TD0Z8QW5R2N7K4P1V9B3HN';

const ROW = {
  address: `${AGENT}:${SESSION}`,
  agent_uid: AGENT,
  session_uid: SESSION,
  locality: 'cloud',
  scope: '01jq',
  name: 'Tea',
  state: 'open',
  mode: 'team',
  turns: 2,
  usage: { requests: 2, input_tokens: 40 },
  opened_at: '2026-12-02T10:00:00Z',
  last_activity_at: '2026-12-02T10:04:12Z',
  agent_spec_id: 'assistant',
  forked_from: null,
  held: true,
  turn: 'idle',
};

const EXPORT = {
  address: `${AGENT}:${SESSION}`,
  agent_uid: AGENT,
  session_uid: SESSION,
  details: { scope: '01jq', name: 'Tea', state: 'paused' },
  revision: '0193',
  messages: [
    {
      kind: 'request',
      parts: [
        { part_kind: 'system-prompt', content: 'Be brief.' },
        {
          part_kind: 'user-prompt',
          content: 'Tea?',
          timestamp: '2026-12-02T10:00:00Z',
        },
      ],
    },
    {
      kind: 'response',
      parts: [
        { part_kind: 'tool-call', tool_name: 'kettle', args: {} },
        { part_kind: 'text', content: 'Earl Grey, hot.' },
      ],
      timestamp: '2026-12-02T10:00:03Z',
    },
  ],
  usage: { requests: 1 },
};

type Asked = { method: string; url: string; body?: unknown; auth?: string };

/** A fake runtime: every call recorded, answered from `answers` by path suffix, else `{}`. */
function fakeFetch(
  answers: Record<string, unknown | ((asked: Asked) => Response)>,
) {
  const asked: Asked[] = [];
  const fetcher = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const entry: Asked = {
        method: init?.method ?? 'GET',
        url,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
        auth: (init?.headers as Record<string, string> | undefined)
          ?.Authorization,
      };
      asked.push(entry);
      const path = new URL(url).pathname + new URL(url).search;
      for (const [suffix, answer] of Object.entries(answers)) {
        if (path.endsWith(suffix)) {
          return typeof answer === 'function'
            ? (answer as (asked: Asked) => Response)(entry)
            : new Response(JSON.stringify(answer), { status: 200 });
        }
      }
      return new Response('{}', { status: 200 });
    },
  );
  return { asked, fetcher: fetcher as unknown as typeof fetch };
}

describe('a session address', () => {
  it('is the agent’s ULID and the session’s, uppercased, or a sentence', () => {
    expect(addressOf(AGENT.toLowerCase(), SESSION)).toBe(`${AGENT}:${SESSION}`);
    expect(parseAddress(`${AGENT.toLowerCase()}:${SESSION}`)).toEqual({
      agentUid: AGENT,
      sessionUid: SESSION,
    });
    expect(isAddress(`${AGENT}:${SESSION}`)).toBe(true);
    expect(isAddress('s-1')).toBe(false);
    expect(() => parseAddress('s-1')).toThrow(
      'A session address is <AGENT_ULID>:<SESSION_ULID>, not "s-1".',
    );
    expect(() => addressOf('nope', SESSION)).toThrow(
      /26 characters of Crockford's base32, not "nope"/,
    );
    expect(sessionsPathOf(AGENT)).toBe(`/api/v1/agents/${AGENT}/sessions`);
  });
});

describe('what the runtime answers', () => {
  it('is read as a session, its address made when unsaid, its state checked', () => {
    expect(agentSessionInfoOf(ROW)).toEqual({
      address: `${AGENT}:${SESSION}`,
      agentUid: AGENT,
      sessionUid: SESSION,
      locality: 'cloud',
      scope: '01jq',
      name: 'Tea',
      state: 'open',
      mode: 'team',
      turns: 2,
      usage: { requests: 2, input_tokens: 40 },
      openedAt: '2026-12-02T10:00:00Z',
      lastActivityAt: '2026-12-02T10:04:12Z',
      agentSpecId: 'assistant',
      forkedFrom: null,
      held: true,
      turn: 'idle',
    });
    expect(agentSessionInfoOf({ ...ROW, address: undefined }).address).toBe(
      `${AGENT}:${SESSION}`,
    );
    // Its mode as the runtime says it; a sentence for none, and for one that is none.
    expect(() => agentSessionInfoOf({ ...ROW, mode: undefined })).toThrow(
      'A session says its mode (team or session); this one says none.',
    );
    expect(agentSessionInfoOf({ ...ROW, mode: 'session' }).mode).toBe(
      'session',
    );
    expect(() => agentSessionInfoOf({ ...ROW, mode: 'both' })).toThrow(
      /A session's mode is one of team, session, not "both"/,
    );
    expect(() => agentSessionInfoOf({ ...ROW, state: 'ended' })).toThrow(
      /There is no session state "ended".*one of open, paused/,
    );
    expect(() => agentSessionInfoOf({ name: 'x' })).toThrow(
      /without its agent_uid and session_uid/,
    );
  });

  it('is read as an export, and drawn as what was said and answered', () => {
    expect(conversationExportOf(EXPORT)).toEqual(EXPORT);
    expect(() => conversationExportOf({ address: 'a' })).toThrow(
      /has no messages/,
    );
    expect(
      messagesOfExport(EXPORT.messages).map(m => [m.role, m.content]),
    ).toEqual([
      ['user', 'Tea?'],
      ['assistant', 'Earl Grey, hot.'],
    ]);
    expect(messagesOfExport(null)).toEqual([]);
  });

  it('keeps who wrote each person’s message of an export, by uid, and none for one kept before authors', () => {
    const ada = {
      kind: 'person',
      uid: '01ADA',
      name: 'Ada',
      handle: 'ada',
      emoji: '🦊',
    };
    const bob = { kind: 'person', uid: '01BOB', name: 'Bob', handle: null };
    const asked = (content: string, metadata?: unknown) => ({
      kind: 'request',
      parts: [{ part_kind: 'user-prompt', content }],
      ...(metadata === undefined ? {} : { metadata }),
    });
    const said = messagesOfExport([
      asked('Tea?', { author: bob }),
      {
        kind: 'response',
        parts: [{ part_kind: 'text', content: 'Earl Grey.' }],
        metadata: { author: ada },
      },
      asked('Milk?', { id: 'u2', author: ada }),
      asked('Sugar?'),
      asked('Lemon?', { author: { uid: '01X' } }),
    ]);
    expect(said.map(m => [m.role, m.author?.uid ?? m.author])).toEqual([
      ['user', '01BOB'],
      ['assistant', undefined],
      ['user', '01ADA'],
      ['user', null],
      ['user', null],
    ]);
    expect(said[2].author).toEqual(ada);
  });
});

describe('an agent’s sessions client', () => {
  const client = (fetcher: typeof fetch) =>
    agentSessionsClient({
      baseUrl: 'https://r/agent-runtimes/rt/',
      agentUid: AGENT,
      getAccessToken: () => 'tok',
      fetch: fetcher,
    });

  it('lists, describes, renames, forks, exports, imports and deletes under the agent’s ULID, with the token', async () => {
    const { asked, fetcher } = fakeFetch({
      [`/sessions?state=open&limit=20`]: { sessions: [ROW] },
      [`/sessions/${SESSION}`]: (entry: Asked) =>
        new Response(
          JSON.stringify(
            entry.method === 'DELETE'
              ? EXPORT
              : { ...ROW, name: entry.body?.name ?? ROW.name },
          ),
        ),
      [`/sessions/${SESSION}/fork`]: {
        ...ROW,
        session_uid: FORKED,
        address: `${AGENT}:${FORKED}`,
        forked_from: SESSION,
        name: 'Tea (2)',
      },
      [`/sessions/${SESSION}/conversation`]: EXPORT,
      [`/sessions/${FORKED}/conversation?replace=true`]: {
        ...ROW,
        session_uid: FORKED,
        address: `${AGENT}:${FORKED}`,
      },
    });
    const sessions = client(fetcher);
    expect(sessions.agentUid).toBe(AGENT);
    expect(sessions.addressOf(SESSION)).toBe(`${AGENT}:${SESSION}`);

    expect(await sessions.list({ state: 'open', limit: 20 })).toHaveLength(1);
    expect(await sessions.info(SESSION)).toMatchObject({
      name: 'Tea',
      held: true,
    });
    expect((await sessions.rename(SESSION, 'Coffee')).name).toBe('Coffee');
    const forked = await sessions.fork(SESSION, { name: 'Tea (2)' });
    expect(forked).toMatchObject({ sessionUid: FORKED, forkedFrom: SESSION });
    expect(await sessions.exportConversation(SESSION)).toEqual(EXPORT);
    const imported = await sessions.importConversation(FORKED, EXPORT, {
      replace: true,
    });
    expect(imported.sessionUid).toBe(FORKED);
    expect(await sessions.remove(SESSION)).toEqual(EXPORT);

    const base = `https://r/agent-runtimes/rt/api/v1/agents/${AGENT}/sessions`;
    expect(asked.map(a => [a.method, a.url])).toEqual([
      ['GET', `${base}?state=open&limit=20`],
      ['GET', `${base}/${SESSION}`],
      ['PUT', `${base}/${SESSION}`],
      ['POST', `${base}/${SESSION}/fork`],
      ['GET', `${base}/${SESSION}/conversation`],
      ['PUT', `${base}/${FORKED}/conversation?replace=true`],
      ['DELETE', `${base}/${SESSION}`],
    ]);
    expect(asked[2].body).toEqual({ name: 'Coffee' });
    expect(asked[3].body).toEqual({ name: 'Tea (2)' });
    // A fork says its mode only when one is chosen: unsaid, its source's.
    await sessions.fork(SESSION, { at: 2, mode: 'session' });
    expect(asked[7].body).toEqual({ at: 2, name: '', mode: 'session' });
    // The import is filed under the address's session uid, whatever the file said.
    expect(asked[5].body).toEqual({ ...EXPORT, session_uid: FORKED });
    expect(new Set(asked.map(a => a.auth))).toEqual(new Set(['Bearer tok']));
  });

  it('starts a session silent under a chosen ULID, and resumes one with no agent named', async () => {
    const stream = () =>
      new Response(
        `data: ${JSON.stringify({ type: 'RUN_STARTED' })}\n\ndata: ${JSON.stringify({ type: 'RUN_FINISHED' })}\n\n`,
        { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
      );
    const { asked, fetcher } = fakeFetch({
      '/sessions': stream,
      '/resume': stream,
    });
    const sessions = client(fetcher);
    const seen: string[] = [];
    await sessions.start(
      { opener: '', sessionUid: SESSION, name: 'Tea' },
      { onEvent: event => seen.push(event.type) },
    );
    await sessions.resume(SESSION, { onEvent: () => undefined });
    expect(seen).toEqual(['RUN_STARTED', 'RUN_FINISHED']);
    expect(asked[0]).toMatchObject({
      method: 'POST',
      url: `https://r/agent-runtimes/rt/api/v1/agents/${AGENT}/sessions`,
      body: { opener: '', session_uid: SESSION, name: 'Tea' },
    });
    expect(asked[1]).toMatchObject({
      method: 'POST',
      url: `https://r/agent-runtimes/rt/api/v1/agents/${AGENT}/sessions/${SESSION}/resume`,
      body: {},
    });
    // The mode is said at creation, when one is chosen.
    expect(asked[0].body).not.toHaveProperty('mode');
    await sessions.start(
      { opener: '', sessionUid: SESSION, mode: 'session' },
      { onEvent: () => undefined },
    );
    expect(asked[2].body).toEqual({
      opener: '',
      session_uid: SESSION,
      mode: 'session',
    });
  });

  it('says a refusal in the runtime’s sentence, and nothing before the agent’s ULID is known', async () => {
    const { fetcher } = fakeFetch({
      [`/sessions/${SESSION}`]: () =>
        new Response(
          JSON.stringify({
            detail: `No session ${AGENT}:${SESSION} is kept here.`,
          }),
          {
            status: 404,
          },
        ),
    });
    const refused = await client(fetcher)
      .rename(SESSION, 'x')
      .catch(error => error);
    expect(refused).toBeInstanceOf(RuntimeRefusal);
    expect(refused).toMatchObject({
      status: 404,
      message: `No session ${AGENT}:${SESSION} is kept here.`,
    });
    const unknown = agentSessionsClient({
      baseUrl: 'https://r',
      agentUid: '',
      getAccessToken: () => undefined,
      fetch: fetcher,
    });
    await expect(unknown.list()).rejects.toThrow(
      "The agent's uid is not known yet",
    );
  });

  it('counts a detach closed on a 2xx only, and says a 404 closed nothing', async () => {
    const path = `/sessions/${SESSION}/attached/G1`;
    const closed = fakeFetch({ [path]: { success: true } });
    await expect(
      client(closed.fetcher).detach(SESSION, 'g1'),
    ).resolves.toBeUndefined();
    const none = fakeFetch({
      [path]: () =>
        new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 }),
    });
    const refused = await client(none.fetcher)
      .detach(SESSION, 'g1')
      .catch(error => error);
    expect(refused).toBeInstanceOf(RuntimeRefusal);
    expect(refused).toMatchObject({ status: 404, message: DETACH_NONE });
  });
});

describe('everyone’s sessions, for the agent’s owner', () => {
  const client = (fetcher: typeof fetch) =>
    agentSessionsClient({
      baseUrl: 'https://r/agent-runtimes/rt',
      agentUid: AGENT,
      getAccessToken: () => 'tok',
      fetch: fetcher,
    });

  it('lists every person’s with whose it is, and reads another’s the owner may join', async () => {
    const { asked, fetcher } = fakeFetch({
      '/sessions?everyone=true': {
        sessions: [
          { ...ROW, owner_uid: '01jq', yours: true },
          {
            ...ROW,
            session_uid: FORKED,
            address: `${AGENT}:${FORKED}`,
            scope: 'bob',
            owner_uid: 'bob',
            yours: false,
            joinable: true,
          },
        ],
      },
      [`/sessions/${FORKED}/conversation`]: {
        ...EXPORT,
        session_uid: FORKED,
        owner_uid: 'bob',
        joinable: true,
      },
      [`/sessions/${FORKED}/messages`]: {
        uid: FORKED,
        address: `${AGENT}:${FORKED}`,
        messages: [
          {
            id: 'm1',
            role: 'user',
            content: 'Hi',
            name: 'Bob',
            author: {
              kind: 'person',
              uid: 'bob',
              name: 'Bob',
              handle: 'bob',
              emoji: '🐢',
            },
          },
          { id: 'm2', role: 'assistant', content: 'Hello Bob' },
          {
            id: 'm3',
            role: 'user',
            content: 'Joining',
            name: 'Ada',
            author: { kind: 'person', uid: 'ada', name: 'Ada', handle: null },
          },
          { id: 'm4', role: 'user', content: 'Before authors', author: null },
        ],
        owner_uid: 'bob',
        joinable: true,
      },
      [`/sessions/${SESSION}/messages`]: {
        uid: SESSION,
        address: `${AGENT}:${SESSION}`,
        messages: [],
        owner_can_read: true,
      },
    });
    const sessions = client(fetcher);
    const listed = await sessions.list({ everyone: true });
    expect(
      listed.map(one => [
        one.sessionUid,
        one.ownerUid,
        one.yours,
        one.joinable,
      ]),
    ).toEqual([
      [SESSION, '01jq', true, undefined],
      [FORKED, 'bob', false, true],
    ]);
    expect(await sessions.exportConversation(FORKED)).toMatchObject({
      owner_uid: 'bob',
      joinable: true,
    });
    const read = await sessions.thread(FORKED);
    expect(read).toMatchObject({
      uid: FORKED,
      ownerUid: 'bob',
      joinable: true,
    });
    expect(read).not.toHaveProperty('readonly');
    expect(read.messages.map(one => [one.id, one.author])).toEqual([
      [
        'm1',
        { kind: 'person', uid: 'bob', name: 'Bob', handle: 'bob', emoji: '🐢' },
      ],
      ['m2', undefined],
      // Ada's, stamped before emojis: none.
      [
        'm3',
        { kind: 'person', uid: 'ada', name: 'Ada', handle: null, emoji: '' },
      ],
      ['m4', null],
    ]);
    expect(await sessions.thread(SESSION)).toMatchObject({
      ownerCanRead: true,
    });
    const base = `https://r/agent-runtimes/rt/api/v1/agents/${AGENT}/sessions`;
    expect(asked[0].url).toBe(`${base}?everyone=true`);
  });

  it('says a session shared with the caller, and who shared it', async () => {
    const shared = {
      ...ROW,
      session_uid: FORKED,
      address: `${AGENT}:${FORKED}`,
      owner_uid: 'bob',
      yours: false,
      joinable: true,
      shared: true,
      shared_by_uid: 'carol',
    };
    expect(agentSessionInfoOf(shared)).toMatchObject({
      ownerUid: 'bob',
      joinable: true,
      shared: true,
      sharedByUid: 'carol',
    });
    expect(agentSessionInfoOf(ROW)).not.toHaveProperty('shared');
    expect(agentSessionInfoOf(ROW)).not.toHaveProperty('sharedByUid');
    const { fetcher } = fakeFetch({
      [`/sessions/${FORKED}/messages`]: {
        uid: FORKED,
        address: `${AGENT}:${FORKED}`,
        messages: [],
        owner_uid: 'bob',
        joinable: true,
        shared: true,
        shared_by_uid: 'carol',
      },
      [`/sessions/${FORKED}/conversation`]: {
        ...EXPORT,
        session_uid: FORKED,
        owner_uid: 'bob',
        joinable: true,
        shared: true,
        shared_by_uid: 'carol',
      },
    });
    const sessions = client(fetcher);
    expect(await sessions.thread(FORKED)).toMatchObject({
      ownerUid: 'bob',
      joinable: true,
      shared: true,
      sharedByUid: 'carol',
    });
    expect(await sessions.exportConversation(FORKED)).toMatchObject({
      shared: true,
      shared_by_uid: 'carol',
    });
  });

  it('says the level a session is shared at, and that only one shared to be written in is', async () => {
    const shared = {
      ...ROW,
      owner_uid: 'bob',
      yours: false,
      joinable: true,
      shared: true,
      shared_by_uid: 'carol',
    };
    expect(
      agentSessionInfoOf({ ...shared, shared_level: 'view' }).sharedLevel,
    ).toBe('view');
    expect(
      agentSessionInfoOf({ ...shared, shared_level: 'execute' }).sharedLevel,
    ).toBe('execute');
    // A level that is none is not said, and such a session is read, not written in.
    for (const level of [undefined, '', 'update', 'EXECUTE', true]) {
      const info = agentSessionInfoOf({ ...shared, shared_level: level });
      expect(info).not.toHaveProperty('sharedLevel');
      expect(sessionIsWritable(info)).toBe(false);
    }
    expect(sessionSharedLevelOf('view')).toBe('view');
    expect(sessionSharedLevelOf('update')).toBeUndefined();
    expect(sessionIsWritable({ shared: true, sharedLevel: 'view' })).toBe(
      false,
    );
    expect(sessionIsWritable({ shared: true, sharedLevel: 'execute' })).toBe(
      true,
    );
    // The caller's own, and one the agent's owner joins, are written in.
    expect(sessionIsWritable(agentSessionInfoOf(ROW))).toBe(true);
    expect(sessionIsWritable({})).toBe(true);
    const { fetcher } = fakeFetch({
      [`/sessions/${FORKED}/messages`]: {
        uid: FORKED,
        address: `${AGENT}:${FORKED}`,
        messages: [],
        owner_uid: 'bob',
        joinable: true,
        shared: true,
        shared_by_uid: 'carol',
        shared_level: 'view',
      },
      [`/sessions/${FORKED}/conversation`]: {
        ...EXPORT,
        session_uid: FORKED,
        shared: true,
        shared_by_uid: 'carol',
        shared_level: 'view',
      },
    });
    const sessions = client(fetcher);
    expect((await sessions.thread(FORKED)).sharedLevel).toBe('view');
    expect((await sessions.exportConversation(FORKED)).shared_level).toBe(
      'view',
    );
  });

  it('says a session of the agent’s owner’s, and refuses a list that does not say whose', async () => {
    expect(
      agentSessionInfoOf({ ...ROW, owner_can_read: true }).ownerCanRead,
    ).toBe(true);
    expect(agentSessionInfoOf(ROW)).not.toHaveProperty('joinable');
    const { fetcher } = fakeFetch({
      '/sessions?everyone=true': { sessions: [ROW] },
    });
    await expect(client(fetcher).list({ everyone: true })).rejects.toThrow(
      'without saying whose',
    );
  });
});

describe('the platform’s ended sessions', () => {
  it('are listed through ai-agents by agent, newest first, each with its address', async () => {
    const { asked, fetcher } = fakeFetch({
      [`/agents/sessions?state=ended&agent_uid=${AGENT}`]: {
        sessions: [
          {
            address: `${AGENT}:${SESSION}`,
            agent_uid: AGENT,
            session_uid: SESSION,
            state: 'ended',
            mode: 'team',
            agent: 'assistant',
            agent_spec_id: 'assistant',
            agentspec_uid: '',
            name: 'Tea',
            turns: 2,
            ended_at: '2026-12-02T11:00:00Z',
            why: 'Ended by you.',
            runtime_uid: 'rt-1',
          },
        ],
      },
      [`/agents/sessions/${encodeURIComponent(`${AGENT}:${SESSION}`)}/conversation`]:
        {
          ...EXPORT,
          kind: 'ended',
        },
    });
    const ended = endedSessionsClient({
      aiAgentsUrl: 'https://run1.example/',
      getAccessToken: () => 'tok',
      fetch: fetcher,
    });
    const listed = await ended.list({ agentUid: AGENT });
    expect(listed).toEqual([
      {
        address: `${AGENT}:${SESSION}`,
        agentUid: AGENT,
        sessionUid: SESSION,
        agentSpecId: 'assistant',
        agentspecUid: '',
        name: 'Tea',
        mode: 'team',
        turns: 2,
        endedAt: '2026-12-02T11:00:00Z',
        why: 'Ended by you.',
        runtimeUid: 'rt-1',
      },
    ]);
    const kept = await ended.conversation(`${AGENT}:${SESSION}`);
    expect(kept.kind).toBe('ended');
    expect(kept.messages).toHaveLength(2);
    expect(asked.map(a => a.url)).toEqual([
      `https://run1.example/api/ai-agents/v1/agents/sessions?state=ended&agent_uid=${AGENT}`,
      `https://run1.example/api/ai-agents/v1/agents/sessions/${encodeURIComponent(`${AGENT}:${SESSION}`)}/conversation`,
    ]);
    expect(asked[0].auth).toBe('Bearer tok');
    expect(() => endedSessionOf({ name: 'no address' })).toThrow(
      /without its address/,
    );
  });
});
