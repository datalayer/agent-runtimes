/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Agents at work on a mention, from the ui socket's `agent_working` op and
 * the session's presence, and the agents taking part in a session's
 * collaborators stack.
 */

import { describe, expect, it } from 'vitest';
import { emptyUiModel, type UiOp } from '@datalayer/reactor/ui';
import type { AgentWorking } from '../../portable/teamMentions';
import type { PresentPerson } from '../../portable/sessionPresence';
import type { MessageAuthor } from '../../types/messages';
import { sessionCollaboratorsOf } from '../base/SessionCollaborators';
import { routeUiOp } from '../base/uiOps';
import {
  agentWorkingOf,
  agentsTakingPart,
  withAgentWorking,
  workingWithPresence,
} from './agentWorking';

const researcher: AgentWorking = {
  uid: 'R',
  name: 'Researcher',
  emoji: '🔎',
  session: 'R:S1',
  since: '2026-12-29T10:00:00Z',
};

const meta = (body: Record<string, unknown>, id = 'agent_working'): UiOp =>
  ({ op: 'meta', id, body }) as UiOp;

const person = (
  uid: string,
  channels: string[],
  name = uid,
): PresentPerson => ({
  uid,
  name,
  handle: null,
  emoji: '',
  role: 'collaborator',
  channels,
  places: [],
  since: '2026-12-29T10:00:00Z',
  lastSeen: '2026-12-29T10:00:00Z',
  connections: 1,
});

describe('the agent_working op', () => {
  it('says an agent at work, then done', () => {
    expect(agentWorkingOf(meta({ agent_working: researcher }))).toEqual({
      working: researcher,
    });
    expect(agentWorkingOf(meta({ agent_working: null, uid: 'R' }))).toEqual({
      done: 'R',
    });
  });

  it('is nothing for another op', () => {
    expect(agentWorkingOf(meta({ author: 'Ann' }, 'm1'))).toBeNull();
    expect(agentWorkingOf({ op: 'remove', id: 'x' } as UiOp)).toBeNull();
  });

  it('throws for an op that says nobody', () => {
    expect(() => agentWorkingOf(meta({ agent_working: null }))).toThrow();
    expect(() =>
      agentWorkingOf(meta({ agent_working: { uid: 'R', name: 'R' } })),
    ).toThrow();
  });

  it('is routed to the page, never to a message', () => {
    const { routed } = routeUiOp(
      meta({ agent_working: researcher }),
      emptyUiModel(),
      new Set(),
    );
    expect(routed).toEqual({
      to: 'working',
      change: { working: researcher },
    });
  });

  it('keeps those at work by uid', () => {
    const one = withAgentWorking([], { working: researcher });
    expect(one).toEqual([researcher]);
    const again = withAgentWorking(one, {
      working: { ...researcher, since: '2026-12-29T10:05:00Z' },
    });
    expect(again).toHaveLength(1);
    expect(again[0].since).toBe('2026-12-29T10:05:00Z');
    expect(withAgentWorking(again, { done: 'R' })).toEqual([]);
    // Done for one not at work: the same list.
    expect(withAgentWorking(again, { done: 'X' })).toBe(again);
  });
});

describe('agents taking part', () => {
  it('adds an agent the presence lists that no op told', () => {
    const present = [person('ann', ['web']), person('W', ['agent'], 'Writer')];
    expect(workingWithPresence([researcher], present)).toEqual([
      researcher,
      {
        uid: 'W',
        name: 'Writer',
        emoji: '',
        session: '',
        since: '2026-12-29T10:00:00Z',
      },
    ]);
    const working = [researcher];
    expect(workingWithPresence(working, [person('ann', ['web'])])).toBe(
      working,
    );
  });

  it('lists those at work, then the agents that answered', () => {
    const writer: MessageAuthor = {
      kind: 'agent',
      uid: 'W',
      name: 'Writer',
      handle: null,
      emoji: '',
      session: 'W:S2',
      runs_as: { kind: 'user', handle: 'ann' },
    };
    const agents = agentsTakingPart(
      [researcher],
      [
        { author: { ...writer } },
        { author: null },
        {
          author: {
            kind: 'person',
            uid: 'ann',
            name: 'Ann',
            handle: 'ann',
            emoji: '',
          },
        },
        { author: writer },
      ],
    );
    expect(agents.map(one => [one.author.uid, one.working])).toEqual([
      ['R', true],
      ['W', false],
    ]);
  });

  it('draws agents in the stack, bright while one works, never as a person', () => {
    const collaborators = sessionCollaboratorsOf(
      [{ kind: 'user', uid: 'ann', name: 'Ann', role: 'Opened it' }],
      [person('ann', ['web']), person('R', ['agent'], 'Researcher')],
      [
        {
          author: {
            kind: 'agent',
            uid: 'R',
            name: 'Researcher',
            handle: null,
            emoji: '🔎',
            runs_as: { kind: 'organization', handle: 'pharmacie-bayart' },
          },
          working: true,
        },
      ],
    );
    expect(
      collaborators.map(one => [one.id, one.name, one.focused, one.detail]),
    ).toEqual([
      ['user:ann', 'Ann', true, 'Opened it · here · Web'],
      [
        'agent:R',
        'Researcher (agent)',
        true,
        'working · runs as @pharmacie-bayart',
      ],
    ]);
  });
});
