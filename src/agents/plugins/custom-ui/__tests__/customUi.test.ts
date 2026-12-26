/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The custom UIs a builder defines in the Studio: each refusal of the rules,
 * in a sentence naming the definition; a value read at a dotted path of a
 * result, shown in its format; a turn filled with plain text only; the spec
 * reading and writing `custom_ui`.
 */

import { describe, expect, it } from 'vitest';
import { dumpAgentspec, parseAgentspec } from '../../../agents/agentspec';
import {
  CUSTOM_UI_ICONS,
  checkedCustomUi,
  customUiPlacementOf,
  fillCustomUiTurn,
  formatCustomUiValue,
  isCustomUiPath,
  plainTurnText,
  readCustomUiPath,
  validateCustomUi,
  type CustomUi,
} from '../customUi';

const card: CustomUi = {
  id: 'invoice-card',
  kind: 'message',
  name: 'Invoice',
  tool: 'get_invoice',
  fields: [
    { label: 'Number', path: 'invoice.number' },
    { label: 'Amount', path: 'invoice.amount', format: 'money' },
  ],
  actions: [{ label: 'Approve', send: 'Approve invoice {{invoice.number}}' }],
};
const button: CustomUi = {
  id: 'open-invoices',
  kind: 'button',
  name: 'Open invoices',
  icon: 'file',
  send: 'Show me the open invoices.',
};
const indicator: CustomUi = {
  id: 'total-due',
  kind: 'indicator',
  name: 'Due',
  tool: 'list_invoices',
  path: 'total',
  format: 'money',
  icon: 'credit-card',
};

/** The problems of one definition changed by `change`. */
const problemsOf = (
  base: CustomUi,
  change: Record<string, unknown>,
): string[] => validateCustomUi([{ ...base, ...change }]);

describe('validateCustomUi', () => {
  it('finds nothing wrong with a card, a button and an indicator', () => {
    expect(validateCustomUi([card, button, indicator])).toEqual([]);
    expect(validateCustomUi(undefined)).toEqual([]);
    expect(validateCustomUi([])).toEqual([]);
    expect(checkedCustomUi([card])).toEqual([card]);
  });

  it('refuses what is not a list, and more than 12', () => {
    expect(validateCustomUi({})).toEqual([
      '`custom_ui` lists custom UIs: it is not a list.',
    ]);
    const many = Array.from({ length: 13 }, (_, index) => ({
      ...button,
      id: `button-${index}`,
    }));
    expect(validateCustomUi(many)).toEqual([
      'An agent has at most 12 custom UIs: this one has 13.',
    ]);
    expect(validateCustomUi(['open-invoices'])).toEqual([
      'The custom UI #1 is not a definition: "open-invoices".',
    ]);
  });

  it('refuses a bad id and a repeated one', () => {
    for (const id of ['Invoice', '1card', 'a', 'a_b', 'x'.repeat(49), '']) {
      expect(problemsOf(button, { id })[0]).toMatch(/has no valid id/);
    }
    expect(problemsOf(button, { id: 'Bad Id' })[0]).toBe(
      "The custom UI 'Bad Id' has no valid id: lower-case letters, digits and hyphens, a letter first, 2 to 48 characters.",
    );
    expect(validateCustomUi([button, button])).toEqual([
      "The custom UI 'open-invoices' is defined twice.",
    ]);
  });

  it('refuses an unknown kind, and a key its kind does not take', () => {
    expect(problemsOf(button, { kind: 'script' })).toEqual([
      'The custom UI \'open-invoices\' is of no kind: message, button or indicator, not "script".',
    ]);
    expect(problemsOf(button, { onClick: 'alert(1)' })).toEqual([
      "The custom UI 'open-invoices' says `onClick`, which a button does not take: id, kind, name, icon, send, placement.",
    ]);
    expect(problemsOf(button, { tool: 'list_invoices' })[0]).toMatch(
      /says `tool`, which a button does not take/,
    );
    expect(problemsOf(card, { send: 'Hi' })[0]).toMatch(
      /says `send`, which a message does not take/,
    );
    expect(
      problemsOf(card, {
        fields: [{ label: 'A', path: 'a', href: 'x' }],
      }),
    ).toEqual([
      "The custom UI 'invoice-card''s field #1 says `href`, which a field does not take: label, path, format.",
    ]);
    expect(
      problemsOf(card, { actions: [{ label: 'A', send: 'Go', tool: 'x' }] }),
    ).toEqual([
      "The custom UI 'invoice-card''s action #1 says `tool`, which an action does not take: label, send.",
    ]);
  });

  it('refuses a name or a label empty, too long, or holding HTML, a link or an address', () => {
    expect(problemsOf(button, { name: ' ' })).toEqual([
      "The custom UI 'open-invoices' has no name.",
    ]);
    expect(problemsOf(button, { name: 'x'.repeat(61) })).toEqual([
      "The custom UI 'open-invoices''s name is 61 characters long: at most 60.",
    ]);
    expect(problemsOf(button, { name: '<b>Open</b>' })).toEqual([
      "The custom UI 'open-invoices''s name holds HTML: plain words only.",
    ]);
    expect(problemsOf(button, { name: '[Open](https://x.io)' })).toEqual([
      "The custom UI 'open-invoices''s name holds a Markdown link: plain words only.",
    ]);
    expect(problemsOf(button, { name: 'See www.evil.io' })).toEqual([
      "The custom UI 'open-invoices''s name holds an address: plain words only.",
    ]);
    expect(problemsOf(button, { name: 'javascript:alert(1)' })).toEqual([
      "The custom UI 'open-invoices''s name holds an address: plain words only.",
    ]);
    expect(
      problemsOf(card, { fields: [{ label: '', path: 'total' }] }),
    ).toEqual(["The custom UI 'invoice-card''s field #1 has no label."]);
  });

  it('refuses a card or an indicator without a tool', () => {
    expect(problemsOf(card, { tool: undefined })).toEqual([
      "The custom UI 'invoice-card' names no tool whose result it reads: a tool's name, as the agent calls it.",
    ]);
    expect(problemsOf(indicator, { tool: 'list invoices' })[0]).toMatch(
      /names no tool/,
    );
  });

  it('refuses two cards for one tool', () => {
    expect(validateCustomUi([card, { ...card, id: 'other-card' }])).toEqual([
      "The custom UI 'other-card' draws the result of get_invoice, which the custom UI 'invoice-card' draws already: one message card per tool.",
    ]);
  });

  it('refuses a path that is not a dotted one', () => {
    for (const path of [
      '',
      'a..b',
      'items[0]',
      'a.__proto__',
      'constructor',
      'total + 1',
      '01',
    ]) {
      expect(isCustomUiPath(path)).toBe(false);
    }
    expect(isCustomUiPath('items.0.name')).toBe(true);
    expect(problemsOf(indicator, { path: undefined })).toEqual([
      "The custom UI 'total-due' names no valid path to the value it shows: a dotted path into the result, such as total, invoice.amount or items.0.name.",
    ]);
    expect(
      problemsOf(card, { fields: [{ label: 'A', path: 'a.prototype' }] }),
    ).toEqual([
      "The custom UI 'invoice-card''s field #1 names no valid path: a dotted path into the result, such as total, invoice.amount or items.0.name.",
    ]);
  });

  it('refuses a button without a turn, with a {{path}}, or holding an address', () => {
    expect(problemsOf(button, { send: undefined })).toEqual([
      "The custom UI 'open-invoices' sends no turn.",
    ]);
    expect(problemsOf(button, { send: 'Approve {{invoice.number}}' })).toEqual([
      "The custom UI 'open-invoices' is a button: its turn is filled from nothing, and says no {{path}}.",
    ]);
    expect(problemsOf(button, { send: 'x'.repeat(2001) })).toEqual([
      "The custom UI 'open-invoices''s turn is 2001 characters long: at most 2000.",
    ]);
    expect(problemsOf(button, { send: 'Open https://evil.io now' })).toEqual([
      "The custom UI 'open-invoices''s turn holds an address: plain words only.",
    ]);
  });

  it('refuses an action whose turn fills what is not a path', () => {
    expect(
      problemsOf(card, {
        actions: [{ label: 'Go', send: 'Go {{ total * 2 }}' }],
      }),
    ).toEqual([
      "The custom UI 'invoice-card''s action #1's turn fills {{total * 2}}, which is not a dotted path into the result.",
    ]);
    expect(
      problemsOf(card, { actions: [{ label: 'Go', send: 'Go {{total' }] }),
    ).toEqual([
      "The custom UI 'invoice-card''s action #1's turn has a {{ or a }} that opens or closes no {{path}}.",
    ]);
  });

  it('refuses an icon off the list, a format or a placement that is not one', () => {
    expect(problemsOf(button, { icon: 'skull' })).toEqual([
      `The custom UI 'open-invoices' shows the icon "skull", which is not one of ${CUSTOM_UI_ICONS.join(', ')}.`,
    ]);
    expect(problemsOf(indicator, { format: 'html' })).toEqual([
      'The custom UI \'total-due\' shows a value as "html": as text, number, money, percent, date.',
    ]);
    expect(problemsOf(button, { placement: 'banner' })).toEqual([
      "The custom UI 'open-invoices' goes in the chat's header, toolbar or footer, not \"banner\".",
    ]);
  });

  it('refuses more than 12 fields and 3 actions', () => {
    const fields = Array.from({ length: 13 }, (_, index) => ({
      label: `F${index}`,
      path: `f${index}`,
    }));
    const actions = Array.from({ length: 4 }, (_, index) => ({
      label: `A${index}`,
      send: `Do ${index}`,
    }));
    expect(problemsOf(card, { fields, actions })).toEqual([
      "The custom UI 'invoice-card' shows 13 fields: at most 12.",
      "The custom UI 'invoice-card' offers 4 actions: at most 3.",
    ]);
  });

  it('refuses a list with one problem whole', () => {
    expect(() => checkedCustomUi([button, { ...button, id: 'X' }])).toThrow(
      "The custom UI 'X' has no valid id",
    );
  });
});

describe('reading a result', () => {
  const result = {
    total: 1234.5,
    invoice: { number: 'INV/7', amount: '99.9' },
    items: [{ name: 'Paper' }, { name: 'Ink' }],
  };

  it('reads a key, a nested key and an index', () => {
    expect(readCustomUiPath(result, 'total')).toBe(1234.5);
    expect(readCustomUiPath(result, 'invoice.number')).toBe('INV/7');
    expect(readCustomUiPath(result, 'items.1.name')).toBe('Ink');
  });

  it('reads a result said as JSON, and nothing where nothing is', () => {
    expect(readCustomUiPath(JSON.stringify(result), 'items.0.name')).toBe(
      'Paper',
    );
    expect(readCustomUiPath(result, 'items.5.name')).toBeUndefined();
    expect(readCustomUiPath(result, 'invoice.missing')).toBeUndefined();
    expect(readCustomUiPath(result, 'items.name')).toBeUndefined();
    expect(readCustomUiPath(undefined, 'total')).toBeUndefined();
  });

  it('never reads an object’s machinery', () => {
    expect(readCustomUiPath(result, 'constructor')).toBeUndefined();
    expect(readCustomUiPath(result, 'invoice.__proto__')).toBeUndefined();
    expect(readCustomUiPath(result, 'toString')).toBeUndefined();
  });
});

describe('formatCustomUiValue', () => {
  it('shows each format as text', () => {
    expect(formatCustomUiValue('Paper')).toBe('Paper');
    expect(formatCustomUiValue(true)).toBe('yes');
    expect(formatCustomUiValue(1234.567, 'number')).toBe('1,234.57');
    expect(formatCustomUiValue('1234.5', 'money')).toBe('1,234.50');
    expect(formatCustomUiValue(12.5, 'percent')).toBe('12.5%');
    expect(formatCustomUiValue('2026-12-21', 'date')).toBe('Dec 21, 2026');
    expect(formatCustomUiValue('2026-12-21T23:30:00Z', 'date')).toBe(
      'Dec 21, 2026',
    );
  });

  it('shows words where a number or a date was expected, and nothing for an object', () => {
    expect(formatCustomUiValue('n/a', 'money')).toBe('n/a');
    expect(formatCustomUiValue('soon', 'date')).toBe('soon');
    expect(formatCustomUiValue({ a: 1 })).toBe('');
    expect(formatCustomUiValue([1, 2], 'number')).toBe('');
    expect(formatCustomUiValue(undefined, 'money')).toBe('');
  });
});

describe('filling a turn', () => {
  it('fills each {{path}} from the result, nothing where nothing is', () => {
    expect(
      fillCustomUiTurn('Approve {{ invoice.number }} for {{total}}{{none}}.', {
        invoice: { number: 'INV/7' },
        total: 12,
      }),
    ).toBe('Approve INV/7 for 12.');
  });

  it('fills a value with HTML, a link or an address as plain text', () => {
    const turn = fillCustomUiTurn('Approve {{name}}', {
      name: '<script>alert(1)</script> [x](https://evil.io) www.evil.io `rm`',
    });
    expect(turn).toBe(
      'Approve \\<script\\>alert(1)\\</script\\> \\[x\\](https\\://evil.io) www\\.evil.io \\`rm\\`',
    );
    expect(turn).not.toMatch(/(^|[^\\])</);
  });

  it('fills a value on one line, at most 200 characters, never an object', () => {
    expect(plainTurnText('a\n\nb\tc')).toBe('a b c');
    expect(plainTurnText('x'.repeat(300))).toHaveLength(200);
    expect(fillCustomUiTurn('Is {{a}}', { a: { b: 1 } })).toBe('Is ');
  });
});

describe('placement', () => {
  it('is the toolbar for a button and the header for an indicator, unless said', () => {
    expect(customUiPlacementOf(button)).toBe('toolbar');
    expect(customUiPlacementOf(indicator)).toBe('header');
    expect(customUiPlacementOf({ ...button, placement: 'footer' })).toBe(
      'footer',
    );
  });
});

describe('the spec', () => {
  const document = {
    schema: 'agent/v1',
    id: 'books',
    name: 'Books',
    custom_ui: [card, button, indicator],
  };

  it('reads `custom_ui` and writes it back as said', () => {
    const { app, problems } = parseAgentspec(document);
    expect(problems).toEqual([]);
    expect(app.customUi).toEqual([card, button, indicator]);
    expect(dumpAgentspec(app).custom_ui).toEqual([card, button, indicator]);
  });

  it('says what is wrong with one, and writes none when it has none', () => {
    const { problems } = parseAgentspec({
      ...document,
      custom_ui: [{ ...button, send: 'Go {{x}}' }],
    });
    expect(problems).toContain(
      "The custom UI 'open-invoices' is a button: its turn is filled from nothing, and says no {{path}}.",
    );
    const { app } = parseAgentspec({ ...document, custom_ui: undefined });
    expect(app.customUi).toBeUndefined();
    expect('custom_ui' in dumpAgentspec(app)).toBe(false);
  });
});
