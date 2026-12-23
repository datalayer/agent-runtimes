/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { runtimes } from '..';
import { requestDatalayerAPI } from '@datalayer/core/lib/api/DatalayerApi';
import { MOCK_JWT_TOKEN } from '../../../__tests__/shared/test-constants';

vi.mock('@datalayer/core/lib/api/DatalayerApi', () => ({
  requestDatalayerAPI: vi.fn(),
}));

describe('Runtimes API', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('should list runtimes', async () => {
    const mockResponse = {
      success: true,
      runtimes: [{ runtime_name: 'test-runtime' }],
    };
    vi.mocked(requestDatalayerAPI).mockResolvedValue(mockResponse);

    const result = await runtimes.listRuntimes(MOCK_JWT_TOKEN);
    expect(requestDatalayerAPI).toHaveBeenCalled();
    expect(result).toEqual(mockResponse);
  });

  it('should list runtime memories with query params', async () => {
    const mockResponse = {
      success: true,
      count: 1,
      limit: 10,
      offset: 0,
      memories: [{ id: 'm-1', memory: 'remember this' }],
    };
    vi.mocked(requestDatalayerAPI).mockResolvedValue(mockResponse);

    const result = await runtimes.listRuntimeMemories(MOCK_JWT_TOKEN, {
      agentId: 'agent-1',
      limit: 10,
      offset: 0,
    });

    expect(requestDatalayerAPI).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'GET',
        token: MOCK_JWT_TOKEN,
      }),
    );
    const call = vi.mocked(requestDatalayerAPI).mock.calls.at(0)?.[0] as any;
    expect(String(call?.url || '')).toContain('/api/runtimes/v1/memories');
    expect(String(call?.url || '')).toContain('agent_id=agent-1');
    expect(result.memories).toHaveLength(1);
  });

  it("lists one session's memories by its ULID", async () => {
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      count: 0,
      memories: [],
    });
    await runtimes.listRuntimeMemories(MOCK_JWT_TOKEN, {
      sessionId: '01KS0000000000000000000001',
    });
    const call = vi.mocked(requestDatalayerAPI).mock.calls.at(-1)?.[0] as any;
    expect(String(call?.url || '')).toContain(
      'session_id=01KS0000000000000000000001',
    );
  });

  it('forgets one memory of the caller by its id', async () => {
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      forgotten: 1,
    });

    const result = await runtimes.forgetRuntimeMemory(MOCK_JWT_TOKEN, 'm 1');

    const call = vi.mocked(requestDatalayerAPI).mock.calls.at(0)?.[0] as any;
    expect(call.method).toBe('DELETE');
    expect(String(call.url)).toMatch(/\/api\/runtimes\/v1\/memories\/m%201$/);
    expect(result).toEqual({ success: true, forgotten: 1 });
  });

  it('corrects one memory in place, with the words it should remember', async () => {
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      memory: {
        id: 'm 1',
        memory: 'Prefers long replies',
        corrected_by: 'ada',
      },
    });

    const result = await runtimes.correctRuntimeMemory(
      MOCK_JWT_TOKEN,
      'm 1',
      'Prefers long replies',
    );

    const call = vi.mocked(requestDatalayerAPI).mock.calls.at(0)?.[0] as any;
    expect(call.method).toBe('PATCH');
    expect(String(call.url)).toMatch(/\/api\/runtimes\/v1\/memories\/m%201$/);
    expect(call.body).toEqual({ memory: 'Prefers long replies' });
    expect(result.memory.corrected_by).toBe('ada');
    await expect(
      runtimes.correctRuntimeMemory(MOCK_JWT_TOKEN, 'm 1', ' '),
    ).rejects.toThrow();
  });

  it('forgets everything an agent remembers, no more than confirmed', async () => {
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      forgotten: 7,
    });

    const result = await runtimes.forgetRuntimeMemories(
      MOCK_JWT_TOKEN,
      'app:01ABC',
      7,
    );

    const call = vi.mocked(requestDatalayerAPI).mock.calls.at(0)?.[0] as any;
    expect(call.method).toBe('DELETE');
    expect(String(call.url)).toContain(
      '/api/runtimes/v1/memories?agent_id=app%3A01ABC&count=7',
    );
    expect(result.forgotten).toBe(7);
    await expect(
      runtimes.forgetRuntimeMemories(MOCK_JWT_TOKEN, 'app:01ABC', -1),
    ).rejects.toThrow('the count confirmed');
  });
  it('reads, allows and stops what an agent shares of the caller', async () => {
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      shares: [{ source: 'app:01A', reader: 'app:01B', allowed_at: null }],
      share: { source: 'app:01A', reader: 'app:01B', allowed_at: null },
    });

    const shares = await runtimes.listRuntimeMemoryShares(MOCK_JWT_TOKEN, {
      source: 'app:01A',
    });
    let call = vi.mocked(requestDatalayerAPI).mock.calls.at(-1)?.[0] as any;
    expect(call.method).toBe('GET');
    expect(String(call.url)).toMatch(
      /\/api\/runtimes\/v1\/memory-shares\?source=app%3A01A$/,
    );
    expect(shares[0].reader).toBe('app:01B');

    await runtimes.allowRuntimeMemoryShare(
      MOCK_JWT_TOKEN,
      'app:01A',
      'app:01B',
    );
    call = vi.mocked(requestDatalayerAPI).mock.calls.at(-1)?.[0] as any;
    expect(call.method).toBe('PUT');
    expect(call.body).toEqual({ source: 'app:01A', reader: 'app:01B' });

    await runtimes.stopRuntimeMemoryShare(MOCK_JWT_TOKEN, 'app:01A', 'app:01B');
    call = vi.mocked(requestDatalayerAPI).mock.calls.at(-1)?.[0] as any;
    expect(call.method).toBe('DELETE');
    expect(String(call.url)).toContain(
      '/memory-shares?source=app%3A01A&reader=app%3A01B',
    );
    await expect(
      runtimes.allowRuntimeMemoryShare(MOCK_JWT_TOKEN, ' ', 'app:01B'),
    ).rejects.toThrow();
  });
  it('pauses with the body the Operator reads: mode, why, agentspec', async () => {
    const answer = {
      success: true,
      message: 'Runtime rt-1 is pausing.',
      runtime_object: 'runtime-rt-1',
      runtime_uid: 'rt-1',
      phase: 'pausing',
    };
    vi.mocked(requestDatalayerAPI).mockResolvedValue(answer);

    const result = await runtimes.pauseRuntime(
      MOCK_JWT_TOKEN,
      'rt-1',
      'https://runtimes.example',
      { mode: 'criu', why: 'before the upgrade' },
    );

    expect(requestDatalayerAPI).toHaveBeenCalledWith({
      url: 'https://runtimes.example/api/runtimes/v1/runtimes/rt-1/pause',
      method: 'POST',
      token: MOCK_JWT_TOKEN,
      body: { mode: 'criu', why: 'before the upgrade' },
    });
    expect(result.phase).toBe('pausing');
  });

  it('resumes with the body the Operator reads, and none when nothing is given', async () => {
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      message: 'Runtime rt-1 is resuming.',
      runtime_object: 'runtime-rt-1',
      runtime_uid: 'rt-2',
      phase: 'resuming',
    });

    await runtimes.resumeRuntime(
      MOCK_JWT_TOKEN,
      'rt-1',
      'https://runtimes.example',
      {
        credits_limit: 5,
        environment_name: 'ai-agents-env',
      },
    );
    expect(requestDatalayerAPI).toHaveBeenLastCalledWith({
      url: 'https://runtimes.example/api/runtimes/v1/runtimes/rt-1/resume',
      method: 'POST',
      token: MOCK_JWT_TOKEN,
      body: { credits_limit: 5, environment_name: 'ai-agents-env' },
    });

    await runtimes.resumeRuntime(
      MOCK_JWT_TOKEN,
      'rt-1',
      'https://runtimes.example',
    );
    expect(requestDatalayerAPI).toHaveBeenLastCalledWith({
      url: 'https://runtimes.example/api/runtimes/v1/runtimes/rt-1/resume',
      method: 'POST',
      token: MOCK_JWT_TOKEN,
    });
  });
});
