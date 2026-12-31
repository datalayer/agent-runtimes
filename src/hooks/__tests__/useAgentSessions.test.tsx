/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * One agent's sessions beside its chat (`useAgentSessions`): the live ones
 * listed, the current one kept per agent in the tab's storage (the
 * address's first, else the kept one, else the most recent), New under a
 * fresh ULID, rename, fork, delete answering the export, an ended one read
 * as a transcript and forked into a live session by an import under a new
 * ULID; a refusal said in the runtime's sentence.
 */

// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  AGENT_SESSIONS_WORDS,
  currentSessionKey,
  useAgentSessions,
} from '../useAgentSessions';
import type {
  AgentSessionInfo,
  ConversationExport,
  EndedSession,
} from '../../portable/sessions';

afterEach(cleanup);

const AGENT = '01M8TC4K0Q6V0Z3S7F6YQ4W1AH';
const S1 = '01M8TD0Z8QW5R2N7K4P1V9B3H1';
const S2 = '01M8TD0Z8QW5R2N7K4P1V9B3H2';
const ENDED = '01M8TD0Z8QW5R2N7K4P1V9B3H9';

const info = (
  uid: string,
  over: Partial<AgentSessionInfo> = {},
): AgentSessionInfo => ({
  address: `${AGENT}:${uid}`,
  agentUid: AGENT,
  sessionUid: uid,
  locality: 'cloud',
  scope: 'ada',
  name: '',
  state: 'open',
  mode: 'team',
  turns: 1,
  usage: {},
  openedAt: '2026-12-02T10:00:00Z',
  lastActivityAt: '2026-12-02T10:00:00Z',
  agentSpecId: 'assistant',
  forkedFrom: null,
  held: true,
  turn: 'idle',
  ...over,
});

const exportOf = (uid: string): ConversationExport => ({
  address: `${AGENT}:${uid}`,
  agent_uid: AGENT,
  session_uid: uid,
  details: { name: 'Tea' },
  revision: 'r1',
  messages: [
    { kind: 'request', parts: [{ part_kind: 'user-prompt', content: 'Tea?' }] },
    { kind: 'response', parts: [{ part_kind: 'text', content: 'Earl Grey.' }] },
  ],
  usage: {},
});

const endedRow: EndedSession = {
  address: `${AGENT}:${ENDED}`,
  agentUid: AGENT,
  sessionUid: ENDED,
  agentSpecId: 'assistant',
  agentspecUid: '',
  name: 'Tea',
  mode: 'team',
  turns: 1,
  endedAt: '2026-12-01T10:00:00Z',
  why: 'Ended by you.',
  runtimeUid: 'rt-1',
};

/** A fake runtime holding `sessions`, and a fake platform holding one ended conversation. */
function world(initial: AgentSessionInfo[]) {
  let sessions = [...initial];
  const client = {
    list: vi.fn(async () => [...sessions]),
    start: vi.fn(async (start: { sessionUid?: string; title?: string }) => {
      sessions = [
        info(start.sessionUid ?? 'NEW', { name: start.name ?? '' }),
        ...sessions,
      ];
    }),
    rename: vi.fn(async (uid: string, name: string) => {
      sessions = sessions.map(each =>
        each.sessionUid === uid ? { ...each, name } : each,
      );
      return sessions.find(each => each.sessionUid === uid)!;
    }),
    fork: vi.fn(async (uid: string) => {
      const forked = info(`${uid.slice(0, 25)}F`, { forkedFrom: uid });
      sessions = [forked, ...sessions];
      return forked;
    }),
    remove: vi.fn(async (uid: string) => {
      sessions = sessions.filter(each => each.sessionUid !== uid);
      return exportOf(uid);
    }),
    exportConversation: vi.fn(async (uid: string) => exportOf(uid)),
    importConversation: vi.fn(
      async (uid: string, exported: ConversationExport) => {
        const imported = info(uid, {
          name: String(exported.details.name || ''),
        });
        sessions = [imported, ...sessions];
        return imported;
      },
    ),
  };
  const ended = {
    list: vi.fn(async () => [endedRow]),
    conversation: vi.fn(async () => ({
      ...exportOf(ENDED),
      kind: 'ended' as const,
    })),
  };
  const store = new Map<string, string>();
  const storage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
  };
  return { client, ended, storage, store, current: () => sessions };
}

describe('useAgentSessions', () => {
  it('lists the agent’s sessions and the ended ones, the most recent current and kept per agent', async () => {
    const w = world([
      info(S2, { lastActivityAt: '2026-12-02T11:00:00Z' }),
      info(S1),
    ]);
    const { result } = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: w.client,
        ended: w.ended,
        storage: w.storage,
      }),
    );
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.sessions.map(each => each.sessionUid)).toEqual([
      S2,
      S1,
    ]);
    expect(result.current.ended).toEqual([endedRow]);
    expect(result.current.current).toBe(S2);
    expect(w.store.get(currentSessionKey(AGENT))).toBe(S2);
    expect(w.ended.list).toHaveBeenCalledWith({ agentUid: AGENT });
  });

  it('lists everyone’s for the agent’s owner, the owner’s own current, another’s joinable', async () => {
    const w = world([
      info(S2, {
        scope: 'bob',
        ownerUid: 'bob',
        yours: false,
        joinable: true,
        lastActivityAt: '2026-12-02T11:00:00Z',
      }),
      info(S1, { ownerUid: 'ada', yours: true }),
    ]);
    const { result } = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: w.client,
        storage: w.storage,
        everyone: true,
      }),
    );
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(w.client.list).toHaveBeenCalledWith({ everyone: true });
    // Bob's is the most recent, but the current one unsaid is Ada's own.
    expect(result.current.current).toBe(S1);
    expect(result.current.currentJoined).toBe(false);
    act(() => result.current.switchTo(S2));
    expect(result.current.currentJoined).toBe(true);
  });

  it('lands on the kept session after a reload, and on the address’s when it names one of the agent’s', async () => {
    const w = world([info(S2), info(S1)]);
    w.store.set(currentSessionKey(AGENT), S1);
    const kept = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: w.client,
        storage: w.storage,
      }),
    );
    await waitFor(() => expect(kept.result.current.current).toBe(S1));

    const asked = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: w.client,
        storage: w.storage,
        requested: S2.toLowerCase(),
      }),
    );
    await waitFor(() => expect(asked.result.current.current).toBe(S2));
    expect(w.store.get(currentSessionKey(AGENT))).toBe(S2);

    const other = world([info(S2), info(S1)]);
    const unknown = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: other.client,
        storage: other.storage,
        requested: ENDED,
      }),
    );
    await waitFor(() => expect(unknown.result.current.loading).toBe(false));
    expect(unknown.result.current.current).toBe(S2);
    expect(unknown.result.current.error).toBe(
      AGENT_SESSIONS_WORDS.notListed(ENDED),
    );
  });

  it('opens a new session silent under a new ULID and makes it current; switches; renames; forks', async () => {
    const w = world([info(S1)]);
    const { result } = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: w.client,
        storage: w.storage,
      }),
    );
    await waitFor(() => expect(result.current.current).toBe(S1));
    let opened: string | undefined;
    await act(async () => {
      opened = await result.current.open('Coffee');
    });
    expect(opened).toMatch(/^[0-9A-HJKMNP-TV-Z]{26}$/);
    expect(w.client.start).toHaveBeenCalledWith(
      { opener: '', sessionUid: opened, name: 'Coffee' },
      expect.objectContaining({ onEvent: expect.any(Function) }),
    );
    await waitFor(() => expect(result.current.sessions).toHaveLength(2));
    expect(result.current.current).toBe(opened);
    expect(w.store.get(currentSessionKey(AGENT))).toBe(opened);

    act(() => result.current.switchTo(S1));
    expect(result.current.current).toBe(S1);
    expect(w.store.get(currentSessionKey(AGENT))).toBe(S1);

    await act(async () => {
      await result.current.rename(S1, 'Tea');
    });
    expect(w.client.rename).toHaveBeenCalledWith(S1, 'Tea');
    await waitFor(() =>
      expect(
        result.current.sessions.find(each => each.sessionUid === S1)?.name,
      ).toBe('Tea'),
    );

    await act(async () => {
      await result.current.fork(S1);
    });
    expect(w.client.fork).toHaveBeenCalledWith(S1, {});
    await waitFor(() =>
      expect(result.current.current).toBe(`${S1.slice(0, 25)}F`),
    );

    // A mode is said when one is chosen: at creation, and for a fork.
    await act(async () => {
      opened = await result.current.open('', 'session');
    });
    expect(w.client.start).toHaveBeenLastCalledWith(
      { opener: '', sessionUid: opened, mode: 'session' },
      expect.objectContaining({ onEvent: expect.any(Function) }),
    );
    await act(async () => {
      await result.current.fork(S1, undefined, 'session');
    });
    expect(w.client.fork).toHaveBeenLastCalledWith(S1, { mode: 'session' });
  });

  it('deletes with the export answered, the next most recent made current; says a refusal', async () => {
    const w = world([info(S2), info(S1)]);
    const { result } = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: w.client,
        storage: w.storage,
      }),
    );
    await waitFor(() => expect(result.current.current).toBe(S2));
    let exported: ConversationExport | undefined;
    await act(async () => {
      exported = await result.current.remove(S2);
    });
    expect(exported?.session_uid).toBe(S2);
    await waitFor(() =>
      expect(result.current.sessions.map(each => each.sessionUid)).toEqual([
        S1,
      ]),
    );
    expect(result.current.current).toBe(S1);

    w.client.rename.mockRejectedValueOnce(
      new Error('A name is at most 200 characters.'),
    );
    await act(async () => {
      await result.current.rename(S1, 'x'.repeat(201));
    });
    expect(result.current.error).toBe('A name is at most 200 characters.');
  });

  it('reads an ended conversation as a transcript, and forks it into a live session by an import under a new ULID', async () => {
    const w = world([info(S1)]);
    const { result } = renderHook(() =>
      useAgentSessions({
        agentUid: AGENT,
        client: w.client,
        ended: w.ended,
        storage: w.storage,
      }),
    );
    await waitFor(() => expect(result.current.ended).toHaveLength(1));
    await act(async () => {
      await result.current.openEnded(endedRow.address);
    });
    expect(w.ended.conversation).toHaveBeenCalledWith(endedRow.address);
    expect(result.current.transcript).toMatchObject({
      address: endedRow.address,
      kind: 'ended',
    });
    expect(
      result.current.transcript?.messages.map(m => [m.role, m.content]),
    ).toEqual([
      ['user', 'Tea?'],
      ['assistant', 'Earl Grey.'],
    ]);

    await act(async () => {
      await result.current.forkEnded(endedRow.address);
    });
    const [uid, body] = w.client.importConversation.mock.calls[0];
    expect(uid).toMatch(/^[0-9A-HJKMNP-TV-Z]{26}$/);
    expect(uid).not.toBe(ENDED);
    expect(body.details).toMatchObject({
      name: AGENT_SESSIONS_WORDS.forkName('Tea'),
      forked_from: endedRow.address,
    });
    await waitFor(() => expect(result.current.current).toBe(uid));
    // Back on a live session: the transcript is closed.
    expect(result.current.transcript).toBeUndefined();
  });

  it('asks nothing while disabled or without an agent', async () => {
    const w = world([info(S1)]);
    const { result } = renderHook(() =>
      useAgentSessions({
        agentUid: '',
        client: w.client,
        ended: w.ended,
        storage: w.storage,
      }),
    );
    await act(async () => undefined);
    expect(result.current.sessions).toEqual([]);
    expect(w.client.list).not.toHaveBeenCalled();
    expect(w.ended.list).not.toHaveBeenCalled();
  });
});
