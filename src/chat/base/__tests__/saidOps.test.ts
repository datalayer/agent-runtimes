/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A message a turn added, told to everybody connected to the session on
 * its ui socket as the turn ends — a `meta` op `{said, by}` — goes to the
 * conversation, with its author; a `meta` op that says a message's author
 * goes to the messages as before.
 */

import { describe, expect, it } from 'vitest';
import { emptyUiModel, type UiOp } from '@datalayer/reactor/ui';
import { routeUiOp, saidOf } from '../uiOps';

const ADA = {
  kind: 'person',
  uid: 'ada',
  name: 'Ada Lovelace',
  handle: 'ada',
  emoji: '🦊',
};

function said(id: string, message: Record<string, unknown>, by = 'ada'): UiOp {
  return {
    v: 1,
    op: 'meta',
    scope: 'S1',
    id,
    body: { said: { id, ...message }, by },
  } as UiOp;
}

describe('a message said on the ui socket', () => {
  it('is a person’s message with its author, emoji and all', () => {
    expect(
      saidOf(
        said('u2', {
          role: 'user',
          content: 'Ada joins in',
          name: 'Ada Lovelace',
          author: ADA,
        }),
      ),
    ).toEqual({
      id: 'u2',
      role: 'user',
      text: 'Ada joins in',
      author: ADA,
      by: 'ada',
    });
  });

  it('is the agent’s answer, with no author', () => {
    expect(
      saidOf(said('a2', { role: 'assistant', content: 'Hello Ada' })),
    ).toEqual({
      id: 'a2',
      role: 'assistant',
      text: 'Hello Ada',
      author: null,
      by: 'ada',
    });
  });

  it('reads an author stamped before emojis with none', () => {
    const { emoji: _emoji, ...before } = ADA;
    expect(
      saidOf(said('u3', { role: 'user', content: 'Hi', author: before }))
        ?.author,
    ).toEqual({ ...before, emoji: '' });
  });

  it('is none for a meta op that says a message’s author', () => {
    const op = {
      v: 1,
      op: 'meta',
      scope: 'S1',
      id: 'm1',
      body: { author: 'Researcher' },
    } as UiOp;
    expect(saidOf(op)).toBeNull();
    expect(routeUiOp(op, emptyUiModel(), new Set()).routed).toEqual({
      to: 'messages',
      op,
    });
  });

  it('goes to the conversation', () => {
    const op = said('u2', { role: 'user', content: 'Hi', author: ADA });
    expect(routeUiOp(op, emptyUiModel(), new Set()).routed).toEqual({
      to: 'said',
      said: { id: 'u2', role: 'user', text: 'Hi', author: ADA, by: 'ada' },
    });
  });

  it('throws for what is not a message said', () => {
    expect(() => saidOf(said('u2', { role: 'system', content: 'x' }))).toThrow(
      /not a message said/,
    );
    expect(() =>
      saidOf({
        v: 1,
        op: 'meta',
        scope: 'S1',
        id: 'other',
        body: { said: { id: 'u2', role: 'user', content: 'x' }, by: 'ada' },
      } as UiOp),
    ).toThrow(/not a message said/);
    expect(() =>
      saidOf({
        v: 1,
        op: 'meta',
        scope: 'S1',
        id: 'u2',
        body: { said: { id: 'u2', role: 'user', content: 'x' } },
      } as UiOp),
    ).toThrow(/not a message said/);
  });
});
