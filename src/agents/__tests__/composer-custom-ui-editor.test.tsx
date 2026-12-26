/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The editor of an agent's own UI, drawn (`CustomUiEditor`): the list, New
 * card / button / indicator, the form of the one selected, its preview over
 * an example result the builder edits, and what `validateCustomUi` finds
 * said above it.
 */

import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { ThemeProvider, BaseStyles } from '@primer/react';
import { emptyAgentspec } from '../agents/agentspec';
import type { AgentSpec, CustomUi } from '../../types/agentspecs';
import { CustomUiEditor } from '../composer/CustomUiEditor';

beforeAll(() => {
  (
    globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
  ).IS_REACT_ACT_ENVIRONMENT = true;
});

const card: CustomUi = {
  id: 'card-1',
  kind: 'message',
  name: 'Order',
  tool: 'get_order',
  fields: [{ label: 'Total', path: 'order.total', format: 'money' }],
  actions: [{ label: 'Track', send: 'Track order {{order.id}}' }],
};

const specWith = (customUi?: CustomUi[]): AgentSpec => ({
  ...(emptyAgentspec() as AgentSpec),
  codeTools: [{ name: 'get_order', description: '', parameters: {}, does: [] }],
  ...(customUi ? { customUi } : {}),
});

let root: Root | null = null;
let host: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
});

/** The editor drawn over a spec, each change applied to it as the page would. */
function draw(initial: AgentSpec) {
  const changes: AgentSpec[] = [];
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  let spec = initial;
  const render = () =>
    root!.render(
      <ThemeProvider>
        <BaseStyles>
          <CustomUiEditor
            spec={spec}
            onChange={next => {
              changes.push(next);
              spec = next;
              render();
            }}
          />
        </BaseStyles>
      </ThemeProvider>,
    );
  act(render);
  return { changes, host: host! };
}

const setValue = (
  element: HTMLInputElement | HTMLTextAreaElement,
  value: string,
) => {
  const proto = Object.getPrototypeOf(element);
  Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(element, value);
  element.dispatchEvent(new Event('input', { bubbles: true }));
};

describe('CustomUiEditor', () => {
  it('draws a card in its preview from the example result written from its values', () => {
    const { host } = draw(specWith([card]));
    expect(
      host.querySelector('[data-custom-ui-form="message"]'),
    ).not.toBeNull();
    const preview = host.querySelector('[data-custom-ui-preview="card-1"]');
    expect(preview?.textContent).toContain('Total');
    expect(preview?.textContent).toContain('Track');
    // A card with a tool and its values is right: nothing is said above it.
    expect(host.querySelector('[data-custom-ui-problems]')).toBeNull();
  });

  it('says when the example result is not JSON, and draws nothing from it', () => {
    const { host } = draw(specWith([card]));
    const sample = host.querySelector(
      '[data-custom-ui-preview="card-1"] textarea',
    ) as HTMLTextAreaElement;
    act(() => setValue(sample, '{"order": '));
    expect(host.textContent).toMatch(/The example result is not JSON/);
  });

  it('adds a button and an indicator, says what is missing, and removes one', () => {
    const { host, changes } = draw(specWith());
    expect(host.textContent).toContain('None yet.');
    const add = (kind: string) =>
      act(() =>
        (
          host.querySelector(
            `[data-custom-ui-add="${kind}"]`,
          ) as HTMLButtonElement
        ).click(),
      );
    add('button');
    add('indicator');
    const last = changes[changes.length - 1];
    expect(last.customUi?.map(entry => entry.id)).toEqual([
      'button-1',
      'indicator-1',
    ]);
    // A button with nothing to send, an indicator with no tool: said above the form.
    expect(host.querySelector('[data-custom-ui-problems]')).not.toBeNull();
    const remove = [...host.querySelectorAll('button')].find(button =>
      /Remove this indicator/.test(button.textContent ?? ''),
    );
    act(() => remove!.click());
    expect(
      changes[changes.length - 1].customUi?.map(entry => entry.id),
    ).toEqual(['button-1']);
  });

  it('writes the form into the definition: the turn a button sends', () => {
    const { host, changes } = draw(
      specWith([
        { id: 'button-1', kind: 'button', name: 'Orders', icon: 'zap' },
      ]),
    );
    const turn = host.querySelector(
      '[data-custom-ui-form="button"] textarea',
    ) as HTMLTextAreaElement;
    act(() => setValue(turn, 'Show my open orders'));
    expect(changes[changes.length - 1].customUi?.[0]).toEqual({
      id: 'button-1',
      kind: 'button',
      name: 'Orders',
      icon: 'zap',
      send: 'Show my open orders',
    });
  });
});
