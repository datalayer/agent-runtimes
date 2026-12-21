/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's own UI, as the Studio builds it (`customUiEditing`): entries
 * added with an id of their own and removed, the form an entry is edited in
 * and the definition it stands for, the tools it may read, and the sample
 * result its preview is drawn from.
 */

import { readFileSync } from 'fs';
import { join } from 'path';
import { describe, expect, it } from 'vitest';
import { emptyAgentspec } from '../agents/agentspec';
import type { AgentSpec, CustomUi } from '../../types/agentspecs';
import { CUSTOM_UI_LIMITS } from '../plugins/custom-ui/customUi';
import {
  customUiDetailOf,
  customUiOf,
  definitionOf,
  formOf,
  newCustomUiId,
  readSample,
  sampleResultOf,
  toolsKnownOf,
  withActionAdded,
  withActionSet,
  withCustomUi,
  withCustomUiAdded,
  withCustomUiRemoved,
  withCustomUiReplaced,
  withFieldAdded,
  withFieldRemoved,
  withFieldSet,
} from '../composer/customUiEditing';

const card: CustomUi = {
  id: 'card-1',
  kind: 'message',
  name: 'Order',
  tool: 'get_order',
  fields: [
    { label: 'Total', path: 'order.total', format: 'money' },
    { label: 'Status', path: 'order.status' },
  ],
  actions: [{ label: 'Track', send: 'Track order {{order.id}}' }],
};

describe('adding and removing', () => {
  it('gives each new entry an id unique among the agent’s, by its kind', () => {
    const one = withCustomUiAdded([], 'message');
    expect(one.id).toBe('card-1');
    const two = withCustomUiAdded(one.list, 'message');
    expect(two.id).toBe('card-2');
    const button = withCustomUiAdded(two.list, 'button', ['zap', 'rocket']);
    expect(button.id).toBe('button-1');
    expect(button.list).toHaveLength(3);
    expect(button.list[2]).toMatchObject({
      kind: 'button',
      icon: 'zap',
      placement: 'toolbar',
    });
    expect(newCustomUiId('message', [{ ...card, id: 'card-2' }])).toBe(
      'card-1',
    );
  });

  it('starts an indicator in the header, with an icon only among those offered', () => {
    const { list } = withCustomUiAdded([], 'indicator', ['graph']);
    expect(list[0]).toMatchObject({
      kind: 'indicator',
      icon: 'graph',
      placement: 'header',
      format: 'text',
    });
    expect(withCustomUiAdded([], 'indicator').list[0].icon).toBeUndefined();
  });

  it('adds nothing past the most an agent has', () => {
    let list: CustomUi[] = [];
    for (let n = 0; n < CUSTOM_UI_LIMITS.perAgent; n += 1) {
      list = withCustomUiAdded(list, 'button').list;
    }
    const more = withCustomUiAdded(list, 'message');
    expect(more.id).toBeNull();
    expect(more.list).toHaveLength(CUSTOM_UI_LIMITS.perAgent);
  });

  it('removes and replaces by id, the others left in place', () => {
    const list = [card, { ...card, id: 'card-2', name: 'Two' }];
    expect(withCustomUiRemoved(list, 'card-1').map(e => e.id)).toEqual([
      'card-2',
    ]);
    const replaced = withCustomUiReplaced(list, 'card-1', {
      ...card,
      name: 'Renamed',
    });
    expect(replaced.map(e => e.name)).toEqual(['Renamed', 'Two']);
  });

  it('writes the list on the spec, the key gone when it is empty', () => {
    const spec = emptyAgentspec() as AgentSpec;
    const withOne = withCustomUi(spec, [card]);
    expect(customUiOf(withOne)).toEqual([card]);
    const none = withCustomUi(withOne, []);
    expect('customUi' in none).toBe(false);
    expect(customUiOf(none)).toEqual([]);
  });
});

describe('the form and the definition', () => {
  it('reads a card into its form and back, unchanged', () => {
    expect(definitionOf(formOf(card))).toEqual(card);
  });

  it('keeps the keys of the entry’s kind only, an empty optional value unsaid', () => {
    const form = {
      ...formOf({ id: 'button-1', kind: 'button', name: 'Go' }),
      tool: 'get_order',
      path: 'x',
      fields: [{ label: 'a', path: 'b' }],
      send: 'Show my orders',
      icon: '',
      placement: '' as const,
    };
    expect(definitionOf(form)).toEqual({
      id: 'button-1',
      kind: 'button',
      name: 'Go',
      send: 'Show my orders',
    });
    const indicator = definitionOf({
      ...formOf({ id: 'indicator-1', kind: 'indicator', name: 'Left' }),
      tool: 'budget',
      path: 'left',
      format: 'money',
      send: 'ignored',
    });
    expect(indicator).toEqual({
      id: 'indicator-1',
      kind: 'indicator',
      name: 'Left',
      tool: 'budget',
      path: 'left',
      format: 'money',
    });
  });

  it('keeps a row being written, untrimmed: the checks say what is missing', () => {
    let form = withFieldAdded(formOf(card));
    form = withFieldSet(form, 2, { label: 'Due ' });
    const saved = definitionOf(form);
    expect(saved.fields?.[2]).toEqual({
      label: 'Due ',
      path: '',
      format: 'text',
    });
    expect(definitionOf(withFieldRemoved(form, 0)).fields).toHaveLength(2);
  });

  it('adds actions up to three, each a label and the turn it sends', () => {
    let form = formOf({ ...card, actions: [] });
    form = withActionAdded(withActionAdded(withActionAdded(form)));
    expect(withActionAdded(form).actions).toHaveLength(
      CUSTOM_UI_LIMITS.actions,
    );
    form = withActionSet(form, 1, { label: 'Pay', send: 'Pay {{id}}' });
    expect(definitionOf(form).actions?.[1]).toEqual({
      label: 'Pay',
      send: 'Pay {{id}}',
    });
    expect('actions' in definitionOf(formOf({ ...card, actions: [] }))).toBe(
      false,
    );
  });
});

describe('the tools and the sample', () => {
  it('lists the tools the agent names, a pattern left out', () => {
    const spec = {
      ...(emptyAgentspec() as AgentSpec),
      backendTools: ['post_to_x'],
      frontendTools: ['open_panel'],
      codeTools: [
        { name: 'get_order', description: '', parameters: {}, does: [] },
      ],
      mcpServers: [
        {
          server: 'odoo',
          access: 'read',
          as: 'owner',
          only: ['search', 'read_*'],
        },
      ],
    } as AgentSpec;
    expect(toolsKnownOf(spec)).toEqual([
      'get_order',
      'open_panel',
      'post_to_x',
      'search',
    ]);
    expect(toolsKnownOf(null)).toEqual([]);
  });

  it('writes a sample result at each path the entry reads', () => {
    expect(sampleResultOf(card)).toEqual({
      order: { total: 1250.5, status: 'Sample', id: 'Sample' },
    });
    expect(
      sampleResultOf({
        id: 'indicator-1',
        kind: 'indicator',
        name: 'Left',
        path: 'budget.left',
        format: 'percent',
      }),
    ).toEqual({ budget: { left: 0.12 } });
    expect(
      sampleResultOf({ id: 'button-1', kind: 'button', name: 'Go' }),
    ).toEqual({});
  });

  it('reads the sample the builder edits safely: invalid JSON says so', () => {
    expect(readSample('{"a": 1}')).toEqual({ ok: true, value: { a: 1 } });
    expect(readSample('  ')).toEqual({ ok: true, value: undefined });
    const bad = readSample('{"a": ');
    expect(bad.ok).toBe(false);
    expect(!bad.ok && bad.problem).toMatch(/^The example result is not JSON: /);
  });

  it('says each entry in a line', () => {
    expect(customUiDetailOf(card)).toBe('A card under get_order, 2 values');
    expect(
      customUiDetailOf({
        id: 'button-1',
        kind: 'button',
        name: 'Go',
        send: 'Hi',
      }),
    ).toBe('A button: sends “Hi”');
  });
});

describe('where it is built', () => {
  const read = (file: string) =>
    readFileSync(join(__dirname, '..', 'composer', file), 'utf8');

  it('sits in the Canvas’s UI section, drawn by the components a chat draws it with', () => {
    const canvas = read('AgentCanvasEditor.tsx');
    expect(canvas).toMatch(/group\.kind === 'ui'[\s\S]{0,200}<CustomUiSection/);
    const editor = read('CustomUiEditor.tsx');
    expect(editor).toMatch(/from '\.\.\/plugins\/custom-ui'/);
    for (const name of [
      'CustomUiMessageCard',
      'CustomUiButton',
      'CustomUiIndicator',
      'validateCustomUi',
      'CUSTOM_UI_ICONS',
    ]) {
      expect(editor).toContain(name);
    }
    const primer = editor.match(/import \{([^}]*)\} from '@primer\/react';/);
    expect(primer?.[1]).not.toMatch(/\bBox\b/);
    expect(editor).toMatch(/import \{ Box \} from '@datalayer\/primer-addons'/);
  });
});
