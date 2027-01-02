/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 *
 * @vitest-environment node
 */

/**
 * Quotas before costly work: the rules,
 * the memory store, and the store in a host's Solr collection.
 */

import { describe, expect, it } from 'vitest';
import {
  DEFAULT_QUOTAS,
  MemoryQuotaStore,
  quotaEntries,
  quotaWords,
  resetOf,
  SolrQuotaStore,
  windowOf,
} from '../quotas';
import { MemorySolr } from '../memorySolr';
import { SolrRecords } from '../solrRecords';

const turn = {
  applicationId: 'dep-1',
  externalUserId: 'U1',
  installation: 'A1:-:T1',
  organizationId: 'org-1',
};

describe('quota rules', () => {
  it("counts a turn against the person, the installation (by the host's key prefix), the organization and the application", () => {
    expect(quotaEntries(DEFAULT_QUOTAS, turn, 'workspace')).toEqual([
      { key: 'user:A1:-:T1:U1', limit: 60, scope: 'user' },
      { key: 'workspace:A1:-:T1', limit: 600, scope: 'installation' },
      { key: 'organization:org-1', limit: 2000, scope: 'organization' },
      { key: 'application:dep-1', limit: 600, scope: 'application' },
    ]);
    expect(
      quotaEntries(DEFAULT_QUOTAS, { ...turn, organizationId: undefined }).map(
        one => one.key,
      ),
    ).toEqual(['user:A1:-:T1:U1', 'installation:A1:-:T1', 'application:dep-1']);
  });

  it('keeps counts by the hour, and says when one resets in the host’s words', () => {
    const now = new Date('2026-10-16T10:42:00Z');
    expect(windowOf(now)).toBe('2026-10-16T10');
    expect(resetOf(now).toISOString()).toBe('2026-10-16T11:00:00.000Z');
    expect(
      quotaWords(
        {
          ok: false,
          limit: 600,
          resetsAt: resetOf(now),
          scope: 'installation',
        },
        'this server',
        '@Books',
      ),
    ).toBe(
      '@Books has answered 600 questions this hour for this server, its limit. Ask again after 11:00 UTC.',
    );
  });
});

describe('MemoryQuotaStore', () => {
  it('takes all or none, refusing the spent entry by name', async () => {
    const store = new MemoryQuotaStore();
    const entries = quotaEntries({ ...DEFAULT_QUOTAS, user: 2 }, turn);
    expect(await store.takeQuota(entries, 'w')).toEqual({ ok: true });
    expect(await store.takeQuota(entries, 'w')).toEqual({ ok: true });
    const third = await store.takeQuota(entries, 'w');
    expect(third).toMatchObject({ ok: false, entry: { scope: 'user' } });
    // A refusal takes nothing: the application was not counted a third time.
    expect(await store.quotaUsed('application:dep-1', 'w')).toBe(2);
    expect(await store.takeQuota(entries, 'next')).toEqual({ ok: true });
  });
});

describe('SolrQuotaStore', () => {
  it('takes all or none, never past a limit, however many turns ask at once', async () => {
    const store = new SolrQuotaStore(
      new SolrRecords(new MemorySolr(), { stripes: 2 }),
    );
    const entries = quotaEntries({ ...DEFAULT_QUOTAS, user: 3 }, turn);
    const taken = await Promise.all(
      Array.from({ length: 6 }, async () => store.takeQuota(entries, 'w')),
    );
    expect(taken.filter(one => one.ok)).toHaveLength(3);
    expect(taken.find(one => !one.ok)).toMatchObject({
      entry: { scope: 'user' },
    });
    expect(await store.quotaUsed('application:dep-1', 'w')).toBe(3);
    expect(await store.takeQuota(entries, 'next')).toEqual({ ok: true });
  });
});
