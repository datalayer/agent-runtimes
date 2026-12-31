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
  inviteConfigs,
  inviteStateOf,
  invitesPath,
  isMessageId,
  mentionablePath,
  sessionInviteOf,
} from './teamMentions';

/** The configs `agent_teams.mentions.invites.client_configs` says, word for word. */
const FIXTURE = JSON.parse(
  readFileSync(join(__dirname, 'team-invite-configs.json'), 'utf8'),
) as {
  address: string;
  program: string;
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

  it('builds the configs the CLI prints, word for word', () => {
    for (const [client, expected] of Object.entries(FIXTURE.configs)) {
      expect(
        inviteConfigs(
          FIXTURE.address.toLowerCase(),
          client,
          FIXTURE.program,
        ).map(one => [one.title, one.text]),
      ).toEqual(expected);
    }
    // Each agent a page offers a setup for leads with its own, under its own name.
    expect(Object.keys(FIXTURE.configs)).toEqual([
      'claude-code',
      'codex',
      'copilot',
      'opencode',
      'cursor',
    ]);
    for (const client of ['codex', 'copilot', 'opencode', 'cursor']) {
      const [lead] = inviteConfigs(FIXTURE.address, client, FIXTURE.program);
      expect(lead.text).toContain(client);
      expect(lead.text).not.toContain('claude-code');
    }
    // The address and the client, and nothing secret.
    expect(JSON.stringify(FIXTURE.configs)).not.toMatch(/dlai_|token|key/i);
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

  it('names what an invite is made for: the native agents, then another', () => {
    expect(INVITE_CLIENTS.map(one => [one.client, one.label])).toEqual([
      ['claude-code', 'Claude Code'],
      ['codex', 'Codex'],
      ['copilot', 'VS Code Copilot'],
      ['opencode', 'OpenCode'],
      ['cursor', 'Cursor'],
      ['other', 'Other'],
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
  });

  it('draws each native agent’s mark, none for another', () => {
    for (const client of ['claude-code', 'codex', 'copilot']) {
      expect(attachedClientAvatarUrl(client)).toMatch(/^data:image\/svg\+xml,/);
    }
    expect(attachedClientAvatarUrl('other')).toBe('');
  });
});
