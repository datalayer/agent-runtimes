/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The four regions around the input, and the bands they are made of.
 *
 * The footers were always two bands with different rules; the headers had one
 * slot. Making all four regions lists is the change these cover — along with
 * the two behaviours the old footers had that a naive list would lose: a band
 * that reserves height while empty, and a band that disappears entirely.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { BelowPromptFooter, BelowPromptHeader, InPromptHeader } from '..';
import { clearOfAssistant, cornerOverlap, spaceLength } from '../stack';

async function render(element: React.ReactElement) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(element);
  });
  return { container, root };
}

/** The bands actually in the document, in order. */
function bands(container: HTMLElement): string[] {
  return [...container.querySelectorAll('[data-prompt-stack]')].map(
    element => element.getAttribute('data-prompt-stack') ?? '',
  );
}

describe('prompt regions', () => {
  it('renders several bands in a header, in order', async () => {
    const { container, root } = await render(
      <InPromptHeader
        stacks={[
          { id: 'first', content: <span>one</span> },
          { id: 'second', content: <span>two</span> },
        ]}
      />,
    );

    expect(bands(container)).toEqual(['first', 'second']);
    await act(async () => root.unmount());
  });

  it('puts the children shorthand before declared bands', async () => {
    const { container, root } = await render(
      <BelowPromptHeader stacks={[{ id: 'declared', content: <span>b</span> }]}>
        <span>a</span>
      </BelowPromptHeader>,
    );

    // The two compose rather than compete: a caller that already passed
    // children keeps them when it starts declaring bands as well.
    expect(bands(container)).toEqual(['default', 'declared']);
    await act(async () => root.unmount());
  });

  it('leaves out a band with nothing in it', async () => {
    const { container, root } = await render(
      <BelowPromptFooter
        stacks={[
          { id: 'empty', content: null },
          { id: 'full', content: <span>here</span> },
        ]}
      />,
    );

    // A band reserved for something that never arrives is a permanent stripe
    // across the prompt, which reads as a rendering fault.
    expect(bands(container)).toEqual(['full']);
    await act(async () => root.unmount());
  });

  it('keeps an empty band that reserves height', async () => {
    const { container, root } = await render(
      <BelowPromptHeader
        stacks={[{ id: 'usage', content: null, minHeight: 28 }]}
      />,
    );

    // This is how the token-usage band stops the layout jumping when the
    // counts arrive late.
    expect(bands(container)).toEqual(['usage']);
    await act(async () => root.unmount());
  });

  it('renders nothing at all when every band is empty', async () => {
    const { container, root } = await render(
      <InPromptHeader stacks={[{ id: 'nothing' }]} />,
    );

    expect(container.innerHTML).toBe('');
    await act(async () => root.unmount());
  });

  it('disables a whole region, and one band on its own', async () => {
    const { container, root } = await render(
      <BelowPromptFooter
        disabled
        stacks={[{ id: 'controls', content: <span>menus</span> }]}
      />,
    );

    const controls = container.querySelector('[data-prompt-stack="controls"]');
    expect(controls?.getAttribute('aria-disabled')).toBe('true');

    await act(async () => root.unmount());

    const single = await render(
      <BelowPromptFooter
        stacks={[
          { id: 'on', content: <span>a</span> },
          { id: 'off', content: <span>b</span>, disabled: true },
        ]}
      />,
    );
    expect(
      single.container
        .querySelector('[data-prompt-stack="on"]')
        ?.getAttribute('aria-disabled'),
    ).toBeNull();
    expect(
      single.container
        .querySelector('[data-prompt-stack="off"]')
        ?.getAttribute('aria-disabled'),
    ).toBe('true');
    await act(async () => single.root.unmount());
  });
});

describe('how a band lays out', () => {
  it('is a flex row of controls by default', async () => {
    const { container, root } = await render(
      <BelowPromptFooter
        stacks={[{ id: 'controls', content: <span>menus</span> }]}
      />,
    );

    const band = container.querySelector<HTMLElement>(
      '[data-prompt-stack="controls"]',
    )!;
    expect(window.getComputedStyle(band).display).toBe('flex');

    await act(async () => root.unmount());
  });

  it('leaves a block band alone', async () => {
    const { container, root } = await render(
      <BelowPromptHeader
        stacks={[
          { id: 'usage', layout: 'block', content: <span>0 / 200K ctx</span> },
        ]}
      />,
    );

    // The context ring draws its own full-width band, background included. As
    // a flex item it shrank to its content and left the page showing beside
    // it — a pale stripe down the right of the prompt.
    const band = container.querySelector<HTMLElement>(
      '[data-prompt-stack="usage"]',
    )!;
    expect(window.getComputedStyle(band).display).not.toBe('flex');

    await act(async () => root.unmount());
  });

  it('wraps a band with a live part, so the two never overlap', async () => {
    const { container, root } = await render(
      <BelowPromptFooter
        stacks={[
          {
            id: 'session-controls',
            content: <span>Bedrock Claude Sonnet 4.6</span>,
            live: <span>Limited preview 9/10 turns today</span>,
          },
        ]}
      />,
    );

    // Beside a panel the chat is narrow: the live part goes to a line of its
    // own instead of being drawn over the model's name.
    const band = container.querySelector<HTMLElement>(
      '[data-prompt-stack="session-controls"]',
    )!;
    expect(window.getComputedStyle(band).flexWrap).toBe('wrap');
    const content = band.querySelector<HTMLElement>(
      '[data-prompt-stack-content]',
    )!;
    expect(window.getComputedStyle(content).minWidth).not.toBe('0px');

    await act(async () => root.unmount());
  });
});

describe('a band clear of the floating assistant', () => {
  it("pads its right end by the assistant's clearance, else its own padding", () => {
    // On an agent's page the character stands in the bottom-right
    // corner, over the right end of the composer's session controls — the
    // microphone, the voice menu, *Talk with it* — and took their clicks.
    expect(clearOfAssistant('16px')).toBe('var(--assistant-clearance, 16px)');
    expect(spaceLength(2)).toBe('8px');
    expect(spaceLength(3, ['0', '4px', '8px', '16px'])).toBe('16px');
    expect(spaceLength(1, [0, 4])).toBe('4px');
    // A theme with a shorter scale falls back on Primer's.
    expect(spaceLength(4, ['0'])).toBe('24px');
  });

  it('leaves free only what of the corner reaches the band', () => {
    // The assistant covers 112px from the window's right edge.
    // A band to that edge: all of it.
    expect(cornerOverlap('112px', 1200, 1200)).toBe(112);
    // A band ending 300px before it, a panel on its right: none — its
    // controls at its right end, with its own margin (the user, 6 December 2026).
    expect(cornerOverlap('112px', 900, 1200)).toBe(0);
    // A band ending 40px before it: what reaches past those 40px.
    expect(cornerOverlap('112px', 1160, 1200)).toBe(72);
    // No assistant in a corner.
    expect(cornerOverlap('', 1200, 1200)).toBeNull();
    expect(cornerOverlap('  ', 1200, 1200)).toBeNull();
  });

  it('marks and pads only the band that asks', async () => {
    const { container, root } = await render(
      <BelowPromptFooter
        stacks={[
          {
            id: 'session-controls',
            px: 3,
            clearsAssistant: true,
            content: <button type="button">mic</button>,
          },
          { id: 'other', content: <span>b</span> },
        ]}
      />,
    );
    const clear = container.querySelector<HTMLElement>(
      '[data-prompt-stack="session-controls"]',
    )!;
    const other = container.querySelector<HTMLElement>(
      '[data-prompt-stack="other"]',
    )!;
    expect(clear.hasAttribute('data-clears-assistant')).toBe(true);
    expect(other.hasAttribute('data-clears-assistant')).toBe(false);
    // No assistant in a corner: its own padding.
    expect(window.getComputedStyle(clear).paddingRight).toBe('16px');
    expect(window.getComputedStyle(other).paddingRight).not.toContain(
      '--assistant-clearance',
    );
    await act(async () => root.unmount());
  });
});
