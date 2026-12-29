/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's title renamed in place in the title bar (Enter saves, Esc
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
  SessionTitleEditor,
  TITLE_EDITOR_WORDS,
  titleKeyAction,
} from '../SessionTitleEditor';
import { SessionInfoPanel } from '../SessionInfo';
import { sessionInfoOf } from '../../../portable/sessionInfo';

afterEach(cleanup);

const themed = (node: React.ReactElement) =>
  render(<ThemeProvider>{node}</ThemeProvider>);

describe('titleKeyAction', () => {
  it('saves on Enter, cancels on Escape, ignores the rest', () => {
    expect(titleKeyAction('Enter')).toBe('save');
    expect(titleKeyAction('Escape')).toBe('cancel');
    expect(titleKeyAction('a')).toBeNull();
  });
});

describe('SessionTitleEditor', () => {
  it('is read only without a rename', () => {
    themed(<SessionTitleEditor title="Q4" />);
    expect(screen.queryByLabelText(TITLE_EDITOR_WORDS.rename)).toBeNull();
    expect(
      document.querySelector('[data-session-title-editor="read-only"]'),
    ).not.toBeNull();
  });

  it('renames on Enter, the new title shown at once', async () => {
    const rename = vi.fn(async () => undefined);
    themed(<SessionTitleEditor title="Q4" rename={rename} />);
    fireEvent.click(screen.getByLabelText(TITLE_EDITOR_WORDS.rename));
    const input = screen.getByLabelText(TITLE_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: ' Q4 closing ' } });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    expect(rename).toHaveBeenCalledWith('Q4 closing');
    expect(screen.getByText('Q4 closing')).toBeTruthy();
  });

  it('keeps the title on Escape', () => {
    const rename = vi.fn(async () => undefined);
    themed(<SessionTitleEditor title="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(TITLE_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Other' } });
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(rename).not.toHaveBeenCalled();
    expect(screen.getByText('Q4')).toBeTruthy();
  });

  it('takes the title back when refused, saying why', async () => {
    const rename = vi.fn(async () => {
      throw new Error('Only the person who opened a session renames it.');
    });
    themed(<SessionTitleEditor title="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(TITLE_EDITOR_WORDS.label);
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
    themed(<SessionTitleEditor title="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(TITLE_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Q4 closing' } });
    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' });
    });
    // Pending: neither the title nor the pencil opens the editor.
    fireEvent.click(screen.getByText('Q4 closing'));
    fireEvent.click(screen.getByLabelText(TITLE_EDITOR_WORDS.rename));
    expect(screen.queryByLabelText(TITLE_EDITOR_WORDS.label)).toBeNull();
    await act(async () => {
      answer();
    });
    fireEvent.click(screen.getByText('Q4 closing'));
    expect(screen.getByLabelText(TITLE_EDITOR_WORDS.label)).toBeTruthy();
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
    themed(<SessionTitleEditor title="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(TITLE_EDITOR_WORDS.label);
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

  it('lets Tab reach its own buttons: Keep the title cancels, nothing saved', () => {
    const rename = vi.fn(async () => undefined);
    themed(<SessionTitleEditor title="Q4" rename={rename} />);
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(TITLE_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Other' } });
    const keep = screen.getByLabelText(TITLE_EDITOR_WORDS.cancel);
    // Tab from the field to "Keep the title": focus stays in the editor.
    fireEvent.blur(input, { relatedTarget: keep });
    expect(rename).not.toHaveBeenCalled();
    expect(screen.getByLabelText(TITLE_EDITOR_WORDS.cancel)).toBe(keep);
    fireEvent.click(keep);
    expect(rename).not.toHaveBeenCalled();
    expect(screen.getByText('Q4')).toBeTruthy();
  });

  it('saves when focus leaves the editor', async () => {
    const rename = vi.fn(async () => undefined);
    themed(
      <>
        <SessionTitleEditor title="Q4" rename={rename} />
        <button type="button">elsewhere</button>
      </>,
    );
    fireEvent.click(screen.getByText('Q4'));
    const input = screen.getByLabelText(TITLE_EDITOR_WORDS.label);
    fireEvent.change(input, { target: { value: 'Other' } });
    await act(async () => {
      fireEvent.blur(input, { relatedTarget: screen.getByText('elsewhere') });
    });
    expect(rename).toHaveBeenCalledWith('Other');
  });
});

describe('SessionInfoPanel', () => {
  it('draws the facts, the tokens and the people, present ones lit', () => {
    const info = sessionInfoOf({
      address: 'A:B',
      agent_uid: 'A',
      session_uid: 'B',
      title: 'Invoices',
      state: 'open',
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
