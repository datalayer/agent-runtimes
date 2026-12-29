/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 *
 * @vitest-environment node
 */

/**
 * The host client's administration call: the
 * contract's request with the host key, and Datalayer's refusal of anyone
 * but the linked owner said as a `HostRefusedError`.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { DatalayerHostClient, HostRefusedError } from '../client';

const contracts = JSON.parse(
  readFileSync(join(__dirname, '..', 'contracts.json'), 'utf8'),
) as {
  admin: {
    request: { external_user_id: string; paused: boolean };
    channel_request: {
      external_user_id: string;
      channel: { id: string; state: 'allow' | 'deny' };
    };
    refusals: Record<string, number>;
  };
  headers: Record<string, string>;
  routes: Record<string, string>;
};

const API = 'https://run1.datalayer.run';

describe('DatalayerHostClient.bind', () => {
  it("asserts the provider the contract's requests name", async () => {
    for (const request of [
      contracts.bind.request,
      contracts.discord.bind_request,
      contracts.whatsapp.bind_request,
    ]) {
      const calls: Array<{ url: string; init?: RequestInit }> = [];
      const client = new DatalayerHostClient(API, (async (
        url: string | URL,
        init?: RequestInit,
      ) => {
        calls.push({ init, url: String(url) });
        return Response.json({
          success: true,
          host: { uid: 'h-1', state: 'active', name: 'Acme' },
          host_key: 'dlhk_key',
        });
      }) as typeof fetch);
      const bound = await client.bind({
        code: request.code,
        externalId: request.external_id,
        name: request.name,
        provider: request.provider,
        customAppId: request.custom_app_id || undefined,
      });
      expect(bound.hostKey).toBe('dlhk_key');
      expect(
        `${calls[0]?.init?.method} ${new URL(calls[0]!.url).pathname}`,
      ).toBe(contracts.routes.bind);
      expect(JSON.parse(String(calls[0]?.init?.body))).toEqual(request);
    }
  });

  it('refuses a custom bind without its app id before asking', async () => {
    const client = new DatalayerHostClient(API, (async () => {
      throw new Error('not asked');
    }) as typeof fetch);
    await expect(
      client.bind({ code: 'dlhc_x', externalId: 'A:-:T', provider: 'custom' }),
    ).rejects.toThrow("A custom app's bind names its app id (customAppId)");
  });
});

describe('DatalayerHostClient.admin', () => {
  it("sends the contract's requests with the host key, and reads the pause back", async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const client = new DatalayerHostClient(API, (async (
      url: string | URL,
      init?: RequestInit,
    ) => {
      calls.push({ init, url: String(url) });
      return Response.json({
        success: true,
        host: { paused: Boolean(JSON.parse(String(init?.body)).paused) },
      });
    }) as typeof fetch);
    const { external_user_id: user, paused } = contracts.admin.request;
    expect(await client.admin('dlhk_key', user, { paused })).toEqual({
      paused: true,
    });
    const { channel } = contracts.admin.channel_request;
    expect(await client.admin('dlhk_key', user, { channel })).toEqual({
      paused: false,
    });
    expect(`${calls[0]?.init?.method} ${new URL(calls[0]!.url).pathname}`).toBe(
      contracts.routes.admin,
    );
    expect(
      (calls[0]?.init?.headers as Record<string, string>)[
        contracts.headers.host_key!
      ],
    ).toBe('dlhk_key');
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual(
      contracts.admin.request,
    );
    expect(JSON.parse(String(calls[1]?.init?.body))).toEqual(
      contracts.admin.channel_request,
    );
  });

  it('says a refusal for anyone but the linked owner', async () => {
    const client = new DatalayerHostClient(API, (async () =>
      Response.json(
        {
          detail:
            'Only the owner of this connection, linked to it, changes it from the host.',
        },
        { status: contracts.admin.refusals.not_the_owner },
      )) as typeof fetch);
    const refused = await client
      .admin('dlhk_key', '1', { paused: true })
      .catch((error: unknown) => error);
    expect(refused).toBeInstanceOf(HostRefusedError);
    expect((refused as HostRefusedError).status).toBe(403);
  });
});

describe('DatalayerHostClient.self', () => {
  it('reads the installation, its uid included, with the host key', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const client = new DatalayerHostClient(API, (async (
      url: string | URL,
      init?: RequestInit,
    ) => {
      calls.push({ init, url: String(url) });
      return Response.json({
        success: true,
        host: {
          uid: 'bd7e7160',
          account_uid: 'owner',
          default_deployment: 'dep-1',
          deployments: [
            { uid: 'dep-1', agentspec_name: 'Chat', always_on: true },
          ],
          channels: [],
          anywhere: 'dep-1',
          paused: false,
        },
      });
    }) as typeof fetch);
    expect(await client.self('dlhk_key')).toEqual({
      accountUid: 'owner',
      anywhere: 'dep-1',
      channels: [],
      defaultDeployment: 'dep-1',
      deployments: [{ alwaysOn: true, agentspecName: 'Chat', uid: 'dep-1' }],
      paused: false,
      uid: 'bd7e7160',
    });
    expect(new URL(calls[0]!.url).pathname).toBe(
      '/api/ai-agents/v1/agents/hosts/self',
    );
    expect(
      (calls[0]?.init?.headers as Record<string, string>)[
        contracts.headers.host_key!
      ],
    ).toBe('dlhk_key');
  });

  it('reads the registered webhook: its key, and whether ai-agents asks it registered again', async () => {
    const answer = (delivery: Record<string, unknown>) =>
      new DatalayerHostClient(API, (async () =>
        Response.json({
          success: true,
          host: { uid: 'h-1', deployments: [], delivery },
        })) as typeof fetch);
    const url = 'https://slack.example/datalayer/deliveries/h-1';
    expect(
      (await answer({ url, version: 1, renew: true }).self('k')).delivery,
    ).toEqual({ renew: true, url, version: 1 });
    expect(
      (
        await answer({
          url,
          version: 2,
          key: 'ai-agents-host-deliveries-v1',
          renew: false,
        }).self('k')
      ).delivery,
    ).toEqual({
      key: 'ai-agents-host-deliveries-v1',
      renew: false,
      url,
      version: 2,
    });
    // No webhook registered (the outbox is read): nothing to renew.
    expect((await answer({ version: 1 }).self('k')).delivery).toBeUndefined();
  });

  it('refuses an answer without the installation uid', async () => {
    const client = new DatalayerHostClient(API, (async () =>
      Response.json({
        success: true,
        host: { deployments: [] },
      })) as typeof fetch);
    await expect(client.self('dlhk_key')).rejects.toThrow();
  });
});

describe('DatalayerHostClient.setWebhook', () => {
  it('answers the secret and the key it is derived under, and refuses a key of another ring', async () => {
    const reply = (key?: string) =>
      new DatalayerHostClient(API, (async () =>
        Response.json({
          success: true,
          url: 'https://slack.example/datalayer/deliveries/h-1',
          events: ['approval.requested'],
          version: 2,
          signing_secret: 's'.repeat(64),
          ...(key ? { key } : {}),
        })) as typeof fetch);
    expect(
      await reply('ai-agents-host-deliveries-v3').setWebhook('k', 'https://x'),
    ).toEqual({
      key: 'ai-agents-host-deliveries-v3',
      signingSecret: 's'.repeat(64),
      version: 2,
    });
    expect(await reply().setWebhook('k', 'https://x')).toEqual({
      signingSecret: 's'.repeat(64),
      version: 2,
    });
    await expect(
      reply('ai-agents-host-tokens-v1').setWebhook('k', 'https://x'),
    ).rejects.toThrow();
  });
});
