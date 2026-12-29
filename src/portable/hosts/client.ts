/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The ai-agents host client every chat host calls (moved from the Slack service).
 *
 * @module portable/hosts/client
 */

import { z } from 'zod';

import {
  bindSchema,
  decisionSchema,
  deliveryOfOutbox,
  HOST_KEY_HEADER,
  linkCodeSchema,
  linkStateSchema,
  handoffSchema,
  presentationSchema,
  selfSchema,
  webhookSchema,
  type ApprovalPresentation,
  type HostDelivery,
} from './contracts';

/** What ai-agents refused, with its status and its sentence. */
export class HostRefusedError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
    readonly what: string,
  ) {
    super(`${what} (${status}): ${detail}`);
  }
}

export type HostSelf = Readonly<{
  accountUid: string;
  /** The one deployment answering in any channel the host is invited to; `''` for none. */
  anywhere: string;
  /** Each channel turned off (`deny`), or bound to the one deployment answering there (`allow`). */
  channels: ReadonlyArray<{
    deployment: string;
    id: string;
    state: 'allow' | 'deny';
  }>;
  defaultDeployment?: string;
  deployments: ReadonlyArray<{
    alwaysOn: boolean;
    agentspecName: string;
    uid: string;
  }>;
  paused: boolean;
  /**
   * The registered webhook, if any: where, the key its secret is derived
   * under, and whether ai-agents asks it registered again.
   */
  delivery?: Readonly<{
    key?: string;
    renew: boolean;
    url: string;
    version: number;
  }>;
  /** The installation's own uid: what its deliveries are addressed to. */
  uid: string;
}>;

export type BoundHost = Readonly<{
  defaultDeployment?: string;
  hostKey: string;
  hostUid: string;
  name?: string;
}>;

/**
 * The generic host routes of ai-agents a host calls besides the credential exchange: as the installation,
 * with its key in `X-Datalayer-Host-Key`, or as a person, with the host token
 * the exchange answered. Any host speaks them.
 */
/** Which app a host runs as: Datalayer's own, or one the person brought (`custom`). */
export type HostProvider = 'datalayer' | 'custom';

export class DatalayerHostClient {
  constructor(
    readonly apiUrl: string,
    readonly fetchImplementation: typeof fetch = fetch,
  ) {}

  #url(path: string): string {
    return `${this.apiUrl}/api/ai-agents/v1${path}`;
  }

  async #call<T>(
    what: string,
    path: string,
    init: { body?: unknown; hostKey?: string; method?: string; token?: string },
    schema: z.ZodType<T>,
  ): Promise<T> {
    const headers: Record<string, string> = {};
    if (init.body !== undefined) headers['content-type'] = 'application/json';
    if (init.hostKey) headers[HOST_KEY_HEADER] = init.hostKey;
    if (init.token) headers.authorization = `Bearer ${init.token}`;
    const response = await this.fetchImplementation(this.#url(path), {
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      headers,
      method: init.method ?? 'GET',
    });
    const body = (await response.json().catch(() => ({}))) as Record<
      string,
      unknown
    >;
    if (!response.ok || body.success === false)
      throw new HostRefusedError(
        response.status,
        typeof body.detail === 'string' ? body.detail : 'refused',
        what,
      );
    return schema.parse(body);
  }

  /**
   * Bind the installation its owner set up, with the code their browser
   * carried, asserting the app this host runs as: `datalayer` for
   * Datalayer's own app, `custom` with the app's id for one the person
   * brought. Datalayer refuses a provider that is not the one the
   * installation was registered for (409), and a bind without one (422).
   */
  async bind(input: {
    code: string;
    externalId: string;
    name?: string;
    provider: HostProvider;
    customAppId?: string;
  }): Promise<BoundHost> {
    if (input.provider === 'custom' && !input.customAppId) {
      throw new Error(
        "A custom app's bind names its app id (customAppId): Datalayer refuses it otherwise.",
      );
    }
    const bound = await this.#call(
      'Datalayer did not bind the installation',
      '/agents/hosts/bind',
      {
        body: {
          code: input.code,
          external_id: input.externalId,
          name: input.name ?? '',
          provider: input.provider,
          custom_app_id:
            input.provider === 'custom' ? (input.customAppId ?? '') : '',
        },
        method: 'POST',
      },
      bindSchema,
    );
    return {
      defaultDeployment: bound.host.default_deployment || undefined,
      hostKey: bound.host_key,
      hostUid: bound.host.uid,
      name: bound.host.name,
    };
  }

  /** The installation was removed from its host: it ends at Datalayer (revocation). */
  async uninstalled(hostKey: string): Promise<void> {
    await this.#call(
      'Datalayer did not end the installation',
      '/agents/hosts/self',
      { hostKey, method: 'DELETE' },
      z.unknown(),
    );
  }

  /**
   * The installation as Datalayer keeps it: the deployments it allows (with
   * their application's name and whether each is always on), the default, the
   * channel policy, whether it is paused, and its uid (a host bound
   * outside the install flow, such as a development app given its key,
   * reads it here to poll its deliveries).
   */
  async self(hostKey: string): Promise<HostSelf> {
    const answered = await this.#call(
      'Datalayer did not answer the installation',
      '/agents/hosts/self',
      { hostKey },
      selfSchema,
    );
    const host = answered.host;
    return {
      accountUid: host.account_uid ?? '',
      anywhere: host.anywhere ?? '',
      channels: (host.channels ?? []).map(one => ({
        deployment: one.deployment ?? '',
        id: one.id,
        state: one.state,
      })),
      defaultDeployment: host.default_deployment || undefined,
      deployments: host.deployments.map(one => ({
        alwaysOn: one.always_on ?? false,
        agentspecName: one.agentspec_name ?? '',
        uid: one.uid,
      })),
      paused: host.paused ?? false,
      ...(host.delivery?.url
        ? {
            delivery: {
              ...(host.delivery.key ? { key: host.delivery.key } : {}),
              renew: host.delivery.renew ?? false,
              url: host.delivery.url,
              version: host.delivery.version ?? 0,
            },
          }
        : {}),
      uid: host.uid,
    };
  }

  /**
   * The host's own administration (`/datalayer-admin`):
   * pause, resume or one channel's rule, for the host
   * user linked to the installation's owner; Datalayer refuses anyone else
   * (403), whatever their role in the host.
   */
  async admin(
    hostKey: string,
    externalUserId: string,
    change: Readonly<{
      paused?: boolean;
      channel?: Readonly<{
        id: string;
        state: 'allow' | 'deny';
        deployment?: string;
      }>;
    }>,
  ): Promise<{ paused: boolean }> {
    const answered = await this.#call(
      'Datalayer did not take the change',
      '/agents/hosts/self/admin',
      {
        body: { external_user_id: externalUserId, ...change },
        hostKey,
        method: 'POST',
      },
      z.object({
        host: z.object({ paused: z.boolean().optional() }).loose(),
      }),
    );
    return { paused: answered.host.paused ?? false };
  }

  /** The host unlinks one of its users: how many links ended. */
  async unlink(hostKey: string, externalUserId: string): Promise<number> {
    const answered = await this.#call(
      'Datalayer did not unlink the account',
      `/agents/hosts/self/links/${encodeURIComponent(externalUserId)}`,
      { hostKey, method: 'DELETE' },
      z.object({ revoked: z.number().int() }),
    );
    return answered.revoked;
  }

  /** A one-use code a host user redeems, signed in to Datalayer, to link their account. */
  async linkCode(
    hostKey: string,
    externalUserId: string,
    externalUserName = '',
  ): Promise<{ code: string; expiresIn: number }> {
    const answered = await this.#call(
      'Datalayer did not answer a link code',
      '/agents/hosts/self/link-codes',
      {
        body: {
          external_user_id: externalUserId,
          external_user_name: externalUserName,
        },
        hostKey,
        method: 'POST',
      },
      linkCodeSchema,
    );
    return { code: answered.code, expiresIn: answered.expires_in };
  }

  /** Whether a host user is linked, and to which principal. */
  async linkState(
    hostKey: string,
    externalUserId: string,
  ): Promise<{ linked: boolean; principalUid?: string }> {
    const state = await this.#call(
      'Datalayer did not say whether the account is linked',
      `/agents/hosts/self/links/${encodeURIComponent(externalUserId)}`,
      { hostKey },
      linkStateSchema,
    );
    return { linked: state.linked, principalUid: state.principal_uid };
  }

  /**
   * Where deliveries are pushed: answered the secret they are signed with,
   * once, and the key it is derived under (kept beside it: every push names
   * it). Registering again moves the version: the old secret stops.
   */
  async setWebhook(
    hostKey: string,
    url: string,
  ): Promise<{ key?: string; signingSecret: string; version: number }> {
    const hook = await this.#call(
      'Datalayer did not register the delivery address',
      '/agents/hosts/self/delivery',
      {
        body: {
          events: ['approval.requested', 'approval.decided', 'turn.completed'],
          url,
        },
        hostKey,
        method: 'PUT',
      },
      webhookSchema,
    );
    return {
      ...(hook.key ? { key: hook.key } : {}),
      signingSecret: hook.signing_secret,
      version: hook.version,
    };
  }

  /** What the installation has not acknowledged, oldest first: pushed or not. */
  async outbox(hostKey: string, limit = 100): Promise<HostDelivery[]> {
    const listed = await this.#call(
      'Datalayer did not answer the outbox',
      `/agents/hosts/self/deliveries?limit=${limit}`,
      { hostKey },
      z.object({ deliveries: z.array(z.unknown()) }),
    );
    return listed.deliveries.map(deliveryOfOutbox);
  }

  async acknowledge(hostKey: string, deliveryUid: string): Promise<void> {
    await this.#call(
      'Datalayer did not take the acknowledgement',
      `/agents/hosts/self/deliveries/${encodeURIComponent(deliveryUid)}/ack`,
      { hostKey, method: 'POST' },
      z.unknown(),
    );
  }

  /**
   * *Open in Datalayer*: a one-use code for the host token's person
   * that opens one session or approval after sign-in. Answers the landing's
   * path that redeems it; never a bearer token in a URL.
   */
  async handoff(
    token: string,
    kind: 'session' | 'approval',
    target: string,
  ): Promise<{ path: string; expiresIn: number }> {
    const made = await this.#call(
      'Datalayer did not make the link',
      '/agents/hosts/handoffs',
      { body: { kind, target }, method: 'POST', token },
      handoffSchema,
    );
    return { expiresIn: made.expires_in, path: made.path };
  }

  /** How an approval is shown, read as the person it waits on (their host token). */
  async presentation(
    token: string,
    approvalId: string,
  ): Promise<ApprovalPresentation> {
    const answered = await this.#call(
      'Datalayer did not answer the approval',
      `/tool-approvals/${encodeURIComponent(approvalId)}/presentation`,
      { token },
      z.object({ presentation: presentationSchema }),
    );
    return answered.presentation;
  }

  /** Decide an approval as its person, on the very presentation shown (its digest). */
  async decide(
    token: string,
    approvalId: string,
    decision: { approve: boolean; digest: string; note?: string },
  ): Promise<{ status: string }> {
    const answered = await this.#call(
      'Datalayer did not take the decision',
      `/agents/hosts/approvals/${encodeURIComponent(approvalId)}/decision`,
      {
        body: {
          approve: decision.approve,
          digest: decision.digest,
          note: decision.note || null,
        },
        method: 'POST',
        token,
      },
      decisionSchema,
    );
    return { status: answered.approval.status };
  }
}
