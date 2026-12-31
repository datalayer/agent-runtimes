/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The TypeScript twin of the contract of mentions: a message id is the session's own.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  ATTACHED_CLIENTS,
  attachedClientAvatarUrl,
  attachedClientOf,
  attachedClientSaid,
  INVITE_CLIENTS,
  inviteConfig,
  inviteStateOf,
  invitesPath,
  isMessageId,
  mentionablePath,
  runnerCommand,
  sessionInviteOf,
  TEAMS_MCP_URL,
} from './teamMentions';

/**
 * What `agent_runtimes.commands.session_attach.direct_configs` says for each
 * client, word for word: the Python tests hold the CLI to the same file.
 */
const FIXTURE = JSON.parse(
  readFileSync(join(__dirname, 'team-invite-configs.json'), 'utf8'),
) as {
  url: string;
  configs: Record<string, string[][]>;
};

describe('team mentions contract', () => {
  it('takes the session’s message ids, not ULIDs only', () => {
    expect(isMessageId('0123456789abcdef0123456789abcdef')).toBe(true);
    expect(isMessageId('01JMESSAGE0000000000000000')).toBe(true);
    for (const bad of ['', 'x'.repeat(65), 'a b', 'a/b', 'a:b']) {
      expect(isMessageId(bad)).toBe(false);
    }
  });

  it('builds the mentionable path', () => {
    expect(mentionablePath('A', 'S')).toBe('/agents/A/sessions/S/mentionable');
  });

  it('builds the setup the CLI prints, word for word: the MCP server’s address, no session, no key', () => {
    expect(TEAMS_MCP_URL).toBe(FIXTURE.url);
    expect(Object.keys(FIXTURE.configs)).toEqual([
      'claude-code',
      'codex',
      'copilot',
      'opencode',
      'cursor',
      'other',
    ]);
    for (const [client, expected] of Object.entries(FIXTURE.configs)) {
      const { title, text } = inviteConfig(client);
      expect([[title, text]]).toEqual(expected);
      expect(text).toContain(FIXTURE.url);
      expect(text).not.toMatch(/dlai_|token|key|attach|stdio/i);
    }
    // Another server: its address, in the same words.
    expect(inviteConfig('codex', 'https://mcp.example/mcp?only=teams')).toEqual(
      {
        title: 'Codex (~/.codex/config.toml)',
        text: '[mcp_servers.datalayer_teams]\nurl = "https://mcp.example/mcp?only=teams"',
      },
    );
  });

  it('says the runner’s command for the agents it starts, none for another', () => {
    const at = (client: string) => runnerCommand({ session: 'a:s', client });
    expect(at('codex')).toBe('agent sessions attach A:S --drive codex');
    expect(at('claude-code')).toBe(
      'agent sessions attach A:S --drive claude-code',
    );
    expect(at('datalayer')).toBe(
      'agent sessions attach A:S --drive agent --spec <agentspec>',
    );
    expect(at('agentcore')).toBe(
      'agent sessions attach A:S --drive agent --spec <agentspec> --target agentcore',
    );
    for (const client of ['copilot', 'opencode', 'cursor', 'other']) {
      expect(at(client)).toBe('');
    }
  });

  it('builds the invites path, uppercased', () => {
    expect(invitesPath('a:b')).toBe('/sessions/A%3AB/invites');
    expect(invitesPath('a:b', 'x1')).toBe('/sessions/A%3AB/invites/X1');
  });

  it('reads an invite and where it stands', () => {
    const invite = sessionInviteOf({
      uid: 'I1',
      session: 'A:S',
      sponsor: { uid: 'u', name: 'Ann' },
      client: 'codex',
      agent_uid: '',
      invited_by_uid: 'u',
      expires: '2030-01-01T00:00:00Z',
      revoked: false,
      mode: 'session',
    });
    expect(invite).toMatchObject({
      uid: 'I1',
      client: 'codex',
      sponsor: { name: 'Ann' },
      mode: 'session',
    });
    const now = Date.parse('2029-01-01T00:00:00Z');
    expect(inviteStateOf(invite!, now)).toBe('waiting');
    expect(inviteStateOf({ ...invite!, agent_uid: 'G' }, now)).toBe('attached');
    expect(inviteStateOf(invite!, Date.parse('2031-01-01T00:00:00Z'))).toBe(
      'expired',
    );
    expect(inviteStateOf({ ...invite!, revoked: true }, now)).toBe('revoked');
    expect(inviteStateOf({ ...invite!, ended: true }, now)).toBe('ended');
    expect(
      sessionInviteOf({ uid: 'I3', ended: true, mode: 'team' })?.ended,
    ).toBe(true);
    // No machine approved yet, then the one its sponsor approved.
    expect(invite).toMatchObject({
      approved: false,
      key: { fingerprint: '', label: '' },
    });
    const approved = sessionInviteOf({
      uid: 'I4',
      mode: 'team',
      approved: true,
      key: { fingerprint: 'kLmN', label: 'ann-laptop', d: 'never read' },
    });
    expect(approved?.approved).toBe(true);
    expect(approved?.key).toEqual({ fingerprint: 'kLmN', label: 'ann-laptop' });
    expect(sessionInviteOf({})).toBeNull();
    // An invite says its session's mode: one that says none is refused, not read as team.
    expect(() => sessionInviteOf({ uid: 'I5' })).toThrow('says none');
    expect(() => sessionInviteOf({ uid: 'I5', mode: 'solo' })).toThrow(
      'one of team, session',
    );
    expect(
      sessionInviteOf({ uid: 'I2', client: 'cursor', mode: 'team' })?.client,
    ).toBe('cursor');
    expect(
      sessionInviteOf({ uid: 'I2', client: 'emacs', mode: 'team' })?.client,
    ).toBe('other');
  });

  it('names what an invite is made for: the native agents, another, then a local agent', () => {
    expect(INVITE_CLIENTS.map(one => [one.client, one.label])).toEqual([
      ['claude-code', 'Claude Code'],
      ['codex', 'Codex'],
      ['copilot', 'VS Code Copilot'],
      ['opencode', 'OpenCode'],
      ['cursor', 'Cursor'],
      ['other', 'Other'],
      ['datalayer', 'Local Datalayer agent'],
      ['agentcore', 'Local AgentCore agent'],
    ]);
    expect(ATTACHED_CLIENTS).toEqual([
      'claude-code',
      'codex',
      'copilot',
      'opencode',
      'cursor',
      'datalayer',
      'agentcore',
      'other',
    ]);
    expect(attachedClientOf('opencode')).toBe('opencode');
    expect(attachedClientOf('emacs')).toBeNull();
    expect(attachedClientSaid('cursor')).toBe('Cursor');
    expect(attachedClientSaid('copilot')).toBe('VS Code Copilot');
    // Another, and an agent of the platform, are called an agent.
    expect(attachedClientSaid('other')).toBe('Agent');
    expect(attachedClientSaid('datalayer')).toBe('Agent');
    expect(attachedClientSaid('agentcore')).toBe('Agent');
  });

  it('draws each native agent’s mark, none for another', () => {
    for (const client of ['claude-code', 'codex', 'copilot']) {
      expect(attachedClientAvatarUrl(client)).toMatch(/^data:image\/svg\+xml,/);
    }
    expect(attachedClientAvatarUrl('other')).toBe('');
  });
});
