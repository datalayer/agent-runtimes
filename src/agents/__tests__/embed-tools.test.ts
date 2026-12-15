/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import type { FrontendToolDefinition } from '../../types/tools';
import { registerWebMcpTools } from '../../tools/webmcp';
import {
  NO_EMBED_TOOLS,
  embedConfigurationSourceOf,
  embedPolicedTools,
  isHostTool,
  readAgentEmbedTools,
} from '../embed/embedTools';

const tool = (
  name: string,
  more: Partial<FrontendToolDefinition> = {},
): FrontendToolDefinition =>
  ({
    name,
    description: `Does ${name}.`,
    parameters: { type: 'object', properties: {} },
    handler: async () => name,
    ...more,
  }) as FrontendToolDefinition;

const TOOLS = [
  tool('cellsReadRange'),
  tool('cellsWriteRange'),
  tool('host_context'),
  tool('host_open_ticket', { requiresApproval: true }),
  // It says it is exposed itself: embedded, its owner's word decides.
  tool('deckDeleteSlide', { webmcp: true }),
];

afterEach(() => {
  vi.restoreAllMocks();
  delete (globalThis as { toolManager?: unknown }).toolManager;
});

describe('an embedded agent’s tools', () => {
  it('are read from ai-agents by the agent’s id, with no credentials', async () => {
    expect(embedConfigurationSourceOf('https://run.example/', '01ABC/x')).toBe(
      'https://run.example/api/ai-agents/v1/agents/embedded/01ABC%2Fx/config',
    );
    const fetcher = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        new Response(
          JSON.stringify({
            tools: {
              available: ['cellsReadRange'],
              webmcp: [],
              unlisted: false,
            },
          }),
        ),
    );
    const policy = await readAgentEmbedTools({
      api: 'https://run.example',
      agent: '01ABC',
      fetcher: fetcher as unknown as typeof fetch,
    });
    expect(policy.available).toEqual(['cellsReadRange']);
    expect(fetcher.mock.calls[0][1]).toMatchObject({ credentials: 'omit' });
    expect(JSON.stringify(fetcher.mock.calls[0])).not.toMatch(/authorization/i);
  });

  it('are none when the configuration is not read, said once on the console', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const policy = await readAgentEmbedTools({
      api: 'https://run.example',
      agent: '01ABC',
      fetcher: (async () =>
        new Response('{}', { status: 403 })) as unknown as typeof fetch,
    });
    expect(policy).toBe(NO_EMBED_TOOLS);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(embedPolicedTools(TOOLS, policy)).toEqual([]);
  });

  it('are only those the server lists, the page’s own marked as untrusted content', () => {
    const offered = embedPolicedTools(TOOLS, {
      available: ['cellsReadRange', 'host_context', 'host_open_ticket'],
      webmcp: ['cellsReadRange'],
      unlisted: false,
    });
    expect(offered.map(entry => [entry.name, entry.webmcp])).toEqual([
      ['cellsReadRange', true],
      ['host_context', false],
      ['host_open_ticket', false],
    ]);
    expect(offered[0].annotations?.untrustedContentHint).toBeUndefined();
    expect(offered[1].annotations?.untrustedContentHint).toBe(true);
    expect(isHostTool('host_context') && isHostTool('host_x')).toBe(true);
    expect(isHostTool('cellsReadRange')).toBe(false);
  });

  it('are registered through WebMCP as the owner said, and never one a person must approve', () => {
    const registered: string[] = [];
    (globalThis as { toolManager?: unknown }).toolManager = {
      registerTool: (entry: { name: string }) => {
        registered.push(entry.name);
      },
    };
    // A policy naming an approval-gated tool (the server refuses to keep
    // one): the page still does not register it.
    const offered = embedPolicedTools(TOOLS, {
      available: TOOLS.map(entry => entry.name),
      webmcp: ['cellsReadRange', 'host_open_ticket', 'host_context'],
      unlisted: false,
    });
    // The chat's default is on here: a tool the owner left off stays off.
    const release = registerWebMcpTools(offered, { byDefault: true });
    expect(registered).toEqual(['cellsReadRange', 'host_context']);
    release();
  });

  it('exposes nothing the server did not name, whatever a tool says itself', () => {
    const registered: string[] = [];
    (globalThis as { toolManager?: unknown }).toolManager = {
      registerTool: (entry: { name: string }) => {
        registered.push(entry.name);
      },
    };
    registerWebMcpTools(
      embedPolicedTools(TOOLS, {
        available: [],
        webmcp: [],
        unlisted: true,
      }),
      { byDefault: true },
    );
    expect(registered).toEqual([]);
  });
});
