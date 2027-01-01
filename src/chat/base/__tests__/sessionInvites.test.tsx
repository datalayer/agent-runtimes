/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's *Add an agent*: the invites read once, an invite made shows
 * what the CLI prints (the Datalayer MCP server to add to the agent, the
 * session's address, the runner's command), a revoke closes the agent's
 * connection on the runtime.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import React from 'react';
import { ThemeProvider } from '@primer/react';
import {
  SESSION_INVITE_WORDS,
  SessionInvites,
  inviteIsHere,
  type SessionInviteWays,
  setupOf,
} from '../SessionInvites';
import type { PresentPerson } from '../../../portable/sessionPresence';
import {
  INVITE_HOURS,
  TEAMS_MCP_URL,
  type SessionInvite,
} from '../../../portable/teamMentions';

afterEach(cleanup);

const invite = (over: Partial<SessionInvite> = {}): SessionInvite => ({
  uid: 'I1',
  session: 'A:S',
  sponsor: { uid: 'ann', name: 'Ann' },
  client: 'claude-code',
  agent_uid: '',
  approved: false,
  key: { fingerprint: '', label: '' },
  invited_by_uid: 'ann',
  expires: new Date(Date.now() + 3_600_000).toISOString(),
  revoked: false,
  ended: false,
  mode: 'team',
  ...over,
});

const waysOf = (listed: SessionInvite[]): SessionInviteWays => ({
  list: vi.fn(async () => listed),
  invite: vi.fn(async made => ({
    invite: invite({ uid: 'I9', client: made.client }),
  })),
  revoke: vi.fn(async uid => ({
    ...(listed.find(one => one.uid === uid) ?? invite()),
    revoked: true,
  })),
  detach: vi.fn(async () => undefined),
});

const themed = (node: React.ReactElement) =>
  render(<ThemeProvider>{node}</ThemeProvider>);

describe('SessionInvites', () => {
  it('reads the invites once and lists the open ones only', async () => {
    const ways = waysOf([
      invite(),
      invite({ uid: 'I2', revoked: true }),
      invite({ uid: 'I3', expires: '2000-01-01T00:00:00Z' }),
    ]);
    themed(<SessionInvites mode="team" ways={ways} />);
    await waitFor(() =>
      expect(
        document.querySelector('[data-session-invite="I1"]'),
      ).not.toBeNull(),
    );
    expect(document.querySelector('[data-session-invite="I2"]')).toBeNull();
    expect(document.querySelector('[data-session-invite="I3"]')).toBeNull();
    expect(ways.list).toHaveBeenCalledTimes(1);
  });

  it('takes the host’s read when it started one', async () => {
    const ways = waysOf([]);
    themed(
      <SessionInvites
        mode="team"
        ways={ways}
        listed={Promise.resolve([invite()])}
      />,
    );
    await waitFor(() =>
      expect(
        document.querySelector('[data-session-invite="I1"]'),
      ).not.toBeNull(),
    );
    expect(ways.list).not.toHaveBeenCalled();
  });

  it('makes an invite for a writer and shows the MCP server to add to its agent, the session’s address and the runner’s command: no code', async () => {
    const ways = waysOf([]);
    themed(
      <SessionInvites
        mode="team"
        ways={ways}
        writers={[{ uid: 'bob', name: 'Bob' }]}
      />,
    );
    await waitFor(() => screen.getByText(SESSION_INVITE_WORDS.none));
    fireEvent.click(
      document.querySelector('[data-session-invite-client="codex"]')!,
    );
    fireEvent.change(document.querySelector('[data-session-invite-sponsor]')!, {
      target: { value: 'bob' },
    });
    await act(async () => {
      fireEvent.click(screen.getByText(SESSION_INVITE_WORDS.make));
    });
    expect(ways.invite).toHaveBeenCalledWith({
      client: 'codex',
      sponsorUid: 'bob',
      hours: INVITE_HOURS,
    });
    const config = document.querySelector('[data-session-invite-config]');
    expect(config?.getAttribute('data-session-invite-config')).toBe(
      'Codex (~/.codex/config.toml)',
    );
    expect(config?.textContent).toBe(
      `[mcp_servers.datalayer_teams]\nurl = "${TEAMS_MCP_URL}"`,
    );
    // The server's address and nothing else: the session is told to the agent.
    expect(config?.textContent).not.toContain('A:S');
    expect(
      document.querySelector('[data-session-invite-address]')?.textContent,
    ).toBe('A:S');
    expect(
      document.querySelector('[data-session-invite-runner]')?.textContent,
    ).toBe('agent sessions attach A:S --drive codex');
    const card = document.querySelector('[data-session-invite-made]');
    expect(card?.textContent).toContain(SESSION_INVITE_WORDS.addressHint);
    expect(card?.textContent).not.toMatch(/sessions setup|--client|stdio/);
    expect(document.querySelector('[data-session-invite="I9"]')).not.toBeNull();
    fireEvent.click(screen.getByText(SESSION_INVITE_WORDS.done));
    expect(document.querySelector('[data-session-invite-made]')).toBeNull();
  });

  it('offers the native agents, another, then a local agent, each invited as itself', async () => {
    const ways = waysOf([]);
    themed(<SessionInvites mode="team" ways={ways} />);
    await waitFor(() => screen.getByText(SESSION_INVITE_WORDS.none));
    const offered = Array.from(
      document.querySelectorAll<HTMLElement>('[data-session-invite-client]'),
    );
    expect(offered.map(one => one.dataset.sessionInviteClient)).toEqual([
      'claude-code',
      'codex',
      'copilot',
      'opencode',
      'cursor',
      'other',
      'datalayer',
      'agentcore',
    ]);
    expect(offered.map(one => one.textContent)).toEqual([
      expect.stringContaining('Claude Code'),
      expect.stringContaining('Codex'),
      expect.stringContaining('VS Code Copilot'),
      expect.stringContaining('OpenCode'),
      expect.stringContaining('Cursor'),
      expect.stringContaining('Other'),
      expect.stringContaining('Local Datalayer agent'),
      expect.stringContaining('Local AgentCore agent'),
    ]);
    fireEvent.click(
      document.querySelector('[data-session-invite-client="opencode"]')!,
    );
    await act(async () => {
      fireEvent.click(screen.getByText(SESSION_INVITE_WORDS.make));
    });
    expect(ways.invite).toHaveBeenCalledWith({
      client: 'opencode',
      sponsorUid: '',
      hours: INVITE_HOURS,
    });
    // Its own setup, and one only: never another agent's command.
    const shown = document.querySelectorAll('[data-session-invite-config]');
    expect(shown).toHaveLength(1);
    expect(JSON.parse(shown[0].textContent as string)).toEqual({
      mcp: { 'datalayer-teams': { type: 'remote', url: TEAMS_MCP_URL } },
    });
    // The runner starts Codex and Claude Code only.
    expect(document.querySelector('[data-session-invite-runner]')).toBeNull();
  });

  it('shows a local agent the runner’s command alone, and the host’s MCP server when it says one', async () => {
    const ways = waysOf([]);
    const drawn = themed(<SessionInvites mode="team" ways={ways} />);
    await waitFor(() => screen.getByText(SESSION_INVITE_WORDS.none));
    fireEvent.click(
      document.querySelector('[data-session-invite-client="agentcore"]')!,
    );
    await act(async () => {
      fireEvent.click(screen.getByText(SESSION_INVITE_WORDS.make));
    });
    expect(document.querySelector('[data-session-invite-config]')).toBeNull();
    expect(document.querySelector('[data-session-invite-address]')).toBeNull();
    expect(
      document.querySelector('[data-session-invite-runner]')?.textContent,
    ).toBe(
      'agent sessions attach A:S --drive agent --spec <agentspec> --target agentcore',
    );
    expect(
      document.querySelector('[data-session-invite-made]')?.textContent,
    ).toContain(SESSION_INVITE_WORDS.localHint);
    drawn.unmount();

    themed(
      <SessionInvites
        mode="team"
        ways={ways}
        mcpUrl="https://mcp.example/mcp?only=teams"
      />,
    );
    await waitFor(() => screen.getByText(SESSION_INVITE_WORDS.none));
    await act(async () => {
      fireEvent.click(screen.getByText(SESSION_INVITE_WORDS.make));
    });
    expect(
      document.querySelector('[data-session-invite-config]')?.textContent,
    ).toBe(
      "claude mcp add --scope user --transport http datalayer-teams 'https://mcp.example/mcp?only=teams'",
    );
    expect(
      document.querySelector('[data-session-invite-runner]')?.textContent,
    ).toBe('agent sessions attach A:S --drive claude-code');
  });

  it('makes each setup from the invite alone, and says where each goes', () => {
    expect(setupOf({ session: 'a:s', client: 'other' })).toEqual({
      config: {
        title: 'Any MCP client (a remote MCP server, Streamable HTTP)',
        text: TEAMS_MCP_URL,
      },
      address: 'A:S',
      runner: '',
    });
    expect(setupOf({ session: 'a:s', client: 'datalayer' }, 'dla')).toEqual({
      config: null,
      address: 'A:S',
      runner: 'dla sessions attach A:S --drive agent --spec <agentspec>',
    });
    for (const client of [
      'claude-code',
      'codex',
      'copilot',
      'opencode',
      'cursor',
      'other',
    ] as const) {
      const { config } = setupOf({ session: 'a:s', client });
      expect(SESSION_INVITE_WORDS.setupWhere[config!.title]).toBeTruthy();
      expect(config!.text).not.toMatch(/A:S|attach|stdio/);
    }
  });

  it('says what the invited agent reads in the session’s mode: the whole session, sent to its person’s model provider, in session mode', async () => {
    const team = themed(<SessionInvites mode="team" ways={waysOf([])} />);
    const reads = () =>
      document.querySelector<HTMLElement>('[data-session-invites-reads]')!;
    expect(reads().dataset.sessionInvitesReads).toBe('team');
    expect(reads().textContent).toContain(SESSION_INVITE_WORDS.reads.team);
    expect(reads().textContent).not.toContain('model provider');
    expect(reads().querySelector('[data-session-mode]')?.textContent).toContain(
      'Team mode',
    );
    team.unmount();
    themed(<SessionInvites ways={waysOf([])} mode="session" />);
    expect(reads().dataset.sessionInvitesReads).toBe('session');
    expect(reads().textContent).toContain(
      'In session mode, the invited agent reads the whole session and sends it to its person’s model provider.',
    );
    expect(reads().querySelector('[data-session-mode]')?.textContent).toContain(
      'Session mode',
    );
    await waitFor(() => screen.getByText(SESSION_INVITE_WORDS.none));
  });

  it('refuses too long an invite before any call', async () => {
    const ways = waysOf([]);
    themed(<SessionInvites mode="team" ways={ways} />);
    fireEvent.change(document.querySelector('[data-session-invite-hours]')!, {
      target: { value: '500' },
    });
    expect(
      (
        screen
          .getByText(SESSION_INVITE_WORDS.make)
          .closest('button') as HTMLButtonElement
      ).disabled,
    ).toBe(true);
  });

  it('revokes an attached invite and closes its agent’s connection', async () => {
    const ways = waysOf([invite({ agent_uid: 'G1' })]);
    themed(<SessionInvites mode="team" ways={ways} />);
    await waitFor(() =>
      expect(
        document.querySelector('[data-session-invite="I1"]'),
      ).not.toBeNull(),
    );
    await act(async () => {
      fireEvent.click(
        document.querySelector('[data-session-invite-revoke="I1"]')!,
      );
    });
    expect(ways.revoke).toHaveBeenCalledWith('I1');
    expect(ways.detach).toHaveBeenCalledWith('G1');
    expect(document.querySelector('[data-session-invite="I1"]')).toBeNull();
  });

  it('says when the connection closes later', async () => {
    const ways = {
      ...waysOf([invite({ agent_uid: 'G1' })]),
      detach: vi.fn(async () => {
        throw new Error('The runtime did not answer.');
      }),
    };
    themed(<SessionInvites mode="team" ways={ways} />);
    await waitFor(() =>
      expect(
        document.querySelector('[data-session-invite="I1"]'),
      ).not.toBeNull(),
    );
    await act(async () => {
      fireEvent.click(
        document.querySelector('[data-session-invite-revoke="I1"]')!,
      );
    });
    expect(
      document.querySelector('[data-session-invites-note]')?.textContent,
    ).toContain('The runtime did not answer.');
  });

  it('says an invite’s agent is in the session from the presence, and asks nothing for it', async () => {
    const agent = (over: Partial<PresentPerson> = {}): PresentPerson => ({
      uid: 'AG1',
      name: 'Claude Code',
      handle: null,
      emoji: '',
      role: 'collaborator',
      channels: [],
      places: [],
      since: '',
      lastSeen: '',
      connections: 1,
      kind: 'agent',
      client: 'claude-code',
      sponsor: { uid: 'ann', name: 'Ann' },
      ...over,
    });
    expect(inviteIsHere(invite(), [agent()])).toBe(true);
    expect(inviteIsHere(invite({ agent_uid: 'AG1' }), [agent()])).toBe(true);
    expect(inviteIsHere(invite(), [agent({ client: 'codex' })])).toBe(false);
    expect(
      inviteIsHere(invite(), [agent({ sponsor: { uid: 'bob', name: 'Bob' } })]),
    ).toBe(false);
    expect(inviteIsHere(invite(), [agent({ kind: undefined })])).toBe(false);

    const ways = waysOf([
      invite(),
      invite({ uid: 'I2', client: 'codex' }),
      invite({ uid: 'I3', client: 'copilot', agent_uid: 'AG3' }),
    ]);
    themed(<SessionInvites mode="team" ways={ways} present={[agent()]} />);
    await waitFor(() =>
      expect(
        document.querySelector('[data-session-invite="I1"]'),
      ).not.toBeNull(),
    );
    const here = document.querySelector('[data-session-invite="I1"]');
    expect(here?.hasAttribute('data-session-invite-here')).toBe(true);
    expect(here?.textContent).toContain(SESSION_INVITE_WORDS.hereLabel);
    const waiting = document.querySelector('[data-session-invite="I2"]');
    expect(waiting?.hasAttribute('data-session-invite-here')).toBe(false);
    expect(waiting?.textContent).toContain(SESSION_INVITE_WORDS.states.waiting);
    // Redeemed, and its agent holds no wait now: away.
    const away = document.querySelector('[data-session-invite="I3"]');
    expect(away?.hasAttribute('data-session-invite-here')).toBe(false);
    expect(away?.textContent).toContain('Away');
    expect(SESSION_INVITE_WORDS.states.attached).toBe('Away');
    expect(ways.list).toHaveBeenCalledTimes(1);
  });
});
