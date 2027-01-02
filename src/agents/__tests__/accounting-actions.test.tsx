/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The accounting buttons and the invoice card they lead to: each press is a
 * request the person sends, never a tool called; the settings change the
 * buttons; what is due and late reads in words; how a call to Odoo ended is
 * said in a sentence.
 */

// @vitest-environment jsdom
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import * as React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { buildReactorFromPlugins, configurePlugin } from '@datalayer/reactor';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChatLanguage } from '../../chat/ChatLanguage';
import type { ToolCallRenderContext } from '../../types/chat';
import {
  AgentChatSuggestion,
  AgentPromptPanel,
  type AgentWorkspaceContext,
} from '../core';
import {
  AccountingActions,
  accountingActions,
  accountingActionsPlugin,
  accountingOpeners,
  fillDates,
} from '../plugins/accounting-actions';
import {
  INVOICE_WORDS,
  InvoiceApprovalCard,
  callOutcome,
  followUpsOf,
  readInvoices,
} from '../plugins/invoice-approval';
import { CardChatProvider } from '../toolCards/kit';
import { ToolResultsContext, ToolResultsStore } from '../toolCards/toolResults';

afterEach(() => cleanup());

const LABELS = [
  'Unpaid bills',
  'Overdue bills',
  'Drafts to approve',
  'Unpaid customer invoices',
  'This month',
  'Which company am I in?',
];

const press = async (button: HTMLElement) => {
  await act(async () => {
    fireEvent.click(button);
  });
};

describe('the accounting buttons', () => {
  it('are six, in French or English, each with a request and a line', () => {
    const english = accountingActions(undefined, 'en');
    expect(english.map(action => action.label)).toEqual(LABELS);
    const french = accountingActions(undefined, 'fr-BE');
    expect(french.map(action => action.id)).toEqual(
      english.map(action => action.id),
    );
    expect(french[1].label).toBe('Factures en retard');
    for (const action of [...english, ...french]) {
      expect(action.prompt && action.description && action.group).toBeTruthy();
    }
    // The settings' language wins over the chat's; another reads English.
    expect(accountingActions({ language: 'fr' }, 'en')[0].label).toBe(
      'Factures à payer',
    );
    expect(accountingActions(undefined, 'de')[0].label).toBe('Unpaid bills');
  });

  it('are what the settings say: kept, changed, added, and none without words', () => {
    const actions = accountingActions(
      {
        actions: [
          { id: 'drafts' },
          { id: 'unpaid-bills', label: 'Te betalen' },
          { label: 'Bank', prompt: 'Show the bank', icon: 'nope' as never },
          { id: 'drafts', label: 'Again' },
          { label: 'No request' },
        ],
      },
      'en',
    );
    expect(actions.map(action => action.label)).toEqual([
      'Drafts to approve',
      'Te betalen',
      'Bank',
    ]);
    expect(actions[1].prompt).toContain('unpaid supplier bills');
    expect(actions[2].icon).toBe('question');
  });

  it('name the dates of the person’s day', () => {
    const now = new Date(2028, 1, 9);
    expect(fillDates('{today} {month_start} {month_end} {other}', now)).toBe(
      '2028-02-09 2028-02-01 2028-02-29 {other}',
    );
    for (const opener of accountingOpeners('fr')) {
      expect(opener.message).not.toMatch(/[{}]/);
    }
  });

  it('send their request as the person’s turn in a Chat, none while it answers', async () => {
    const send = vi.fn(() => true);
    const bar = (busy: boolean) => (
      <ChatLanguage language="en">
        <CardChatProvider send={send} busy={busy}>
          <AccountingActions />
        </CardChatProvider>
      </ChatLanguage>
    );
    const view = render(bar(false));
    expect(
      view.getByRole('group', { name: 'Accounting actions' }),
    ).toBeTruthy();
    expect(view.getAllByRole('button').map(each => each.textContent)).toEqual(
      LABELS,
    );
    await press(view.getByRole('button', { name: 'Unpaid bills' }));
    expect(send).toHaveBeenCalledWith(
      expect.stringContaining('unpaid supplier bills'),
    );
    view.rerender(bar(true));
    const waiting = view.getByRole('button', { name: 'Unpaid bills' });
    expect(waiting.getAttribute('aria-disabled')).toBe('true');
    // Still focusable: the keyboard keeps its place while the agent answers.
    expect(waiting.hasAttribute('disabled')).toBe(false);
    await press(waiting);
    expect(send).toHaveBeenCalledTimes(1);
    cleanup();
    // No chat to send in: no buttons that do nothing.
    expect(render(<AccountingActions />).container.textContent).toBe('');
  });

  it('are the openers and a panel over the composer in an Agent workspace', async () => {
    const reactor = buildReactorFromPlugins([
      configurePlugin(accountingActionsPlugin(), {
        actions: [{ id: 'company' }],
      }),
    ]);
    reactor.start();
    await reactor.whenReady();
    const [openers] = reactor.getContributions(AgentChatSuggestion);
    expect(openers.value.suggestionsIn?.('fr').map(each => each.text)).toEqual([
      'Dans quelle société suis-je ?',
    ]);
    const [panel] = reactor.getContributions(AgentPromptPanel);
    expect(panel.value.placement).toBe('above');
    const submit = vi.fn(async () => ({ handled: true }));
    const Panel = panel.value.Component;
    const view = render(
      <ChatLanguage language="en">
        <Panel
          workspace={
            { viewControls: {}, submit } as unknown as AgentWorkspaceContext
          }
        />
      </ChatLanguage>,
    );
    await press(view.getByRole('button'));
    expect(submit).toHaveBeenCalledWith(
      'Which company am I working in? Check it in Odoo.',
    );
  });
});

const BILL = {
  move_type: 'in_invoice',
  state: 'posted',
  payment_state: 'not_paid',
  currency: 'EUR',
};

const UNPAID = {
  shown: 'invoices',
  company: 'Sample Company A',
  as_of: '2026-12-20',
  invoices: [
    {
      ...BILL,
      id: '1',
      number: 'BILL/1',
      partner: 'Sample Supplies',
      total: 50,
      due_date: '2026-12-31',
    },
    {
      ...BILL,
      id: '2',
      number: 'BILL/2',
      partner: 'Sample Services',
      total: 300,
      amount_due: 100,
      payment_state: 'partial',
      due_date: '2026-12-19',
    },
    {
      ...BILL,
      id: '3',
      number: 'BILL/3',
      partner: 'Sample Supplies',
      total: 20,
      due_date: '2026-12-10',
    },
  ],
};

const contextOf = (
  toolName: string,
  result: unknown,
  status: ToolCallRenderContext['status'] = 'complete',
  more: Partial<ToolCallRenderContext> = {},
): ToolCallRenderContext =>
  ({
    toolCallId: 'call-1',
    toolName,
    name: toolName,
    args: {},
    status,
    result,
    defaultUI: <span data-testid="row">the chat's row</span>,
    ...more,
  }) as ToolCallRenderContext;

const draw = (
  context: ToolCallRenderContext,
  {
    language = 'en',
    send = vi.fn(() => true),
    busy = false,
    store = new ToolResultsStore(),
  }: {
    language?: string;
    send?: (message: string) => boolean;
    busy?: boolean;
    store?: ToolResultsStore;
  } = {},
) =>
  render(
    <ToolResultsContext.Provider value={store}>
      <ChatLanguage language={language}>
        <CardChatProvider send={send} busy={busy}>
          <InvoiceApprovalCard context={context} />
        </CardChatProvider>
      </ChatLanguage>
    </ToolResultsContext.Provider>,
  );

describe('the unpaid bills', () => {
  it('put the overdue first, the oldest on top, with what is left and the days in words', () => {
    const view = draw(contextOf('show_invoices', UNPAID));
    expect(
      view.getByRole('region', { name: 'Supplier bills of Sample Company A' }),
    ).toBeTruthy();
    expect(
      [...view.container.querySelectorAll('[data-invoice]')].map(row =>
        row.getAttribute('data-invoice'),
      ),
    ).toEqual(['3', '2', '1']);
    expect(view.getByText('10 days overdue')).toBeTruthy();
    expect(view.getByText('1 day overdue')).toBeTruthy();
    expect(view.getByText('2 overdue')).toBeTruthy();
    expect(view.getByText('of EUR 300.00')).toBeTruthy();
    const due = view.getByText('Still due').parentElement!;
    expect(due.textContent).toContain('EUR 170.00');
    expect(
      view.getByText('of which overdue').parentElement!.textContent,
    ).toContain('EUR 120.00');
    // Read as a table, stacked on a phone or not.
    expect(view.getAllByRole('columnheader')).toHaveLength(5);
    expect(view.getAllByRole('row').length).toBeGreaterThan(3);
  });

  it('say the same in French', () => {
    const view = draw(contextOf('show_invoices', UNPAID), { language: 'fr' });
    expect(view.getByText('10 jours de retard')).toBeTruthy();
    expect(view.getByText('En retard (2)')).toBeTruthy();
    expect(
      view
        .getByText('Reste dû')
        .parentElement!.textContent?.replace(/\s/g, ' '),
    ).toContain('170,00 €');
    expect(
      view.getByRole('button', { name: 'Détails de BILL/3' }),
    ).toBeTruthy();
  });

  it('ask for one invoice, or for what fits them next, as the person’s turn', async () => {
    const send = vi.fn((_: string) => true);
    const view = draw(contextOf('show_invoices', UNPAID), { send });
    await press(view.getByRole('button', { name: 'Details of BILL/2' }));
    expect(send.mock.calls[0][0]).toContain('BILL/2 (Odoo id 2)');
    const next = view.getByRole('group', { name: 'What next?' });
    expect(
      [...next.querySelectorAll('button')].map(each => each.textContent),
    ).toEqual(['Only overdue', 'By supplier', 'Drafts to approve']);
    await press(view.getByRole('button', { name: 'Only overdue' }));
    expect(send.mock.calls[1][0]).toContain('only the overdue bills');
  });

  it('ask nothing while the agent answers, and nothing more under an older list', async () => {
    const send = vi.fn(() => true);
    const busy = draw(contextOf('show_invoices', UNPAID), { send, busy: true });
    await press(busy.getByRole('button', { name: 'Details of BILL/2' }));
    expect(send).not.toHaveBeenCalled();
    cleanup();
    const store = new ToolResultsStore();
    store.record([
      {
        type: 'tool-call',
        toolCallId: 'call-2',
        toolName: 'show_invoices',
        status: 'complete',
      },
    ]);
    const older = draw(contextOf('show_invoices', UNPAID), { store });
    expect(older.queryByRole('group', { name: 'What next?' })).toBeNull();
  });

  it('sum a credit note as less, never late, and say when a total is short', () => {
    const read = readInvoices({
      company: 'A',
      as_of: '2026-12-20',
      invoices: [
        ...UNPAID.invoices,
        {
          ...BILL,
          id: '4',
          total: 30,
          move_type: 'in_refund',
          due_date: '2026-01-01',
        },
        { ...BILL, id: '5', total: 9, payment_state: 'partial' },
      ],
    });
    expect(read.overdue).toBe(2);
    expect(read.dueTotals).toEqual([{ currency: 'EUR', total: 140 }]);
    expect(read.someUnknown).toBe(true);
    expect(read.kind).toBe('supplier');
    // Bills with customer invoices: no one sum of what is paid and received.
    const mixed = {
      ...UNPAID,
      invoices: [
        ...UNPAID.invoices,
        { ...BILL, id: '6', total: 1, move_type: 'out_invoice' },
      ],
    };
    const view = draw(contextOf('show_invoices', mixed));
    expect(view.queryByText('Still due')).toBeNull();
  });

  it('offer what fits: the unpaid bills after an empty answer, never the same list', () => {
    expect(followUpsOf(readInvoices({ company: 'A', invoices: [] }))).toEqual([
      'drafts',
      'unpaid',
    ]);
    const drafts = readInvoices({
      invoices: [{ ...BILL, id: '1', total: 1, state: 'draft' }],
    });
    expect(followUpsOf(drafts)).toEqual(['unpaid']);
  });
});

const POST = 'odoo_accounting_post_invoice';
const POLICY =
  "'odoo_accounting_post_invoice' is not allowed here: your team may only read. An administrator of your team can change this.";

describe('how a call to Odoo ended', () => {
  it('is told apart: data, waiting, refused, failed', () => {
    expect(callOutcome({ invoice_id: 1, state: 'posted' }).end).toBe('data');
    expect(callOutcome([{ partner: 'Not Allowed SA' }]).end).toBe('data');
    expect(callOutcome('[{"partner": "Not allowed SA"}]').end).toBe('data');
    expect(
      callOutcome("'x' is suspended until a resolver decides it.").end,
    ).toBe('waiting');
    expect(callOutcome(`${POLICY}\n\nFix the errors and try again.`)).toEqual({
      end: 'refused',
      reason:
        'This is not allowed here: your team may only read. An administrator of your team can change this.',
    });
    expect(callOutcome({ error: { message: POLICY } }).end).toBe('refused');
    expect(callOutcome('HTTP 500: Traceback {…}').end).toBe('failed');
    // A person said no: told apart from what a policy refuses.
    expect(
      callOutcome(
        `A person refused the call of \`${POST}\`, so it did not run: not this one`,
      ),
    ).toEqual({ end: 'declined', reason: 'not this one' });
    // A refusal that is a dump is said without it.
    expect(callOutcome('not allowed {"code": -32003}').reason).toBe('');
  });

  it('reads every sentence the runtime refuses a call with, and what it was told', () => {
    // The sentences the runtime's own test says it emits.
    const said: Record<string, { sentence: string; end: string }> = JSON.parse(
      readFileSync(
        resolve(
          __dirname,
          '../../../agent_runtimes/tests/fixtures/refusal_sentences.json',
        ),
        'utf-8',
      ),
    );
    const read = Object.entries(said).map(([why, one]) => [
      why,
      callOutcome(one.sentence).end,
    ]);
    expect(Object.fromEntries(read)).toEqual(
      Object.fromEntries(
        Object.entries(said).map(([why, one]) => [why, one.end]),
      ),
    );
    expect(callOutcome(said['a person, with a note'].sentence).reason).toBe(
      'not this one',
    );
    expect(callOutcome(said['a policy'].sentence).reason).toBe(
      'outside office hours',
    );
  });

  it('reads a call declined in a conversation kept from before', () => {
    expect(
      callOutcome(
        `Tool '${POST}' was rejected by human reviewer: not this one`,
      ),
    ).toEqual({ end: 'declined', reason: 'not this one' });
  });

  it('says a refusal in plain words, for a post and for a reading', () => {
    const post = draw(contextOf(POST, POLICY));
    const said = post.getByRole('status').textContent ?? '';
    expect(said).toContain(INVOICE_WORDS.en.post.refused);
    expect(said).toContain('your team may only read');
    expect(said).not.toContain('odoo_');
    cleanup();
    const list = draw(
      contextOf('odoo_accounting_list_invoices', undefined, 'error', {
        error: POLICY,
      }),
    );
    expect(list.getByRole('status').textContent).toContain(
      INVOICE_WORDS.en.refused,
    );
    cleanup();
    const failed = draw(
      contextOf('odoo_accounting_list_invoices', undefined, 'error', {
        error: 'HTTP 500: Traceback',
      }),
    );
    expect(failed.getByRole('status').textContent).toBe(
      INVOICE_WORDS.en.failed,
    );
    cleanup();
    // What a reading answered keeps the chat's own row.
    const read = draw(contextOf('odoo_accounting_list_invoices', []));
    expect(read.getByTestId('row')).toBeTruthy();
  });

  it('keeps the chat’s Approve and Deny while a post waits, and says nothing is posted', () => {
    const held = draw(
      contextOf(POST, { pending_approval: true }, 'inProgress'),
    );
    expect(held.getByRole('status').textContent).toContain(
      INVOICE_WORDS.en.post.waiting,
    );
    expect(held.getByTestId('row')).toBeTruthy();
    cleanup();
    const running = draw(contextOf(POST, undefined, 'executing'));
    expect(running.getByRole('status').getAttribute('aria-busy')).toBe('true');
  });

  it('names the invoice posted, and marks its row; a refused one may be approved again', () => {
    const list = {
      ...UNPAID,
      invoices: [{ ...UNPAID.invoices[0], state: 'draft' }],
    };
    const storeWith = (result: unknown) => {
      const store = new ToolResultsStore();
      store.record([
        {
          type: 'tool-call',
          toolCallId: 'call-1',
          toolName: 'show_invoices',
          result: list,
          status: 'complete',
        },
        {
          type: 'tool-call',
          toolCallId: 'call-2',
          toolName: POST,
          args: { invoice_id: 1 },
          result,
          status: 'complete',
        },
      ]);
      return store;
    };
    const done = { invoice_id: 1, state: 'posted' };
    const posted = draw(
      contextOf(POST, done, 'complete', { args: { invoice_id: 1 } }),
      { store: storeWith(done) },
    );
    expect(posted.getByRole('status').textContent).toBe(
      'BILL/1 · Sample Supplies is posted in Odoo.',
    );
    cleanup();
    const row = draw(contextOf('show_invoices', list), {
      store: storeWith(done),
    });
    expect(row.getByText('Posted')).toBeTruthy();
    expect(row.queryByRole('button', { name: /^Approve/ })).toBeNull();
    cleanup();
    const again = draw(contextOf('show_invoices', list), {
      store: storeWith(POLICY),
    });
    expect(again.getByText('Refused')).toBeTruthy();
    expect(again.getByRole('button', { name: 'Approve BILL/1' })).toBeTruthy();
  });
});
