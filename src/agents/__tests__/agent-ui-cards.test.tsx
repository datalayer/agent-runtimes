/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The cards the agents' UI plugins draw where their tools land: from what the agent passed while the call runs, from the tool's
 * answer once done, the chat's own row for a refusal; the person's answer
 * sent back through the chat; the X budget and Link LinkedIn read back.
 */

// @vitest-environment jsdom
import * as React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ToolCallRenderContext } from '../../types/chat';
import { ToolCardSendContext } from '../toolCards/kit';
import { readPostPreview } from '../toolCards/postPreview';
import { ShoppingBasketCard } from '../plugins/shopping-basket';
import {
  APPROVE_MATCH_ACTION,
  readReconciliation,
  reconciliationCard,
} from '../plugins/bank-reconciliation';
import {
  INVOICE_APPROVAL_WORDS,
  InvoiceApprovalCard,
  invoiceApproval,
  readInvoices,
} from '../plugins/invoice-approval';
import { readTripOptions, tripOptionsCard } from '../plugins/trip-options';
import { cardMessages } from '../toolCards/a2uiCard';
import { readItinerary } from '../plugins/trip-itinerary';
import { readTripBudget } from '../plugins/trip-budget';
import { readVatSummary } from '../plugins/vat-summary';
import { readTrialBalance } from '../plugins/trial-balance';
import { readEarthScenes } from '../plugins/earth-scenes';
import { readIndexResult } from '../plugins/earth-index';
import { readSavings } from '../plugins/aws-savings';
import { readSocialAccounts } from '../plugins/social-accounts';
import { papPurchasePhotos, readPapPurchase } from '../plugins/poppy-purchase';
import { linkedInAsks } from '../plugins/linkedin-link';
import { xBudgetLeft } from '../plugins/x-budget/xBudget';
import {
  STRIPE_CHECKOUT_ACTION,
  checkoutSurface,
  readCheckoutSession,
} from '../plugins/stripe-checkout/read';

afterEach(() => cleanup());

const contextOf = (
  toolName: string,
  args: Record<string, unknown>,
  status: ToolCallRenderContext['status'] = 'complete',
  result?: unknown,
): ToolCallRenderContext =>
  ({
    toolCallId: 'call-1',
    toolName,
    name: toolName,
    args,
    status,
    result,
    defaultUI: <span data-testid="row">the chat's row</span>,
  }) as ToolCallRenderContext;

describe('a message drawn by the A2UI renderer', () => {
  it('draws the basket as an A2UI surface and sends Buy as the person’s turn', async () => {
    const send = vi.fn(() => true);
    const view = render(
      <ToolCardSendContext.Provider value={send}>
        <ShoppingBasketCard
          context={contextOf('show_basket', {}, 'complete', {
            shown: 'basket',
            currency: 'USD',
            shipping: 4,
            items: [
              { title: 'Boots', price: 80, quantity: 1 },
              { title: 'Socks', price: 5.5, quantity: 2 },
            ],
          })}
        />
      </ToolCardSendContext.Provider>,
    );
    expect(view.container.querySelector('[data-a2ui-card]')).toBeTruthy();
    const buy = await view.findByRole('button', { name: 'Buy' });
    expect(await view.findByText(/Total: USD 95\.00/)).toBeTruthy();
    await act(async () => {
      fireEvent.click(buy);
    });
    expect((send.mock.calls[0] as unknown as [string])[0]).toContain(
      'Buy this basket',
    );
  });

  it('keeps the chat’s row for a refusal', () => {
    const view = render(
      <ShoppingBasketCard
        context={contextOf(
          'show_basket',
          {},
          'complete',
          'Refused: the basket was not shown (items is a non-empty list).',
        )}
      />,
    );
    expect(view.getByTestId('row')).toBeTruthy();
  });

  it('writes Approve per match, Choose per trip, and the savings, as A2UI', () => {
    const reconciliation = reconciliationCard(
      readReconciliation({
        currency: 'EUR',
        lines: [
          {
            id: 'b1',
            label: 'ACME',
            amount: 120,
            invoice: 'INV/1',
            invoice_amount: 100,
          },
          { id: 'b2', label: 'Fee', amount: -5 },
        ],
      }),
      'c1',
      { approve: true },
    );
    expect(
      reconciliation.sections?.map(section => section.actions?.length),
    ).toEqual([1, 0]);
    expect(reconciliation.sections?.[0].actions?.[0]).toMatchObject({
      name: APPROVE_MATCH_ACTION,
      context: { line: 'b1', invoice: 'INV/1' },
    });
    const trips = tripOptionsCard(
      readTripOptions({
        options: [1, 2, 3, 4].map(n => ({ id: `o${n}`, title: `Trip ${n}` })),
      }),
      'c2',
      { choose: true },
    );
    expect(trips.sections).toHaveLength(3);
    expect(
      tripOptionsCard(
        readTripOptions({ options: [{ id: 'o1', title: 'Trip 1' }] }),
        'c2',
        { choose: true, chosen: 'o1' },
      ).sections?.[0].actions,
    ).toEqual([]);
    const messages = JSON.stringify(cardMessages(reconciliation, 'catalog'));
    expect(messages).toContain('"component":"Button"');
    expect(messages).toContain(APPROVE_MATCH_ACTION);
  });
});

const INVOICES = {
  shown: 'invoices',
  company: 'Sample Company A',
  currency: 'EUR',
  invoices: [
    {
      id: '42',
      number: 'INV/2026/0042',
      partner: 'Sample Supplies',
      date: '2026-12-01',
      due_date: '2026-12-31',
      total: 1210,
      currency: 'EUR',
      state: 'draft',
      payment_state: 'not_paid',
      company: 'Sample Company A',
    },
    {
      id: '41',
      number: 'INV/2026/0041',
      partner: 'Sample Services',
      total: 50,
      currency: 'EUR',
      state: 'posted',
      payment_state: 'paid',
      company: 'Sample Company A',
    },
  ],
};

describe('the invoice approval card', () => {
  it('names the session’s company and lists the invoices, totals right-aligned', () => {
    const view = render(
      <InvoiceApprovalCard
        context={contextOf('show_invoices', {}, 'complete', INVOICES)}
      />,
    );
    const region = view.getByRole('region', {
      name: 'Invoices of Sample Company A',
    });
    expect(
      region.querySelector('[data-invoice-company]')?.textContent,
    ).toContain('Sample Company A');
    expect(view.getByText('INV/2026/0042')).toBeTruthy();
    expect(view.getByText('Draft')).toBeTruthy();
    expect(view.getByText('Not paid')).toBeTruthy();
    // The row's total, and the drafts' total under the table.
    expect(view.getAllByText('EUR 1,210.00')).toHaveLength(2);
    expect(view.getByText(INVOICE_APPROVAL_WORDS.draftsTotal)).toBeTruthy();
    expect(view.getAllByRole('columnheader').map(th => th.textContent)).toEqual(
      [
        'Number',
        'Partner',
        'Date',
        'Due',
        'Total',
        'State',
        'Payment',
        'Action',
      ],
    );
    // No company switch: the card offers nothing but Approve.
    expect(view.queryByRole('combobox')).toBeNull();
    expect(view.queryByRole('listbox')).toBeNull();
  });

  it('sends Approve as the person’s turn asking to post that draft, and calls no tool', async () => {
    const send = vi.fn(() => true);
    const view = render(
      <ToolCardSendContext.Provider value={send}>
        <InvoiceApprovalCard
          context={contextOf('show_invoices', {}, 'complete', INVOICES)}
        />
      </ToolCardSendContext.Provider>,
    );
    // One button: the posted invoice is approved already, and has none.
    const buttons = view.getAllByRole('button');
    expect(buttons).toHaveLength(1);
    const approve = view.getByRole('button', {
      name: 'Approve INV/2026/0042',
    });
    expect(view.getByText('Approved')).toBeTruthy();
    await act(async () => {
      fireEvent.click(approve);
    });
    expect(send).toHaveBeenCalledTimes(1);
    const turn = (send.mock.calls[0] as unknown as [string])[0];
    expect(turn).toContain(INVOICE_APPROVAL_WORDS.form);
    expect(turn).toContain('"invoice_id": "42"');
    expect(turn).toContain('odoo_accounting_post_invoice');
    expect(view.queryByRole('button')).toBeNull();
    expect(view.getByText(INVOICE_APPROVAL_WORDS.sent)).toBeTruthy();
  });

  it('offers no Approve while the call runs or without a chat to send in', () => {
    const running = render(
      <ToolCardSendContext.Provider value={() => true}>
        <InvoiceApprovalCard
          context={contextOf('show_invoices', INVOICES, 'executing')}
        />
      </ToolCardSendContext.Provider>,
    );
    expect(running.queryByRole('button')).toBeNull();
    cleanup();
    const alone = render(
      <InvoiceApprovalCard
        context={contextOf('show_invoices', {}, 'complete', INVOICES)}
      />,
    );
    expect(alone.queryByRole('button')).toBeNull();
  });

  it('says when the company has no invoice, and keeps the chat’s row for a refusal', () => {
    const empty = render(
      <InvoiceApprovalCard
        context={contextOf('show_invoices', {}, 'complete', {
          shown: 'invoices',
          company: 'Sample Company B',
          invoices: [],
        })}
      />,
    );
    expect(empty.getByText(INVOICE_APPROVAL_WORDS.empty)).toBeTruthy();
    expect(
      empty.container.querySelector('[data-invoice-company]')?.textContent,
    ).toContain('Sample Company B');
    cleanup();
    const refused = render(
      <InvoiceApprovalCard
        context={contextOf(
          'show_invoices',
          {},
          'complete',
          'Refused: the invoices were not shown (company is the session’s company).',
        )}
      />,
    );
    expect(refused.getByTestId('row')).toBeTruthy();
  });

  it('reads the drafts and their totals per currency, and what an approval says', () => {
    const read = readInvoices({
      company: 'Sample Company A',
      invoices: [
        ...INVOICES.invoices,
        { id: '43', partner: 'X', total: 10.005, state: 'draft' },
        { id: '44', partner: 'Y', total: 5, currency: 'USD', state: 'DRAFT' },
        { id: '45', partner: 'Z', total: 1, state: 'approved' },
      ],
      currency: 'EUR',
    });
    expect(read.drafts).toBe(3);
    expect(read.draftTotals).toEqual([
      { currency: 'EUR', total: 1220.01 },
      { currency: 'USD', total: 5 },
    ]);
    expect(read.invoices.find(each => each.id === '45')?.state).toBe('');
    expect(invoiceApproval(read.invoices[2], read.company)).toEqual({
      approve: 'draft 43',
      invoice_id: '43',
      company: 'Sample Company A',
      post_with: 'odoo_accounting_post_invoice',
    });
  });
});

describe('what each card reads', () => {
  it('reads the days with a map for each place', () => {
    const { days } = readItinerary({
      days: [
        {
          date: '2026-11-20',
          items: [
            {
              time: '09:00',
              what: 'Tram 28',
              place: 'Praça Martim Moniz, Lisboa',
            },
          ],
        },
      ],
    });
    expect(days[0].title).toBe('Day 1');
    expect(days[0].stops[0].mapUrl).toBe(
      'https://www.google.com/maps/search/?api=1&query=Pra%C3%A7a%20Martim%20Moniz%2C%20Lisboa',
    );
  });

  it('sums budgets, balances and VAT here, never on the agent’s word', () => {
    expect(
      readTripBudget({
        lines: [{ label: 'Flight', amount: 300 }],
        budget: 250,
        currency: 'EUR',
        total: 1,
      }).left,
    ).toBe(-50);
    expect(
      readTrialBalance({
        accounts: [
          { code: '400', debit: 10 },
          { code: '700', credit: 9 },
        ],
      }).balanced,
    ).toBe(false);
    expect(
      readVatSummary({
        boxes: [
          { box: '54', tax: 21 },
          { box: '59', tax: 30, direction: 'deductible' },
        ],
      }).net,
    ).toBe(-9);
  });

  it('orders scenes by date and clamps the cloud cover', () => {
    const { scenes } = readEarthScenes({
      scenes: [
        { date: '2026-08-01', cloud_cover: 140 },
        { date: '2026-05-01' },
      ],
    });
    expect(scenes.map(scene => scene.date)).toEqual([
      '2026-05-01',
      '2026-08-01',
    ]);
    expect(scenes[1].cloudCover).toBe(100);
    const index = readIndexResult({
      index: 'ndvi',
      dates: [
        { date: '2026-08-01', mean: 0.4 },
        { date: '2026-05-01', mean: 0.6 },
      ],
    });
    expect(index.change?.meanDelta).toBe(-0.2);
  });

  it('lists the savings largest first, summed', () => {
    const { savings, monthly } = readSavings({
      recommendations: [
        { id: 'a', finding: 'Idle', estimate: { monthly_saving_usd: 10 } },
        { id: 'b', finding: 'Oversized', estimate: { monthly_saving_usd: 40 } },
      ],
    });
    expect(savings.map(saving => saving.id)).toEqual(['b', 'a']);
    expect(monthly).toBe(50);
  });

  it('says which social account posts only or needs reconnecting', () => {
    const accounts = readSocialAccounts({
      x: { linked: true, username: 'datalayer', reads: true },
      bluesky: { linked: true, handle: 'dl.bsky.social', reads: false },
      linkedin: { linked: true, name: 'Eric', reconnect: true },
    });
    expect(accounts.map(account => account.state)).toEqual([
      'linked',
      'posting-only',
      'reconnect',
    ]);
  });

  it('previews a post against its network’s limit', () => {
    const preview = readPostPreview(
      'x',
      'post_to_x',
      { text: 'é'.repeat(281) },
      undefined,
    );
    expect(preview.length).toBe(281);
    expect(preview.tooLong).toBe(true);
    const out = readPostPreview(
      'bluesky',
      'reply_on_bluesky',
      { post: 'at://p', text: 'hi' },
      { post_url: 'https://bsky.app/x' },
    );
    expect([out.kind, out.answering, out.postedUrl]).toEqual([
      'reply',
      'at://p',
      'https://bsky.app/x',
    ]);
  });

  it('shows the photos of a purchase’s products, from its terms and its result', () => {
    const image = (id: string) =>
      `https://images.datalayer.io/landing/demo-shop/${id}.jpg`;
    const args = {
      company: 'online-shop-demo.agent.datalayer.ai',
      terms: {
        items: [
          { product_id: 'p1', title: 'Tennis racket', image: image('p1') },
        ],
      },
    };
    // Done: the shop's test order answers its lines with their photos, nested as the gateway gives them.
    const result = JSON.stringify({
      status: 'confirmed',
      result: {
        order_id: 'TEST-1',
        lines: [
          { product_id: 'p1', title: 'Tennis racket', image: image('p1') },
          { product_id: 'p2', title: 'Tennis ball', image: image('p2') },
          {
            product_id: 'p3',
            title: 'Not a photo',
            image: 'http://insecure.example/p3.jpg',
          },
        ],
      },
    });
    expect(papPurchasePhotos(args, result)).toEqual([
      { url: image('p1'), alt: 'Tennis racket' },
      { url: image('p2'), alt: 'Tennis ball' },
    ]);
    expect(
      papPurchasePhotos({ terms: { total: 'EUR 160' } }, 'not json'),
    ).toEqual([]);
  });

  it('shows a purchase’s exact revision as the hosts do', () => {
    const shown = readPapPurchase('gateway__pap_confirm', {
      company: 'shop.example',
      company_name: 'Shop',
      summary: 'Two boots',
      terms: { total: 'EUR 160' },
      differences: [],
      operation_ref: 'op-1',
      revision: 'r2',
      expires_at: '2026-11-15T12:00:00Z',
      digest: 'abc',
    });
    expect(shown.fields.map(field => field.label)).toEqual(
      expect.arrayContaining([
        'Company',
        'Summary',
        'total',
        'Revision',
        'Holds until',
      ]),
    );
  });
});

describe('the title bar’s chips', () => {
  it('Link LinkedIn shows while LinkedIn is not linked or lapsed, never once linked', () => {
    expect(linkedInAsks({})).toBe('link');
    expect(linkedInAsks({ linkedin: { linked: false } })).toBe('link');
    expect(linkedInAsks({ linkedin: { linked: true, reconnect: true } })).toBe(
      'reconnect',
    );
    expect(linkedInAsks({ linkedin: { linked: true } })).toBe('none');
  });

  it('the X budget left is read from the guardrail, the spec’s budgets under it', () => {
    const budget = {
      id: 'x-api-budget',
      provider: 'x',
      currency: 'USD',
      prices: {},
      budgets: { per_person_daily: 0.5, per_person_monthly: 5 },
    };
    expect(xBudgetLeft(budget, { today: { micros: 180_000 } })?.short).toBe(
      'X: USD 0.32 left today',
    );
    expect(xBudgetLeft(budget, { today: { micros: 500_000 } })?.state).toBe(
      'today',
    );
    expect(
      xBudgetLeft(budget, {
        month: { micros: 5_000_000 },
        month_resets_at: '2026-12-01T00:00:00Z',
      })?.sentence,
    ).toContain('2026-12-01');
    expect(xBudgetLeft(budget, { platform_used_up: true })?.state).toBe(
      'platform',
    );
  });
});

describe('the Stripe checkout card (test mode)', () => {
  const created = {
    id: 'cs_test_a1',
    object: 'checkout.session',
    livemode: false,
    url: 'https://checkout.stripe.com/c/pay/cs_test_a1',
    currency: 'eur',
    amount_total: 16000,
    status: 'open',
    payment_status: 'unpaid',
  };
  const asked = {
    method: 'POST',
    path: '/v1/checkout/sessions',
    params: {
      mode: 'payment',
      line_items: [
        {
          quantity: 2,
          price_data: {
            currency: 'eur',
            unit_amount: 8000,
            product_data: { name: 'Boots' },
          },
        },
      ],
    },
  };

  it('reads a session from Stripe’s answer, MCP text content included, and its lines from the call', () => {
    const session = readCheckoutSession(asked, {
      content: [{ type: 'text', text: JSON.stringify(created) }],
    });
    expect(session).toMatchObject({
      id: 'cs_test_a1',
      currency: 'EUR',
      total: 160,
      status: 'open',
      testMode: true,
    });
    expect(session?.lines).toEqual([
      { name: 'Boots', quantity: 2, total: 160 },
    ]);
    expect(
      readCheckoutSession({}, { object: 'customer', id: 'cus_1' }),
    ).toBeNull();
  });

  it('offers Checkout only for an open test-mode session on Stripe’s page', () => {
    const session = readCheckoutSession(asked, created)!;
    const json = JSON.stringify(checkoutSurface(session, 'catalog'));
    expect(json).toContain(STRIPE_CHECKOUT_ACTION);
    expect(json).toContain('Test mode');
    const live = readCheckoutSession(asked, {
      ...created,
      id: 'cs_live_1',
      livemode: true,
    })!;
    expect(live.testMode).toBe(false);
    expect(JSON.stringify(checkoutSurface(live, 'catalog'))).not.toContain(
      STRIPE_CHECKOUT_ACTION,
    );
    const elsewhere = readCheckoutSession(asked, {
      ...created,
      url: 'https://evil.example/pay',
    })!;
    expect(elsewhere.url).toBe('');
  });

  it('says paid or expired when the person is back', () => {
    expect(
      readCheckoutSession(
        {},
        { ...created, status: 'complete', payment_status: 'paid' },
      )?.status,
    ).toBe('paid');
    expect(
      readCheckoutSession({}, { ...created, status: 'expired' })?.status,
    ).toBe('expired');
  });
});
