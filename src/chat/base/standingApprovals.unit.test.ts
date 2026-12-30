/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the chat shows approved for a conversation.
 *
 * The case behind it: a skill approved inline stands in its conversation
 * alone, yet the chat kept showing it approved in a new chat with the same
 * agent, where the runtime asks again.
 */

import { describe, expect, it } from 'vitest';
import {
  approvedSkillsShown,
  approvedToolsShown,
  noStanding,
  noteStanding,
  standingIn,
} from './standingApprovals';

describe('an approval that stands in a conversation', () => {
  it('is shown in the conversation it was given in', () => {
    let notes = noStanding();
    notes = noteStanding(notes, 'thread-a', { kind: 'skill', skill: 'pdf' });
    notes = noteStanding(notes, 'thread-a', {
      kind: 'tool',
      server: 'github',
      tool: 'create_issue',
    });
    const here = standingIn(notes, 'thread-a');
    expect([...here.skills]).toEqual(['pdf']);
    expect([...(here.tools.get('github') ?? [])]).toEqual(['create_issue']);
    expect([
      ...approvedSkillsShown(new Set(['csv']), new Map(), notes, 'thread-a'),
    ]).toEqual(['csv', 'pdf']);
    const tools = approvedToolsShown(
      new Map([['github', new Set(['get_me'])]]),
      notes,
      'thread-a',
    );
    expect([...(tools.get('github') ?? [])].sort()).toEqual([
      'create_issue',
      'get_me',
    ]);
  });

  it('is not shown in a new chat with the same agent', () => {
    let notes = noStanding();
    notes = noteStanding(notes, 'thread-a', { kind: 'skill', skill: 'pdf' });
    notes = noteStanding(notes, 'thread-a', {
      kind: 'tool',
      server: 'github',
      tool: 'create_issue',
    });
    const there = standingIn(notes, 'thread-b');
    expect(there.skills.size).toBe(0);
    expect(there.tools.size).toBe(0);
    expect([
      ...approvedSkillsShown(new Set(['csv']), new Map(), notes, 'thread-b'),
    ]).toEqual(['csv']);
    const agentWide = new Map([['github', new Set(['get_me'])]]);
    expect(approvedToolsShown(agentWide, notes, 'thread-b')).toBe(agentWide);
  });

  it('given in a new conversation drops what stood in the one before', () => {
    let notes = noStanding();
    notes = noteStanding(notes, 'thread-a', { kind: 'skill', skill: 'pdf' });
    notes = noteStanding(notes, 'thread-b', { kind: 'skill', skill: 'csv' });
    expect([...standingIn(notes, 'thread-b').skills]).toEqual(['csv']);
    expect(standingIn(notes, 'thread-a').skills.size).toBe(0);
  });

  it("follows the menu's own word, in any conversation", () => {
    let notes = noStanding();
    notes = noteStanding(notes, 'thread-a', { kind: 'skill', skill: 'pdf' });
    // Approved switched off in the menu: not shown, though it stood.
    expect([
      ...approvedSkillsShown(
        new Set(['csv']),
        new Map([['pdf', false]]),
        notes,
        'thread-a',
      ),
    ]).toEqual(['csv']);
    // Approved switched on in the menu: the agent's, shown in every chat.
    expect([
      ...approvedSkillsShown(
        new Set(),
        new Map([['csv', true]]),
        notes,
        'thread-b',
      ),
    ]).toEqual(['csv']);
  });
});
