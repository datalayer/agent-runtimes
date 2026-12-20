/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The invoices of one company (`show_invoices`), read. Pure.
 *
 * @module agents/plugins/invoice-approval/read
 */

import { amount, records, words, type Data } from '../../toolCards/kit';

/** Odoo's states of an invoice (`account.move.state`). */
export type InvoiceState = 'draft' | 'posted' | 'cancel' | '';

/** Odoo's payment states (`account.move.payment_state`). */
export type PaymentState =
  | 'not_paid'
  | 'in_payment'
  | 'paid'
  | 'partial'
  | 'reversed'
  | 'invoicing_legacy'
  | '';

export type Invoice = {
  /** Odoo's record id, the one `odoo_accounting_post_invoice` takes. */
  id: string;
  /** Its number (`INV/2026/0042`); empty for a draft Odoo has not numbered. */
  number: string;
  partner: string;
  date: string;
  dueDate: string;
  total?: number;
  currency: string;
  state: InvoiceState;
  paymentState: PaymentState;
  company: string;
};

export type Invoices = {
  /** The session's company, as the agent passed it: the card's header. */
  company: string;
  invoices: Invoice[];
  /** The drafts: the invoices the person may approve. */
  drafts: number;
  /** What the drafts add up to, per currency, in the order first met. */
  draftTotals: Array<{ currency: string; total: number }>;
};

const STATES = new Set<InvoiceState>(['draft', 'posted', 'cancel']);
const PAYMENT_STATES = new Set<PaymentState>([
  'not_paid',
  'in_payment',
  'paid',
  'partial',
  'reversed',
  'invoicing_legacy',
]);

const cents = (value: number): number => Math.round(value * 100) / 100;

export function readInvoices(data: Data): Invoices {
  const fallbackCurrency = words(data.currency);
  const invoices = records(data.invoices)
    .map((invoice, index): Invoice => {
      const state = words(invoice.state).toLowerCase() as InvoiceState;
      const payment = words(
        invoice.payment_state,
      ).toLowerCase() as PaymentState;
      return {
        id: words(invoice.id) || `invoice-${index + 1}`,
        number: words(invoice.number),
        partner: words(invoice.partner),
        date: words(invoice.date),
        dueDate: words(invoice.due_date),
        total: amount(invoice.total),
        currency: words(invoice.currency) || fallbackCurrency,
        state: STATES.has(state) ? state : '',
        paymentState: PAYMENT_STATES.has(payment) ? payment : '',
        company: words(invoice.company),
      };
    })
    .filter(
      invoice =>
        invoice.number || invoice.partner || invoice.total !== undefined,
    );
  const totals = new Map<string, number>();
  for (const invoice of invoices) {
    if (invoice.state === 'draft' && invoice.total !== undefined) {
      totals.set(
        invoice.currency,
        cents((totals.get(invoice.currency) ?? 0) + invoice.total),
      );
    }
  }
  return {
    company: words(data.company),
    invoices,
    drafts: invoices.filter(invoice => invoice.state === 'draft').length,
    draftTotals: [...totals].map(([currency, total]) => ({ currency, total })),
  };
}

/** Whether the person may approve an invoice: a draft, not approved yet. */
export function canApprove(
  invoice: Invoice,
  approved: ReadonlySet<string>,
): boolean {
  return invoice.state === 'draft' && !approved.has(invoice.id);
}

/**
 * What an **Approve** sends back as the person's turn: the invoice to post,
 * by its Odoo id, and the tool the agent posts it with. The card calls no
 * tool itself: the post is the agent's, through the gateway, under the
 * session and its approval hold.
 */
export function invoiceApproval(
  invoice: Invoice,
  company: string,
): Record<string, string> {
  return {
    approve: invoice.number || `draft ${invoice.id}`,
    invoice_id: invoice.id,
    company: invoice.company || company,
    post_with: 'odoo_accounting_post_invoice',
  };
}
