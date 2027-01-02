/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 *
 * @vitest-environment node
 */

/**
 * The in-memory work queue: jobs side by side, in the lanes and orders of
 * the durable one.
 */

import { describe, expect, it, vi } from 'vitest';
import { MemoryWorkQueue, NotYet, SHORTS, type Placement } from '../queue';

describe('MemoryWorkQueue', () => {
  it('acknowledges enqueue before slow work finishes', async () => {
    const queue = new MemoryWorkQueue<number>();
    let release: (() => void) | undefined;
    const handled = vi.fn(
      async () =>
        new Promise<void>(resolve => {
          release = resolve;
        }),
    );
    queue.start(handled);
    await queue.enqueue(1);
    await vi.waitFor(() => expect(handled).toHaveBeenCalledWith(1));
    release?.();
    await queue.stop();
  });

  it('takes a job once under its idempotency key', async () => {
    const queue = new MemoryWorkQueue<string>();
    expect(await queue.enqueue('a', 'ev-1')).toBe(true);
    expect(await queue.enqueue('a', 'ev-1')).toBe(false);
    expect(await queue.ready()).toBe(true);
  });

  it('reports a failed job, drops it and works the next one', async () => {
    const failures: Array<[string, number]> = [];
    const queue = new MemoryWorkQueue<number>({
      onFailure: (error, item) =>
        failures.push([(error as Error).message, item]),
    });
    const done: number[] = [];
    queue.start(async item => {
      if (item === 1) throw new Error('refused');
      done.push(item);
    });
    await queue.enqueue(1);
    await queue.enqueue(2);
    await vi.waitFor(() => expect(done).toEqual([2]));
    expect(failures).toEqual([['refused', 1]]);
    await queue.stop();
  });
});

describe('the jobs of a MemoryWorkQueue, side by side', () => {
  type Item = Placement & { name: string };
  const turn = (name: string, order?: string): Item => ({
    lane: 'turn',
    name,
    order,
  });
  const short = (name: string, order?: string): Item => ({
    lane: 'short',
    name,
    order,
  });

  /** A started queue whose jobs are held until they are let go. */
  function held(turns = 2) {
    const started: string[] = [];
    const gates = new Map<string, () => void>();
    const queue = new MemoryWorkQueue<Item>({
      placementOf: ({ lane, order }) => ({ lane, order }),
      turns,
    });
    queue.start(async ({ name }) => {
      started.push(name);
      await new Promise<void>(resolve => gates.set(name, resolve));
    });
    return {
      queue,
      release: (name: string) => gates.get(name)?.(),
      started,
    };
  }

  it('keeps places for the jobs that are no turns, and frees a turn for the next', async () => {
    const { queue, release, started } = held();
    for (const name of ['t0', 't1', 't2']) await queue.enqueue(turn(name));
    for (let index = 0; index <= SHORTS; index += 1)
      await queue.enqueue(short(`s${index}`));
    await vi.waitFor(() => expect(started).toHaveLength(2 + SHORTS));
    expect(started).not.toContain('t2');
    expect(started).not.toContain(`s${SHORTS}`);
    release('t0');
    await vi.waitFor(() => expect(started).toContain('t2'));
  });

  it('works the jobs of one order one at a time, as enqueued, beside the others', async () => {
    const { queue, release, started } = held(16);
    await queue.enqueue(turn('first', 'thread'));
    await queue.enqueue(short('second', 'thread'));
    await queue.enqueue(turn('other', 'another thread'));
    await vi.waitFor(() => expect(started).toEqual(['first', 'other']));
    release('first');
    await vi.waitFor(() =>
      expect(started).toEqual(['first', 'other', 'second']),
    );
  });

  it('tries again what cannot be done yet, the later jobs of its order still behind it', async () => {
    const failures: unknown[] = [];
    const queue = new MemoryWorkQueue<Item>({
      onFailure: error => failures.push(error),
      placementOf: ({ lane, order }) => ({ lane, order }),
    });
    const seen: string[] = [];
    queue.start(async ({ name }) => {
      seen.push(name);
      if (name === 'asked' && seen.length < 3)
        throw new NotYet('The turn still runs.', 1);
    });
    await queue.enqueue(short('asked', 'approval'));
    await queue.enqueue(short('decided', 'approval'));
    await vi.waitFor(() =>
      expect(seen).toEqual(['asked', 'asked', 'asked', 'decided']),
    );
    expect(failures).toEqual([]);
  });

  it('starts nothing once stopped, and waits for the running jobs within its bound', async () => {
    const { queue, release, started } = held(1);
    await queue.enqueue(turn('running'));
    await queue.enqueue(turn('waiting'));
    await vi.waitFor(() => expect(started).toEqual(['running']));
    let stopped = false;
    const stopping = queue.stop().then(() => (stopped = true));
    await new Promise(resolve => setTimeout(resolve, 10));
    expect(stopped).toBe(false);
    release('running');
    await stopping;
    expect(started).toEqual(['running']);

    const endless = new MemoryWorkQueue<number>({ stopMs: 10 });
    endless.start(() => new Promise(() => undefined));
    await endless.enqueue(1);
    await endless.stop();
  });
});
