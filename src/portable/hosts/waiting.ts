/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a turn waits for, said while its stream is silent.
 *
 * @module portable/hosts/waiting
 */

import { setTimeout } from 'node:timers/promises';

import type { SemanticEvent } from '../semantic';

/** An approval a turn waits for, as its delivery named it. */
export type Waiting = Readonly<{ approvalId: string; toolName: string }>;

/** How long a turn's stream is silent before its turn is asked what it waits for. */
export const SILENT_MS = 2_000;

/**
 * A turn's events, and the approvals it waits for: a call held for approval
 * says nothing on the stream until it is decided, so that the answer would
 * stay empty. Datalayer's delivery does say it, in any worker, and leaves it
 * on the turn's record (`waiting`), read here only while the stream is silent.
 * Each approval is said once, as the event the stream would have carried.
 */
export async function* withApprovals(
  updates: AsyncIterable<SemanticEvent>,
  waiting: () => Promise<Waiting | undefined>,
  silentMs = SILENT_MS,
): AsyncGenerator<SemanticEvent> {
  const events = updates[Symbol.asyncIterator]();
  let said: string | undefined;
  let next: Promise<IteratorResult<SemanticEvent>> | undefined;
  try {
    for (;;) {
      next ??= events.next();
      const silence = new AbortController();
      const event = await Promise.race([
        next,
        setTimeout(silentMs, undefined, { signal: silence.signal }).catch(
          () => undefined,
        ),
      ]).finally(() => silence.abort());
      if (event) {
        next = undefined;
        if (event.done) return;
        yield event.value;
        continue;
      }
      const held = await waiting().catch(() => undefined); // asked again at the next silence
      if (!held || held.approvalId === said) continue;
      said = held.approvalId;
      yield {
        kind: 'approval',
        toolCallId: held.approvalId,
        toolName: held.toolName,
      };
    }
  } finally {
    // Left while an event is awaited: the stream closes when that one comes.
    next?.catch(() => undefined);
    const closed = events.return?.();
    if (next) closed?.catch(() => undefined);
    else await closed;
  }
}
