/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The durable work queue in the service's Solr collection: a job is a
 * document (`type_s:job`), claimed by one worker with optimistic concurrency
 * on its `_version_` (two workers never both win a job), its lease renewed
 * while worked, retried with backoff, dead after five attempts and taken
 * back when its worker stopped renewing. An ingress claim (`type_s:claim`,
 * `ingress:<key>`) keeps a host event from being enqueued twice: claim and
 * job are written under the claim's lock, the job first, so a failure
 * between the two can enqueue a job twice (the turn's own claim answers the
 * second) but never lose one.
 *
 * A worker works many jobs side by side, in the lanes and orders of `queue`;
 * an order holds whichever workers take its jobs. One loop claims for every
 * free place, several jobs in one write.
 *
 * @module portable/hosts/solrQueue
 */

import { createHash, randomUUID } from 'node:crypto';

import {
  NotYet,
  Places,
  settledWithin,
  STOP_MS,
  TURNS,
  type Placement,
  type PlacementOptions,
  type WorkQueue,
} from './queue';
import {
  SolrConflict,
  solrDate,
  term,
  textOf,
  type SolrDoc,
} from './solrClient';
import { documentOf, lockKey, type SolrRecords } from './solrRecords';

const JOB = 'job';
export const CLAIM = 'claim';
const ATTEMPTS = 5;
/** Jobs looked at in one claim: those being worked, then the oldest ready. */
const PAGE = 200;
const RECLAIM_EVERY_MS = 30_000;

export type SolrQueueOptions<T> = PlacementOptions<T> &
  Readonly<{
    pollMs?: number;
    leaseRenewMs?: number;
    /**
     * How long a job is held after its last renewal. Longer than the five
     * minutes a turn's own claim lasts after its last sign of life (given each
     * minute): the worker that takes the job back then finds the turn free,
     * never "still being answered", which would drop it.
     */
    leaseMs?: number;
  }>;

type Job = Readonly<{
  attempts: number;
  id: string;
  payload: string;
  /** This claim's mark on the job: a job taken back carries another. */
  token: string;
}>;

type Running = Placement & Readonly<{ done: Promise<void> }>;

export type DeadJob = Readonly<{
  id: string;
  attempts: number;
  lastError: string | null;
  createdAt: string;
  kind: string;
}>;

export class SolrWorkQueue<T> implements WorkQueue<T> {
  readonly options: Required<SolrQueueOptions<T>>;
  #handler?: (item: T) => Promise<void>;
  #loop?: Promise<void>;
  #stopping = false;
  /** The jobs this worker works now, by document id. */
  readonly #running = new Map<string, Running>();
  #nudged = false;
  #wake?: () => void;

  constructor(
    readonly records: SolrRecords,
    options: SolrQueueOptions<T> = {},
  ) {
    this.options = {
      leaseMs: 7 * 60_000,
      leaseRenewMs: 60_000,
      placementOf: () => ({ lane: 'turn' }),
      pollMs: 500,
      stopMs: STOP_MS,
      turns: TURNS,
      ...options,
    };
  }

  async enqueue(item: T, idempotencyKey?: string): Promise<boolean> {
    if (!idempotencyKey) {
      await this.#add(item);
      return true;
    }
    const claim = `ingress:${idempotencyKey}`;
    return this.records.locked([lockKey(CLAIM, claim)], async () => {
      if (await this.records.getStored(CLAIM, claim)) return false;
      await this.#add(item);
      await this.records.create(CLAIM, claim, { eventId: claim }, {});
      return true;
    });
  }

  async ready(): Promise<boolean> {
    return this.records.client.ready();
  }

  /** Jobs that failed five times, with their metadata only. */
  async dead(limit = 50): Promise<DeadJob[]> {
    const { docs } = await this.records.client.search({
      fq: [term('type_s', JOB), term('state_s', 'dead')],
      rows: limit,
      sort: 'uid asc',
    });
    return docs.map(doc => ({
      attempts: Number(doc.attempts_i ?? 0),
      createdAt: textOf(doc.creation_ts_dt),
      id: textOf(doc.uid),
      kind: textOf(doc.kind_s, 'other'),
      lastError:
        typeof doc.last_error_stored === 'string'
          ? doc.last_error_stored
          : null,
    }));
  }

  /** Put a dead job back to work, once, by its uid; the replay kept with who asked. */
  async replay(uid: string, operator: string): Promise<boolean> {
    const doc = await this.#deadDoc(uid);
    let replayed = false;
    if (doc) {
      try {
        await this.records.client.add([
          {
            _version_: doc._version_,
            attempts_i: { set: 0 },
            available_dt: { set: solrDate(Date.now()) },
            id: doc.id,
            last_error_stored: { set: null },
            last_update_ts_dt: { set: solrDate(Date.now()) },
            state_s: { set: 'ready' },
          },
        ]);
        replayed = true;
      } catch (error) {
        if (!(error instanceof SolrConflict)) throw error;
      }
    }
    await this.records.append(
      'job_replay',
      { jobUid: uid, operator, replayed },
      { job_uid_s: uid, operator_s: operator, replayed_b: replayed },
    );
    return replayed;
  }

  /** A dead job's payload, and only a dead one's. */
  async payloadOf(uid: string): Promise<unknown> {
    const doc = await this.#deadDoc(uid);
    return doc
      ? (JSON.parse(textOf(doc.payload_stored)) as unknown)
      : undefined;
  }

  start(handler: (item: T) => Promise<void>): void {
    if (this.#loop) throw new Error('The Solr work queue has already started.');
    this.#handler = handler;
    this.#stopping = false;
    this.#loop = this.#run();
  }

  /**
   * Claims nothing more, then waits for the running jobs, at most `stopMs`.
   * A job not finished by then keeps its lease until this process ends; it
   * is then taken back by another worker.
   */
  async stop(): Promise<void> {
    this.#stopping = true;
    this.#nudge();
    await this.#loop;
    await settledWithin(
      [...this.#running.values()].map(one => one.done),
      this.options.stopMs,
    );
    this.#loop = undefined;
  }

  async #add(item: T): Promise<void> {
    const now = new Date();
    const { lane, order } = this.options.placementOf(item);
    await this.records.client.add([
      documentOf(JOB, null, {
        attempts_i: 0,
        available_dt: now,
        kind_s: kindOf(item),
        lane_s: lane,
        // Its hash: who talks with whom is in the payload only.
        order_s: order
          ? createHash('sha256').update(order).digest('hex').slice(0, 32)
          : undefined,
        payload_stored: JSON.stringify(item),
        state_s: 'ready',
      }),
    ]);
    this.#nudge();
  }

  async #deadDoc(uid: string): Promise<SolrDoc | undefined> {
    if (!/^[0-9A-HJKMNP-TV-Z]{26}$/.test(uid)) return undefined;
    const { docs } = await this.records.client.search({
      fq: [term('type_s', JOB), term('uid', uid), term('state_s', 'dead')],
      rows: 1,
    });
    return docs[0] ? this.records.client.get(docs[0].id) : undefined;
  }

  async #run(): Promise<void> {
    let reclaimAt = 0;
    while (!this.#stopping) {
      let claimed = 0;
      try {
        if (Date.now() >= reclaimAt) {
          await this.#reclaimAbandoned();
          reclaimAt = Date.now() + RECLAIM_EVERY_MS;
        }
        claimed = await this.#claim();
      } catch {
        // Solr away: poll again
      }
      if (claimed === 0) await this.#idle();
    }
  }

  /** Look again now: a job was added here, a place freed, or the worker stops. */
  #nudge(): void {
    this.#nudged = true;
    this.#wake?.();
  }

  /** Until the next poll, or a nudge (one given since the last wait counts). */
  async #idle(): Promise<void> {
    if (!this.#nudged)
      await new Promise<void>(resolve => {
        const timer = setTimeout(resolve, this.options.pollMs);
        this.#wake = () => {
          clearTimeout(timer);
          resolve();
        };
      });
    this.#nudged = false;
    this.#wake = undefined;
  }

  /** Claim and start a job for each free place that has one: how many. */
  async #claim(): Promise<number> {
    const places = new Places(this.#running.values(), this.options.turns);
    if (places.full) return 0;
    // A full lane's jobs, and those waiting for a job worked here, are not
    // read: however many wait, they never hide one that can start.
    const { docs } = await this.records.client.search({
      fl: 'id,state_s,lane_s,order_s,available_dt,attempts_i,_version_',
      fq: [
        term('type_s', JOB),
        'state_s:(processing OR ready)',
        ...(['short', 'turn'] as const)
          .filter(lane => places.room[lane] <= 0)
          .map(lane => `-(+state_s:ready +lane_s:${lane})`),
        ...(places.orders.size
          ? [`-order_s:(${[...places.orders].join(' OR ')})`]
          : []),
      ],
      rows: PAGE,
      // Those being worked first ("processing" before "ready"): they hold
      // back the later jobs of their order, whichever worker has them.
      sort: 'state_s asc, uid asc',
    });
    const now = Date.now();
    const wanted = docs.filter(doc =>
      places.take(
        placementOf(doc),
        doc.state_s === 'ready' &&
          !this.#running.has(doc.id) &&
          Date.parse(textOf(doc.available_dt)) <= now,
      ),
    );
    if (wanted.length === 0 || this.#stopping) return 0;
    const token = randomUUID();
    let failure: Error | undefined;
    try {
      await this.records.client.add(
        wanted.map(doc => ({
          _version_: doc._version_,
          attempts_i: { set: Number(doc.attempts_i ?? 0) + 1 },
          id: doc.id,
          locked_dt: { set: solrDate(now) },
          state_s: { set: 'processing' },
          worker_s: { set: token },
        })),
      );
    } catch (error) {
      failure = error as Error; // another worker won one of them: some may be ours still
    }
    // Ours are those that carry our token, whatever the write answered.
    const ours = (
      await this.records.client.getAll(wanted.map(doc => doc.id))
    ).filter(doc => doc.worker_s === token);
    for (const doc of ours) this.#start(doc, token);
    if (failure && !(failure instanceof SolrConflict)) throw failure;
    return ours.length;
  }

  #start(doc: SolrDoc, token: string): void {
    const job: Job = {
      attempts: Number(doc.attempts_i),
      id: doc.id,
      payload: textOf(doc.payload_stored),
      token,
    };
    this.#running.set(job.id, {
      done: this.#work(job).finally(() => {
        this.#running.delete(job.id);
        this.#nudge();
      }),
      ...placementOf(doc),
    });
  }

  /** One job, its lease renewed while it runs; it never rejects. */
  async #work(job: Job): Promise<void> {
    const lease = setInterval(() => {
      void this.#renew(job).catch(() => undefined); // the next renewal, or the reclaim, decides
    }, this.options.leaseRenewMs);
    lease.unref();
    try {
      await this.#handler?.(JSON.parse(job.payload) as T);
      await this.records.client.deleteIds([job.id]);
    } catch (error) {
      await this.#fail(job, error).catch(() => undefined); // its lease runs out: taken back
    } finally {
      clearInterval(lease);
    }
  }

  /** The job's document while it is this claim's: not once it was taken back. */
  async #held(job: Job): Promise<SolrDoc | undefined> {
    const doc = await this.records.client.get(job.id);
    return doc?.state_s === 'processing' && doc.worker_s === job.token
      ? doc
      : undefined;
  }

  async #renew(job: Job): Promise<void> {
    const doc = await this.#held(job);
    if (!doc) return;
    await this.records.client.add([
      {
        _version_: doc._version_,
        id: job.id,
        locked_dt: { set: solrDate(Date.now()) },
      },
    ]);
  }

  async #fail(job: Job, error: unknown): Promise<void> {
    const message = (
      error instanceof Error ? error.message : 'Unknown worker failure'
    ).slice(0, 2_000);
    const doc = await this.#held(job);
    if (!doc) return;
    const later = error instanceof NotYet;
    const dead = !later && job.attempts >= ATTEMPTS;
    const wait = later
      ? error.afterMs
      : Math.min(300, 2 ** job.attempts) * 1_000;
    await this.records.client.add([
      {
        _version_: doc._version_,
        attempts_i: later ? { set: job.attempts - 1 } : undefined,
        available_dt: dead ? undefined : { set: solrDate(Date.now() + wait) },
        id: doc.id,
        last_error_stored: { set: message },
        locked_dt: { set: null },
        state_s: { set: dead ? 'dead' : 'ready' },
      },
    ]);
  }

  async #reclaimAbandoned(): Promise<void> {
    const { docs } = await this.records.client.search({
      fq: [
        term('type_s', JOB),
        term('state_s', 'processing'),
        `locked_dt:[* TO ${solrDate(Date.now() - this.options.leaseMs)}]`,
      ],
      rows: 50,
    });
    for (const doc of docs) {
      try {
        await this.records.client.add([
          {
            _version_: doc._version_,
            available_dt: { set: solrDate(Date.now()) },
            id: doc.id,
            last_error_stored: { set: 'Worker lease expired' },
            locked_dt: { set: null },
            state_s: { set: 'ready' },
          },
        ]);
      } catch (error) {
        if (!(error instanceof SolrConflict)) throw error; // renewed meanwhile: still its worker's
      }
    }
  }
}

function kindOf(item: unknown): string {
  if (item && typeof item === 'object') {
    if ('delivery' in item) return 'delivery';
    if ('prompt' in item) return 'prompt';
  }
  return 'other';
}

/** A job's place, as it was enqueued: one without a lane is a turn. */
const placementOf = (doc: SolrDoc): Placement => ({
  lane: doc.lane_s === 'short' ? 'short' : 'turn',
  order: textOf(doc.order_s) || undefined,
});
