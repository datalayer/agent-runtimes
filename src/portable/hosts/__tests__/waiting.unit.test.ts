/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 *
 * @vitest-environment node
 */

/** What a turn waits for, said while its stream is silent. */

import { describe, expect, it } from 'vitest';

import type { SemanticEvent } from '../../semantic';
import { withApprovals, type Waiting } from '../waiting';

const later = async (ms: number) =>
  new Promise(resolve => setTimeout(resolve, ms));

describe("a turn's events with the approvals it waits for", () => {
  it('says each approval once, while the stream is silent, and every event in order', async () => {
    let held: Waiting | undefined;
    let open!: () => void;
    const gate = new Promise<void>(resolve => (open = resolve));
    let asked = 0;
    const events = withApprovals(
      (async function* (): AsyncGenerator<SemanticEvent> {
        yield { kind: 'text', text: 'a' };
        await gate;
        yield { kind: 'text', text: 'b' };
        yield { kind: 'completion' };
      })(),
      async () => {
        asked += 1;
        if (asked === 1) throw new Error('the store is away');
        return held;
      },
      5,
    );
    expect((await events.next()).value).toEqual({ kind: 'text', text: 'a' });
    expect(asked).toBe(0);
    held = { approvalId: 'ap-1', toolName: 'send_email' };
    expect((await events.next()).value).toEqual({
      kind: 'approval',
      toolCallId: 'ap-1',
      toolName: 'send_email',
    });
    const next = events.next();
    await later(30);
    held = { approvalId: 'ap-2', toolName: 'pay' };
    expect((await next).value).toMatchObject({ toolCallId: 'ap-2' });
    open();
    const rest: SemanticEvent[] = [];
    for await (const event of events) rest.push(event);
    expect(rest).toEqual([{ kind: 'text', text: 'b' }, { kind: 'completion' }]);
  });

  it("passes the stream's failure on, and closes the stream when it is left", async () => {
    const failing = withApprovals(
      (async function* (): AsyncGenerator<SemanticEvent> {
        yield { kind: 'text', text: 'a' };
        throw new Error('cut');
      })(),
      async () => undefined,
      5,
    );
    await failing.next();
    await expect(failing.next()).rejects.toThrow('cut');

    let closed = false;
    for await (const event of withApprovals(
      (async function* (): AsyncGenerator<SemanticEvent> {
        try {
          yield { kind: 'text', text: 'a' };
          yield { kind: 'text', text: 'b' };
        } finally {
          closed = true;
        }
      })(),
      async () => undefined,
    )) {
      expect(event).toEqual({ kind: 'text', text: 'a' });
      break;
    }
    expect(closed).toBe(true);
  });
});
