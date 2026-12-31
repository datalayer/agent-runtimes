/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the members of a session's agent team post in it, as the platform
 * tells it (`team_post` on `session:<address>`), and each message said once.
 */

import { describe, expect, it } from 'vitest';
import {
  POSTS_REMEMBERED,
  PostsSaidOnce,
  sessionPostOf,
  sessionPostsChannel,
} from '../sessionPosts';

const RESEARCHER = {
  kind: 'agent',
  uid: '01JAGENT0000000000000000BB',
  name: 'Researcher',
  handle: null,
  emoji: '🔬',
  session: '01JAGENT0000000000000000BB:01JSESSION0000000000000001',
  runs_as: { kind: 'user', handle: 'ada' },
};

const post = (text: string, more: Record<string, unknown> = {}) => ({
  session: '01JA:01JS',
  author: RESEARCHER,
  text,
  message_id: 'm-2',
  reply_to: 'm-1',
  late: false,
  progress: false,
  ...more,
});

describe('a session posts channel', () => {
  it('is the session address, upper case', () => {
    expect(sessionPostsChannel(' 01ja:01js ')).toBe('session:01JA:01JS');
  });
});

describe('a post', () => {
  it('is read whole from the event', () => {
    expect(sessionPostOf(post('Half way', { progress: true }))).toEqual({
      id: 'm-2',
      replyTo: 'm-1',
      text: 'Half way',
      author: RESEARCHER,
      late: false,
      progress: true,
    });
  });

  it('is none for what is no agent post', () => {
    expect(sessionPostOf(null)).toBeNull();
    expect(sessionPostOf('x')).toBeNull();
    expect(sessionPostOf(post('  '))).toBeNull();
    expect(sessionPostOf(post('x', { message_id: '' }))).toBeNull();
    expect(
      sessionPostOf(post('x', { author: { kind: 'user', uid: 'ada' } })),
    ).toBeNull();
  });
});

describe('an agent message that comes both ways', () => {
  it('is drawn once, whichever came first', () => {
    const once = new PostsSaidOnce();
    expect(once.draws('post', RESEARCHER.uid, 'Found it')).toBe(true);
    expect(
      once.draws('socket', RESEARCHER.uid.toLowerCase(), 'Found  it'),
    ).toBe(false);
    // The same words again are a message of their own.
    expect(once.draws('socket', RESEARCHER.uid, 'Found it')).toBe(true);
    expect(once.draws('socket', RESEARCHER.uid, 'Found it')).toBe(true);
    expect(once.draws('post', 'ANOTHER', 'Found it')).toBe(true);
  });

  it('remembers a bounded number', () => {
    const once = new PostsSaidOnce();
    expect(once.draws('post', 'A', 'first')).toBe(true);
    for (let at = 0; at < POSTS_REMEMBERED; at += 1) {
      once.draws('post', 'A', `post ${at}`);
    }
    // Forgotten: its other way is drawn as a new message.
    expect(once.draws('socket', 'A', 'first')).toBe(true);
  });
});
