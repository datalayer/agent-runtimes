/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A deployed agent's page opens on the conversation its runtime's agent
 * holds: a turn a personal agent asked over PAP is drawn without what the
 * runtime told the agent before it.
 */

import { describe, expect, it } from 'vitest';
import { extractChatMessagesFromFullContext } from './fullContextMessages';

const PREAMBLE =
  '<asked-for>Asked over PAP by the personal agent https://core1.datalayer.run/api/iam/v1/poppy/agents/01M4/agent.json for a person signed in here, their account 01JV, who granted it: orders:read, orders:write.</asked-for>';

const drawn = (messages: Array<Record<string, unknown>>) =>
  extractChatMessagesFromFullContext({ messages }).map(m => [
    m.role,
    m.content,
  ]);

describe('a conversation drawn from the agent it is held by', () => {
  it("draws a personal agent's question in the person's words only", () => {
    expect(
      drawn([
        {
          role: 'user',
          content: `${PREAMBLE}\n\nExchange order ord_7Hk2 for size L.`,
        },
        { role: 'assistant', content: 'Proposed to you: size L.' },
      ]),
    ).toEqual([
      ['user', 'Exchange order ord_7Hk2 for size L.'],
      ['assistant', 'Proposed to you: size L.'],
    ]);
  });

  it('draws what a person typed, and what the agent said, as they are', () => {
    const said = `${PREAMBLE} is what it was told.`;
    expect(
      drawn([
        { role: 'user', content: 'Do you exchange jackets?' },
        { role: 'assistant', content: said },
      ]),
    ).toEqual([
      ['user', 'Do you exchange jackets?'],
      ['assistant', said],
    ]);
  });

  it('refuses a preamble that never closes', () => {
    expect(() =>
      drawn([{ role: 'user', content: '<asked-for>Asked over PAP by…' }]),
    ).toThrow(/never closes/);
  });

  it("keeps who wrote each person's message, and none on an answer", () => {
    const messages = extractChatMessagesFromFullContext({
      messages: [
        {
          role: 'user',
          content: 'Is the jacket in stock?',
          author: {
            kind: 'person',
            uid: 'bob',
            name: 'Bob',
            handle: 'bob',
            emoji: '🐢',
          },
        },
        { role: 'assistant', content: 'Yes.' },
        {
          role: 'user',
          content: 'Joining to help.',
          author: { kind: 'person', uid: 'ada', name: 'Ada', handle: null },
        },
        { role: 'user', content: 'Said before authors.', author: null },
      ],
    });
    expect(messages.map(one => one.author)).toEqual([
      { kind: 'person', uid: 'bob', name: 'Bob', handle: 'bob', emoji: '🐢' },
      undefined,
      { kind: 'person', uid: 'ada', name: 'Ada', handle: null, emoji: '' },
      null,
    ]);
  });

  it('leaves system messages out', () => {
    expect(drawn([{ role: 'system', content: 'You are…' }])).toEqual([]);
  });
});
