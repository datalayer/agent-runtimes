/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Where the chat's composer stands in the balloon: the element is given to
 * its owner and taken back, the caret goes in the composer once it arrives —
 * unless the person went elsewhere meanwhile — and an Escape nobody took
 * closes the balloon.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ThemeProvider } from '@primer/react';
import { BalloonPromptHost } from '../assistant/SpeechBalloon';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const mounted: Array<() => void> = [];
afterEach(() => {
  mounted.splice(0).forEach(unmount => unmount());
  document.body.innerHTML = '';
});

async function render(
  props: Partial<React.ComponentProps<typeof BalloonPromptHost>> = {},
) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  const onHost = vi.fn();
  const onClose = vi.fn();
  await act(async () => {
    root.render(
      <React.StrictMode>
        <ThemeProvider>
          <BalloonPromptHost
            label="Write to me…"
            onHost={onHost}
            onClose={onClose}
            focusKey={1}
            {...props}
          />
        </ThemeProvider>
      </React.StrictMode>,
    );
  });
  const unmount = () => act(() => root.unmount());
  mounted.push(unmount);
  const host = container.querySelector('[data-balloon-prompt]') as HTMLElement;
  return { host, onHost, onClose, root };
}

/** The composer, as its owner mounts it in the element. */
async function arrive(host: HTMLElement, disabled = false) {
  const box = document.createElement('textarea');
  box.disabled = disabled;
  await act(async () => {
    host.appendChild(box);
    // The observer hears it in a microtask.
    await Promise.resolve();
  });
  return box;
}

describe('the balloon’s place for the chat’s composer', () => {
  it('gives its element, and takes it back when it goes — mounted twice over (StrictMode), it ends lent once', async () => {
    const { host, onHost, root } = await render();
    expect(host.getAttribute('role')).toBe('group');
    expect(host.getAttribute('aria-label')).toBe('Write to me…');
    expect(onHost.mock.calls.at(-1)).toEqual([host]);
    await act(async () => root.unmount());
    mounted.pop();
    expect(onHost.mock.calls.at(-1)).toEqual([null]);
  });

  it('puts the caret in the composer once it arrives', async () => {
    const { host } = await render();
    const box = await arrive(host);
    expect(document.activeElement).toBe(box);
  });

  it('puts the caret in a composer that was not ready, once it is', async () => {
    const { host } = await render();
    const box = await arrive(host, true);
    expect(document.activeElement).not.toBe(box);
    await act(async () => {
      box.disabled = false;
      await Promise.resolve();
    });
    expect(document.activeElement).toBe(box);
  });

  it('leaves the caret where the person went: pressed elsewhere before the composer arrived', async () => {
    const { host } = await render();
    const elsewhere = document.createElement('input');
    document.body.appendChild(elsewhere);
    await act(async () => {
      elsewhere.dispatchEvent(new Event('pointerdown', { bubbles: true }));
      elsewhere.focus();
    });
    const box = await arrive(host);
    expect(document.activeElement).toBe(elsewhere);
    expect(document.activeElement).not.toBe(box);
  });

  it('leaves the caret where the person went: moved there by the keyboard', async () => {
    const { host } = await render();
    const elsewhere = document.createElement('input');
    document.body.appendChild(elsewhere);
    elsewhere.focus();
    await arrive(host);
    expect(document.activeElement).toBe(elsewhere);
  });

  it('closes on an Escape nobody took, and not on one that was taken', async () => {
    const { host, onClose } = await render();
    const box = await arrive(host);
    const escape = () =>
      new KeyboardEvent('keydown', {
        key: 'Escape',
        bubbles: true,
        cancelable: true,
      });
    box.addEventListener('keydown', event => event.preventDefault(), {
      once: true,
    });
    box.dispatchEvent(escape());
    expect(onClose).not.toHaveBeenCalled();
    const heardAbove = vi.fn();
    document.addEventListener('keydown', heardAbove);
    box.dispatchEvent(escape());
    document.removeEventListener('keydown', heardAbove);
    expect(onClose).toHaveBeenCalledTimes(1);
    // The balloon's own: the page's Escape handlers do not hear it too.
    expect(heardAbove).not.toHaveBeenCalled();
  });
});
