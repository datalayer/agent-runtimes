/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The sessions pane beside a chat (`SessionsPane`): New at the top (in team
 * mode, or in the mode chosen beside it), each live session with its name,
 * its mode, turns, last activity and address, the
 * current one marked, a row's menu with Rename, Fork, Export and Delete
 * (asked in the row first), the ended ones under their heading opened read
 * only with Fork, and a refusal shown as said.
 */

import * as React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { ThemeProvider } from '@primer/react';
import {
  SESSIONS_PANE_WORDS,
  SessionsPane,
  sessionStateWords,
  sessionNameOf,
  type SessionsPaneProps,
} from '../SessionsPane';
import type {
  AgentSessionInfo,
  EndedSession,
} from '../../../portable/sessions';

afterEach(cleanup);

const AGENT = '01M8TC4K0Q6V0Z3S7F6YQ4W1AH';
const S1 = '01M8TD0Z8QW5R2N7K4P1V9B3H1';
const S2 = '01M8TD0Z8QW5R2N7K4P1V9B3H2';
const ENDED = '01M8TD0Z8QW5R2N7K4P1V9B3H9';

const info = (
  uid: string,
  over: Partial<AgentSessionInfo> = {},
): AgentSessionInfo => ({
  address: `${AGENT}:${uid}`,
  agentUid: AGENT,
  sessionUid: uid,
  locality: 'cloud',
  scope: 'ada',
  name: '',
  state: 'open',
  mode: 'team',
  turns: 3,
  usage: {},
  openedAt: '2026-12-02T10:00:00Z',
  lastActivityAt: '2026-12-02T10:00:00Z',
  agentSpecId: 'assistant',
  forkedFrom: null,
  held: true,
  turn: 'idle',
  ...over,
});

const ended: EndedSession = {
  address: `${AGENT}:${ENDED}`,
  agentUid: AGENT,
  sessionUid: ENDED,
  agentSpecId: 'assistant',
  agentspecUid: '',
  name: 'Last week',
  mode: 'team',
  turns: 7,
  endedAt: '2026-11-25T10:00:00Z',
  why: 'Ended by you.',
  runtimeUid: 'rt-1',
};

function draw(over: Partial<SessionsPaneProps> = {}) {
  const on = {
    onNew: vi.fn(),
    onSwitch: vi.fn(),
    onRename: vi.fn(),
    onFork: vi.fn(),
    onDelete: vi.fn(),
    onExport: vi.fn(),
    onOpenEnded: vi.fn(),
    onForkEnded: vi.fn(),
  };
  const view = render(
    <ThemeProvider>
      <SessionsPane
        sessions={[
          info(S1, { name: 'Tea' }),
          info(S2, { state: 'paused', turns: 1 }),
        ]}
        ended={[ended]}
        currentUid={S1}
        {...on}
        {...over}
      />
    </ThemeProvider>,
  );
  return { ...view, on };
}

describe('the sessions pane', () => {
  it('lists the live sessions with their name, turns and address, the current one marked, New at the top', () => {
    const { container, on } = draw();
    const rows = Array.from(
      container.querySelectorAll<HTMLElement>('[data-session-row]'),
    );
    expect(rows.map(row => row.dataset.sessionRow)).toEqual([S1, S2]);
    expect(rows[0].hasAttribute('data-session-current')).toBe(true);
    expect(rows[1].hasAttribute('data-session-current')).toBe(false);
    expect(rows[0].textContent).toContain('Tea');
    expect(rows[0].textContent).toContain('3 turns');
    expect(rows[0].querySelector('[data-session-address]')?.textContent).toBe(
      `${AGENT}:${S1}`,
    );
    // An unnamed, paused one: the plain word, and its state.
    expect(rows[1].textContent).toContain(SESSIONS_PANE_WORDS.unnamed);
    expect(rows[1].textContent).toContain('1 turn');
    expect(rows[1].textContent).toContain(SESSIONS_PANE_WORDS.paused);
    fireEvent.click(container.querySelector('[data-sessions-new]')!);
    expect(on.onNew).toHaveBeenCalledTimes(1);
    // New starts a conversation in team mode, the default.
    expect(on.onNew).toHaveBeenCalledWith('team');
    fireEvent.click(container.querySelector(`[data-session-switch="${S2}"]`)!);
    expect(on.onSwitch).toHaveBeenCalledWith(S2);
  });

  it('offers Rename, Fork, Export and Delete on a row’s menu; Delete asks in the row first', async () => {
    const { container, on } = draw();
    fireEvent.click(container.querySelector(`[data-session-menu="${S1}"]`)!);
    const action = (id: string) =>
      document.querySelector<HTMLElement>(`[data-session-action="${id}"]`)!;
    expect(
      ['rename', 'fork', 'export', 'delete'].map(id => Boolean(action(id))),
    ).toEqual([true, true, true, true]);
    fireEvent.click(action('fork'));
    // A plain fork says no mode: its source's.
    expect(on.onFork).toHaveBeenCalledWith(S1);

    fireEvent.click(container.querySelector(`[data-session-menu="${S1}"]`)!);
    fireEvent.click(action('export'));
    expect(on.onExport).toHaveBeenCalledWith(S1);

    fireEvent.click(container.querySelector(`[data-session-menu="${S1}"]`)!);
    fireEvent.click(action('delete'));
    expect(on.onDelete).not.toHaveBeenCalled();
    expect(
      container.querySelector('[data-session-delete-ask]')?.textContent,
    ).toContain(SESSIONS_PANE_WORDS.deleteAsk);
    fireEvent.click(container.querySelector('[data-session-delete-confirm]')!);
    expect(on.onDelete).toHaveBeenCalledWith(S1);

    fireEvent.click(container.querySelector(`[data-session-menu="${S1}"]`)!);
    fireEvent.click(action('rename'));
    // The input comes once the menu has closed and given the focus back.
    const input = await waitFor(() => {
      const found = container.querySelector<HTMLInputElement>(
        '[data-session-rename-input]',
      );
      expect(found).not.toBeNull();
      return found!;
    });
    expect(input.value).toBe('Tea');
    fireEvent.change(input, { target: { value: 'Coffee' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(on.onRename).toHaveBeenCalledWith(S1, 'Coffee');
  });

  it('says each session’s mode in its row, the ended ones too', () => {
    const { container } = draw({
      sessions: [info(S1, { name: 'Tea' }), info(S2, { mode: 'session' })],
    });
    const modeOfRow = (selector: string) =>
      container.querySelector(`${selector} [data-session-mode]`);
    expect(
      modeOfRow(`[data-session-row="${S1}"]`)?.getAttribute(
        'data-session-mode',
      ),
    ).toBe('team');
    const shared = modeOfRow(`[data-session-row="${S2}"]`)!;
    expect(shared.getAttribute('data-session-mode')).toBe('session');
    expect(shared.getAttribute('aria-label')).toBe(
      'Session mode: One shared session: every agent in it reads the whole of it.',
    );
    expect(
      modeOfRow(`[data-ended-session-row="${ended.address}"]`)?.getAttribute(
        'data-session-mode',
      ),
    ).toBe('team');
  });

  it('starts a new conversation in the mode chosen beside New', () => {
    const { container, on } = draw();
    fireEvent.click(container.querySelector('[data-sessions-new-mode]')!);
    const choices = Array.from(
      document.querySelectorAll<HTMLElement>('[data-sessions-new-in]'),
    );
    expect(choices.map(one => one.dataset.sessionsNewIn)).toEqual([
      'team',
      'session',
    ]);
    expect(choices[1].textContent).toContain('Session mode');
    expect(choices[1].textContent).toContain(
      'One shared session: every agent in it reads the whole of it.',
    );
    fireEvent.click(choices[1]);
    expect(on.onNew).toHaveBeenCalledWith('session');
  });

  it('forks a session into the other mode from its row’s menu', () => {
    const { container, on } = draw({
      sessions: [info(S1, { name: 'Tea' }), info(S2, { mode: 'session' })],
    });
    fireEvent.click(container.querySelector(`[data-session-menu="${S1}"]`)!);
    const other = () =>
      document.querySelector<HTMLElement>('[data-session-action="fork-mode"]')!;
    expect(other().textContent).toContain('Fork in session mode');
    fireEvent.click(other());
    expect(on.onFork).toHaveBeenCalledWith(S1, 'session');
    fireEvent.click(container.querySelector(`[data-session-menu="${S2}"]`)!);
    expect(other().textContent).toContain('Fork in team mode');
    fireEvent.click(other());
    expect(on.onFork).toHaveBeenCalledWith(S2, 'team');
  });

  it('offers Share on a row’s menu when the host shares sessions, and never without', () => {
    const without = draw();
    fireEvent.click(
      without.container.querySelector(`[data-session-menu="${S1}"]`)!,
    );
    expect(document.querySelector('[data-session-action="share"]')).toBeNull();
    cleanup();

    const onShare = vi.fn();
    const { container } = draw({ onShare });
    fireEvent.click(container.querySelector(`[data-session-menu="${S2}"]`)!);
    const share = document.querySelector<HTMLElement>(
      '[data-session-action="share"]',
    )!;
    expect(share.textContent).toContain(SESSIONS_PANE_WORDS.share);
    fireEvent.click(share);
    expect(onShare).toHaveBeenCalledWith(S2);
  });

  it('offers Channels on a row’s menu when the host declares channels, and never without', () => {
    const without = draw();
    fireEvent.click(
      without.container.querySelector(`[data-session-menu="${S1}"]`)!,
    );
    expect(
      document.querySelector('[data-session-action="channels"]'),
    ).toBeNull();
    cleanup();

    const onChannels = vi.fn();
    const { container } = draw({ onChannels });
    fireEvent.click(container.querySelector(`[data-session-menu="${S2}"]`)!);
    const channels = document.querySelector<HTMLElement>(
      '[data-session-action="channels"]',
    )!;
    expect(channels.textContent).toContain(SESSIONS_PANE_WORDS.channels);
    fireEvent.click(channels);
    expect(onChannels).toHaveBeenCalledWith(S2);
  });

  it('says who shared a session with the reader, and offers Export alone on it', () => {
    const onShare = vi.fn();
    const { container } = draw({
      onShare,
      sessions: [
        info(S1, { name: 'Tea' }),
        info(S2, {
          name: 'Stock',
          ownerUid: 'bob',
          joinable: true,
          shared: true,
          sharedByUid: 'bob',
          sharedByName: 'Bob Smith',
        }),
      ],
    });
    const row = container.querySelector<HTMLElement>(
      `[data-session-row="${S2}"]`,
    )!;
    expect(row.hasAttribute('data-session-shared')).toBe(true);
    // Who shared it, and what it lets the reader do: to read, its level unsaid.
    expect(row.querySelector('[data-session-shared-by]')?.textContent).toBe(
      `${SESSIONS_PANE_WORDS.sharedBy('Bob Smith')} to read`,
    );
    expect(
      row
        .querySelector('[data-session-shared-level]')
        ?.getAttribute('data-session-shared-level'),
    ).toBe('view');
    expect(SESSIONS_PANE_WORDS.sharedTo('execute')).toBe('to read and write');
    expect(SESSIONS_PANE_WORDS.sharedTo('view')).toBe('to read');
    expect(SESSIONS_PANE_WORDS.sharedTo(undefined)).toBe('to read');
    expect(
      container
        .querySelector(`[data-session-row="${S1}"]`)!
        .hasAttribute('data-session-shared'),
    ).toBe(false);
    fireEvent.click(container.querySelector(`[data-session-menu="${S2}"]`)!);
    expect(
      ['rename', 'fork', 'export', 'delete', 'share'].map(id =>
        Boolean(document.querySelector(`[data-session-action="${id}"]`)),
      ),
    ).toEqual([false, false, true, false, false]);
    // Unnamed, the uid; unsaid, that it is shared.
    expect(SESSIONS_PANE_WORDS.sharedBy('bob')).toBe('Shared by bob');
    expect(SESSIONS_PANE_WORDS.sharedBy('')).toBe('Shared with you');
  });

  it('lists the ended ones under their heading, read only, opened and forked by their address', () => {
    const { container, on } = draw();
    const section = container.querySelector<HTMLElement>(
      '[data-sessions-ended]',
    )!;
    expect(section.querySelector('h3')?.textContent).toBe(
      SESSIONS_PANE_WORDS.ended,
    );
    const row = section.querySelector<HTMLElement>(
      `[data-ended-session-row="${ended.address}"]`,
    )!;
    expect(row.textContent).toContain('Last week');
    expect(row.textContent).toContain('7 turns');
    expect(row.querySelector('[data-session-address]')?.textContent).toBe(
      ended.address,
    );
    fireEvent.click(
      row.querySelector(`[data-ended-session-open="${ended.address}"]`)!,
    );
    expect(on.onOpenEnded).toHaveBeenCalledWith(ended.address);
    fireEvent.click(
      row.querySelector(`[data-ended-session-fork="${ended.address}"]`)!,
    );
    expect(on.onForkEnded).toHaveBeenCalledWith(ended.address);
    // While the transcript is open, the ended row is the one marked, not the live one.
    const viewing = draw({ viewingEnded: ended.address });
    expect(
      viewing.container
        .querySelector(`[data-ended-session-row="${ended.address}"]`)
        ?.hasAttribute('data-session-current'),
    ).toBe(true);
    expect(
      viewing.container
        .querySelector(`[data-session-row="${S1}"]`)
        ?.hasAttribute('data-session-current'),
    ).toBe(false);
  });

  it('says a refusal as the runtime said it, and no conversation yet; no Ended heading without any', () => {
    const { container } = draw({
      sessions: [],
      ended: [],
      currentUid: '',
      error: 'A name is at most 200 characters.',
    });
    expect(screen.getByRole('alert').textContent).toBe(
      'A name is at most 200 characters.',
    );
    expect(container.querySelector('[data-sessions-none]')?.textContent).toBe(
      SESSIONS_PANE_WORDS.none,
    );
    expect(container.querySelector('[data-sessions-ended]')).toBeNull();
  });

  it('says a session’s state and name in words', () => {
    expect(sessionStateWords({ state: 'open', turn: 'idle' })).toBe('');
    expect(sessionStateWords({ state: 'open', turn: 'waiting' })).toBe(
      SESSIONS_PANE_WORDS.waiting,
    );
    expect(sessionStateWords({ state: 'open', turn: 'running' })).toBe(
      SESSIONS_PANE_WORDS.running,
    );
    expect(sessionStateWords({ state: 'paused', turn: '' })).toBe(
      SESSIONS_PANE_WORDS.paused,
    );
    expect(sessionNameOf({ name: '  ' })).toBe(SESSIONS_PANE_WORDS.unnamed);
    expect(sessionNameOf({ name: 'Tea' })).toBe('Tea');
  });
});
