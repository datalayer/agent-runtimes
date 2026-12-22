/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Vercel AI's messages of a history or a resume keep who wrote a person's
 * message (`metadata.author`, stamped by the runtime), so a session the
 * agent's owner joined reads with each message's own author.
 *
 * @module protocols/__tests__/vercelAuthors
 */

import { describe, expect, it } from 'vitest';
import { chatMessageOfVercel } from '../VercelAIAdapter';

describe('a Vercel AI message of a history', () => {
  it('keeps who wrote a person’s message, none on an answer', () => {
    const drawn = [
      {
        id: 'u1',
        role: 'user',
        parts: [{ type: 'text', text: 'Is it in stock?' }],
        metadata: {
          author: {
            kind: 'person',
            uid: 'bob',
            name: 'Bob',
            handle: 'bob',
            emoji: '🐢',
          },
        },
      },
      {
        id: 'a1',
        role: 'assistant',
        parts: [{ type: 'text', text: 'Yes.' }],
      },
      {
        id: 'u2',
        role: 'user',
        parts: [{ type: 'text', text: 'Thanks' }],
        metadata: {
          author: { kind: 'local', uid: 'local', name: 'You', handle: null },
        },
      },
      {
        id: 'u3',
        role: 'user',
        parts: [{ type: 'text', text: 'Before authors' }],
        metadata: { author: null },
      },
      { id: 's1', role: 'system', parts: [{ type: 'text', text: 'x' }] },
    ].map(chatMessageOfVercel);
    expect(
      drawn.map(one => (one ? [one.id, one.content, one.author] : null)),
    ).toEqual([
      [
        'u1',
        'Is it in stock?',
        { kind: 'person', uid: 'bob', name: 'Bob', handle: 'bob', emoji: '🐢' },
      ],
      ['a1', 'Yes.', undefined],
      [
        'u2',
        'Thanks',
        { kind: 'local', uid: 'local', name: 'You', handle: null, emoji: '' },
      ],
      ['u3', 'Before authors', null],
      null,
    ]);
  });
});
