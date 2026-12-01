/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Configuration tab's cards (the user, 29 November 2026): a chat's
 * Welcome, Questions, Commands, Modes and Settings, one card each, every
 * change handed to `onChange` as the definition it makes, an empty card
 * offering its one action, and nothing that writes while the page is busy.
 *
 * jsdom draws no layout: what is checked is what is rendered and what a
 * click and a keystroke hand on, not how it looks.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

vi.mock('@datalayer/primer-addons', async () => {
  const actual = await vi.importActual<Record<string, unknown>>(
    '@datalayer/primer-addons',
  );
  const react = await vi.importActual<typeof import('react')>('react');
  // What a Box passes to its element: behaviour and names, not paint.
  const Box = react.forwardRef(({ as, children, ...rest }: any, ref: any) =>
    react.createElement(
      as ?? 'div',
      {
        ref,
        ...Object.fromEntries(
          Object.entries(rest).filter(
            ([key]) =>
              /^(on[A-Z]|data-|aria-)/.test(key) ||
              ['hidden', 'id', 'role', 'title'].includes(key),
          ),
        ),
      },
      children,
    ),
  );
  const Card: any = (props: any) => react.createElement(Box, props);
  Card.Icon = () => null;
  const Truncate = ({ title, children }: any) =>
    react.createElement('span', { title }, children);
  return { ...actual, Box, Card, Truncate };
});

vi.mock('@datalayer/core/lib/components/principal', async () => {
  const react = await vi.importActual<typeof import('react')>('react');
  return {
    PrincipalAvatarPicker: ({ disabled, onChange }: any) =>
      react.createElement(
        'button',
        {
          type: 'button',
          disabled,
          onClick: () => onChange('fox'),
        },
        'Choose Avatar',
      ),
  };
});

vi.mock('../composer/AgentAvatar', () => ({
  AgentAvatar: () => null,
  faceOfAgentspec: () => null,
}));

import { emptyAgentspec } from '../agents/agentspec';
import type { AgentSpec } from '../../types/agentspecs';
import type { AgentDraft } from '../composer/draft';
import { CanvasChatBlock } from '../composer/CanvasChatBlock';
import { CONFIG_GRID_COLUMNS } from '../composer/ConfigCard';
import {
  CHAT_BLOCK_WORDS as WORDS,
  addCommand,
  addMode,
  addSetting,
  addStarter,
  moveCommand,
  moveMode,
} from '../composer/chatBlock';

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

/** A chat with two of each: what the cards list. */
const full = (): AgentSpec => {
  let spec = emptyAgentspec('chat');
  spec = addStarter(spec, { label: 'Pricing', message: 'What does it cost?' });
  spec = addStarter(spec, { label: 'Hours', message: 'When are you open?' });
  spec = addCommand(spec, {
    name: 'summarise',
    description: 'Summarise',
    prompt: 'Summarise. {input}',
  });
  spec = addCommand(spec, {
    name: 'translate',
    description: 'Translate',
    prompt: 'Translate. {input}',
  });
  spec = addMode(spec, 'Depth', ['Quick', 'Thorough']);
  spec = addMode(spec, 'Tone', ['Plain', 'Warm']);
  spec = addSetting(spec, 'Language', 'text');
  return spec;
};

/** The block drawn, and every definition it hands on. */
function draw(spec: AgentSpec, disabled = false) {
  const changes: AgentDraft[] = [];
  const definition = { spec } as unknown as AgentDraft;
  const render = (current: AgentDraft) =>
    act(() =>
      root.render(
        <CanvasChatBlock
          definition={current}
          disabled={disabled}
          onChange={next => {
            changes.push(next);
            render(next);
          }}
        />,
      ),
    );
  render(definition);
  return { changes, last: () => changes[changes.length - 1]?.spec };
}

const card = (title: string): HTMLElement => {
  const found = host.querySelector<HTMLElement>(
    `[data-config-card="${title}"]`,
  );
  if (!found) {
    throw new Error(`No card ${title}.`);
  }
  return found;
};

/** A button's accessible name: its label, or the tooltip Primer labels an IconButton by. */
const nameOf = (element: HTMLElement): string | null =>
  element.getAttribute('aria-label') ??
  (element.getAttribute('aria-labelledby') ?? '')
    .split(' ')
    .map(id => document.getElementById(id)?.textContent ?? '')
    .join(' ')
    .trim();

const button = (within: HTMLElement, name: string): HTMLButtonElement => {
  const found = [...within.querySelectorAll('button')].find(
    candidate =>
      nameOf(candidate) === name || candidate.textContent?.trim() === name,
  );
  if (!found) {
    throw new Error(`No button ${name}.`);
  }
  return found as HTMLButtonElement;
};

const click = (element: HTMLElement) =>
  act(() => {
    element.click();
  });

/** Types into a field as a person does: React hears the input. */
function type(input: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const prototype =
    input instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : HTMLInputElement.prototype;
  act(() => {
    Object.getOwnPropertyDescriptor(prototype, 'value')!.set!.call(
      input,
      value,
    );
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

const submit = (form: HTMLFormElement) =>
  act(() => {
    form.dispatchEvent(
      new Event('submit', { bubbles: true, cancelable: true }),
    );
  });

describe('the Configuration tab of a chat', () => {
  it('is one card per concern, in a grid of two columns at most', () => {
    draw(full());
    const titles = [...host.querySelectorAll('[data-config-card]')].map(
      element => element.getAttribute('data-config-card'),
    );
    expect(titles).toEqual([
      WORDS.welcomeCard,
      WORDS.questionsCard,
      WORDS.commands,
      WORDS.modes,
      WORDS.settingsCard,
    ]);
    // Never three: each column at least half the grid, one when narrow.
    expect(CONFIG_GRID_COLUMNS).toContain('calc(50% - 8px)');
    expect(CONFIG_GRID_COLUMNS).toContain('min(100%');
    // Each card says how many it holds.
    expect(card(WORDS.questionsCard).textContent).toContain('2/6');
    expect(card(WORDS.commands).textContent).toContain('/summarise');
    expect(card(WORDS.settingsCard).textContent).toContain(
      'read as “language”',
    );
  });

  it('offers one action on an empty card, and adds through it', () => {
    const { changes, last } = draw(emptyAgentspec('chat'));
    for (const [title, says] of [
      [WORDS.questionsCard, WORDS.questionsEmpty],
      [WORDS.commands, WORDS.commandsEmpty],
      [WORDS.modes, WORDS.modesEmpty],
      [WORDS.settingsCard, WORDS.settingsEmpty],
    ]) {
      expect(card(title).textContent).toContain(says);
    }
    click(button(card(WORDS.questionsCard), WORDS.addQuestion));
    const form = card(WORDS.questionsCard).querySelector('form')!;
    const [label, message] = [...form.querySelectorAll('input')];
    type(label, 'Pricing');
    type(message, 'What does it cost?');
    expect(changes).toHaveLength(0);
    submit(form);
    expect(last()!.interface.starters).toEqual([
      { label: 'Pricing', message: 'What does it cost?' },
    ]);
    // The form closes; the card now lists it.
    expect(card(WORDS.questionsCard).querySelector('form')).toBeNull();
    expect(card(WORDS.questionsCard).textContent).toContain('1/6');
  });

  it('says a refusal in the card it was made in', () => {
    const { changes } = draw(emptyAgentspec('chat'));
    click(button(card(WORDS.commands), WORDS.addCommand));
    submit(card(WORDS.commands).querySelector('form')!);
    expect(changes).toHaveLength(0);
    expect(
      card(WORDS.commands).querySelector('[role="alert"]')?.textContent,
    ).toMatch(/A command needs/);
    expect(
      card(WORDS.questionsCard).querySelector('[role="alert"]'),
    ).toBeNull();
  });

  it('reorders, edits and removes questions through onChange', () => {
    const { last } = draw(full());
    const questions = card(WORDS.questionsCard);
    click(button(questions, 'Move suggested question 1 down'));
    expect(last()!.interface.starters!.map(item => item.label)).toEqual([
      'Hours',
      'Pricing',
    ]);
    click(button(card(WORDS.questionsCard), 'Edit suggested question 1'));
    const fields = card(WORDS.questionsCard).querySelectorAll(
      '[data-open] input',
    );
    type(fields[0] as HTMLInputElement, 'Opening hours');
    expect(last()!.interface.starters![0]).toEqual({
      label: 'Opening hours',
      message: 'When are you open?',
    });
    click(button(card(WORDS.questionsCard), 'Remove suggested question 2'));
    expect(last()!.interface.starters!.map(item => item.label)).toEqual([
      'Opening hours',
    ]);
  });

  it('reorders and removes commands and modes', () => {
    const { last } = draw(full());
    click(button(card(WORDS.commands), 'Move the command /summarise down'));
    expect(last()!.interface.commands!.map(item => item.name)).toEqual([
      'translate',
      'summarise',
    ]);
    click(button(card(WORDS.modes), 'Move the mode “Tone” up'));
    expect(last()!.interface.modes!.map(item => item.label)).toEqual([
      'Tone',
      'Depth',
    ]);
    click(button(card(WORDS.commands), 'Remove the command /translate'));
    expect(last()!.interface.commands!.map(item => item.name)).toEqual([
      'summarise',
    ]);
  });

  it('marks the option a mode starts on, and changes it', () => {
    const { last } = draw(full());
    const depth = card(WORDS.modes).querySelector<HTMLElement>(
      '[data-config-row="the mode “Depth”"]',
    )!;
    expect(
      depth.querySelector(`[aria-label="${WORDS.startsHere}"]`),
    ).not.toBeNull();
    click(button(depth, 'Edit the mode “Depth”'));
    const select = depth.querySelector('select')!;
    act(() => {
      select.value = 'thorough';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(last()!.interface.modes![0].default).toBe('thorough');
    // What the switch says of an option: written to its description.
    const description = [...depth.querySelectorAll('input')].find(
      input => input.closest('[data-open] li') && input.value === '',
    ) as HTMLInputElement;
    type(description, 'One paragraph.');
    expect(last()!.interface.modes![0].options[0].description).toBe(
      'One paragraph.',
    );
  });

  it('writes nothing while the page is busy', () => {
    const { changes } = draw(full(), true);
    for (const name of [
      'Move suggested question 1 down',
      'Remove suggested question 1',
      'Remove the command /summarise',
      'Move the mode “Depth” down',
      WORDS.addQuestion,
      WORDS.addCommand,
      WORDS.addMode,
      WORDS.addSetting,
      'Choose Avatar',
    ]) {
      const found = button(host, name);
      expect([name, found.disabled]).toEqual([name, true]);
    }
    expect(host.querySelector('textarea')!.disabled).toBe(true);
    // Its fields open to be read, and stay disabled.
    click(button(card(WORDS.questionsCard), 'Edit suggested question 1'));
    const field = card(WORDS.questionsCard).querySelector<HTMLInputElement>(
      '[data-open] input',
    )!;
    expect(field.disabled).toBe(true);
    expect(changes).toHaveLength(0);
  });
});

describe('the order of commands and modes', () => {
  it('moves one by one place, refused past either end', () => {
    const spec = full();
    expect(
      moveCommand(spec, 1, -1).interface.commands!.map(item => item.name),
    ).toEqual(['translate', 'summarise']);
    expect(() => moveCommand(spec, 0, -1)).toThrow(/already at that end/);
    expect(moveMode(spec, 0, 1).interface.modes!.map(item => item.id)).toEqual([
      'tone',
      'depth',
    ]);
    expect(() => moveMode(spec, 1, 1)).toThrow(/already at that end/);
  });
});
