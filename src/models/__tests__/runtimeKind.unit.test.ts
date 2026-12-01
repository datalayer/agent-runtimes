/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a runtime runs, as the Operator says it (WHAT_RUNS phase 3, WR-09).
 *
 * Every record the runtimes service lists carries the Operator's `kind`,
 * `backend` and `provider` (and the ids of what it runs): the DTO hands
 * them on as they came, derives none of them, and `listRuntimes` asks the
 * Operator for one kind with `?kind=`.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { requestDatalayerAPI } from '@datalayer/core/lib/api/DatalayerApi';
import { RuntimeDTO } from '../RuntimeDTO';
import { listRuntimes } from '../../api/runtimes/runtimes';
import { MOCK_JWT_TOKEN } from '../../__tests__/shared/test-constants';

vi.mock('@datalayer/core/lib/api/DatalayerApi', () => ({
  requestDatalayerAPI: vi.fn(),
}));

const BASE = {
  uid: '01a',
  runtime_name: '01a',
  given_name: 'Accountant',
  environment: { name: 'ai-agents-env', title: 'AI Agents' },
  ingress: '',
  token: '',
  type: 'notebook' as const,
  burning_rate: 0.01,
  started_at: '1794382982',
  expired_at: '1794386582',
};

describe('RuntimeDTO', () => {
  it('hands on the kind, backend, provider and agentspec as the Operator answered them', () => {
    const application = new RuntimeDTO(
      {
        ...BASE,
        kind: 'application',
        backend: 'pod',
        provider: 'datalayer',
        deployment_uid: '01dep',
        agentspec_uid: 'accountant',
        deployment_slug: 'accountant',
        agent_spec_id: 'accountant-agent',
      },
      {} as any,
    );
    expect(application.kind).toBe('application');
    expect(application.backend).toBe('pod');
    expect(application.provider).toBe('datalayer');
    expect(application.agentSpecId).toBe('accountant-agent');
    expect(application.deploymentSlug).toBe('accountant');
    expect(application.toJSON()).toMatchObject({
      kind: 'application',
      backend: 'pod',
      provider: 'datalayer',
      agentSpecId: 'accountant-agent',
    });
  });

  it('reads an external sandbox from its backend and provider, not from its name', () => {
    const sandbox = new RuntimeDTO(
      {
        ...BASE,
        uid: 'x1',
        runtime_name: 'x1',
        kind: 'sandbox',
        backend: 'external',
        provider: 'e2b',
      },
      {} as any,
    );
    expect(sandbox.kind).toBe('sandbox');
    expect(sandbox.backend).toBe('external');
    expect(sandbox.provider).toBe('e2b');
  });

  it('derives no kind for a row of a remote runtimes service', () => {
    const remote = new RuntimeDTO({ ...BASE, location: 'remote' }, {} as any);
    expect(remote.kind).toBe('');
    expect(remote.backend).toBe('');
    expect(remote.toJSON().kind).toBe('');
  });
});

describe('listRuntimes', () => {
  beforeEach(() => {
    vi.mocked(requestDatalayerAPI).mockReset();
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      runtimes: [],
    } as any);
  });

  it('asks the Operator for one kind with ?kind=', async () => {
    await listRuntimes(MOCK_JWT_TOKEN, 'https://r.example', 'sandbox');
    expect(vi.mocked(requestDatalayerAPI).mock.calls[0][0].url).toBe(
      'https://r.example/api/runtimes/v1/runtimes?kind=sandbox',
    );
  });

  it('lists every runtime when no kind is asked', async () => {
    await listRuntimes(MOCK_JWT_TOKEN, 'https://r.example');
    expect(vi.mocked(requestDatalayerAPI).mock.calls[0][0].url).toBe(
      'https://r.example/api/runtimes/v1/runtimes',
    );
  });
});
