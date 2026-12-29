/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who a session is for in the chat's title bar: its members, bright when
 * they are in it now, and whoever is in it through a team, present.
 */

import { describe, expect, it } from 'vitest';
import { renderHook } from '@testing-library/react';
import React, { type ReactNode } from 'react';
import {
  ChatSessionHeaderProvider,
  sessionCollaboratorsOf,
  useChatSessionHeader,
  type ChatSessionHeader,
  type SessionMember,
} from '../SessionCollaborators';
import type { PresentPerson } from '../../../portable/sessionPresence';

const members: SessionMember[] = [
  { kind: 'user', uid: 'bob', name: 'Bob', role: 'Opened it' },
  { kind: 'user', uid: 'carol', name: 'Carol', role: 'Read and write' },
  { kind: 'team', uid: 'team-1', name: 'Team One', role: 'Read' },
];

const person = (uid: string, channels: string[]): PresentPerson => ({
  uid,
  name: uid.toUpperCase(),
  handle: null,
  emoji: '',
  role: 'collaborator',
  channels,
  places: [],
  since: '',
  lastSeen: '',
  connections: 1,
});

describe('sessionCollaboratorsOf', () => {
  it('draws every member, dimmed unless present', () => {
    const drawn = sessionCollaboratorsOf(members, [person('carol', ['web'])]);
    expect(drawn.map(each => [each.id, each.focused])).toEqual([
      ['user:bob', false],
      ['user:carol', true],
      ['team:team-1', false],
    ]);
    expect(drawn[1].detail).toContain('Read and write');
    expect(drawn[1].detail).toContain('here');
    expect(drawn[0].detail).toBe('Opened it');
  });

  it('adds whoever is present through a team, present', () => {
    const drawn = sessionCollaboratorsOf(members, [person('dan', ['cli'])]);
    expect(drawn.at(-1)).toMatchObject({
      id: 'user:dan',
      name: 'DAN',
      focused: true,
    });
    expect(drawn).toHaveLength(4);
  });

  it('gives each person the same colour every time', () => {
    const [first] = sessionCollaboratorsOf(members, []);
    const [again] = sessionCollaboratorsOf(members, [person('bob', ['web'])]);
    expect(first.color).toBe(again.color);
  });
});

describe('useChatSessionHeader', () => {
  const said: ChatSessionHeader = { sessionUid: '01ABC', members };
  const wrapper = ({ children }: { children: ReactNode }) => (
    <ChatSessionHeaderProvider value={said}>
      {children}
    </ChatSessionHeaderProvider>
  );

  it('is the session it was said for, whatever the case', () => {
    const { result } = renderHook(() => useChatSessionHeader('01abc'), {
      wrapper,
    });
    expect(result.current).toBe(said);
  });

  it('is nothing for another thread, or none', () => {
    expect(
      renderHook(() => useChatSessionHeader('01XYZ'), { wrapper }).result
        .current,
    ).toBeNull();
    expect(
      renderHook(() => useChatSessionHeader(undefined), { wrapper }).result
        .current,
    ).toBeNull();
    expect(
      renderHook(() => useChatSessionHeader('01ABC')).result.current,
    ).toBeNull();
  });
});
