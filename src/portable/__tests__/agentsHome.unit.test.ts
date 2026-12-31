/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A home's agents and sessions: the runtimes service's records as agents
 * (running, changing, paused; always-on marked; no sandbox, no pod name),
 * the open and paused sessions with what each offers, the cut of more
 * than six, the address a session's verbs go to, and the agents' verbs as
 * requests and as a client.
 *
 * @module portable/__tests__/agentsHome
 */

import { describe, expect, it, vi } from 'vitest';
import {
  agentActionsOf,
  agentsLifecycleClient,
  agentVerbRequest,
  cutSessions,
  HOME_WORDS,
  homeAgentOf,
  homeAgentsOf,
  homeSessionsOf,
  NO_AGENT_SAID,
  NOT_ON_A_RUNTIME_SAID,
  pauseSession,
  sessionBaseOf,
} from '../agentsHome';
import { RuntimeRefusal } from '../sessions';
import {
  ELSEWHERE_SENTENCE,
  listedSessionOf,
  type SessionEntry,
  type SessionPlace,
} from '../sessionList';

const DATALAYER: SessionPlace = { kind: 'datalayer' };
const LOCAL: SessionPlace = {
  kind: 'local',
  folder: '/home/ada/project',
  folderName: 'project',
  url: 'http://127.0.0.1:41231',
};

const RECORDS = [
  {
    uid: '01KRUNNING0000000000000000',
    runtime_name: 'runtime-pod-abc-123',
    given_name: 'Writer',
    kind: 'agent',
    phase: 'Running',
    always_on: true,
    agent_spec_id: 'writer',
    sessions: 2,
    agents: [{ agentUid: '01KAGENT00000000000000000A', agentSpecId: 'writer' }],
    ingress: 'https://run1.datalayer.run/jupyter/server/runtime-x',
  },
  {
    uid: '01KPAUSED00000000000000000',
    runtime_name: 'runtime-pod-def-456',
    given_name: '',
    kind: 'agent',
    phase: 'paused',
    agent_spec_id: 'analyst',
    sessions: [{ uid: 's1' }],
    pause: { mode: 'light', failed: '' },
    ingress: '',
  },
  {
    uid: '01KSTARTING000000000000000',
    given_name: 'Builder',
    kind: 'agent',
    phase: 'starting',
    agent_spec_id: 'builder',
  },
  { uid: '01KSANDBOX0000000000000000', kind: 'sandbox', phase: 'running' },
  { uid: '01KENDED000000000000000000', kind: 'agent', phase: 'ended' },
  {
    runtime_name: 'remote-notebook',
    type: 'notebook',
    phase: 'Running',
    location: 'remote',
  },
];

describe('the agents', () => {
  const agents = homeAgentsOf(RECORDS);

  it('lists agent runtimes only, running, then changing, then paused', () => {
    expect(agents.map(agent => agent.uid)).toEqual([
      '01KRUNNING0000000000000000',
      '01KSTARTING000000000000000',
      '01KPAUSED00000000000000000',
    ]);
    expect(agents.map(agent => agent.state)).toEqual([
      'running',
      'changing',
      'paused',
    ]);
  });

  it('names an agent as given, else by its agentspec, never by its pod', () => {
    expect(agents[0].name).toBe('Writer');
    expect(agents[2].name).toBe('analyst');
    expect(JSON.stringify(agents)).not.toContain('runtime-pod');
  });

  it('marks always-on, counts sessions and reads its agents', () => {
    expect(agents[0]).toMatchObject({
      alwaysOn: true,
      sessions: 2,
      phase: 'running',
      agentUids: ['01KAGENT00000000000000000A'],
    });
    expect(agents[2]).toMatchObject({ alwaysOn: false, sessions: 1 });
  });

  it('offers what its state allows', () => {
    expect(agents[0].actions).toEqual(['new-session', 'pause', 'remove']);
    expect(agents[1].actions).toEqual(['remove']);
    expect(agents[2].actions).toEqual(['resume', 'remove']);
    expect(agentActionsOf('other')).toEqual(['remove']);
  });

  it('refuses an agent without its uid', () => {
    expect(() => homeAgentOf({ kind: 'agent', phase: 'running' })).toThrow(
      /without its uid/,
    );
  });

  it('says an unknown phase as such', () => {
    expect(homeAgentOf({ uid: 'u', kind: 'agent' })).toMatchObject({
      phase: 'unknown',
      state: 'other',
    });
  });
});

const raw = (over: Record<string, unknown>) => ({
  uid: 'S1',
  agent_uid: '01KAGENT00000000000000000A',
  agentspec_uid: 'spec-1',
  agentspec: { id: 'writer', name: 'Writer' },
  name: 'A talk',
  state: 'open',
  mode: 'team',
  turn: '',
  held: null,
  turns: 1,
  runs_on: { kind: 'runtime', uid: '01KRUNNING0000000000000000' },
  lineage: { forked_from: null, imported_from: null },
  started_at: '2026-12-20T10:00:00Z',
  archived: false,
  ...over,
});

const entry = (
  over: Record<string, unknown>,
  place: SessionPlace = DATALAYER,
  elsewhere = false,
): SessionEntry => ({
  ...listedSessionOf(raw(over)),
  place,
  elsewhere,
});

describe('the sessions', () => {
  const agents = homeAgentsOf(RECORDS);

  it('keeps the open and paused ones, most recently active first', () => {
    const sessions = homeSessionsOf(
      [
        entry({ uid: 'OLD', last_activity_at: '2026-12-20T10:00:00Z' }),
        entry({ uid: 'NEW', last_activity_at: '2026-12-22T10:00:00Z' }),
        entry({ uid: 'END', state: 'ended' }),
        entry({ uid: 'ARC', archived: true }),
        entry({ uid: 'TST', purpose: 'test' }),
      ],
      agents,
    );
    expect(sessions.map(session => session.uid)).toEqual(['NEW', 'OLD']);
    expect(sessions[0]).toMatchObject({
      address: '01KAGENT00000000000000000A:NEW',
      agent: 'Writer',
      where: 'On Datalayer',
      runtimeUid: '01KRUNNING0000000000000000',
    });
  });

  it('lists the same uid once per place', () => {
    const sessions = homeSessionsOf([
      entry({ uid: 'A' }),
      entry({ uid: 'a' }),
      entry({ uid: 'A' }, LOCAL),
    ]);
    expect(sessions).toHaveLength(2);
  });

  it('offers open, pause and remove on an open session', () => {
    const [session] = homeSessionsOf([entry({})], agents);
    expect(session.actions).toEqual(['open', 'pause', 'remove']);
    expect(session.why).toBe('');
  });

  it('resumes a paused session on a running agent itself', () => {
    const [session] = homeSessionsOf([entry({ state: 'paused' })], agents);
    expect(session.actions).toEqual(['open', 'resume', 'remove']);
    expect(session.resumeAgent).toBe('');
  });

  it('resumes a session paused with its agent through its agent', () => {
    const [session] = homeSessionsOf(
      [
        entry({
          state: 'paused',
          runs_on: { kind: 'runtime', uid: '01KPAUSED00000000000000000' },
        }),
      ],
      agents,
    );
    // Its removal is its runtime's, which does not answer while paused.
    expect(session.actions).toEqual(['open', 'resume']);
    expect(session.resumeAgent).toBe('01KPAUSED00000000000000000');
    expect(session.why).toBe(HOME_WORDS.agentPaused(agents[2].name));
  });

  it('offers no verb while its agent is changing, and says why', () => {
    const [session] = homeSessionsOf(
      [
        entry({
          state: 'paused',
          runs_on: { kind: 'runtime', uid: '01KSTARTING000000000000000' },
        }),
      ],
      agents,
    );
    expect(session.actions).toEqual(['open']);
    expect(session.why).toBe(HOME_WORDS.agentChanging('Builder', 'starting'));
  });

  it('opens alone a session that names no agent', () => {
    const [session] = homeSessionsOf([entry({ agent_uid: '' })], agents);
    expect(session.actions).toEqual(['open']);
    expect(session.why).toBe(NO_AGENT_SAID);
  });

  it('opens alone a team run seat', () => {
    const [session] = homeSessionsOf(
      [entry({ runs_on: { kind: 'team_run', execution_id: 'x', seat: 'a' } })],
      agents,
    );
    expect(session.actions).toEqual(['open']);
    expect(session.why).toBe(NOT_ON_A_RUNTIME_SAID);
  });

  it('removes only a local session another host holds', () => {
    const [session] = homeSessionsOf(
      [entry({ runs_on: null }, LOCAL, true)],
      agents,
    );
    expect(session.actions).toEqual(['remove']);
    expect(session.why).toBe(ELSEWHERE_SENTENCE);
  });
});

describe('the cut', () => {
  const rows = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'];

  it('shows six whole', () => {
    expect(cutSessions(rows.slice(0, 6))).toEqual({
      first: rows.slice(0, 6),
      hidden: 0,
      last: [],
    });
  });

  it('cuts more to the first three and the last three', () => {
    expect(cutSessions(rows)).toEqual({
      first: ['a', 'b', 'c'],
      hidden: 2,
      last: ['f', 'g', 'h'],
    });
  });

  it('shows all when asked', () => {
    expect(cutSessions(rows, true).first).toEqual(rows);
  });
});

describe('where a session is asked', () => {
  const agents = homeAgentsOf(RECORDS);

  it('asks a local runtime over loopback, without the token', () => {
    const [session] = homeSessionsOf([entry({ runs_on: null }, LOCAL)]);
    expect(sessionBaseOf(session, agents)).toEqual({
      baseUrl: 'http://127.0.0.1:41231',
      signed: false,
    });
  });

  it("asks a Datalayer session's runtime at its agents' address", () => {
    const [session] = homeSessionsOf([entry({})], agents);
    expect(sessionBaseOf(session, agents)).toEqual({
      baseUrl: 'https://run1.datalayer.run/agent-runtimes/runtime-x',
      signed: true,
    });
  });

  it('says so when no agent listed holds it', () => {
    const [session] = homeSessionsOf(
      [entry({ runs_on: { kind: 'runtime', uid: 'gone' } })],
      agents,
    );
    expect(sessionBaseOf(session, agents)).toMatch(/runs on no agent of yours/);
  });
});

describe('a session paused', () => {
  const refusal = (status: number) =>
    new RuntimeRefusal(status, `refused ${status}`);
  const info = (state: 'open' | 'paused') =>
    ({ state }) as Awaited<
      ReturnType<Parameters<typeof pauseSession>[0]['info']>
    >;

  it('stops one the runtime holds, and asks nothing else', async () => {
    const client = {
      stop: vi.fn(async () => ({})),
      info: vi.fn(),
      resume: vi.fn(),
    };
    await pauseSession(client, 'S1');
    expect(client.stop).toHaveBeenCalledTimes(1);
    expect(client.info).not.toHaveBeenCalled();
    expect(client.resume).not.toHaveBeenCalled();
  });

  it('holds again an open one the resumed runtime only keeps, then stops it', async () => {
    const calls: string[] = [];
    const client = {
      stop: vi.fn(async () => {
        calls.push('stop');
        if (calls.filter(call => call === 'stop').length === 1) {
          throw refusal(404);
        }
        return {};
      }),
      info: vi.fn(async () => {
        calls.push('info');
        return info('open');
      }),
      resume: vi.fn(async () => {
        calls.push('resume');
      }),
    };
    await pauseSession(client, 'S1');
    expect(calls).toEqual(['stop', 'info', 'resume', 'stop']);
  });

  it('never resumes one kept paused to pause it again', async () => {
    const client = {
      stop: vi.fn(async () => {
        throw refusal(404);
      }),
      info: vi.fn(async () => info('paused')),
      resume: vi.fn(),
    };
    await expect(pauseSession(client, 'S1')).rejects.toMatchObject({
      status: 409,
      message: 'Session S1 is paused already.',
    });
    expect(client.resume).not.toHaveBeenCalled();
  });

  it("says the runtime's own refusal for one it does not keep, or any other", async () => {
    const gone = {
      stop: vi.fn(async () => {
        throw refusal(404);
      }),
      info: vi.fn(async () => {
        throw refusal(404);
      }),
      resume: vi.fn(),
    };
    await expect(pauseSession(gone, 'S1')).rejects.toThrow('refused 404');
    expect(gone.resume).not.toHaveBeenCalled();
    const held = {
      stop: vi.fn(async () => {
        throw refusal(409);
      }),
      info: vi.fn(),
      resume: vi.fn(),
    };
    await expect(pauseSession(held, 'S1')).rejects.toThrow('refused 409');
    expect(held.info).not.toHaveBeenCalled();
  });
});

describe("the agents' verbs", () => {
  it('pauses light, resumes and removes through the runtimes service', () => {
    expect(
      agentVerbRequest('https://core1.datalayer.run/', 'U1', 'pause'),
    ).toEqual({
      url: 'https://core1.datalayer.run/api/runtimes/v1/runtimes/U1/pause',
      method: 'POST',
      body: { mode: 'light' },
    });
    expect(agentVerbRequest('https://x', 'U1', 'resume')).toEqual({
      url: 'https://x/api/runtimes/v1/runtimes/U1/resume',
      method: 'POST',
      body: {},
    });
    expect(agentVerbRequest('https://x', 'U1', 'remove')).toEqual({
      url: 'https://x/api/runtimes/v1/runtimes/U1',
      method: 'DELETE',
    });
  });

  it('sends the token and the body', async () => {
    const fetcher = vi.fn(async () => new Response(null, { status: 202 }));
    const client = agentsLifecycleClient({
      runtimesUrl: 'https://x',
      getAccessToken: () => 'token-1',
      fetch: fetcher as unknown as typeof fetch,
    });
    await client.pause('U1');
    const [url, init] = fetcher.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe('https://x/api/runtimes/v1/runtimes/U1/pause');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>).Authorization).toBe(
      'Bearer token-1',
    );
    expect(init.body).toBe('{"mode":"light"}');
  });

  it("says the service's refusal", async () => {
    const client = agentsLifecycleClient({
      runtimesUrl: 'https://x',
      getAccessToken: () => 'token-1',
      fetch: (async () =>
        new Response(JSON.stringify({ detail: 'It is paused already.' }), {
          status: 409,
        })) as unknown as typeof fetch,
    });
    await expect(client.pause('U1')).rejects.toThrow('It is paused already.');
    await expect(client.pause('U1')).rejects.toBeInstanceOf(RuntimeRefusal);
  });

  it('refuses without a sign-in, asking nothing', async () => {
    const fetcher = vi.fn();
    const client = agentsLifecycleClient({
      runtimesUrl: 'https://x',
      getAccessToken: () => undefined,
      fetch: fetcher as unknown as typeof fetch,
    });
    await expect(client.remove('U1')).rejects.toThrow(HOME_WORDS.signedOut);
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe('the words', () => {
  it('says what a removal ends', () => {
    expect(
      HOME_WORDS.confirmRemoveAgent({
        name: 'Writer',
        sessions: 2,
        alwaysOn: true,
      }),
    ).toBe(
      'Remove Writer (always-on)? Its 2 sessions are ended, each conversation kept as ended history (readable, never resumed), and its runtime is deleted: this is the only real end, a pause keeps it.',
    );
    expect(HOME_WORDS.hidden(1)).toBe('1 more session: show all');
    // A session paused on its own is not promised back with its agent.
    expect(HOME_WORDS.resumed('Writer')).toContain(
      'one paused on its own still paused',
    );
    expect(HOME_WORDS.sessionResumedWithAgent('A talk', 'Writer')).toContain(
      'resume it once Writer runs',
    );
  });
});
