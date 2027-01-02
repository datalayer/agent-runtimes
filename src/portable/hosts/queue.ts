/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A host's work queue: where a job is worked and after which others, shared
 * by the durable queue (`solrQueue`) and its in-memory stand-in.
 *
 * A worker works many jobs side by side. Each job has a lane: turns, which
 * mostly wait (on a model, a tool, a person's approval), take at most
 * `turns` places; everything else (a delivery, a button, a page) has `SHORTS`
 * places of its own, so no number of turns holds it up. Jobs that name the
 * same order (one conversation, one approval) are worked one at a time, as
 * they were enqueued: the oldest not finished holds back the others, also
 * while it waits to be tried again.
 *
 * @module portable/hosts/queue
 */

import type { DeliveryJob } from './deliveries';

export interface WorkQueue<T> {
  /**
   * Persist one job. With an idempotency key (a host event or action id), a
   * second job under the same key is not enqueued: `false`.
   */
  enqueue(item: T, idempotencyKey?: string): Promise<boolean>;
  /** Whether the queue can take durable work now: what readiness reports. */
  ready(): Promise<boolean>;
  start(handler: (item: T) => Promise<void>): void;
  stop(): Promise<void>;
}

/** The places of the jobs that are no turns. */
export const SHORTS = 8;

/** Turns worked at once by one worker, unless it says otherwise. */
export const TURNS = 16;

/** How long `stop` waits for the running jobs: under a pod's 60 seconds of grace. */
export const STOP_MS = 50_000;

/** Where a job is worked, and after which others. */
export type Placement = Readonly<{
  lane: 'turn' | 'short';
  /** Jobs of one order are worked one at a time, as enqueued; without one, a job waits for none. */
  order?: string;
}>;

/** What every queue is told of its jobs and its worker. */
export type PlacementOptions<T> = Readonly<{
  /** Without it, every job is a turn that waits for no other. */
  placementOf?: (item: T) => Placement;
  /** Turns worked at once by this worker. */
  turns?: number;
  /** How long `stop` waits for the running jobs. */
  stopMs?: number;
}>;

/**
 * Thrown by a handler whose job cannot be done yet, though nothing failed:
 * the job is put back for `afterMs`, no attempt counted.
 */
export class NotYet extends Error {
  constructor(
    message: string,
    readonly afterMs = 2_000,
  ) {
    super(message);
    this.name = 'NotYet';
  }
}

/** A delivery never waits for a turn: only for an earlier one on the same approval, or session. */
export function deliveryPlacement({
  delivery,
  hostUid,
}: DeliveryJob): Placement {
  const about =
    delivery.event === 'turn.completed'
      ? `session:${delivery.payload.session_uid}`
      : `approval:${delivery.payload.approval_id}`;
  return { lane: 'short', order: `${hostUid}:${about}` };
}

/** What a worker has free beside the jobs it works: places in each lane, and the orders it holds. */
export class Places {
  readonly room: Record<Placement['lane'], number>;
  readonly orders = new Set<string>();

  constructor(running: Iterable<Placement>, turns: number) {
    this.room = { short: SHORTS, turn: turns };
    for (const { lane, order } of running) {
      this.room[lane] -= 1;
      if (order) {
        this.orders.add(order);
      }
    }
  }

  get full(): boolean {
    return this.room.short <= 0 && this.room.turn <= 0;
  }

  /**
   * Whether the next of the waiting jobs, asked about oldest first, starts
   * now, and takes its place: its lane has one, it can be worked
   * (`workable`) and no earlier job of its order is left.
   */
  take({ lane, order }: Placement, workable: boolean): boolean {
    const held = order !== undefined && this.orders.has(order);
    if (order) {
      this.orders.add(order);
    }
    if (held || !workable || this.room[lane] <= 0) {
      return false;
    }
    this.room[lane] -= 1;
    return true;
  }
}

/** Until these jobs are done, at most `milliseconds`. */
export async function settledWithin(
  jobs: Iterable<Promise<void>>,
  milliseconds: number,
): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    Promise.all(jobs),
    new Promise(resolve => {
      timer = setTimeout(resolve, milliseconds);
    }),
  ]);
  clearTimeout(timer);
}

export type MemoryQueueOptions<T> = PlacementOptions<T> &
  Readonly<{
    /**
     * A job that throws is reported here and dropped: one failure never
     * stops the queue, nor the process with an unhandled rejection. The
     * durable queue tries again and keeps its dead letters instead.
     */
    onFailure?: (error: unknown, item: T) => void;
  }>;

type MemoryJob<T> = {
  readonly item: T;
  readonly placement: Placement;
  /** When it can be worked: later than now once it said `NotYet`. */
  availableAt: number;
  done?: Promise<void>;
};

/**
 * In-process development queue: jobs side by side, in the lanes and orders
 * of the durable one, which production requires.
 */
export class MemoryWorkQueue<T> implements WorkQueue<T> {
  readonly options: Required<MemoryQueueOptions<T>>;
  /** Every job not finished, as enqueued; those being worked have `done`. */
  readonly #jobs = new Set<MemoryJob<T>>();
  readonly #keys = new Set<string>();
  #handler?: (item: T) => Promise<void>;
  #retry?: ReturnType<typeof setTimeout>;

  constructor(options: MemoryQueueOptions<T> = {}) {
    this.options = {
      onFailure: error => {
        console.error(
          `A job failed and was dropped: ${error instanceof Error ? error.message : String(error)}`,
        );
      },
      placementOf: () => ({ lane: 'turn' }),
      stopMs: STOP_MS,
      turns: TURNS,
      ...options,
    };
  }

  async enqueue(item: T, idempotencyKey?: string): Promise<boolean> {
    if (idempotencyKey) {
      if (this.#keys.has(idempotencyKey)) {
        return false;
      }
      this.#keys.add(idempotencyKey);
    }
    this.#jobs.add({
      availableAt: 0,
      item,
      placement: this.options.placementOf(item),
    });
    queueMicrotask(() => this.#startJobs());
    return true;
  }

  async ready(): Promise<boolean> {
    return true;
  }

  start(handler: (item: T) => Promise<void>): void {
    this.#handler = handler;
    this.#startJobs();
  }

  /** Starts nothing more, then waits for the running jobs, at most `stopMs`. */
  async stop(): Promise<void> {
    this.#handler = undefined;
    clearTimeout(this.#retry);
    await settledWithin(
      [...this.#jobs].flatMap(job => job.done ?? []),
      this.options.stopMs,
    );
  }

  #startJobs(): void {
    const handler = this.#handler;
    if (!handler) {
      return;
    }
    clearTimeout(this.#retry);
    const now = Date.now();
    const jobs = [...this.#jobs];
    const places = new Places(
      jobs.filter(job => job.done).map(job => job.placement),
      this.options.turns,
    );
    let next = Infinity;
    for (const job of jobs) {
      if (job.done) {
        continue;
      }
      if (places.take(job.placement, job.availableAt <= now)) {
        job.done = this.#work(job, handler);
      } else if (job.availableAt > now) {
        next = Math.min(next, job.availableAt);
      }
    }
    if (next < Infinity) {
      this.#retry = setTimeout(() => this.#startJobs(), next - now);
    }
  }

  async #work(
    job: MemoryJob<T>,
    handler: (item: T) => Promise<void>,
  ): Promise<void> {
    try {
      await handler(job.item);
      this.#jobs.delete(job);
    } catch (error) {
      if (error instanceof NotYet) {
        job.availableAt = Date.now() + error.afterMs;
      } else {
        this.#jobs.delete(job);
        this.options.onFailure(error, job.item);
      }
    } finally {
      job.done = undefined;
      this.#startJobs();
    }
  }
}
