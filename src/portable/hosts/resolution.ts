/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Which application a host's turn runs. In a direct conversation: the
 * thread's own, else an explicit choice, else the one chosen for the
 * thread's next session, else the installation's default. In a channel,
 * exactly one application may answer: the one the channel is bound to, else
 * the installation's any-channel application; a channel turned off, or one
 * no application was shipped to, answers nobody, and a thread's own or a
 * chosen application that is not that one is refused there. Then that
 * application allowed and enabled. Datalayer's exchange checks the same
 * rule and the person at every turn: nothing here authorizes alone. The
 * host says each refusal in its own words. Moved from the Slack service.
 *
 * @module portable/hosts/resolution
 */

/** An application the installation allows, as a host keeps it to show and choose from. */
export type AllowanceView = Readonly<{
  applicationId: string;
  name: string;
  enabled: boolean;
}>;

/** A channel's own rule: turned off, or bound to the one application answering there. */
export type ChannelRule = Readonly<{
  state: 'allow' | 'deny';
  applicationId?: string;
}>;

export type ApplicationRefusal =
  'channel-denied' | 'not-shipped-here' | 'no-application' | 'not-allowed';

export type ApplicationResolution<A extends AllowanceView> =
  | Readonly<{ ok: true; applicationId: string; allowance?: A }>
  | Readonly<{ ok: false; refusal: ApplicationRefusal; allowance?: A }>;

/**
 * The application a turn runs, or why none does. The lookups are read only
 * when the order reaches them: each is one kept record of the installation,
 * never a scan. With no allowance kept, any application is taken
 * (Datalayer's exchange still decides).
 */
export async function resolveApplication<A extends AllowanceView>(input: {
  visibility: 'channel' | 'direct';
  /** The thread's application once it has a session: switching is explicit. */
  threadApplication?: string;
  /** The application chosen with this very prompt. */
  explicit?: string;
  /** The application chosen for the thread's next session. */
  next: () => Promise<string | undefined>;
  /** The channel's own rule; never read in a direct conversation. */
  channel: () => Promise<ChannelRule | undefined>;
  /** The installation's any-channel application; never read in a direct conversation. */
  anywhere: () => Promise<string | undefined>;
  /** The installation's default in a direct conversation; never read in a channel. */
  defaultApplication: () => Promise<string | undefined>;
  allowances: readonly A[];
}): Promise<ApplicationResolution<A>> {
  const wanted = async () =>
    input.threadApplication ?? input.explicit ?? (await input.next());
  let applicationId: string | undefined;
  if (input.visibility === 'channel') {
    const rule = await input.channel();
    if (rule?.state === 'deny') {
      return { ok: false, refusal: 'channel-denied' };
    }
    const placed =
      (rule?.state === 'allow' ? rule.applicationId : undefined) ||
      (await input.anywhere());
    if (!placed) {
      return { ok: false, refusal: 'not-shipped-here' };
    }
    const asked = await wanted();
    if (asked && asked !== placed) {
      return {
        ok: false,
        refusal: 'not-shipped-here',
        allowance: input.allowances.find(one => one.applicationId === asked),
      };
    }
    applicationId = placed;
  } else {
    applicationId = (await wanted()) ?? (await input.defaultApplication());
  }
  if (!applicationId) {
    return { ok: false, refusal: 'no-application' };
  }
  const allowance = input.allowances.find(
    one => one.applicationId === applicationId && one.enabled,
  );
  if (input.allowances.length > 0 && !allowance) {
    return { ok: false, refusal: 'not-allowed' };
  }
  return { ok: true, applicationId, allowance };
}

/** The applications a person may choose from in a direct conversation: the enabled ones. */
export function usableAllowances<A extends AllowanceView>(
  allowances: readonly A[],
): A[] {
  return allowances.filter(one => one.enabled);
}

/**
 * Where an application of an installation answers: in any channel (the
 * installation's any-channel application), in the channels bound to it, or
 * in direct conversations only. What a host says of it, never what
 * authorizes a turn.
 */
export function scopeOf(
  installation: Readonly<{
    anywhere: string;
    channels: ReadonlyArray<{ state: 'allow' | 'deny'; deployment: string }>;
  }>,
  applicationId: string,
): 'anywhere' | 'channels' | 'direct' {
  if (installation.anywhere === applicationId) return 'anywhere';
  return installation.channels.some(
    one => one.state === 'allow' && one.deployment === applicationId,
  )
    ? 'channels'
    : 'direct';
}
