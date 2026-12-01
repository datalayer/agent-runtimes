/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An optional connection (agentspecs 0.0.189, the marketer agent's
 * Discord since 0.0.194): read, written back and checked as agentspecs and
 * the Python side do — the agent starts without that server, and only
 * a server its agent says optional may be.
 */

import { describe, expect, it } from 'vitest';
import { dumpAgentspec, parseAgentspec } from '../agents/agentspec';
import { checkAgentspec } from '../agents/checks';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';

const app = (connections: unknown[]) => ({
  schema: 'agent.app/v1',
  id: 'posting',
  name: 'Posting',
  kind: 'chat',
  agent: 'marketer:0.0.1',
  connections,
  ui: [{ plugin: 'chat' }],
});

describe('an optional connection', () => {
  it('is read and written back, and left out when not optional', () => {
    const { app: read, problems } = parseAgentspec(
      app([
        { server: 'discord:0.0.1', access: 'write', optional: true },
        { server: 'github:0.0.1' },
      ]),
    );
    expect(problems).toEqual([]);
    expect(read.connections.map(connection => connection.optional)).toEqual([
      true,
      false,
    ]);
    expect(dumpAgentspec(read).connections).toEqual([
      { server: 'discord:0.0.1', access: 'write', optional: true },
      { server: 'github:0.0.1' },
    ]);
  });

  it('is carried for the catalogue’s marketer agent', () => {
    const marketer = AGENT_CATALOGUE['marketer'];
    expect(
      marketer.connections.find(connection =>
        connection.server.startsWith('discord'),
      )?.optional,
    ).toBe(true);
  });

  it('is only a server its agent starts without', () => {
    const ok = checkAgentspec(
      app([{ server: 'discord:0.0.1', access: 'write', optional: true }]),
    );
    expect(ok.problems.join(' ')).not.toContain('is optional');
    const refused = checkAgentspec(
      app([{ server: 'github:0.0.1', optional: true }]),
    );
    expect(refused.problems).toContain(
      'The connection “github:0.0.1” is optional, and its agent does not start without it: only a server the agent says optional may be.',
    );
  });

  it('is true or false', () => {
    const wrong = checkAgentspec(
      app([{ server: 'discord:0.0.1', optional: 'yes' }]),
    );
    expect(wrong.problems.join(' ')).toContain('optional: is true or false');
  });
});
