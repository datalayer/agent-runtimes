/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent as the author of a message in another's session: read from what
 * the runtime stamps (`{kind: "agent", uid, name, emoji, session, runs_as}`,
 * and for a person's attached agent its `client` and `sponsor`), and
 * said as "Name (agent)" or "Claude Code (agent), with Ann".
 */

import { describe, expect, it } from 'vitest';
import {
  agentSaidBy,
  channelSaidBy,
  messageAuthorOf,
  runsAsSaid,
} from './authors';

const AGENT = '01JRESEARCHER0000000000000';
const SESSION = `${AGENT}:01JSESSION00000000000000000`;

const researcher = {
  kind: 'agent',
  uid: AGENT,
  name: 'Researcher',
  handle: null,
  emoji: '🔎',
  session: SESSION,
  runs_as: { kind: 'organization', handle: 'pharmacie-bayart' },
};

describe('a person whose question came through a client', () => {
  const eric = { kind: 'person', uid: 'u-1', name: 'Eric', handle: 'eric' };

  it('keeps the client it came through, and a message of their own says none', () => {
    expect(
      messageAuthorOf({ ...eric, through: ' Claude Code ' })?.through,
    ).toBe('Claude Code');
    expect(messageAuthorOf(eric)).not.toHaveProperty('through');
    expect(messageAuthorOf({ ...eric, through: 7 })).not.toHaveProperty(
      'through',
    );
  });
});

describe('an agent author', () => {
  it('is read with its session and the account it runs as', () => {
    expect(messageAuthorOf(researcher)).toEqual({
      kind: 'agent',
      uid: AGENT,
      name: 'Researcher',
      handle: null,
      emoji: '🔎',
      session: SESSION,
      runs_as: { kind: 'organization', handle: 'pharmacie-bayart' },
    });
  });

  it('never carries a handle, whatever is sent', () => {
    expect(messageAuthorOf({ ...researcher, handle: 'mimic' })?.handle).toBe(
      null,
    );
  });

  it('is nobody without its session or the account it runs as', () => {
    expect(messageAuthorOf({ ...researcher, session: '' })).toBeNull();
    expect(messageAuthorOf({ ...researcher, session: AGENT })).toBeNull();
    expect(messageAuthorOf({ ...researcher, runs_as: undefined })).toBeNull();
    expect(
      messageAuthorOf({
        ...researcher,
        runs_as: { kind: 'robot', handle: 'x' },
      }),
    ).toBeNull();
    expect(
      messageAuthorOf({
        ...researcher,
        runs_as: { kind: 'user', handle: '' },
      }),
    ).toBeNull();
  });

  it('keeps an attached agent’s client and sponsor', () => {
    const attached = messageAuthorOf({
      ...researcher,
      name: 'Claude Code',
      emoji: '',
      runs_as: { kind: 'user', handle: 'ann' },
      client: 'claude-code',
      sponsor: { uid: 'ann-uid', name: 'Ann' },
    });
    expect(attached?.client).toBe('claude-code');
    expect(attached?.sponsor).toEqual({ uid: 'ann-uid', name: 'Ann' });
    expect(agentSaidBy(attached)).toBe('Claude Code (agent), with Ann');
  });

  it('drops a client or sponsor it cannot read', () => {
    const author = messageAuthorOf({
      ...researcher,
      client: 'skynet',
      sponsor: { uid: 'ann-uid' },
    });
    expect(author).not.toBeNull();
    expect(author).not.toHaveProperty('client');
    expect(author).not.toHaveProperty('sponsor');
  });

  it('is said as an agent', () => {
    expect(agentSaidBy(messageAuthorOf(researcher))).toBe('Researcher (agent)');
    expect(channelSaidBy(messageAuthorOf(researcher))).toBe('');
  });

  it('says nothing for a person', () => {
    const person = messageAuthorOf({
      kind: 'person',
      uid: 'ann-uid',
      name: 'Ann',
      handle: 'ann',
      emoji: '',
    });
    expect(person?.kind).toBe('person');
    expect(agentSaidBy(person)).toBe('');
    expect(agentSaidBy(null)).toBe('');
  });

  it('says the account it runs as', () => {
    expect(
      runsAsSaid({ kind: 'team', handle: 'pharmacie-bayart-hensies' }),
    ).toBe('runs as @pharmacie-bayart-hensies');
    expect(runsAsSaid(undefined)).toBe('');
  });
});
