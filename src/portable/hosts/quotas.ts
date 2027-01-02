/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Quotas before costly work: questions an
 * hour per person, installation (a Slack workspace, a Discord server),
 * organization and application, taken atomically before a turn starts at
 * Datalayer. A refusal says which limit and when it resets. Moved from the
 * Slack service.
 *
 * @module portable/hosts/quotas
 */

import { documentOf, lockKey, type SolrRecords } from './solrRecords';

export type QuotaScope =
  'user' | 'installation' | 'organization' | 'application';

export type QuotaLimits = Readonly<Record<QuotaScope, number>>;

export const DEFAULT_QUOTAS: QuotaLimits = {
  application: 600,
  installation: 600,
  organization: 2_000,
  user: 60,
};

export type QuotaEntry = Readonly<{
  scope: QuotaScope;
  key: string;
  limit: number;
}>;

export type QuotaTaken =
  | Readonly<{ ok: true }>
  | Readonly<{ ok: false; scope: QuotaScope; limit: number; resetsAt: Date }>;

/** The hour a moment falls in: the period counts are kept by. */
export function windowOf(now: Date): string {
  return now.toISOString().slice(0, 13);
}

export function resetOf(now: Date): Date {
  const next = new Date(now);
  next.setUTCMinutes(0, 0, 0);
  next.setUTCHours(next.getUTCHours() + 1);
  return next;
}

/** A person's quota key in an installation: what their usage line reads. */
export function userQuotaKey(
  installation: string,
  externalUserId: string,
): string {
  return `user:${installation}:${externalUserId}`;
}

/**
 * What each quota counts, for one turn. `keyPrefix` names the installation's
 * key (`installation:<id>` by default; Slack keeps `workspace:<id>`, the keys
 * its counts were kept under).
 */
export function quotaEntries(
  limits: QuotaLimits,
  turn: {
    installation: string;
    externalUserId: string;
    applicationId: string;
    organizationId?: string;
  },
  keyPrefix = 'installation',
): QuotaEntry[] {
  return [
    {
      key: userQuotaKey(turn.installation, turn.externalUserId),
      limit: limits.user,
      scope: 'user',
    },
    {
      key: `${keyPrefix}:${turn.installation}`,
      limit: limits.installation,
      scope: 'installation',
    },
    ...(turn.organizationId
      ? [
          {
            key: `organization:${turn.organizationId}`,
            limit: limits.organization,
            scope: 'organization' as const,
          },
        ]
      : []),
    {
      key: `application:${turn.applicationId}`,
      limit: limits.application,
      scope: 'application',
    },
  ];
}

/**
 * Words for a refusal, said privately. `installation` names the host's
 * installation as its people say it: "this workspace", "this server".
 * `self` is how the host names the app that says it: every app is one a
 * person brought, under its own name (a mention of its bot, its name).
 */
export function quotaWords(
  taken: Extract<QuotaTaken, { ok: false }>,
  installation: string,
  self: string,
): string {
  const whose: Record<QuotaScope, string> = {
    application: 'this application',
    installation,
    organization: 'your organization',
    user: 'you',
  };
  const at = taken.resetsAt.toISOString().slice(11, 16);
  return `${self} has answered ${taken.limit} questions this hour for ${whose[taken.scope]}, its limit. Ask again after ${at} UTC.`;
}

export type QuotaTake =
  Readonly<{ ok: true }> | Readonly<{ ok: false; entry: QuotaEntry }>;

/** Where quota counts are kept. */
export interface QuotaStore {
  /**
   * Take one of each quota for a period, all or none: refused when
   * any is spent, naming it.
   */
  takeQuota(entries: readonly QuotaEntry[], period: string): Promise<QuotaTake>;
  /** How much of a quota is used in a period. */
  quotaUsed(key: string, period: string): Promise<number>;
}

/** Counts in memory: development and tests. */
export class MemoryQuotaStore implements QuotaStore {
  readonly #usage = new Map<string, number>();

  async takeQuota(
    entries: readonly QuotaEntry[],
    period: string,
  ): Promise<QuotaTake> {
    const spent = entries.find(
      entry => (this.#usage.get(`${period}:${entry.key}`) ?? 0) >= entry.limit,
    );
    if (spent) {
      return { entry: spent, ok: false };
    }
    for (const entry of entries) {
      this.#usage.set(
        `${period}:${entry.key}`,
        (this.#usage.get(`${period}:${entry.key}`) ?? 0) + 1,
      );
    }
    return { ok: true };
  }

  async quotaUsed(key: string, period: string): Promise<number> {
    return this.#usage.get(`${period}:${key}`) ?? 0;
  }
}

/**
 * Quota counts (`type_s:usage`, one per key and hour), taken all or none:
 * under the locks of every count a turn takes, read, checked and written
 * back in one request. The locks are taken in a stable order: two turns
 * never wait on each other.
 */
const USAGE = 'usage';

type Usage = Readonly<{ key: string; period: string; used: number }>;

const usageKey = (key: string, period: string): string =>
  `${period}\u0000${key}`;

export class SolrQuotaStore implements QuotaStore {
  constructor(readonly records: SolrRecords) {}

  async takeQuota(
    entries: readonly QuotaEntry[],
    period: string,
  ): Promise<QuotaTake> {
    const keys = entries.map(entry => usageKey(entry.key, period));
    return this.records.locked(
      keys.map(key => lockKey(USAGE, key)),
      async () => {
        const kept = await Promise.all(
          keys.map(async key => this.records.getStored<Usage>(USAGE, key)),
        );
        const spent = entries.find(
          (entry, index) => (kept[index]?.record.used ?? 0) >= entry.limit,
        );
        if (spent) return { entry: spent, ok: false };
        await this.records.client.add(
          entries.map((entry, index) => {
            const used = (kept[index]?.record.used ?? 0) + 1;
            return documentOf(
              USAGE,
              { key: entry.key, period, used } satisfies Usage,
              {
                key_s: usageKey(entry.key, period),
                usage_key_s: entry.key,
                usage_window_s: period,
                used_i: used,
              },
              kept[index],
            );
          }),
        );
        return { ok: true };
      },
    );
  }

  async quotaUsed(key: string, period: string): Promise<number> {
    return (
      (await this.records.get<Usage>(USAGE, usageKey(key, period)))?.used ?? 0
    );
  }
}
