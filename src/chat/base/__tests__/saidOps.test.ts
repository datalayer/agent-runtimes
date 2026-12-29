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
import { routeUiOp, saidOf, saidOnOwnRun } from '../uiOps';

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

describe('a mention refused, told to its poster alone', () => {
  const refusal: UiOp = {
    v: 1,
    op: 'meta',
    scope: 'S1',
    id: 'r1',
    body: {
      said: {
        id: 'r1',
        role: 'assistant',
        content: '@researcher was not run: you may not run it.',
      },
      // The poster's uid, with no agent author: what a turn of their own says.
      by: 'ada',
      only_for: 'user:ada',
    },
  } as UiOp;

  it('keeps who it is told to', () => {
    expect(saidOf(refusal)).toEqual({
      id: 'r1',
      role: 'assistant',
      text: '@researcher was not run: you may not run it.',
      author: null,
      by: 'ada',
      onlyFor: 'user:ada',
    });
  });

  it('is drawn for its poster, never taken for their own run', () => {
    expect(saidOnOwnRun(saidOf(refusal)!, 'ada')).toBe(false);
  });

  it('leaves a turn of the viewer’s own undrawn, and draws the others', () => {
    const own = saidOf(
      said('u2', { role: 'user', content: 'Hi', author: ADA }),
    )!;
    expect(saidOnOwnRun(own, 'ada')).toBe(true);
    expect(saidOnOwnRun(own, 'bob')).toBe(false);
    const answer = saidOf(
      said('a3', {
        role: 'assistant',
        content: 'Done',
      }),
    )!;
    expect(saidOnOwnRun(answer, 'ada')).toBe(true);
    expect(
      saidOnOwnRun(
        { ...own, author: { ...ADA, kind: 'agent' } } as never,
        'ada',
      ),
    ).toBe(false);
  });

  it('throws for a reader that is not a string', () => {
    expect(() =>
      saidOf({
        ...refusal,
        body: { ...(refusal.body as object), only_for: 7 },
      } as UiOp),
    ).toThrow(/not a message said/);
  });
});
