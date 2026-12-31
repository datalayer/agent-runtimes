/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agent that answers on a runtime, its ULID, and the sessions it keeps
 * (`agents/runtimeAgent`): what a host asks before it draws an `Agent`
 * in runtime mode, nothing guessed.
 */

import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import {
  NO_SUCH_AGENT,
  OLDER_RUNTIME,
  readAgentUid,
  readRuntimeSessions,
  runtimeAgentAnswering,
  runtimeAgentsOf,
  useAgentUid,
  useRuntimeAgent,
} from '../runtimeAgent';

afterEach(() => cleanup());

const AGENT_UID = '01M8TC4K0Q6V0Z3S7F6YQ4W1AH';
const OTHER_UID = '01M8TC4K0Q6V0Z3S7F6YQ4W1BK';

type Answer = { ok: boolean; status: number; json: () => Promise<unknown> };
const answer = (status: number, body: unknown = {}): Answer => ({
  ok: status === 200,
  status,
  json: async () => body,
});

const session = (uid: string, lastActivityAt: string, state = 'open') => ({
  address: `${AGENT_UID}:${uid}`,
  agent_uid: AGENT_UID,
  session_uid: uid,
  locality: 'cloud',
  scope: 'ada',
  title: '',
  state,
  mode: 'team',
  turns: 1,
  usage: {},
  opened_at: lastActivityAt,
  last_activity_at: lastActivityAt,
});

/** A runtime listing `agents`, answering `sessions` under the agent's ULID (or `sessionsStatus`). */
const runtime = (
  agents: unknown[] | undefined,
  sessions: unknown[] = [],
  sessionsStatus = 200,
) => {
  const calls: string[] = [];
  const fetcher = (async (url: string) => {
    calls.push(url);
    if (url.endsWith('/api/v1/runtime-agents')) {
      return agents === undefined ? answer(503) : answer(200, { agents });
    }
    if (url.includes(`/api/v1/agents/${AGENT_UID}/sessions`)) {
      return answer(sessionsStatus, { sessions });
    }
    return answer(404);
  }) as unknown as typeof fetch;
  return { calls, fetcher };
};

const DEFAULT = {
  id: 'default',
  agent_uid: AGENT_UID,
  agent_spec_id: 'assistant',
};
const MARKETER = {
  id: 'marketer',
  agent_uid: OTHER_UID,
  agent_spec_id: 'marketer',
};

describe('the agent that answers on a runtime', () => {
  it('is the record’s when the runtime lists it, else default, else the first', () => {
    expect(runtimeAgentAnswering(['default'], 'crawler')).toBe('default');
    expect(runtimeAgentAnswering(['default', 'crawler'], 'crawler')).toBe(
      'crawler',
    );
    expect(runtimeAgentAnswering(['a', 'b'], '')).toBe('a');
    expect(runtimeAgentAnswering([], 'crawler')).toBe('');
  });

  it('is listed with its ULID, uppercased, and its agentspec', () => {
    expect(
      runtimeAgentsOf({
        agents: [
          {
            id: 'default',
            agent_uid: AGENT_UID.toLowerCase(),
            agent_spec_id: 'assistant',
          },
          { agent_id: 'old' },
          'not an agent',
        ],
      }),
    ).toEqual([
      { id: 'default', agentUid: AGENT_UID, agentSpecId: 'assistant' },
      { id: 'old', agentUid: '', agentSpecId: '' },
    ]);
    expect(runtimeAgentsOf(null)).toEqual([]);
  });

  it('says its ULID, or why there is none', async () => {
    expect(
      await readAgentUid({
        baseUrl: 'https://x/rt/',
        agentId: 'marketer',
        fetcher: runtime([DEFAULT, MARKETER]).fetcher,
      }),
    ).toBe(OTHER_UID);
    await expect(
      readAgentUid({
        baseUrl: 'https://x/rt',
        agentId: 'crawler',
        fetcher: runtime([DEFAULT]).fetcher,
      }),
    ).rejects.toThrow(NO_SUCH_AGENT('crawler'));
    await expect(
      readAgentUid({
        baseUrl: 'https://x/rt',
        agentId: 'old',
        fetcher: runtime([{ id: 'old' }]).fetcher,
      }),
    ).rejects.toThrow(OLDER_RUNTIME(''));
  });
});

describe('what a runtime keeps of an agent', () => {
  it('asks nothing more of an agent listed without a ULID: it keeps no sessions', async () => {
    const { calls, fetcher } = runtime([{ id: 'default' }]);
    expect(
      await readRuntimeSessions({
        baseUrl: 'https://x/rt/',
        token: 'ada',
        fetcher,
      }),
    ).toEqual({
      agentId: 'default',
      agentUid: '',
      capable: false,
      held: '',
      sessions: [],
    });
    expect(calls).toEqual(['https://x/rt/api/v1/runtime-agents']);
  });

  it('says the agent’s sessions under its ULID, the most recently active first', async () => {
    const { calls, fetcher } = runtime(
      [DEFAULT, MARKETER],
      [
        session('S-OLD', '2026-11-10T00:00:00Z', 'paused'),
        session('S-NEW', '2026-11-11T00:00:00Z'),
      ],
    );
    const said = await readRuntimeSessions({
      baseUrl: 'https://x/rt',
      fetcher,
      token: 'ada',
    });
    expect(said).toMatchObject({
      agentId: 'default',
      agentUid: AGENT_UID,
      capable: true,
      held: 'S-NEW',
    });
    expect(said.sessions.map(each => each.sessionUid)).toEqual([
      'S-NEW',
      'S-OLD',
    ]);
    expect(said.sessions[0].address).toBe(`${AGENT_UID}:S-NEW`);
    expect(calls).toEqual([
      'https://x/rt/api/v1/runtime-agents',
      `https://x/rt/api/v1/agents/${AGENT_UID}/sessions`,
    ]);
  });

  it('lists every person’s for the agent’s owner, and goes on with the owner’s own', async () => {
    const { calls, fetcher } = runtime(
      [DEFAULT],
      [
        {
          ...session('S-BOB', '2026-12-21T10:00:00Z'),
          owner_uid: 'bob',
          yours: false,
          joinable: true,
        },
        {
          ...session('S-ADA', '2026-12-20T10:00:00Z'),
          owner_uid: 'ada',
          yours: true,
        },
      ],
    );
    const said = await readRuntimeSessions({
      baseUrl: 'https://x/rt',
      fetcher,
      token: 'ada',
      everyone: true,
    });
    // Bob's is the most recent: the one gone on with unnamed is Ada's own.
    expect(said.held).toBe('S-ADA');
    expect(said.sessions.map(each => [each.sessionUid, each.joinable])).toEqual(
      [
        ['S-BOB', true],
        ['S-ADA', undefined],
      ],
    );
    expect(calls[1]).toBe(
      `https://x/rt/api/v1/agents/${AGENT_UID}/sessions?everyone=true`,
    );
  });

  it('guesses nothing: a runtime that does not answer is an error', async () => {
    await expect(
      readRuntimeSessions({
        baseUrl: 'https://x',
        fetcher: runtime(undefined).fetcher,
      }),
    ).rejects.toThrow('The runtime did not list its agents (503).');
    await expect(
      readRuntimeSessions({
        baseUrl: 'https://x',
        fetcher: runtime([]).fetcher,
      }),
    ).rejects.toThrow('No agent answers on the runtime yet.');
    await expect(
      readRuntimeSessions({
        baseUrl: 'https://x',
        fetcher: runtime([DEFAULT], [], 500).fetcher,
      }),
    ).rejects.toThrow('did not say which sessions it keeps (500)');
  });
});

describe('useRuntimeAgent', () => {
  it('says the agent, its ULID and the session it keeps', async () => {
    const { fetcher } = runtime(
      [DEFAULT, { ...MARKETER, agent_uid: AGENT_UID }],
      [session('S-1', '2026-11-22T00:00:00Z')],
    );
    const { result } = renderHook(() =>
      useRuntimeAgent({
        url: 'https://x/rt',
        recordAgentId: 'marketer',
        fetcher,
      }),
    );
    await waitFor(() => expect(result.current).toBeDefined());
    expect(result.current).toEqual({
      agentId: 'marketer',
      agentUid: AGENT_UID,
      thread: { id: 'S-1', messages: [], fromRuntime: true },
    });
  });

  it('goes on with the session the host kept, in place of the most recent', async () => {
    const { fetcher } = runtime(
      [DEFAULT],
      [session('S-1', '2026-11-22T00:00:00Z')],
    );
    const { result } = renderHook(() =>
      useRuntimeAgent({
        url: 'https://x/rt',
        resumed: () => 'S-KEPT',
        fetcher,
      }),
    );
    await waitFor(() => expect(result.current).toBeDefined());
    expect(result.current).toMatchObject({
      agentId: 'default',
      agentUid: AGENT_UID,
      thread: { id: 'S-KEPT' },
    });
  });

  it('says an agent that keeps no session, after asking again, in the host’s words or its own', async () => {
    const { fetcher, calls } = runtime([{ id: 'default' }]);
    const { result } = renderHook(() =>
      useRuntimeAgent({
        url: 'https://x/rt',
        fetcher,
        askEveryMs: 1,
        askAtMost: 3,
      }),
    );
    await waitFor(() => expect(result.current).toBeDefined());
    expect(result.current).toEqual({ error: OLDER_RUNTIME('') });
    expect(
      calls.filter(url => url.endsWith('/api/v1/runtime-agents')),
    ).toHaveLength(3);
    const own = renderHook(() =>
      useRuntimeAgent({
        url: 'https://x/rt',
        fetcher,
        askEveryMs: 1,
        askAtMost: 2,
        olderRuntime: version => `old ${version || 'runtime'}`,
      }),
    );
    await waitFor(() =>
      expect(own.result.current).toEqual({ error: 'old runtime' }),
    );
  });

  it('finds the agent once a runtime just launched gives it its ULID', async () => {
    let asked = 0;
    const base = runtime([DEFAULT]).fetcher;
    const fetcher = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/v1/runtime-agents') && asked++ === 0) {
        return new Response(JSON.stringify({ agents: [{ id: 'default' }] }), {
          status: 200,
        });
      }
      return base(input, init);
    }) as typeof fetch;
    const { result } = renderHook(() =>
      useRuntimeAgent({ url: 'https://x/rt', fetcher, askEveryMs: 1 }),
    );
    await waitFor(() => expect(result.current).toBeDefined());
    expect(result.current).toMatchObject({
      agentId: 'default',
      agentUid: AGENT_UID,
    });
  });

  it('asks again while the runtime comes up, then says why', async () => {
    const { fetcher, calls } = runtime([]);
    const { result } = renderHook(() =>
      useRuntimeAgent({
        url: 'https://x/rt',
        fetcher,
        askEveryMs: 1,
        askAtMost: 3,
      }),
    );
    await waitFor(() => expect(result.current).toBeDefined());
    expect(result.current).toEqual({
      error: 'No agent answers on the runtime yet.',
    });
    expect(
      calls.filter(url => url.endsWith('/api/v1/runtime-agents')),
    ).toHaveLength(3);
  });

  it('asks nothing while the runtime has no address', () => {
    const { fetcher, calls } = runtime([DEFAULT]);
    const { result } = renderHook(() => useRuntimeAgent({ url: '', fetcher }));
    expect(result.current).toBeUndefined();
    expect(calls).toEqual([]);
  });
});

describe('useAgentUid', () => {
  it('says the agent’s ULID once, or why there is none; nothing without a runtime or an agent', async () => {
    const { fetcher, calls } = runtime([DEFAULT, MARKETER]);
    const { result } = renderHook(() =>
      useAgentUid({ url: 'https://x/rt', agentId: 'marketer', fetcher }),
    );
    await waitFor(() =>
      expect(result.current).toEqual({ agentUid: OTHER_UID }),
    );
    expect(calls).toEqual(['https://x/rt/api/v1/runtime-agents']);
    const refused = renderHook(() =>
      useAgentUid({
        url: 'https://x/rt',
        agentId: 'crawler',
        fetcher,
        askEveryMs: 1,
        askAtMost: 2,
      }),
    );
    await waitFor(() =>
      expect(refused.result.current).toEqual({
        error: NO_SUCH_AGENT('crawler'),
      }),
    );
    const none = renderHook(() =>
      useAgentUid({ url: undefined, agentId: 'default', fetcher }),
    );
    expect(none.result.current).toBeUndefined();
  });

  it('asks again until a runtime just launched lists the agent, saying nothing meanwhile', async () => {
    const listings = [[], [DEFAULT], [DEFAULT, MARKETER]];
    let asked = 0;
    const said: unknown[] = [];
    const fetcher = (async () =>
      new Response(JSON.stringify({ agents: listings[Math.min(asked++, 2)] }), {
        status: 200,
      })) as typeof fetch;
    const { result } = renderHook(() => {
      const found = useAgentUid({
        url: 'https://x/rt',
        agentId: 'marketer',
        fetcher,
        askEveryMs: 1,
      });
      said.push(found);
      return found;
    });
    await waitFor(() =>
      expect(result.current).toEqual({ agentUid: OTHER_UID }),
    );
    expect(asked).toBe(3);
    expect(said.some(each => each && 'error' in (each as object))).toBe(false);
  });
});
