/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Files attached in the chat's composer: picked by the paper clip, held as
 * chips — a name cut short, its details on hover, a button that removes it
 * — refused in a sentence when the agent does not take them, and let go
 * once the message is sent.
 */

import { act, createElement, type JSX } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it } from 'vitest';
import {
  PromptAttachButton,
  PromptAttachedFiles,
  PromptDropZone,
  REFUSAL_FLASH,
  attachOnDropAndPaste,
  fileDetails,
  sizeInWords,
  usePromptAttachments,
  usePromptDrop,
  type PromptAttachments,
} from '../PromptAttachments';
import {
  DEFAULT_PROMPT_FILE_LIMITS,
  limitsAccept,
  type PromptFileLimits,
} from '../promptFileLimits';
import { DEFAULT_UPLOADS } from '../../../agents/agents/uploads';
import type { GivenFile } from '../../../components/a2ui/datalayer/FileUpload';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const MB = 1024 * 1024;

const read = async (file: File): Promise<GivenFile> => ({
  name: file.name,
  type: file.type,
  size: file.size,
  data_url: `data:${file.type};base64,eA==`,
});

/** A file of `size` bytes, without allocating them. */
function sized(name: string, type: string, size: number): File {
  const file = new File(['x'], name, { type });
  Object.defineProperty(file, 'size', { value: size });
  return file;
}

let root: Root | undefined;
let container: HTMLDivElement | undefined;

afterEach(async () => {
  await act(async () => root?.unmount());
  container?.remove();
  root = undefined;
  container = undefined;
});

/** The composer's attachments, drawn as the prompt draws them. */
async function mount(
  limits: Partial<PromptFileLimits> = {},
): Promise<{ held: () => PromptAttachments }> {
  let current: PromptAttachments | undefined;
  function Harness(): JSX.Element | null {
    current = usePromptAttachments('Desk', DEFAULT_UPLOADS, read, limits);
    const drop = usePromptDrop(current);
    if (!current) {
      return null;
    }
    return createElement(
      'div',
      drop.handlers,
      drop.dragging
        ? createElement(PromptDropZone, { attachments: current })
        : null,
      createElement(PromptAttachedFiles, { attachments: current }),
      createElement(PromptAttachButton, { attachments: current }),
    );
  }
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root!.render(createElement(Harness)));
  return { held: () => current! };
}

async function give(files: File[]): Promise<void> {
  const input = container!.querySelector(
    'input[data-prompt-attach]',
  ) as HTMLInputElement;
  Object.defineProperty(input, 'files', { value: files, configurable: true });
  await act(async () => {
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

const chips = () =>
  Array.from(
    container!.querySelectorAll('[data-file-chip] [data-file-name]'),
  ).map(chip => chip.textContent);

/** A button by its accessible name: its label, or the element labelling it. */
function button(name: string): HTMLButtonElement | null {
  return (
    Array.from(container!.querySelectorAll('button')).find(each => {
      const labelledBy = each.getAttribute('aria-labelledby');
      const said =
        each.getAttribute('aria-label') ??
        (labelledBy
          ? document.getElementById(labelledBy)?.textContent
          : undefined);
      return said === name;
    }) ?? null
  );
}

/** What a chip's tooltip says. */
const tooltipOf = (name: string): string | undefined =>
  Array.from(container!.querySelectorAll('[data-file-chip]'))
    .find(chip => chip.querySelector('[data-file-name]')?.textContent === name)
    ?.textContent?.slice(name.length)
    .split('Remove ')[0];

describe('files attached in the composer', () => {
  it('offers a paper clip that picks several files, saying what it takes', async () => {
    await mount();
    const input = container!.querySelector(
      'input[data-prompt-attach]',
    ) as HTMLInputElement;
    expect(input.multiple).toBe(true);
    // The chat's own kinds: its media types, then its extensions.
    expect(input.accept).toBe(limitsAccept(DEFAULT_PROMPT_FILE_LIMITS));
    expect(input.accept.split(',')).toEqual(
      expect.arrayContaining(['application/pdf', 'image/png', '.py', '.docx']),
    );
    expect(
      button(
        'Attach files. Takes images, recordings and PDFs up to 10 MB each, and text files up to 0.5 MB; 5 at most at once, 25 MB together.',
      ),
    ).not.toBeNull();
  });

  it('shows each file as a chip with its details, and removes one before sending', async () => {
    const { held } = await mount();
    await give([
      new File(['x'], 'a-rather-long-name-for-a-picture.png', {
        type: 'image/png',
      }),
      new File(['# Tea'], 'notes.md', { type: 'text/markdown' }),
    ]);
    expect(chips()).toEqual([
      'a-rather-long-name-for-a-picture.png',
      'notes.md',
    ]);
    // Its name cut short when long, never wrapped.
    const name = container!.querySelector(
      '[data-file-chip] [data-file-name]',
    ) as HTMLElement;
    expect(getComputedStyle(name).textOverflow).toBe('ellipsis');
    expect(getComputedStyle(name).whiteSpace).toBe('nowrap');
    // The tooltip's words: whole name, type and size.
    expect(fileDetails(held().files[1])).toBe('notes.md — text/markdown, 5 B');
    expect(tooltipOf('notes.md')).toBe('notes.md — text/markdown, 5 B');
    expect(sizeInWords(1536)).toBe('1.5 KB');
    expect(sizeInWords(3 * MB)).toBe('3.0 MB');
    const remove = button('Remove notes.md');
    expect(remove).not.toBeNull();
    await act(async () => remove!.click());
    expect(chips()).toEqual(['a-rather-long-name-for-a-picture.png']);
    expect(button('Remove notes.md')).toBeNull();
  });

  it('refuses what the chat or the agent does not take, in a chip, keeping the rest', async () => {
    const { held } = await mount();
    await give([new File(['x'], 'p.png', { type: 'image/png' })]);
    // Not a kind the chat takes.
    await give([new File(['x'], 'a.zip', { type: 'application/zip' })]);
    expect(chips()).toEqual(['p.png']);
    expect(container!.querySelector('[role="alert"]')?.textContent).toBe(
      'a.zip is not a kind of file this chat takes (application/zip).',
    );
    // A kind the chat takes, but not the agent.
    await give([
      new File(['x'], 'notes.docx', {
        type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      }),
    ]);
    expect(container!.querySelector('[role="alert"]')?.textContent).toMatch(
      /^notes\.docx is not a kind of file Desk takes: it takes image\/\*/,
    );
    // Too large for the chat: never read.
    await give([sized('big.png', 'image/png', 11 * MB)]);
    expect(container!.querySelector('[role="alert"]')?.textContent).toBe(
      'big.png is too large: 11 MB, 10 MB at most per file.',
    );
    await give(
      Array.from(
        { length: 5 },
        (_, index) => new File(['x'], `${index}.png`, { type: 'image/png' }),
      ),
    );
    expect(container!.querySelector('[role="alert"]')?.textContent).toBe(
      '6 files were sent at once: Desk takes at most 5.',
    );
    expect(held().files.map(file => file.name)).toEqual(['p.png']);
  });

  it('sends the files held once, and the chips clear', async () => {
    const { held } = await mount();
    await give([new File(['x'], 'p.png', { type: 'image/png' })]);
    let taken: GivenFile[] = [];
    await act(async () => {
      taken = held().take();
    });
    expect(taken.map(file => file.name)).toEqual(['p.png']);
    expect(chips()).toEqual([]);
    expect(container!.querySelector('[data-prompt-attachments]')).toBeNull();
    // Nothing held: the next message carries none.
    expect(held().take()).toEqual([]);
  });

  it('attaches a file dropped on the prompt or pasted in it', async () => {
    await mount();
    const prompt = container!.firstElementChild as HTMLElement;
    const drop = new Event('drop', { bubbles: true, cancelable: true });
    Object.defineProperty(drop, 'dataTransfer', {
      value: {
        types: ['Files'],
        files: [new File(['x'], 'dropped.pdf', { type: 'application/pdf' })],
      },
    });
    await act(async () => {
      prompt.dispatchEvent(drop);
    });
    const paste = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(paste, 'clipboardData', {
      value: {
        files: [new File(['x'], 'pasted.png', { type: 'image/png' })],
      },
    });
    await act(async () => {
      prompt.dispatchEvent(paste);
    });
    expect(chips()).toEqual(['dropped.pdf', 'pasted.png']);
    expect(paste.defaultPrevented).toBe(true);
  });

  it('says it takes the files dragged over it, and not words', async () => {
    await mount();
    const prompt = container!.firstElementChild as HTMLElement;
    const drag = (type: string, types: string[]): Event => {
      const event = new Event(type, { bubbles: true, cancelable: true });
      Object.defineProperty(event, 'dataTransfer', {
        value: { types, files: [], dropEffect: 'none' },
      });
      return event;
    };
    const zone = () => container!.querySelector('[data-prompt-drop-zone]');
    // Words dragged: left to the editor, nothing shown.
    const words = drag('dragover', ['text/plain']);
    await act(async () => {
      prompt.dispatchEvent(words);
    });
    expect(words.defaultPrevented).toBe(false);
    expect(zone()).toBeNull();
    // Files dragged from the system: the drop zone, in the theme's accent.
    const files = drag('dragover', ['Files']);
    await act(async () => {
      prompt.dispatchEvent(files);
    });
    expect(files.defaultPrevented).toBe(true);
    expect(zone()?.textContent).toContain('Drop files to attach');
    // Leaving the prompt, it goes.
    await act(async () => {
      prompt.dispatchEvent(drag('dragleave', ['Files']));
    });
    expect(zone()).toBeNull();
  });

  it('attaches files dropped as the paper clip does: one choose, several files', async () => {
    const chosen: string[][] = [];
    const attachments = {
      files: [],
      refused: null,
      refusals: 0,
      uploads: DEFAULT_UPLOADS,
      limits: DEFAULT_PROMPT_FILE_LIMITS,
      choose: async (files: readonly File[]) => {
        chosen.push(files.map(file => file.name));
      },
      remove: () => undefined,
      dismiss: () => undefined,
      take: () => [],
    } satisfies PromptAttachments;
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () =>
      root!.render(
        createElement(
          'div',
          attachOnDropAndPaste(attachments),
          createElement(PromptAttachButton, { attachments }),
        ),
      ),
    );
    await give([
      new File(['x'], 'a.png', { type: 'image/png' }),
      new File(['x'], 'b.md', { type: 'text/markdown' }),
    ]);
    const drop = new Event('drop', { bubbles: true, cancelable: true });
    Object.defineProperty(drop, 'dataTransfer', {
      value: {
        types: ['Files'],
        files: [
          new File(['x'], 'a.png', { type: 'image/png' }),
          new File(['x'], 'b.md', { type: 'text/markdown' }),
        ],
      },
    });
    await act(async () => {
      container!.firstElementChild!.dispatchEvent(drop);
    });
    expect(drop.defaultPrevented).toBe(true);
    expect(chosen).toEqual([
      ['a.png', 'b.md'],
      ['a.png', 'b.md'],
    ]);
  });

  it('flashes the refusal chip, then keeps it until dismissed or the next files', async () => {
    const { held } = await mount();
    await give([sized('big.pdf', 'application/pdf', 14.2 * MB)]);
    const chip = () => container!.querySelector('[data-refusal-chip]');
    expect(chip()?.querySelector('[role="alert"]')?.textContent).toBe(
      'big.pdf is too large: 14.2 MB, 10 MB at most per file.',
    );
    // Three pulses, none for a reader who asked for less motion.
    expect(REFUSAL_FLASH.animation).toMatch(/^dla-prompt-refusal-flash .* 3$/);
    expect(
      REFUSAL_FLASH['@media (prefers-reduced-motion: reduce)'].animation,
    ).toBe('none');
    // Another refusal is another chip: it flashes again.
    const first = chip();
    await give([sized('bigger.pdf', 'application/pdf', 12 * MB)]);
    expect(chip()).not.toBe(first);
    expect(held().refusals).toBe(2);
    // Dismissed, it goes.
    await act(async () => button('Dismiss')!.click());
    expect(chip()).toBeNull();
    // The next files taken clear it too.
    await give([sized('big.pdf', 'application/pdf', 14.2 * MB)]);
    expect(chip()).not.toBeNull();
    await give([new File(['x'], 'ok.pdf', { type: 'application/pdf' })]);
    expect(chip()).toBeNull();
    expect(chips()).toEqual(['ok.pdf']);
  });

  it('holds to the limits and kinds its chat says', async () => {
    await mount({
      maxFileSize: 1024,
      maxTotalFileSize: 1536,
      acceptedMimeTypes: [],
      acceptedExtensions: ['png'],
    });
    const input = container!.querySelector(
      'input[data-prompt-attach]',
    ) as HTMLInputElement;
    expect(input.accept).toBe('.png');
    await give([new File(['x'], 'a.pdf', { type: 'application/pdf' })]);
    expect(container!.querySelector('[role="alert"]')?.textContent).toBe(
      'a.pdf is not a kind of file this chat takes (application/pdf).',
    );
    await give([sized('p.png', 'image/png', 2048)]);
    expect(container!.querySelector('[role="alert"]')?.textContent).toBe(
      'p.png is too large: 2.0 KB, 1.0 KB at most per file.',
    );
    await give([sized('p.png', 'image/png', 1000)]);
    await give([sized('q.png', 'image/png', 1000)]);
    expect(chips()).toEqual(['p.png']);
    expect(container!.querySelector('[role="alert"]')?.textContent).toBe(
      'The files attached are too large together: 2.0 KB, 1.5 KB at most with one message.',
    );
  });

  it('offers nothing where the chat cannot carry a file', async () => {
    let offered: PromptAttachments | undefined;
    function Harness(): null {
      offered = usePromptAttachments('Desk', null, read);
      return null;
    }
    container = document.createElement('div');
    root = createRoot(container);
    await act(async () => root!.render(createElement(Harness)));
    expect(offered).toBeUndefined();
  });
});
