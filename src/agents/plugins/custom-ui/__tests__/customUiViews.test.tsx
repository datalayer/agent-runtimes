/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The three kinds of custom UI drawn from a definition and a sample result:
 * the card's fields and actions, the button, the indicator; every value as
 * text, every click one turn in the person's name; and the plugins mounted
 * for an agent whose spec defines them.
 */

// @vitest-environment jsdom
import * as React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CardChatProvider } from '../../../toolCards/kit';
import {
  ToolResultsContext,
  ToolResultsStore,
} from '../../../toolCards/toolResults';
import {
  CustomUiButton,
  CustomUiIndicator,
  CustomUiMessageCard,
  customUiPluginsFor,
  type CustomUi,
} from '..';

afterEach(cleanup);

const press = async (button: HTMLElement) => {
  await act(async () => {
    fireEvent.click(button);
  });
};

const card: CustomUi = {
  id: 'invoice-card',
  kind: 'message',
  name: 'Invoice',
  tool: 'get_invoice',
  fields: [
    { label: 'Number', path: 'invoice.number' },
    { label: 'Amount', path: 'invoice.amount', format: 'money' },
    { label: 'Due', path: 'invoice.due', format: 'date' },
    { label: 'Note', path: 'invoice.note' },
  ],
  actions: [
    { label: 'Approve', send: 'Approve invoice {{invoice.number}}' },
    { label: 'Hold', send: 'Hold invoice {{invoice.number}}' },
  ],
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
const sample = {
  invoice: {
    number: 'INV/7',
    amount: 1234.5,
    due: '2026-12-31',
    note: '<img src=x onerror=alert(1)><script>alert(2)</script>',
  },
};

describe('CustomUiMessageCard', () => {
  it('shows its fields, formatted, every value as text', () => {
    const view = render(
      <CustomUiMessageCard definition={card} result={sample} />,
    );
    expect(view.getByRole('region', { name: 'Invoice' })).toBeTruthy();
    const terms = [...view.container.querySelectorAll('dt')].map(
      term => term.textContent,
    );
    const values = [...view.container.querySelectorAll('dd')].map(
      value => value.textContent,
    );
    expect(terms).toEqual(['Number', 'Amount', 'Due', 'Note']);
    expect(values).toEqual([
      'INV/7',
      '1,234.50',
      'Dec 31, 2026',
      sample.invoice.note,
    ]);
    expect(view.container.querySelector('img')).toBeNull();
    expect(view.container.querySelector('script')).toBeNull();
    expect(view.container.querySelector('a')).toBeNull();
  });

  it('sends the filled turn of an action once, in the person’s name', async () => {
    const onSend = vi.fn((_: string) => true);
    const view = render(
      <CustomUiMessageCard definition={card} result={sample} onSend={onSend} />,
    );
    await press(view.getByRole('button', { name: 'Approve' }));
    expect(onSend.mock.calls).toEqual([['Approve invoice INV/7']]);
    expect(view.getByText('Sent as your turn')).toBeTruthy();
    // Once sent, the card takes no other press.
    await press(view.getByRole('button', { name: 'Hold' }));
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it('fills a turn with a value holding HTML as plain text', async () => {
    const onSend = vi.fn((_: string) => true);
    const view = render(
      <CustomUiMessageCard
        definition={{
          ...card,
          actions: [{ label: 'Ask', send: 'About {{invoice.note}}' }],
        }}
        result={sample}
        onSend={onSend}
      />,
    );
    await press(view.getByRole('button', { name: 'Ask' }));
    expect(onSend.mock.calls[0][0]).toBe(
      'About \\<img src=x onerror=alert(1)\\>\\<script\\>alert(2)\\</script\\>',
    );
  });

  it('takes the chat’s send, none while the agent answers, and a dash for nothing', async () => {
    const send = vi.fn((_: string) => true);
    const view = render(
      <CardChatProvider send={send} busy>
        <CustomUiMessageCard definition={card} result={{}} />
      </CardChatProvider>,
    );
    expect(
      [...view.container.querySelectorAll('dd')].map(dd => dd.textContent),
    ).toEqual(['—', '—', '—', '—']);
    const approve = view.getByRole('button', { name: 'Approve' });
    expect(approve.getAttribute('aria-disabled')).toBe('true');
    await press(approve);
    expect(send).not.toHaveBeenCalled();
  });
});

describe('CustomUiButton', () => {
  it('sends its turn in the person’s name, none without a chat', async () => {
    const onSend = vi.fn((_: string) => true);
    const view = render(<CustomUiButton definition={button} onSend={onSend} />);
    const pressed = view.getByRole('button', { name: 'Open invoices' });
    expect(pressed.querySelector('svg')).toBeTruthy();
    await press(pressed);
    expect(onSend.mock.calls).toEqual([['Show me the open invoices.']]);
    cleanup();
    const alone = render(<CustomUiButton definition={button} />);
    const idle = alone.getByRole('button', { name: 'Open invoices' });
    expect(idle.getAttribute('aria-disabled')).toBe('true');
  });
});

describe('CustomUiIndicator', () => {
  it('shows its value, formatted, and nothing before a result', () => {
    expect(
      render(<CustomUiIndicator definition={indicator} />).container
        .textContent,
    ).toBe('');
    cleanup();
    expect(
      render(<CustomUiIndicator definition={indicator} result={{}} />).container
        .textContent,
    ).toBe('');
    cleanup();
    const view = render(
      <CustomUiIndicator definition={indicator} result={{ total: 99.5 }} />,
    );
    expect(view.container.textContent).toBe('Due: 99.50');
    expect(view.container.querySelector('svg')).toBeTruthy();
  });
});

describe('customUiPluginsFor', () => {
  it('makes one plugin each, under a name apart from the catalogue’s', () => {
    const plugins = customUiPluginsFor([card, button, indicator]) as Array<{
      name: string;
    }>;
    expect(plugins.map(plugin => plugin.name)).toEqual([
      '@datalayer/agent-plugin-custom-ui-invoice-card',
      '@datalayer/agent-plugin-custom-ui-open-invoices',
      '@datalayer/agent-plugin-custom-ui-total-due',
    ]);
    expect(customUiPluginsFor(undefined)).toEqual([]);
  });

  it('refuses a list the rules refuse, saying why', () => {
    expect(() => customUiPluginsFor([{ ...button, send: 'Go {{x}}' }])).toThrow(
      "The custom UI 'open-invoices' is a button: its turn is filled from nothing, and says no {{path}}.",
    );
  });

  it('shows an indicator from the latest result of its tool', () => {
    const store = new ToolResultsStore();
    const plugin = customUiPluginsFor([indicator])[0] as unknown as {
      build: () => {
        components: Array<{ Component: React.ComponentType }>;
      };
    };
    const [{ Component }] = plugin.build().components;
    const view = render(
      <ToolResultsContext.Provider value={store}>
        <Component />
      </ToolResultsContext.Provider>,
    );
    expect(view.container.textContent).toBe('');
    act(() => {
      store.record([
        {
          type: 'tool-call',
          toolCallId: 'a',
          toolName: 'books_list_invoices',
          args: {},
          result: { total: 10 },
          status: 'complete',
        },
        {
          type: 'tool-call',
          toolCallId: 'b',
          toolName: 'list_invoices',
          args: {},
          result: JSON.stringify({ total: 12.25 }),
          status: 'complete',
        },
      ]);
    });
    expect(view.container.textContent).toBe('Due: 12.25');
  });
});
