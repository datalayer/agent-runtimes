/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An optional MCP server (agentspecs 0.0.189): said once for the agent,
 * under `optional.mcp_servers`, the agent starting without that server when
 * its secrets are not set up. Read and written back as agentspecs does;
 * an MCP server itself carries no `optional`.
 */

import { describe, expect, it } from 'vitest';
import { dumpAgentspec, parseAgentspec } from '../agents/agentspec';
import { checkAgentspec } from '../agents/checks';
import { AGENT_SOURCES } from '../../specs/agentCatalogue';

const agent = (extra: Record<string, unknown>) => ({
  schema: 'agent/v1',
  id: 'posting',
  name: 'Posting',
  extends: 'marketer:0.0.1',
  ui: [{ plugin: 'chat' }],
  ...extra,
});

describe('an optional MCP server', () => {
  it('is read and written back under `optional.mcp_servers`', () => {
    const document = agent({
      mcp_servers: [
        { server: 'discord:0.0.1', access: 'write' },
        'github:0.0.1',
      ],
      optional: { mcp_servers: ['discord:0.0.1'] },
    });
    const { app, problems } = parseAgentspec(document);
    expect(problems).toEqual([]);
    expect(app.mcpServers.map(connection => connection.server)).toEqual([
      'discord:0.0.1',
      'github:0.0.1',
    ]);
    expect(app.runSettings?.optional).toEqual({
      mcp_servers: ['discord:0.0.1'],
    });
    expect(dumpAgentspec(app).optional).toEqual(document.optional);
    expect(dumpAgentspec(app).mcp_servers).toEqual(document.mcp_servers);
  });

  it('is said by the catalogue’s marketer agent', () => {
    expect(
      (AGENT_SOURCES['marketer'].optional as Record<string, string[]>)
        .mcp_servers,
    ).toEqual(expect.arrayContaining(['discord:0.0.1']));
  });

  it('is not said on an MCP server', () => {
    const wrong = checkAgentspec(
      agent({ mcp_servers: [{ server: 'discord:0.0.1', optional: true }] }),
    );
    expect(wrong.problems.join(' ')).toContain(
      'mcp_servers.0.optional: is not a key of an MCP server',
    );
  });
});
