/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 *
 * @vitest-environment node
 */

/** Which application a host's turn runs: in a channel, only the one shipped there. */

import { describe, expect, it, vi } from 'vitest';
import {
  resolveApplication,
  scopeOf,
  usableAllowances,
  type AllowanceView,
} from '../resolution';

const allowance = (
  applicationId: string,
  more: Partial<AllowanceView> = {},
): AllowanceView => ({
  applicationId,
  enabled: true,
  name: applicationId,
  ...more,
});

const lookups = (
  more: Partial<Parameters<typeof resolveApplication>[0]> = {},
) => ({
  allowances: [] as AllowanceView[],
  anywhere: vi.fn(async (): Promise<string | undefined> => 'anywhere-app'),
  channel: vi.fn(async () => undefined),
  defaultApplication: vi.fn(async () => 'default-app'),
  next: vi.fn(async (): Promise<string | undefined> => undefined),
  visibility: 'channel' as const,
  ...more,
});

describe('resolveApplication in a direct conversation', () => {
  it("keeps the thread's own, then the choice, the next session, the default; never a channel's rule", async () => {
    const direct = { visibility: 'direct' as const };
    const own = lookups({
      ...direct,
      threadApplication: 'thread-app',
      explicit: 'x',
    });
    expect(await resolveApplication(own)).toMatchObject({
      ok: true,
      applicationId: 'thread-app',
    });
    expect(own.next).not.toHaveBeenCalled();
    expect(
      await resolveApplication(lookups({ ...direct, explicit: 'chosen' })),
    ).toMatchObject({ applicationId: 'chosen' });
    expect(
      await resolveApplication(
        lookups({ ...direct, next: async () => 'next-app' }),
      ),
    ).toMatchObject({ applicationId: 'next-app' });
    const plain = lookups({
      ...direct,
      channel: vi.fn(async () => ({ state: 'deny' as const })),
    });
    expect(await resolveApplication(plain)).toMatchObject({
      applicationId: 'default-app',
    });
    expect(plain.channel).not.toHaveBeenCalled();
    expect(plain.anywhere).not.toHaveBeenCalled();
    expect(
      await resolveApplication(
        lookups({ ...direct, defaultApplication: async () => undefined }),
      ),
    ).toEqual({ ok: false, refusal: 'no-application' });
  });
});

describe('resolveApplication in a channel', () => {
  it('runs the application bound to the channel, before the any-channel one', async () => {
    const bound = lookups({
      channel: vi.fn(async () => ({
        state: 'allow' as const,
        applicationId: 'chan-app',
      })),
    });
    expect(await resolveApplication(bound)).toMatchObject({
      ok: true,
      applicationId: 'chan-app',
    });
    expect(bound.anywhere).not.toHaveBeenCalled();
    expect(bound.defaultApplication).not.toHaveBeenCalled();
    const open = lookups();
    expect(await resolveApplication(open)).toMatchObject({
      ok: true,
      applicationId: 'anywhere-app',
    });
    expect(open.defaultApplication).not.toHaveBeenCalled();
  });

  it('answers nobody in a channel turned off, or shipped no application', async () => {
    const denied = lookups({
      channel: vi.fn(async () => ({ state: 'deny' as const })),
    });
    expect(await resolveApplication(denied)).toEqual({
      ok: false,
      refusal: 'channel-denied',
    });
    expect(denied.anywhere).not.toHaveBeenCalled();
    expect(
      await resolveApplication(lookups({ anywhere: async () => undefined })),
    ).toEqual({ ok: false, refusal: 'not-shipped-here' });
    // The default answers in direct conversations only: never in a channel.
    expect(
      await resolveApplication(
        lookups({
          anywhere: async () => '',
          defaultApplication: async () => 'default-app',
        }),
      ),
    ).toEqual({ ok: false, refusal: 'not-shipped-here' });
  });

  it("refuses a thread's own, a chosen or a next application other than the one shipped there", async () => {
    const other = allowance('other-app');
    for (const asked of [
      { threadApplication: 'other-app' },
      { explicit: 'other-app' },
      { next: async () => 'other-app' },
    ]) {
      expect(
        await resolveApplication(
          lookups({ allowances: [other, allowance('anywhere-app')], ...asked }),
        ),
      ).toEqual({ ok: false, refusal: 'not-shipped-here', allowance: other });
    }
    expect(
      await resolveApplication(lookups({ threadApplication: 'anywhere-app' })),
    ).toMatchObject({ ok: true, applicationId: 'anywhere-app' });
  });

  it('refuses the one shipped there when the installation no longer allows it, or it is off', async () => {
    expect(
      await resolveApplication(lookups({ allowances: [allowance('other')] })),
    ).toEqual({ ok: false, refusal: 'not-allowed' });
    expect(
      await resolveApplication(
        lookups({
          allowances: [allowance('anywhere-app', { enabled: false })],
        }),
      ),
    ).toEqual({ ok: false, refusal: 'not-allowed' });
  });
});

describe('usableAllowances and scopeOf', () => {
  it('offers the enabled ones', () => {
    expect(
      usableAllowances([
        allowance('a'),
        allowance('b', { enabled: false }),
      ]).map(one => one.applicationId),
    ).toEqual(['a']);
  });

  it('says where each application answers', () => {
    const installation = {
      anywhere: 'a',
      channels: [
        { state: 'allow' as const, deployment: 'b' },
        { state: 'deny' as const, deployment: '' },
      ],
    };
    expect(['a', 'b', 'c'].map(uid => scopeOf(installation, uid))).toEqual([
      'anywhere',
      'channels',
      'direct',
    ]);
  });
});
