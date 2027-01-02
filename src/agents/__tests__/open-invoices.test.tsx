/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * *Open invoices* in the chat's title bar, and the list that answers it: the
 * button sends one request as the person's turn and waits while the agent
 * answers; the list is read from rows as Odoo gives them; Approve asks the
 * agent to post one invoice, once, and its row says what came of it.
 */

// @vitest-environment jsdom
import * as React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { uiChromeHeaderItems } from '../../chat/header/uiChromeItems';
import { ChatLanguage } from '../../chat/ChatLanguage';
import { agentRuntimeStore } from '../../stores/agentRuntimeStore';
import type { ToolCallRenderContext } from '../../types/chat';
import { agentUiChoicesOf, agentUiPluginsFor } from '../agentUiPlugins';
import { AgentSlots, type AgentWorkspaceContext } from '../core';
import { headerSlotItems } from '../plugins/chat/headerSlotItems';
import { InvoiceApprovalCard } from '../plugins/invoice-approval';
import { OPEN_INVOICES_WORDS } from '../plugins/open-invoices';
import { CardChatProvider } from '../toolCards/kit';
import { ToolResultsContext, ToolResultsStore } from '../toolCards/toolResults';

afterEach(() => {
  cleanup();
  agentRuntimeStore.setState({ approvals: [] });
});

const press = async (button: HTMLElement) => {
  await act(async () => {
    fireEvent.click(button);
  });
};

describe('the button in the title bar', () => {
  const [item] = uiChromeHeaderItems(['open-invoices']);
  const bar = (
    send: (text: string) => boolean,
    busy: boolean,
    language = 'en',
  ) => (
    <ChatLanguage language={language}>
      <CardChatProvider send={send} busy={busy}>
        {item.render?.()}
      </CardChatProvider>
    </ChatLanguage>
  );

  it('sends its request as the person’s turn, and none while the agent answers', async () => {
    const send = vi.fn((_: string) => true);
    const view = render(bar(send, false));
    const button = view.getByRole('button', { name: 'Open invoices' });
    expect(button.querySelector('svg')).toBeTruthy();
    expect(view.getByText(OPEN_INVOICES_WORDS.en.tooltip)).toBeTruthy();
    await press(button);
    expect(send.mock.calls).toEqual([[OPEN_INVOICES_WORDS.en.prompt]]);
    view.rerender(bar(send, true));
    const waiting = view.getByRole('button', { name: 'Open invoices' });
    expect(waiting.getAttribute('aria-disabled')).toBe('true');
    await press(waiting);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it('speaks French, and is not there where no chat takes a turn', async () => {
    const send = vi.fn((_: string) => true);
    const view = render(bar(send, false, 'fr'));
    await press(view.getByRole('button', { name: 'Factures ouvertes' }));
    expect(send.mock.calls[0][0]).toContain('factures ouvertes de ma société');
    cleanup();
    expect(render(<>{item.render?.()}</>).container.textContent).toBe('');
  });

  it('stays on a narrow bar, in a Chat and in an Agent workspace', async () => {
    expect(item.pinned).toBe(true);
    // Another header UI still leaves for the "…" menu first.
    const [chip] = uiChromeHeaderItems(['odoo-context']);
    expect([chip.pinned, chip.priority]).toEqual([undefined, -1]);
    const { registrationOf } = await import('./fixtures/uiPluginRegistrations');
    const registration = await registrationOf(() =>
      agentUiPluginsFor(['open-invoices']),
    );
    expect(registration.slots).toEqual([AgentSlots.chatHeaderAction]);
    const [placed] = headerSlotItems(
      [
        {
          slot: AgentSlots.chatHeaderAction,
          id: 'open-invoices',
          Component: () => null,
        },
      ] as never,
      {} as AgentWorkspaceContext,
      'action',
    );
    expect(placed.pinned).toBe(true);
  });

  it('comes with the Bills Reviewer and the shared accounting agent, the invoices as messages', () => {
    for (const id of ['bills-reviewer', 'shared-accounting']) {
      const placed = new Map(
        agentUiChoicesOf(id).map(each => [each.plugin, each.placement]),
      );
      expect(placed.get('open-invoices'), id).toBe('header');
      expect(placed.get('odoo-context'), id).toBe('header');
      expect(placed.get('invoice-approval'), id).toBe('message');
    }
  });
});

// Rows as odoo_accounting_list_invoices answers them.
const ROWS = [
  {
    id: 41,
    name: '/',
    move_type: 'in_invoice',
    partner_id: [7, 'Sample Supplies'],
    invoice_date: false,
    invoice_date_due: '2026-12-31',
    currency_id: [1, 'EUR'],
    amount_untaxed: 100,
    amount_tax: 21,
    amount_total: 121,
    amount_residual: 121,
    state: 'draft',
    payment_state: 'not_paid',
  },
  {
    id: 42,
    name: 'BILL/2026/12/0042',
    move_type: 'in_invoice',
    partner_id: [8, 'Sample Services'],
    invoice_date: '2026-11-18',
    invoice_date_due: '2026-12-18',
    currency_id: [1, 'EUR'],
    amount_untaxed: 200,
    amount_tax: 42,
    amount_total: 242,
    amount_residual: 42,
    state: 'posted',
    payment_state: 'partial',
  },
];
const LIST = {
  shown: 'invoices',
  company: 'Sample Company A',
  as_of: '2026-12-20',
  invoices: ROWS,
};
const POST = 'odoo_accounting_post_invoice';

const list = (
  store: ToolResultsStore,
  send: (text: string) => boolean = () => true,
  result: unknown = LIST,
) => (
  <ToolResultsContext.Provider value={store}>
    <ChatLanguage language="en">
      <CardChatProvider send={send} busy={false}>
        <InvoiceApprovalCard
          context={
            {
              toolCallId: 'list-1',
              toolName: 'show_invoices',
              name: 'show_invoices',
              args: {},
              status: 'complete',
              result,
              defaultUI: null,
            } as unknown as ToolCallRenderContext
          }
        />
      </CardChatProvider>
    </ChatLanguage>
  </ToolResultsContext.Provider>
);

const posted = (id: string, more: Record<string, unknown>) => ({
  type: 'tool-call',
  toolCallId: id,
  toolName: POST,
  args: { invoice_id: 41 },
  status: 'complete',
  ...more,
});

const approveButtons = (view: ReturnType<typeof render>) =>
  view.queryAllByRole('button', { name: /^Approve/ });

describe('the open invoices', () => {
  it('are read from Odoo’s own rows, Approve on the draft alone', () => {
    const view = render(list(new ToolResultsStore()));
    expect(view.getByText('Sample Supplies')).toBeTruthy();
    expect(view.getByText(/^Draft 41/)).toBeTruthy();
    expect(view.getByText(/BILL\/2026\/12\/0042 · 18 Nov 2026/)).toBeTruthy();
    expect(view.getByText('18 Dec 2026')).toBeTruthy();
    expect(view.getByText('2 days overdue')).toBeTruthy();
    expect(view.getByText('of EUR 242.00')).toBeTruthy();
    expect(view.getByText('Partly paid')).toBeTruthy();
    expect(
      approveButtons(view).map(each => each.getAttribute('aria-label')),
    ).toEqual(['Approve Draft 41']);
  });

  it('ask for the post of that one invoice, once however often it is pressed', async () => {
    const send = vi.fn((_: string) => true);
    const view = render(list(new ToolResultsStore(), send));
    const [approve] = approveButtons(view);
    await act(async () => {
      fireEvent.click(approve);
      fireEvent.click(approve);
    });
    expect(send).toHaveBeenCalledTimes(1);
    const [turn] = send.mock.calls[0];
    expect(turn).toContain('41');
    expect(turn).toContain('Sample Supplies');
    expect(turn).toContain(POST);
    expect(turn).not.toContain('42');
    expect(approveButtons(view)).toHaveLength(0);
    expect(view.getByText('Sent to the agent')).toBeTruthy();
  });

  it('say what came of it: waiting, declined with the reason, then posted', async () => {
    const store = new ToolResultsStore();
    const view = render(list(store));
    await press(approveButtons(view)[0]);
    act(() =>
      agentRuntimeStore.setState({
        approvals: [
          {
            id: 'a1',
            tool_name: POST,
            tool_args: { invoice_id: 41 },
            status: 'pending',
          },
        ],
      }),
    );
    expect(view.getByText('Waiting for confirmation')).toBeTruthy();
    expect(approveButtons(view)).toHaveLength(0);
    act(() => {
      agentRuntimeStore.setState({ approvals: [] });
      store.record([
        posted('p1', {
          status: 'error',
          error: `A person refused the call of \`${POST}\`, so it did not run: wrong supplier`,
        }),
      ]);
    });
    expect(view.getByText('Declined')).toBeTruthy();
    expect(view.getByText('wrong supplier')).toBeTruthy();
    // Approved again: the old answer is not this one's.
    await press(approveButtons(view)[0]);
    expect(view.getByText('Sent to the agent')).toBeTruthy();
    expect(approveButtons(view)).toHaveLength(0);
    act(() =>
      store.record([
        posted('p2', { result: { invoice_id: 41, state: 'posted' } }),
      ]),
    );
    expect(view.getByText('Posted')).toBeTruthy();
    expect(approveButtons(view)).toHaveLength(0);
  });

  it('name no company the result does not name', async () => {
    const send = vi.fn((_: string) => true);
    const view = render(
      list(new ToolResultsStore(), send, { ...LIST, company: '' }),
    );
    expect(view.container.querySelector('[data-invoice-company]')).toBeNull();
    await press(approveButtons(view)[0]);
    expect(send.mock.calls[0][0]).not.toMatch(/company/i);
  });
});

describe('the calls a conversation ended', () => {
  it('keep a failed call apart from the answers, and take the answer of one that was held', () => {
    const store = new ToolResultsStore();
    store.record([
      posted('p1', { status: 'error', error: 'no' }),
      posted('p2', { result: 'suspended until a resolver decides it' }),
    ]);
    expect(store.callsOf([POST]).map(call => call.toolCallId)).toEqual(['p2']);
    expect(store.endedCallsOf([POST])).toHaveLength(2);
    const before = store.getRevision();
    store.record([posted('p1', { status: 'error', error: 'no' })]);
    expect(store.getRevision()).toBe(before);
    const answer = { invoice_id: 41, state: 'posted' };
    store.record([posted('p2', { result: answer })]);
    expect(store.callsOf([POST])[0].result).toEqual(answer);
    const after = store.getRevision();
    store.record([posted('p2', { result: { ...answer } })]);
    expect(store.getRevision()).toBe(after);
  });
});
