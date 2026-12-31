/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's information as ai-agents answers it, said in words, its people
 * with who is in it now, and where its name is changed.
 */

import { describe, expect, it, vi } from 'vitest';
import {
  checkedName,
  DEFAULT_SESSION_MODE,
  durationSaid,
  faceSaid,
  modeDescribed,
  modeOf,
  modeSaid,
  renameWayOf,
  SESSION_MODE_WORDS,
  SESSION_MODES,
  SESSION_NAME_LIMIT,
  sessionInfoOf,
  sessionPeopleOf,
  tokensSaid,
} from '../sessionInfo';
import { endedSessionsClient } from '../sessions';

const ADDRESS = '01MAVTJ536ESQ995ENYBKW7ENX:01MAX83WY06HMY05DK5HVNFQJS';

const answered = {
  success: true,
  address: ADDRESS,
  agent_uid: '01MAVTJ536ESQ995ENYBKW7ENX',
  session_uid: '01MAX83WY06HMY05DK5HVNFQJS',
  name: 'Invoices of December',
  state: 'open',
  mode: 'team',
  agent: {
    agentspec_uid: 'spec',
    spec_id: 'accountant',
    name: 'Accountant',
    slug: 'acc',
    deployment_uid: 'dep',
    always_on: true,
  },
  runs_as: { uid: 'org-1', handle: '', name: '', avatar_url: '' },
  person: {
    uid: 'ada',
    handle: 'ada',
    name: 'Ada',
    avatar_url: 'https://a/ada.png',
  },
  you: {
    standing: 'person',
    level: 'execute',
    may_share: true,
    may_rename: true,
  },
  opened_at: '2027-01-01T10:00:00Z',
  last_activity_at: '2027-01-01T11:00:00Z',
  paused_at: '',
  ended_at: '',
  duration_seconds: 3600,
  turns: 7,
  usage: {
    input_tokens: 12000,
    output_tokens: 3400,
    reasoning_tokens: 900,
    requests: 9,
    tool_calls: 4,
  },
  credits: 1.234,
  runtime: {
    uid: 'rt-1',
    engine: 'datalayer',
    environment: 'ai-agents-env',
    image: 'reg/ai-agents:1.2',
  },
  sharing: {
    audience: 'shared',
    shared_by: { uid: 'ada', handle: 'ada', name: 'Ada', avatar_url: '' },
    with: [
      {
        kind: 'user',
        uid: 'bob',
        handle: 'bob',
        name: '',
        avatar_url: '',
        level: 'view',
      },
    ],
  },
  collaborators: [
    {
      kind: 'user',
      uid: 'bob',
      handle: 'bob',
      name: '',
      avatar_url: '',
      level: 'execute',
    },
    {
      kind: 'team',
      uid: 'team-1',
      handle: 'finance',
      name: 'Finance',
      avatar_url: '',
      level: 'view',
    },
  ],
};

describe('a session’s mode', () => {
  it('is team or session, and a sentence for an answer that says none or another', () => {
    expect(SESSION_MODES).toEqual(['team', 'session']);
    expect(DEFAULT_SESSION_MODE).toBe('team');
    expect(modeOf('team')).toBe('team');
    expect(modeOf('session')).toBe('session');
    for (const none of [undefined, null, '']) {
      expect(() => modeOf(none)).toThrow(
        'A session says its mode (team or session); this one says none.',
      );
    }
    expect(() => modeOf('shared')).toThrow(
      /A session's mode is one of team, session, not "shared"/,
    );
  });

  it('is said in plain words, with what it is in a line', () => {
    expect(modeSaid('team')).toBe('Team mode');
    expect(modeSaid('session')).toBe('Session mode');
    expect(modeDescribed('team')).toBe(
      'Each agent keeps its own session; agents work together by messages.',
    );
    expect(modeDescribed('session')).toBe(
      'One shared session: every agent in it reads the whole of it.',
    );
    expect(Object.keys(SESSION_MODE_WORDS)).toEqual([...SESSION_MODES]);
  });

  it('rides on the session’s information, which is refused when it says none', () => {
    expect(sessionInfoOf(answered).mode).toBe('team');
    expect(sessionInfoOf({ ...answered, mode: 'session' }).mode).toBe(
      'session',
    );
    expect(() => sessionInfoOf({ ...answered, mode: undefined })).toThrow(
      /this one says none/,
    );
    expect(() => sessionInfoOf({ ...answered, mode: 'solo' })).toThrow(
      /A session's mode is one of/,
    );
  });
});

describe('sessionInfoOf', () => {
  it('reads the whole answer', () => {
    const info = sessionInfoOf(answered);
    expect(info.address).toBe(ADDRESS);
    expect(info.agent).toMatchObject({ name: 'Accountant', alwaysOn: true });
    expect(info.you).toEqual({
      standing: 'person',
      level: 'execute',
      mayShare: true,
      mayRename: true,
    });
    expect(info.usage).toMatchObject({
      inputTokens: 12000,
      outputTokens: 3400,
      reasoningTokens: 900,
      totalTokens: 15400,
    });
    expect(info.credits).toBe(1.234);
    expect(info.runtime).toEqual({
      uid: 'rt-1',
      engine: 'datalayer',
      environment: 'ai-agents-env',
      image: 'reg/ai-agents:1.2',
    });
    expect(info.sharing.sharedBy?.uid).toBe('ada');
    expect(info.collaborators).toHaveLength(2);
  });

  it('says none for what is unknown', () => {
    const info = sessionInfoOf({
      ...answered,
      usage: {},
      credits: null,
      runtime: null,
      duration_seconds: null,
    });
    expect(info.usage).toBeNull();
    expect(info.credits).toBeNull();
    expect(info.runtime).toBeNull();
    expect(info.durationSeconds).toBeNull();
  });

  it('refuses an unknown state and a missing address', () => {
    expect(() => sessionInfoOf({ ...answered, state: 'gone' })).toThrow(
      /open, paused or ended/,
    );
    expect(() => sessionInfoOf({ ...answered, address: '' })).toThrow(
      /without its address/,
    );
  });
});

describe('words', () => {
  it('says a duration in its two largest units', () => {
    expect(durationSaid(null)).toBe('—');
    expect(durationSaid(0)).toBe('0s');
    expect(durationSaid(45)).toBe('45s');
    expect(durationSaid(725)).toBe('12m 5s');
    expect(durationSaid(3600)).toBe('1h');
    expect(durationSaid(12_000)).toBe('3h 20m');
    expect(durationSaid(187_200)).toBe('2d 4h');
  });

  it('says tokens short', () => {
    expect(tokensSaid(0)).toBe('0');
    expect(tokensSaid(812)).toBe('812');
    expect(tokensSaid(12_400)).toBe('12k');
    expect(tokensSaid(1_500)).toBe('1.5k');
    expect(tokensSaid(3_100_000)).toBe('3.1M');
  });

  it('names somebody by name, handle, else a short uid', () => {
    expect(faceSaid({ uid: 'u', handle: 'h', name: 'N' })).toBe('N');
    expect(faceSaid({ uid: 'u', handle: 'h', name: '' })).toBe('@h');
    expect(faceSaid({ uid: '0123456789', handle: '', name: '' })).toBe(
      '01234567…',
    );
  });
});

describe('sessionPeopleOf', () => {
  it('lists each once, present ones lit, agents last', () => {
    const people = sessionPeopleOf(
      sessionInfoOf(answered),
      [{ uid: 'bob' }, { uid: 'eve', name: 'Eve' }],
      [{ uid: 'agent-1', name: 'Researcher (agent)', working: true }],
    );
    expect(people.map(one => [one.id, one.present, one.role])).toEqual([
      ['user:ada', false, 'Opened it'],
      ['user:bob', true, 'Read'],
      ['team:team-1', false, 'Collaborator · Read'],
      ['user:eve', true, 'Here now'],
      ['agent:agent-1', true, 'Working'],
    ]);
  });

  it('draws an agent in it now once, as an agent, never as a person', () => {
    const people = sessionPeopleOf(
      sessionInfoOf(answered),
      [
        { uid: 'eve', name: 'Eve' },
        // At work: in the presence and among the agents.
        { uid: 'agent-1', name: 'Researcher', kind: 'agent' },
        // Listed by the presence without its kind, but one of the agents.
        { uid: 'agent-2', name: 'Writer' },
        // Attached, not answered yet: in the presence alone.
        { uid: 'claude-1', name: 'Claude Code', kind: 'agent' },
      ],
      [
        { uid: 'agent-1', name: 'Researcher (agent)', working: true },
        { uid: 'agent-2', name: 'Writer (agent)', working: false },
      ],
    );
    expect(people.map(one => [one.id, one.kind, one.role])).toEqual([
      ['user:ada', 'user', 'Opened it'],
      ['user:bob', 'user', 'Read'],
      ['team:team-1', 'team', 'Collaborator · Read'],
      ['user:eve', 'user', 'Here now'],
      ['agent:agent-1', 'agent', 'Working'],
      ['agent:agent-2', 'agent', 'Answered here'],
      ['agent:claude-1', 'agent', 'Here now'],
    ]);
  });

  it('draws an attached agent that is away as away, unlit, once', () => {
    const people = sessionPeopleOf(
      sessionInfoOf(answered),
      [{ uid: 'claude-1', name: 'Claude Code', kind: 'agent' }],
      [],
      [
        { uid: 'codex-1', name: 'Codex' },
        // Present and listed away at once (a stale list): present wins.
        { uid: 'claude-1', name: 'Claude Code' },
      ],
    );
    expect(
      people.slice(-2).map(one => [one.id, one.present, one.role]),
    ).toEqual([
      ['agent:claude-1', true, 'Here now'],
      ['agent:codex-1', false, 'Away'],
    ]);
  });

  it('draws an agent that answered, then went away, as away, last', () => {
    const people = sessionPeopleOf(
      sessionInfoOf(answered),
      [{ uid: 'copilot-1', name: 'Copilot', kind: 'agent' }],
      [
        { uid: 'codex-1', name: 'Codex', working: false },
        { uid: 'claude-1', name: 'Claude Code', working: true },
        { uid: 'agent-2', name: 'Writer (agent)', working: false },
        { uid: 'copilot-1', name: 'Copilot', working: false },
      ],
      [
        { uid: 'codex-1', name: 'Codex' },
        { uid: 'claude-1', name: 'Claude Code' },
        // Present and listed away at once (a stale list): present wins.
        { uid: 'copilot-1', name: 'Copilot' },
      ],
    );
    expect(
      people.slice(-4).map(one => [one.id, one.present, one.role]),
    ).toEqual([
      ['agent:agent-2', false, 'Answered here'],
      ['agent:copilot-1', false, 'Answered here'],
      ['agent:codex-1', false, 'Away'],
      ['agent:claude-1', false, 'Away'],
    ]);
    expect(people.filter(one => one.id === 'agent:codex-1')).toHaveLength(1);
  });
});

describe('renaming', () => {
  it('renames an ended session at the platform, any other on its runtime', () => {
    expect(renameWayOf('ended')).toBe('platform');
    expect(renameWayOf('open')).toBe('runtime');
    expect(renameWayOf('paused')).toBe('runtime');
  });

  it('trims a name and refuses one too long', () => {
    expect(checkedName('  Q4  ')).toBe('Q4');
    expect(checkedName('')).toBe('');
    expect(() => checkedName('x'.repeat(SESSION_NAME_LIMIT + 1))).toThrow(
      /at most 200/,
    );
  });

  it('asks ai-agents for the information and the rename of an ended session', async () => {
    const fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const said = String(url);
      if (said.endsWith('/info'))
        return new Response(JSON.stringify(answered), { status: 200 });
      return new Response(
        JSON.stringify({
          success: true,
          address: ADDRESS,
          name: JSON.parse(String(init?.body)).name,
        }),
        { status: 200 },
      );
    });
    const client = endedSessionsClient({
      aiAgentsUrl: 'https://p',
      getAccessToken: () => 't',
      fetch,
    });
    expect((await client.info(ADDRESS)).name).toBe('Invoices of December');
    expect(await client.rename(ADDRESS, ' Closed ')).toBe('Closed');
    const [url, init] = fetch.mock.calls[1];
    expect(String(url)).toBe(
      `https://p/api/ai-agents/v1/agents/sessions/${encodeURIComponent(ADDRESS)}`,
    );
    expect(init?.method).toBe('PATCH');
    expect((init?.headers as Record<string, string>).Authorization).toBe(
      'Bearer t',
    );
  });
});
