/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The durable queue's collection without a Solr: tests only.
 *
 * @module portable/hosts/memorySolr
 */

import { randomUUID } from 'node:crypto';

import {
  SolrClient,
  SolrConflict,
  type SolrDoc,
  type SolrSearch,
  type SolrWrite,
} from './solrClient';

type Doc = Record<string, unknown> & { id: string; _version_: string };

/**
 * A Solr collection in memory, for the tests of what is kept in one: the
 * filters the queue, the quotas and the records' locks use (any other
 * throws), real-time gets, atomic updates and optimistic concurrency. Two
 * queues over one of these are two worker pods. Every request is counted.
 */
export class MemorySolr extends SolrClient {
  readonly docs = new Map<string, Doc>();
  readonly requests: Array<{ kind: string; size: number }> = [];
  /** Called before a write is applied: where a test puts another worker's. */
  beforeAdd?: (docs: readonly SolrWrite[]) => void | Promise<void>;
  /** Fail the next requests, as Solr away does. */
  failures = 0;
  #version = 0;

  constructor() {
    super({
      collection: 'memory',
      password: '-',
      url: 'http://solr.invalid',
      username: '-',
    });
  }

  count(kind: string): number {
    return this.requests.filter(one => one.kind === kind).length;
  }

  jobs(): Doc[] {
    return [...this.docs.values()].filter(doc => doc.type_s === 'job');
  }

  /** Every waiting job can be tried now: the backoff over. */
  makeAvailable(): void {
    for (const doc of this.jobs()) doc.available_dt = new Date(0).toISOString();
  }

  async #request(kind: string, size = 1): Promise<void> {
    this.requests.push({ kind, size });
    await new Promise(resolve => setImmediate(resolve));
    if (this.failures > 0) {
      this.failures -= 1;
      throw new Error('Solr is away');
    }
  }

  override async search(
    search: SolrSearch,
  ): Promise<{ docs: SolrDoc[]; numFound: number }> {
    await this.#request('search');
    const filters = (search.fq ?? []).map(filterOf);
    const found = [...this.docs.values()].filter(doc =>
      filters.every(filter => filter(doc)),
    );
    for (const [field, way] of (search.sort ?? '')
      .split(',')
      .map(one => one.trim().split(' '))
      .filter(([one]) => one)
      .reverse())
      found.sort(
        (a, b) =>
          String(a[field!]).localeCompare(String(b[field!])) *
          (way === 'desc' ? -1 : 1),
      );
    const start = search.start ?? 0;
    return {
      docs: found
        .slice(start, start + (search.rows ?? 100))
        .map(doc => ({ ...doc })),
      numFound: found.length,
    };
  }

  override async get(id: string): Promise<SolrDoc | undefined> {
    await this.#request('get');
    const doc = this.docs.get(id);
    return doc && { ...doc };
  }

  override async getAll(ids: readonly string[]): Promise<SolrDoc[]> {
    await this.#request('getAll', ids.length);
    return ids.flatMap(id => {
      const doc = this.docs.get(id);
      return doc ? [{ ...doc }] : [];
    });
  }

  /** In order: a conflict stops the batch there, what came before it stays. */
  override async add(docs: readonly SolrWrite[]): Promise<void> {
    if (docs.length === 0) return;
    await this.#request('add', docs.length);
    await this.beforeAdd?.(docs);
    for (const write of docs) {
      const id = typeof write.id === 'string' ? write.id : randomUUID();
      const before = this.docs.get(id);
      if (write._version_ && write._version_ !== before?._version_)
        throw new SolrConflict('version conflict');
      const next: Record<string, unknown> = { ...before };
      for (const [field, value] of Object.entries(write)) {
        if (value === undefined) continue;
        const change =
          value && typeof value === 'object' && 'set' in value
            ? (value as { set: unknown }).set
            : value;
        if (change === null) delete next[field];
        else next[field] = change;
      }
      this.#version += 1;
      this.docs.set(id, { ...next, _version_: String(this.#version), id });
    }
  }

  override async deleteIds(ids: readonly string[]): Promise<void> {
    if (ids.length === 0) return;
    await this.#request('delete', ids.length);
    for (const id of ids) this.docs.delete(id);
  }

  override async deleteWhere(): Promise<void> {
    throw new Error('The memory Solr deletes by id only.');
  }
}

type Filter = (doc: Doc) => boolean;

function filterOf(fq: string): Filter {
  const not = /^-\(?(.*?)\)?$/.exec(fq);
  if (not && fq.startsWith('-(+')) {
    const all = not[1]!.split(' ').map(one => filterOf(one.slice(1)));
    return doc => !all.every(filter => filter(doc));
  }
  if (fq.startsWith('-')) {
    const inner = filterOf(fq.slice(1));
    return doc => !inner(doc);
  }
  const term = /^\{!term f=(\w+)\}(.*)$/.exec(fq);
  if (term) return doc => String(doc[term[1]!]) === term[2];
  const any = /^(\w+):\((.+)\)$/.exec(fq);
  if (any) {
    const values = new Set(any[2]!.split(' OR '));
    return doc => values.has(String(doc[any[1]!]));
  }
  const until = /^(\w+):\[\* TO (\S+)\]$/.exec(fq);
  if (until)
    return doc => {
      const value = doc[until[1]!];
      return typeof value === 'string' && value <= until[2]!;
    };
  const exact = /^(\w+):(\w+)$/.exec(fq);
  if (exact) return doc => String(doc[exact[1]!]) === exact[2];
  throw new Error(`The memory Solr does not know this filter: ${fq}`);
}
