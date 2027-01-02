/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 *
 * @vitest-environment node
 */

/**
 * The durable queue over a Solr collection in memory: lanes, orders, leases,
 * two workers, stopping and failures.
 */

import { afterEach, describe, expect, it } from 'vitest';

import type { DeliveryJob } from '../deliveries';
import { MemorySolr } from '../memorySolr';
import { deliveryPlacement, NotYet, SHORTS } from '../queue';
import { SolrWorkQueue, type SolrQueueOptions } from '../solrQueue';
import { SolrRecords } from '../solrRecords';

/** A job of these tests: its name, its lane, and the order it belongs to. */
type Item = Readonly<{ name: string; short?: boolean; order?: string }>;

const turn = (name: string, order?: string): Item => ({ name, order });
const short = (name: string, order?: string): Item => ({
  name,
  order,
  short: true,
});

const queues: SolrWorkQueue<Item>[] = [];
afterEach(async () => {
  await Promise.all(queues.splice(0).map(queue => queue.stop()));
});

/** A worker pod over `solr`: two of them share nothing but the collection. */
function podOn(
  solr: MemorySolr,
  options: SolrQueueOptions<Item> = {},
): SolrWorkQueue<Item> {
  const queue = new SolrWorkQueue<Item>(new SolrRecords(solr, { stripes: 2 }), {
    placementOf: ({ order, short }) => ({
      lane: short ? 'short' : 'turn',
      order,
    }),
    pollMs: 10,
    stopMs: 50,
    ...options,
  });
  queues.push(queue);
  return queue;
}

/** A handler that holds each job until it is let go, and keeps what ran when. */
function held() {
  const running = new Set<string>();
  const started: string[] = [];
  const done: string[] = [];
  const gates = new Map<string, () => void>();
  return {
    done,
    handler: async ({ name }: Item) => {
      running.add(name);
      started.push(name);
      await new Promise<void>(resolve => gates.set(name, resolve));
      running.delete(name);
      done.push(name);
    },
    release: (...names: string[]) => {
      for (const name of names) gates.get(name)?.();
    },
    releaseAll: () => {
      for (const open of gates.values()) open();
    },
    running,
    started,
  };
}

const pause = async (ms: number) =>
  new Promise(resolve => setTimeout(resolve, ms));
const numbered = (n: number, prefix: string) =>
  Array.from({ length: n }, (_, index) => `${prefix}${index}`);

describe('many jobs side by side', () => {
  it('works a delivery while the turn that waits for it runs', async () => {
    const queue = podOn(new MemorySolr());
    let delivered!: () => void;
    const delivery = new Promise<void>(resolve => (delivered = resolve));
    const finished: string[] = [];
    queue.start(async ({ name }) => {
      if (name === 'turn') await delivery;
      else delivered();
      finished.push(name);
    });
    await queue.enqueue(turn('turn', 'thread'));
    await queue.enqueue(short('approval', 'approval'));
    await expect.poll(() => finished).toEqual(['approval', 'turn']);
  });

  it('works at most its number of turns, all claimed in one write, the next one as soon as a place frees', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr, { pollMs: 60_000, turns: 3 });
    for (const name of numbered(5, 't')) await queue.enqueue(turn(name));
    const before = solr.count('add');
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => work.started).toEqual(['t0', 't1', 't2']);
    expect(solr.count('add') - before).toBe(1);
    expect(solr.count('getAll')).toBe(1);
    work.release('t1');
    // No poll comes: the finished job woke the loop.
    await expect.poll(() => work.started).toEqual(['t0', 't1', 't2', 't3']);
    expect(work.running.size).toBe(3);
    work.releaseAll();
  });

  it('keeps room for short jobs behind a full load of turns, and hundreds waiting', async () => {
    const queue = podOn(new MemorySolr(), { turns: 2 });
    for (const name of numbered(250, 't')) await queue.enqueue(turn(name));
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => work.running.size).toBe(2);
    await queue.enqueue(short('approval'));
    await expect.poll(() => work.running.has('approval')).toBe(true);
    work.releaseAll();
  });

  it('keeps room for turns behind a full load of short jobs', async () => {
    const queue = podOn(new MemorySolr());
    for (const name of numbered(SHORTS + 5, 's'))
      await queue.enqueue(short(name));
    await queue.enqueue(turn('turn'));
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => work.running.has('turn')).toBe(true);
    await pause(40);
    expect(work.running.size).toBe(SHORTS + 1);
    work.releaseAll();
  });

  it('starts a first message at once, and asks Solr once per poll when idle', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr, { pollMs: 60_000 });
    const work = held();
    queue.start(work.handler);
    await pause(30);
    // One search to take back what was abandoned, one for work.
    expect(solr.count('search')).toBe(2);
    await queue.enqueue(turn('first'));
    await expect.poll(() => work.started).toEqual(['first']);
    work.releaseAll();
  });
});

describe("the order of a conversation's jobs", () => {
  it('works them one at a time as they were enqueued, on two workers, beside the others', async () => {
    const solr = new MemorySolr();
    const pods = [podOn(solr), podOn(solr)];
    let now = 0;
    let most = 0;
    const order: string[] = [];
    for (const pod of pods)
      pod.start(async ({ name, order: key }) => {
        if (!key) return;
        most = Math.max(most, (now += 1));
        order.push(name);
        await pause(3);
        now -= 1;
      });
    const names = numbered(10, 'm');
    for (const name of names) {
      await pods[0]!.enqueue(turn(name, 'thread'));
      await pods[1]!.enqueue(turn(`other-${name}`));
    }
    await expect.poll(() => solr.jobs().length, { timeout: 5_000 }).toBe(0);
    expect(order).toEqual(names);
    expect(most).toBe(1);
  });

  it('holds the later ones back while the first waits to be tried again', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr);
    const seen: string[] = [];
    let fail = true;
    queue.start(async ({ name }) => {
      seen.push(name);
      if (name === 'asked' && fail) throw new Error('Slack is away');
    });
    await queue.enqueue(short('asked', 'approval-1'));
    await queue.enqueue(short('decided', 'approval-1'));
    await queue.enqueue(short('another', 'approval-2'));
    await expect.poll(() => [...seen].sort()).toEqual(['another', 'asked']);
    await pause(40);
    expect(seen).not.toContain('decided');
    fail = false;
    solr.makeAvailable();
    await expect
      .poll(() => seen.filter(name => name !== 'another'))
      .toEqual(['asked', 'asked', 'decided']);
  });

  it('orders deliveries by approval, never behind a turn', () => {
    const delivery = (event: string, approval_id: string) =>
      deliveryPlacement({
        delivery: { delivery: 'd', event, payload: { approval_id } },
        hostUid: 'host-1',
      } as unknown as DeliveryJob);
    const asked = delivery('approval.requested', 'ap-1');
    expect(asked.lane).toBe('short');
    expect(delivery('approval.decided', 'ap-1')).toEqual(asked);
    expect(delivery('approval.decided', 'ap-2')).not.toEqual(asked);
  });
});

describe('two workers', () => {
  it('never work one job twice, whoever wins it', async () => {
    const solr = new MemorySolr();
    const pods = [podOn(solr), podOn(solr), podOn(solr)];
    const names = numbered(60, 't');
    for (const name of names) await pods[0]!.enqueue(turn(name));
    const seen: string[] = [];
    for (const pod of pods)
      pod.start(async ({ name }) => {
        seen.push(name);
        await pause(1);
      });
    await expect.poll(() => solr.jobs().length, { timeout: 5_000 }).toBe(0);
    expect(seen.sort()).toEqual([...names].sort());
  });

  it('keeps the jobs it won when another worker wins one of the same claim', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr);
    for (const name of ['a', 'b', 'c']) await queue.enqueue(turn(name));
    solr.beforeAdd = docs => {
      solr.beforeAdd = undefined;
      const taken = solr.docs.get(docs[1]!.id as string)!;
      Object.assign(taken, {
        _version_: 'another',
        locked_dt: new Date().toISOString(),
        state_s: 'processing',
        worker_s: 'another',
      });
    };
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => [...work.started].sort()).toEqual(['a', 'c']);
    await pause(40);
    expect(work.started).not.toContain('b');
    work.releaseAll();
  });
});

describe("a job's lease", () => {
  it('is renewed for each running job, so that none is taken back', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr, { leaseRenewMs: 10 });
    await queue.enqueue(turn('a'));
    await queue.enqueue(short('b'));
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => work.running.size).toBe(2);
    const leases = () => solr.jobs().map(doc => String(doc.locked_dt));
    const before = leases();
    await expect
      .poll(() => leases().every((lease, index) => lease > before[index]!))
      .toBe(true);
    work.releaseAll();
  });

  it('is not renewed, nor its job failed, by a worker it was taken from', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr, { leaseRenewMs: 10 });
    await queue.enqueue(turn('a'));
    let fail!: () => void;
    queue.start(
      async () =>
        new Promise((_, reject) => (fail = () => reject(new Error('late')))),
    );
    await expect.poll(() => solr.jobs()[0]?.state_s).toBe('processing');
    const doc = solr.jobs()[0]!;
    const lease = '2001-01-01T00:00:00.000Z';
    Object.assign(solr.docs.get(doc.id)!, {
      locked_dt: lease,
      worker_s: 'another',
    });
    await pause(40);
    fail();
    await pause(40);
    expect(solr.jobs()[0]).toMatchObject({
      locked_dt: lease,
      state_s: 'processing',
      worker_s: 'another',
    });
  });

  it('run out, gives the job to another worker', async () => {
    const solr = new MemorySolr();
    const gone = podOn(solr, { leaseRenewMs: 60_000 });
    await gone.enqueue(turn('a'));
    gone.start(() => new Promise(() => undefined));
    await expect.poll(() => solr.jobs()[0]?.state_s).toBe('processing');
    await pause(5);
    const work = held();
    podOn(solr, { leaseMs: 1 }).start(work.handler);
    await expect.poll(() => work.started).toEqual(['a']);
    work.releaseAll();
  });
});

describe('stopping', () => {
  it('claims nothing more and waits for the running jobs', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr, { stopMs: 5_000, turns: 1 });
    await queue.enqueue(turn('running'));
    await queue.enqueue(turn('waiting'));
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => work.started).toEqual(['running']);
    const stopped = queue.stop();
    await pause(20);
    expect(work.done).toEqual([]);
    work.releaseAll();
    await stopped;
    expect(work.done).toEqual(['running']);
    await pause(30);
    expect(work.started).toEqual(['running']);
    expect(solr.jobs().map(doc => doc.state_s)).toEqual(['ready']);
  });

  it('waits no longer than its bound', async () => {
    const queue = podOn(new MemorySolr(), { stopMs: 30 });
    await queue.enqueue(turn('endless'));
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => work.started).toEqual(['endless']);
    const from = Date.now();
    await queue.stop();
    expect(Date.now() - from).toBeLessThan(1_000);
    expect(work.done).toEqual([]);
  });
});

describe('a job that does not succeed', () => {
  it('never stops the loop nor the jobs beside it, and is dead after five attempts', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr);
    const seen: string[] = [];
    queue.start(async ({ name }) => {
      if (name === 'bad') throw new Error('boom');
      seen.push(name);
    });
    await queue.enqueue(turn('bad'));
    await queue.enqueue(turn('good'));
    await expect.poll(() => seen).toEqual(['good']);
    await expect
      .poll(async () => {
        solr.makeAvailable();
        return (await queue.dead()).map(one => one.attempts);
      })
      .toEqual([5]);
    await queue.enqueue(turn('after'));
    await expect.poll(() => seen).toEqual(['good', 'after']);
  });

  it('is put back without an attempt counted when it cannot be done yet', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr);
    let tries = 0;
    queue.start(async () => {
      tries += 1;
      if (tries <= 8) throw new NotYet('The turn still runs.', 1);
    });
    await queue.enqueue(short('completed'));
    await expect.poll(() => solr.jobs().length).toBe(0);
    expect(tries).toBe(9);
  });

  it('goes on once Solr is back', async () => {
    const solr = new MemorySolr();
    const queue = podOn(solr);
    solr.failures = 3;
    const work = held();
    queue.start(work.handler);
    await expect.poll(() => solr.failures).toBe(0);
    await queue.enqueue(turn('a'));
    await expect.poll(() => work.started).toEqual(['a']);
    work.releaseAll();
  });
});
