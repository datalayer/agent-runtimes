/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The layout of an agent, chosen on the Canvas (Chat, Page, Split),
 * and a page composed for the conversation alone: said in plain words, with
 * its fix, there and wherever the refusal is read (`layoutFixOf`).
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

vi.mock('@datalayer/primer-addons', async () => {
  const actual = await vi.importActual<Record<string, unknown>>(
    '@datalayer/primer-addons',
  );
  const react = await vi.importActual<typeof import('react')>('react');
  return {
    ...actual,
    Box: ({ sx: _sx, children, ...rest }: any) =>
      react.createElement('div', rest, children),
    Card: ({
      as,
      sx: _sx,
      border: _border,
      shadow: _shadow,
      variant: _variant,
      interactive: _interactive,
      selected: _selected,
      children,
      ...rest
    }: any) => react.createElement(as ?? 'div', rest, children),
  };
});

vi.mock('@primer/react', async () => {
  const actual =
    await vi.importActual<Record<string, unknown>>('@primer/react');
  const react = await vi.importActual<typeof import('react')>('react');
  return {
    ...actual,
    Flash: ({ sx: _sx, variant: _variant, children, ...rest }: any) =>
      react.createElement('div', rest, children),
    Heading: ({ sx: _sx, as, children, ...rest }: any) =>
      react.createElement(as ?? 'h2', rest, children),
    Label: ({ variant: _variant, children, ...rest }: any) =>
      react.createElement('span', rest, children),
    Text: ({ sx: _sx, as, children, ...rest }: any) =>
      react.createElement(as ?? 'span', rest, children),
    Button: ({ size: _size, variant: _variant, children, ...rest }: any) =>
      react.createElement('button', rest, children),
  };
});

import { surfaceUnshown } from '../plugins/app-page/agentPageModel';
import { getCatalogueAgent } from '../../specs/agentCatalogue';
import type { AgentLayout, AgentSpec } from '../../types/agentspecs';
import type { AgentDraft } from '../composer/draft';
import {
  AGENT_LAYOUT_ID,
  LAYOUT_CHOICES,
  layoutFixOf,
  layoutOf,
  layoutUnshown,
  pageBlocks,
  withLayout,
} from '../composer/agentLayout';
import { AgentLayoutChooser } from '../composer/AgentLayoutChooser';

/** Support desk, a chat with a page composed on the Canvas, laid out as said. */
const desk = (layout: AgentLayout): AgentDraft => {
  const spec = getCatalogueAgent('support-desk') as AgentSpec;
  return {
    spec: { ...spec, interface: { ...spec.interface, layout } },
  } as unknown as AgentDraft;
};

describe('a page composed for the conversation alone', () => {
  it('is said in agent-runtimes’ sentence, and not once it has a page', () => {
    const unshown = desk('chat');
    expect(layoutUnshown(unshown)).toBe(surfaceUnshown(unshown.spec!));
    expect(layoutUnshown(unshown)).toMatch(/layout is chat.*page or split/);
    expect(layoutUnshown(desk('page'))).toBeNull();
    expect(layoutUnshown(desk('split'))).toBeNull();
    // The catalogue's Support desk shows the page it composes.
    expect(
      layoutUnshown({
        spec: getCatalogueAgent('support-desk'),
      } as unknown as AgentDraft),
    ).toBeNull();
  });

  it('is fixed by another layout, the rest of the spec untouched', () => {
    const unshown = desk('chat');
    const fixed = withLayout(unshown, 'split');
    expect(fixed.spec!.interface.layout).toBe('split');
    expect(layoutUnshown(fixed)).toBeNull();
    expect({
      ...fixed.spec!,
      interface: { ...fixed.spec!.interface, layout: 'chat' },
    }).toEqual(unshown.spec);
  });

  it('is explained in plain words wherever the refusal is read, its fix named', () => {
    // agentspecs', the Canvas's and ai-agents' 409 all say it so.
    const sentences = [
      layoutUnshown(desk('chat'))!,
      'The agent cannot be run: Its page is composed but its layout is chat, the conversation alone: choose page or split to show it.',
    ];
    for (const sentence of sentences) {
      const fix = layoutFixOf(sentence);
      expect(fix?.title).toBe('Its page is hidden by its layout');
      expect(fix?.explain).toContain('shows the conversation alone');
      expect(fix?.fix).toBe('Choose a layout');
    }
    expect(layoutFixOf('Give the app a name.')).toBeNull();
  });
});

describe('the layout chooser', () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  const radios = () =>
    Array.from(host.querySelectorAll<HTMLButtonElement>('[role="radio"]'));

  it('offers Chat, Page and Split, each pictured, the one in use checked', () => {
    act(() =>
      root.render(
        <AgentLayoutChooser definition={desk('split')} onChange={vi.fn()} />,
      ),
    );
    expect(host.querySelector(`#${AGENT_LAYOUT_ID}`)).not.toBeNull();
    expect(host.querySelector('[role="radiogroup"]')).not.toBeNull();
    expect(radios().map(radio => radio.dataset.agentLayoutChoice)).toEqual(
      LAYOUT_CHOICES.map(choice => choice.layout),
    );
    expect(radios().map(radio => radio.getAttribute('aria-checked'))).toEqual([
      'false',
      'false',
      'true',
    ]);
    // Tab reaches the one in use only.
    expect(radios().map(radio => radio.tabIndex)).toEqual([-1, -1, 0]);
    // Its own blocks are drawn in the pictures; a chat's default is said.
    const blocks = pageBlocks(desk('split'));
    expect(blocks.length).toBeGreaterThan(0);
    expect(host.textContent).toContain(blocks[0]);
    expect(host.textContent).toContain('Default');
    // Nothing hidden: no warning.
    expect(host.querySelector('[data-agent-layout-unshown]')).toBeNull();
  });

  it('chooses with a click and with the arrows', () => {
    const onChange = vi.fn();
    act(() =>
      root.render(
        <AgentLayoutChooser definition={desk('page')} onChange={onChange} />,
      ),
    );
    act(() => radios()[2].click());
    expect(layoutOf(onChange.mock.calls[0][0])).toBe('split');
    act(() => {
      radios()[1].dispatchEvent(
        new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }),
      );
    });
    expect(layoutOf(onChange.mock.calls[1][0])).toBe('chat');
    // The one in use again: no change.
    act(() => radios()[1].click());
    expect(onChange).toHaveBeenCalledTimes(2);
  });

  it('says a page hidden by Chat in plain words, and shows it beside the conversation in one click', () => {
    const onChange = vi.fn();
    act(() =>
      root.render(
        <AgentLayoutChooser definition={desk('chat')} onChange={onChange} />,
      ),
    );
    const warning = host.querySelector('[data-agent-layout-unshown]');
    expect(warning?.textContent).toContain('Its page is hidden by its layout');
    expect(host.textContent).toMatch(/blocks? not shown/);
    act(() =>
      host.querySelector<HTMLButtonElement>('[data-agent-layout-fix]')!.click(),
    );
    expect(layoutOf(onChange.mock.calls[0][0])).toBe('split');
  });

  it('takes the focus when a fix button led to it', () => {
    const scrolled = vi.fn();
    (HTMLElement.prototype as any).scrollIntoView = scrolled;
    act(() =>
      root.render(
        <AgentLayoutChooser
          definition={desk('chat')}
          onChange={vi.fn()}
          focus
        />,
      ),
    );
    expect(scrolled).toHaveBeenCalled();
    expect(document.activeElement?.id).toBe(AGENT_LAYOUT_ID);
  });
});
