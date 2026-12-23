/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `InputPrompt` moved between its own place and a `container` (the floating
 * assistant's balloon borrows the chat's composer): the editor is mounted
 * again where it stands, and what was written is in it — the draft is its
 * host's, and an editor mounted with a draft shows it.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { ThemeProvider } from '@primer/react';
import { InputPrompt, type InputPromptProps } from '../InputPrompt';

const BASE_PROPS: Omit<InputPromptProps, 'input' | 'setInput'> = {
  isLoading: false,
  connectionConfirmed: true,
  autoFocus: true,
  padding: 3,
  promptVariant: 'lexical',
  onSend: () => {},
  onStop: () => {},
  showTokenUsage: false,
  showModelSelector: false,
  showToolsMenu: false,
  showSkillsMenu: false,
  hasConfigData: true,
  hasSkillsData: true,
};

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

// jsdom's ranges have no geometry; Lexical reads the caret's to scroll to it.
if (typeof Range.prototype.getBoundingClientRect !== 'function') {
  Range.prototype.getBoundingClientRect = () => new DOMRect(0, 0, 0, 0);
}

const settle = () =>
  act(async () => {
    await new Promise(resolve => setTimeout(resolve, 80));
  });

const editorIn = (where: Element) =>
  where.querySelector<HTMLElement>('[contenteditable]');

describe('a prompt moved to another element and back', () => {
  it('shows the draft it is mounted with (lexical)', async () => {
    const home = document.createElement('div');
    document.body.appendChild(home);
    const root = createRoot(home);
    const drafts: string[] = [];
    await act(async () => {
      root.render(
        <InputPrompt
          {...BASE_PROPS}
          input="Half written"
          setInput={text => drafts.push(text)}
        />,
      );
    });
    await settle();
    expect(editorIn(home)?.textContent).toBe('Half written');
    // Mounting wrote nothing over the draft.
    expect(drafts.filter(text => text !== 'Half written')).toEqual([]);
    await act(async () => root.unmount());
    home.remove();
  });

  it('keeps the draft when lent to a container and when given back (lexical)', async () => {
    const home = document.createElement('div');
    const away = document.createElement('div');
    document.body.append(home, away);
    const root = createRoot(home);
    let lend: (to: HTMLElement | null) => void = () => {};
    let write: (text: string) => void = () => {};
    let held = '';
    function Chat(): React.JSX.Element {
      const [draft, setDraft] = React.useState('');
      const [host, setHost] = React.useState<HTMLElement | null>(null);
      lend = setHost;
      write = setDraft;
      held = draft;
      return (
        <InputPrompt
          {...BASE_PROPS}
          input={draft}
          setInput={setDraft}
          {...(host ? { container: host } : {})}
        />
      );
    }
    await act(async () => {
      root.render(<Chat />);
    });
    await settle();
    // Written in the chat (a suggestion, a history entry, typing).
    await act(async () => write('Half written'));
    await settle();
    expect(editorIn(home)?.textContent).toBe('Half written');
    // Lent: the same words, there.
    await act(async () => lend(away));
    await settle();
    expect(editorIn(home)).toBeNull();
    expect(editorIn(away)?.textContent).toBe('Half written');
    expect(held).toBe('Half written');
    // Given back: still there.
    await act(async () => lend(null));
    await settle();
    expect(editorIn(away)).toBeNull();
    expect(editorIn(home)?.textContent).toBe('Half written');
    expect(held).toBe('Half written');
    await act(async () => root.unmount());
    home.remove();
    away.remove();
  });

  it('an Escape that closes the `/` menu is taken: what holds the prompt hears it as handled', async () => {
    const home = document.createElement('div');
    document.body.appendChild(home);
    const root = createRoot(home);
    let write: (text: string) => void = () => {};
    function Chat(): React.JSX.Element {
      const [draft, setDraft] = React.useState('');
      write = setDraft;
      return (
        <InputPrompt
          {...BASE_PROPS}
          input={draft}
          setInput={setDraft}
          promptCommands={[{ name: 'book', description: 'Book an invoice' }]}
        />
      );
    }
    await act(async () => {
      root.render(
        <ThemeProvider>
          <Chat />
        </ThemeProvider>,
      );
    });
    await settle();
    const editor = editorIn(home)!;
    const escape = () =>
      new KeyboardEvent('keydown', {
        key: 'Escape',
        bubbles: true,
        cancelable: true,
      });
    // What holds the prompt (the balloon's element) hears the key on its
    // way up, before the page: that is when it must read as taken.
    const heard: boolean[] = [];
    const holder = editor.parentElement!;
    holder.addEventListener('keydown', event => {
      heard.push(event.defaultPrevented);
    });
    // No menu: the Escape is nobody's, and whoever holds the prompt may
    // close on it.
    await act(async () => {
      editor.dispatchEvent(escape());
    });
    expect(heard).toEqual([false]);
    // The menu open on `/`: the Escape closes it, and says it was taken.
    await act(async () => write('/'));
    await settle();
    expect(document.body.textContent).toContain('Book an invoice');
    await act(async () => {
      editor.dispatchEvent(escape());
    });
    await settle();
    expect(heard).toEqual([false, true]);
    expect(document.body.textContent).not.toContain('Book an invoice');
    await act(async () => root.unmount());
    home.remove();
  });
});
