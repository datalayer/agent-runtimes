/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's name renamed in place in the title bar (Enter saves, Esc
 * cancels, a refusal takes it back), and its information panel.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from '@testing-library/react';
import React from 'react';
import { ThemeProvider } from '@primer/react';
import {
  SessionNameEditor,
  NAME_EDITOR_WORDS,
  nameKeyAction,
} from '../SessionNameEditor';
import { iamStore } from '@datalayer/core/lib/state/substates/IAMState';
import {
  SessionInfoButton,
  SessionInfoPanel,
  forgetSessionInfo,
  sessionInfoKeyOf,
} from '../SessionInfo';
import { sessionInfoOf } from '../../../portable/sessionInfo';
import { SessionHeaderBar } from '../SessionCollaborators';
import { SessionModeLabel } from '../SessionModeLabel';
import { RuntimeRefusal } from '../../../portable/sessions';

afterEach(cleanup);

const themed = (node: React.ReactElement) =>
  render(<ThemeProvider>{node}</ThemeProvider>);

describe('nameKeyAction', () => {
  it('saves on Enter, cancels on Escape, ignores the rest', () => {
    expect(nameKeyAction('Enter')).toBe('save');
    expect(nameKeyAction('Escape')).toBe('cancel');
    expect(nameKeyAction('a')).toBeNull();
  });
});

describe('SessionNameEditor', () => {
  it('is read only without a rename', () => {
    themed(<SessionNameEditor name="Q4" />);
    expect(screen.queryByLabelText(NAME_EDITOR_WORDS.rename)).toBeNull();
    expect(
      document.querySelector('[data-session-name-editor="read-only"]'),
    ).not.toBeNull();
  });

  it('renames on Enter, the new name shown at once', async () => {
    const rename = vi.fn(async () => undefined);
    themed(<SessionNameEditor name="Q4" rename={rename} />);
    fireEvent.click(screen.getByLabelText(NAME_EDITOR_WORDS.rename));
    const input = screen.getByLabelText(NAME_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: ' Q4 closing ' } });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(rename).toHaveBeenCalledWith('Q4 closing');
    expect(screen.getByText('Q4 closing')).toBeTruthy();
  });

  it('keeps the name on Escape', () => {
    const rename = vi.fn(async () => undefined);
    themed(<SessionNameEditor name="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(NAME_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Other' } });
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(rename).not.toHaveBeenCalled();
    expect(screen.getByText('Q4')).toBeTruthy();
  });

  it('takes the name back when refused, saying why', async () => {
    const rename = vi.fn(async () => {
      throw new Error('Only the person who opened a session renames it.');
    });
    themed(<SessionNameEditor name="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(NAME_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Mine' } });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(screen.getByText('Q4')).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toMatch(/Only the person/);
  });

  it('is not edited again while a rename is pending', async () => {
    let answer: () => void = () => undefined;
    const rename = vi.fn(
      () =>
        new Promise<void>(resolve => {
          answer = resolve;
        }),
    );
    themed(<SessionNameEditor name="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(NAME_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Q4 closing' } });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    // Pending: neither the name nor the pencil opens the editor.
    fireEvent.click(screen.getByText('Q4 closing'));
    fireEvent.click(screen.getByLabelText(NAME_EDITOR_WORDS.rename));
    expect(screen.queryByLabelText(NAME_EDITOR_WORDS.label)).toBeNull();
    await act(async () => {
      answer();
    });
    fireEvent.click(screen.getByText('Q4 closing'));
    expect(screen.getByLabelText(NAME_EDITOR_WORDS.label)).toBeTruthy();
    expect(rename).toHaveBeenCalledTimes(1);
  });

  it('draws only the latest rename: an older refusal answered late takes nothing back', async () => {
    const answers: { resolve: () => void; reject: (e: Error) => void }[] = [];
    const rename = vi.fn(
      () =>
        new Promise<void>((resolve, reject) => {
          answers.push({ resolve, reject });
        }),
    );
    themed(<SessionNameEditor name="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(NAME_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'First' } });
    // Enter, then the field's blur as it goes, before it is drawn again:
    // two renames asked; the first is refused after the second succeeded.
    act(() => {
      fireEvent.keyDown(input, { key: 'Enter' });
      fireEvent.blur(input);
    });
    expect(rename).toHaveBeenCalledTimes(2);
    await act(async () => {
      answers[1].resolve();
    });
    await act(async () => {
      answers[0].reject(new Error('Too late.'));
    });
    expect(screen.getByText('First')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('lets Tab reach its own buttons: Keep the name cancels, nothing saved', () => {
    const rename = vi.fn(async () => undefined);
    themed(<SessionNameEditor name="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(NAME_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Other' } });
    const keep = screen.getByLabelText(NAME_EDITOR_WORDS.cancel);
    // Tab from the field to "Keep the name": focus stays in the editor.
    fireEvent.blur(input, { relatedTarget: keep });
    expect(rename).not.toHaveBeenCalled();
    expect(screen.getByLabelText(NAME_EDITOR_WORDS.cancel)).toBe(keep);
    fireEvent.click(keep);
    expect(rename).not.toHaveBeenCalled();
    expect(screen.getByText('Q4')).toBeTruthy();
  });

  it('saves when focus leaves the editor', async () => {
    const rename = vi.fn(async () => undefined);
    themed(
      <>
        <SessionNameEditor name="Q4" rename={rename} />
        <button type="button">elsewhere</button>
      </>,
    );
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(NAME_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Other' } });
    await act(async () => {
      fireEvent.blur(input, { relatedTarget: screen.getByText('elsewhere') });
    });
    expect(rename).toHaveBeenCalledWith('Other');
  });
});

describe('SessionInfoPanel', () => {
  it('draws the facts, the tokens and the collaborators, present ones lit', () => {
    const info = sessionInfoOf({
      address: 'A:B',
      agent_uid: 'A',
      session_uid: 'B',
      name: 'Invoices',
      state: 'open',
      mode: 'team',
      agent: { name: 'Accountant' },
      runs_as: { uid: 'org-1', handle: 'pharmacie', name: '' },
      person: { uid: 'ada', name: 'Ada' },
      you: { standing: 'shared', level: 'view' },
      opened_at: '',
      duration_seconds: 725,
      turns: 3,
      usage: { input_tokens: 1000, output_tokens: 500 },
      credits: null,
      runtime: {
        uid: 'rt-1',
        engine: 'datalayer',
        environment: 'ai-agents-env',
        image: '',
      },
      sharing: {
        audience: 'shared',
        with: [{ kind: 'user', uid: 'bob', name: 'Bob', level: 'view' }],
      },
      collaborators: [],
    });
    themed(
      <SessionInfoPanel
        info={info}
        present={[
          {
            uid: 'bob',
            name: 'Bob',
            handle: null,
            emoji: '',
            role: 'collaborator',
            channels: ['web'],
            places: [],
            since: '',
            lastSeen: '',
            connections: 1,
          },
        ]}
      />,
    );
    expect(screen.getByText('Invoices')).toBeTruthy();
    expect(screen.getByText('Accountant')).toBeTruthy();
    expect(screen.getByText('@pharmacie')).toBeTruthy();
    expect(screen.getByText('12m 5s')).toBeTruthy();
    expect(screen.getByText('1.5k')).toBeTruthy();
    expect(screen.getByText('ai-agents-env')).toBeTruthy();
    expect(screen.getByText('Collaborators')).toBeTruthy();
    expect(screen.queryByText('People')).toBeNull();
    // Its mode, from the same read.
    expect(
      document
        .querySelector('[data-session-info] [data-session-mode]')
        ?.getAttribute('data-session-mode'),
    ).toBe('team');
    expect(
      document.querySelector('[data-session-info-mode="team"]')?.textContent,
    ).toBe(
      'Each agent keeps its own session; agents work together by messages.',
    );
    expect(
      document
        .querySelector('[data-session-info-person="user:bob"]')
        ?.getAttribute('data-present'),
    ).toBe('true');
    expect(
      document
        .querySelector('[data-session-info-person="user:ada"]')
        ?.getAttribute('data-present'),
    ).toBeNull();
  });
});

describe('a session’s mode', () => {
  const info = (mode: string) =>
    sessionInfoOf({
      address: 'A:B',
      agent_uid: 'A',
      session_uid: 'B',
      state: 'open',
      mode,
    });

  it('is said in the session’s information, with what it is in a line', () => {
    themed(<SessionInfoPanel info={info('session')} />);
    const label = document.querySelector<HTMLElement>(
      '[data-session-info] [data-session-mode="session"]',
    )!;
    expect(label.textContent).toBe('Session mode');
    expect(label.getAttribute('title')).toBe(
      'One shared session: every agent in it reads the whole of it.',
    );
    expect(label.getAttribute('aria-label')).toBe(
      'Session mode: One shared session: every agent in it reads the whole of it.',
    );
    expect(
      document.querySelector('[data-session-info-mode="session"]')?.textContent,
    ).toBe('One shared session: every agent in it reads the whole of it.');
  });

  it('is drawn as its mark alone when compact, still said to a screen reader', () => {
    themed(<SessionModeLabel mode="team" compact />);
    const label = document.querySelector<HTMLElement>('[data-session-mode]')!;
    expect(label.textContent).toBe('');
    expect(label.querySelector('svg')).not.toBeNull();
    expect(label.getAttribute('aria-label')).toBe(
      'Team mode: Each agent keeps its own session; agents work together by messages.',
    );
  });

  it('is said on the title bar after the name when the host says it, and not otherwise', () => {
    const bar = (mode?: 'team' | 'session') =>
      themed(
        <SessionHeaderBar
          header={{ sessionUid: 'B', members: [], name: 'Invoices', mode }}
          present={[]}
        />,
      );
    const none = bar();
    expect(document.querySelector('[data-session-mode]')).toBeNull();
    none.unmount();
    bar('session');
    const said = document.querySelector<HTMLElement>(
      '[data-session-header-bar] [data-session-mode]',
    )!;
    expect(said.dataset.sessionMode).toBe('session');
    expect(said.textContent).toBe('Session mode');
  });
});

describe('SessionInfoButton', () => {
  const infoFor = (name: string) =>
    sessionInfoOf({
      address: 'A:B',
      agent_uid: 'A',
      session_uid: 'B',
      name,
      state: 'open',
      mode: 'team',
      agent: { name: 'Accountant' },
      runs_as: { uid: 'org-1', handle: 'pharmacie', name: '' },
      person: { uid: 'ada', name: 'Ada' },
      you: { standing: 'person' },
      opened_at: '',
      duration_seconds: 1,
      turns: 1,
      usage: null,
      credits: null,
      runtime: null,
      sharing: { audience: 'private', with: [] },
      collaborators: [],
    });
  const signIn = (uid: string, token: string) =>
    act(() => {
      iamStore.setState({ user: { uid }, token } as never);
    });
  const openPanel = async () => {
    await act(async () => {
      fireEvent.click(screen.getByLabelText('Session information'));
    });
  };

  afterEach(() => {
    forgetSessionInfo();
    iamStore.setState({ user: undefined, token: undefined } as never);
  });

  it('keys what was read by the reader, never the token itself', () => {
    const ada = sessionInfoKeyOf('A:B', 'ada', 'secret-token');
    expect(ada).not.toContain('secret-token');
    expect(ada).not.toBe(sessionInfoKeyOf('A:B', 'bob', 'secret-token'));
    expect(ada).not.toBe(sessionInfoKeyOf('A:B', 'ada', 'other-token'));
    expect(ada).toBe(sessionInfoKeyOf('A:B', 'ada', 'secret-token'));
  });

  it('never shows one reader what another read', async () => {
    signIn('ada', 'ada-token');
    let answer: (info: ReturnType<typeof infoFor>) => void = () => undefined;
    const load = vi.fn(
      () =>
        new Promise<ReturnType<typeof infoFor>>(resolve => {
          answer = resolve;
        }),
    );
    const first = themed(<SessionInfoButton address="A:B" load={load} />);
    await openPanel();
    await act(async () => answer(infoFor('Ada’s view')));
    expect(screen.getByText('Ada’s view')).toBeTruthy();
    first.unmount();
    // Bob signs in on the same page: Ada's panel is not his.
    signIn('bob', 'bob-token');
    themed(<SessionInfoButton address="A:B" load={load} />);
    await openPanel();
    expect(screen.queryByText('Ada’s view')).toBeNull();
    await act(async () => answer(infoFor('Bob’s view')));
    expect(screen.getByText('Bob’s view')).toBeTruthy();
  });

  it('forgets what was shown when a read is refused', async () => {
    signIn('ada', 'ada-token');
    const load = vi
      .fn()
      .mockResolvedValueOnce(infoFor('Before'))
      .mockRejectedValueOnce(new RuntimeRefusal(403, 'Not yours any more.'));
    const first = themed(<SessionInfoButton address="A:B" load={load} />);
    await openPanel();
    expect(screen.getByText('Before')).toBeTruthy();
    first.unmount();
    themed(<SessionInfoButton address="A:B" load={load} />);
    await openPanel();
    expect(screen.queryByText('Before')).toBeNull();
    expect(screen.getByRole('alert').textContent).toMatch(/Not yours/);
    cleanup();
    // Forgotten for good: the next button shows nothing of it.
    const again = vi.fn(() => new Promise<never>(() => undefined));
    themed(<SessionInfoButton address="A:B" load={again} />);
    await openPanel();
    expect(screen.queryByText('Before')).toBeNull();
  });
});
