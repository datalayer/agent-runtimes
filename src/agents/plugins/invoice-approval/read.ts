/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The invoices of one company (`show_invoices`), read — what is still due on
 * each, how late it is, the groups and the totals the card draws — and what a
 * call that posts one answered. Pure.
 *
 * @module agents/plugins/invoice-approval/read
 */

import { amount, record, records, words, type Data } from '../../toolCards/kit';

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
  /** What Odoo says is left on it (`amount_residual`), when the agent gave it. */
  amountDue?: number;
  currency: string;
  /** A supplier's or a customer's; empty when the agent did not say. */
  side: 'supplier' | 'customer' | '';
  /** A credit note: it lowers a total. */
  refund: boolean;
  state: InvoiceState;
  paymentState: PaymentState;
  company: string;
  /** What is still to settle: 0 when nothing is, undefined when not known. */
  remaining?: number;
  /** Days past its due date, while something is left on it. */
  daysOverdue: number;
};

/** Whose invoices a card shows. */
export type InvoiceKind = 'supplier' | 'customer' | 'mixed';

/** The card's groups, in the order drawn. */
export const INVOICE_GROUPS = ['overdue', 'unpaid', 'drafts', 'other'] as const;

export type InvoiceGroupId = (typeof INVOICE_GROUPS)[number];

export type CurrencyTotal = { currency: string; total: number };

export type InvoiceGroup = { id: InvoiceGroupId; invoices: Invoice[] };

export type Invoices = {
  /** The session's company, as the agent passed it: the card's header. */
  company: string;
  invoices: Invoice[];
  /** The drafts: the invoices the person may approve. */
  drafts: number;
  /** What the drafts add up to, per currency, in the order first met. */
  draftTotals: CurrencyTotal[];
  /** Whose they are, for the card's title. */
  kind: InvoiceKind;
  /** The invoices by group, none empty: the overdue first, each group's oldest due date first. */
  groups: InvoiceGroup[];
  overdue: number;
  /** What is still due, and the overdue part of it, per currency. */
  dueTotals: CurrencyTotal[];
  overdueTotals: CurrencyTotal[];
  /** Some partly paid invoice did not say what is left: the totals are without it. */
  someUnknown: boolean;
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

const DAY = 24 * 60 * 60 * 1000;

const dayOf = (value: string): number | undefined => {
  const found = /^\d{4}-\d{2}-\d{2}/.exec(value)?.[0];
  const time = found ? Date.parse(`${found}T00:00:00Z`) : Number.NaN;
  return Number.isNaN(time) ? undefined : time;
};

const today = (): number => {
  const now = new Date();
  return Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
};

/** Sums per currency, in the order first met. */
function totalsOf(
  rows: readonly Invoice[],
  valueOf: (invoice: Invoice) => number | undefined,
): CurrencyTotal[] {
  const totals = new Map<string, number>();
  for (const invoice of rows) {
    const value = valueOf(invoice);
    if (value) {
      const signed = invoice.refund ? -value : value;
      totals.set(
        invoice.currency,
        cents((totals.get(invoice.currency) ?? 0) + signed),
      );
    }
  }
  return [...totals].map(([currency, total]) => ({ currency, total }));
}

const groupOf = (invoice: Invoice): InvoiceGroupId => {
  if (invoice.state === 'draft') {
    return 'drafts';
  }
  if (invoice.daysOverdue > 0) {
    return 'overdue';
  }
  return invoice.remaining === 0 ? 'other' : 'unpaid';
};

/** The oldest due date first; one without a due date last. */
const byDueDate = (left: Invoice, right: Invoice): number =>
  (dayOf(left.dueDate) ?? Infinity) === (dayOf(right.dueDate) ?? Infinity)
    ? 0
    : (dayOf(left.dueDate) ?? Infinity) - (dayOf(right.dueDate) ?? Infinity);

/** Odoo's own names of the fields (`account.move`), under the card's. */
const ODOO_FIELDS: Record<string, string> = {
  number: 'name',
  partner: 'partner_id',
  date: 'invoice_date',
  due_date: 'invoice_date_due',
  total: 'amount_total',
  amount_due: 'amount_residual',
  currency: 'currency_id',
  company: 'company_id',
};

/** An invoice's field by the card's name or Odoo's: a relation `[id, name]` by its name, an unset one (`false`) empty. */
function fieldOf(invoice: Data, name: string): unknown {
  const value = invoice[name] ?? invoice[ODOO_FIELDS[name]];
  if (value === false) {
    return undefined;
  }
  return Array.isArray(value) ? value[1] : value;
}

export function readInvoices(data: Data): Invoices {
  const fallbackCurrency = words(data.currency);
  // The day the runtime read them: an answer opened again says what it said.
  const asOf = dayOf(words(data.as_of)) ?? today();
  const invoices = records(data.invoices)
    .map((invoice, index): Invoice => {
      const state = words(invoice.state).toLowerCase() as InvoiceState;
      const payment = words(
        invoice.payment_state,
      ).toLowerCase() as PaymentState;
      const move = words(invoice.move_type).toLowerCase();
      const read: Invoice = {
        id: words(invoice.id) || `invoice-${index + 1}`,
        // Odoo calls a draft it has not numbered `/`.
        number: words(fieldOf(invoice, 'number')).replace(/^\/$/, ''),
        partner: words(fieldOf(invoice, 'partner')),
        date: words(fieldOf(invoice, 'date')),
        dueDate: words(fieldOf(invoice, 'due_date')),
        total: amount(fieldOf(invoice, 'total')),
        amountDue: amount(fieldOf(invoice, 'amount_due')),
        currency: words(fieldOf(invoice, 'currency')) || fallbackCurrency,
        side: move.startsWith('in_')
          ? 'supplier'
          : move.startsWith('out_')
            ? 'customer'
            : '',
        refund: move.endsWith('_refund'),
        state: STATES.has(state) ? state : '',
        paymentState: PAYMENT_STATES.has(payment) ? payment : '',
        company: words(fieldOf(invoice, 'company')),
        remaining: 0,
        daysOverdue: 0,
      };
      if (
        read.state === 'posted' &&
        (read.paymentState === 'not_paid' || read.paymentState === 'partial')
      ) {
        read.remaining =
          read.amountDue ??
          (read.paymentState === 'not_paid' ? read.total : undefined);
        const due = dayOf(read.dueDate);
        if (due !== undefined && !read.refund && read.remaining !== 0) {
          read.daysOverdue = Math.max(0, Math.round((asOf - due) / DAY));
        }
      }
      return read;
    })
    .filter(
      invoice =>
        invoice.number || invoice.partner || invoice.total !== undefined,
    );
  const drafts = invoices.filter(invoice => invoice.state === 'draft');
  const overdue = invoices.filter(invoice => invoice.daysOverdue > 0);
  const sides = new Set(invoices.map(invoice => invoice.side));
  const [side] = sides;
  return {
    company: words(data.company),
    invoices,
    drafts: drafts.length,
    draftTotals: totalsOf(drafts, invoice => invoice.total),
    kind: sides.size === 1 && side ? side : 'mixed',
    groups: INVOICE_GROUPS.map(id => {
      const rows = invoices.filter(invoice => groupOf(invoice) === id);
      return {
        id,
        invoices:
          id === 'overdue' || id === 'unpaid' ? rows.sort(byDueDate) : rows,
      };
    }).filter(group => group.invoices.length > 0),
    overdue: overdue.length,
    dueTotals: totalsOf(invoices, invoice => invoice.remaining),
    overdueTotals: totalsOf(overdue, invoice => invoice.remaining),
    someUnknown: invoices.some(invoice => invoice.remaining === undefined),
  };
}

/** Whether an invoice is one the person may approve: a draft, which waits for its posting. */
export function canApprove(invoice: Invoice): boolean {
  return invoice.state === 'draft';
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
  answerIn?: string,
): Record<string, string> {
  const named = invoice.company || company;
  return {
    approve: invoice.number || `draft ${invoice.id}`,
    invoice_id: invoice.id,
    ...(invoice.partner ? { partner: invoice.partner } : {}),
    ...(named ? { company: named } : {}),
    post_with: 'odoo_accounting_post_invoice',
    ...(answerIn ? { answer_in: answerIn } : {}),
  };
}

/** What a follow-up button asks for next. */
export type FollowUp = 'overdue' | 'partner' | 'drafts' | 'unpaid';

/** The requests that fit what is shown: never the list the person is looking at, three at most. */
export function followUpsOf(shown: Invoices): FollowUp[] {
  const open = shown.invoices.filter(
    invoice => invoice.state === 'posted' && invoice.remaining !== 0,
  );
  const next: FollowUp[] = [];
  if (shown.overdue > 0 && shown.overdue < shown.invoices.length) {
    next.push('overdue');
  }
  if (new Set(open.map(invoice => invoice.partner)).size > 1) {
    next.push('partner');
  }
  if (shown.drafts === 0 || shown.drafts < shown.invoices.length) {
    next.push('drafts');
  }
  if (open.length === 0) {
    next.push('unpaid');
  }
  return next.slice(0, 3);
}

/** How a call to Odoo ended, for the person: `data` when it answered what was asked. */
export type CallOutcome = {
  end: 'data' | 'waiting' | 'declined' | 'refused' | 'failed';
  /** Why, in the gateway's or the reviewer's words, when they read as a sentence. */
  reason: string;
};

const WAITING =
  /is suspended until|waiting for (?:an |your )?approval|approval (?:is )?(?:pending|required)/i;
/**
 * A person said no to it, where a policy had it wait. `rejected by human
 * reviewer` is what a conversation kept from before says.
 */
const DECLINED =
  /a person refused the call of `[^`]*`, so it did not run|you refused .+: it was not run|rejected by human reviewer|denied by (?:the )?reviewer|refused it/i;
/**
 * It was not let do it, nobody saying no. With `DECLINED`, every sentence of
 * `agent_runtimes/tests/fixtures/refusal_sentences.json`.
 */
const REFUSED =
  /not allowed|is not permitted|access (?:denied|rights)|a policy refused the call of `[^`]*`, so it did not run|nobody answered in time|left to you|leave it to (?:you|me)|no rule of its own|the connection only reads|agent's connection leaves|is not connected to what|was not called|without an account|nobody is asked/i;

/** The sentence a call answered, when it did not answer data. */
function sentenceOf(result: unknown, error: string | undefined): string {
  if (error) {
    return error;
  }
  if (typeof result === 'string') {
    const said = result.trim();
    return /^[[{]/.test(said) ? sentenceOf(record(said), undefined) : said;
  }
  const answer = record(result);
  if (!answer) {
    return '';
  }
  const failure = record(answer.error);
  return (
    words(failure?.message) ||
    words(answer.error) ||
    (answer.isError === true
      ? records(answer.content)
          .map(part => words(part.text))
          .join(' ')
      : '')
  );
}

/**
 * The reason without what is the machine's: the tool's name becomes *this*,
 * the retry hint of the model goes; nothing at all when it is a dump.
 */
function plainReason(sentence: string): string {
  const said = sentence
    .replace(/\s*Fix the errors and try again\.?\s*$/i, '')
    .replace(/['`"]?\b(?:[\w-]+__)?odoo_\w+['`"]?/g, 'This')
    .trim();
  return said.length > 240 || /[{}<>]|Traceback|\n/.test(said) ? '' : said;
}

/** What was written with a refusal, after the words that say it. */
function noteAfter(sentence: string, said: RegExpExecArray): string {
  return (
    /^\s*:\s*(.+)$/s.exec(sentence.slice(said.index + said[0].length))?.[1] ??
    ''
  );
}

export function callOutcome(result: unknown, error?: string): CallOutcome {
  const sentence = sentenceOf(result, error);
  if (!sentence) {
    return { end: 'data', reason: '' };
  }
  if (WAITING.test(sentence)) {
    return { end: 'waiting', reason: '' };
  }
  const declined = DECLINED.exec(sentence);
  if (declined) {
    // What the person wrote with it, when they did.
    return {
      end: 'declined',
      reason: plainReason(noteAfter(sentence, declined)),
    };
  }
  const refused = REFUSED.exec(sentence);
  return refused
    ? {
        end: 'refused',
        // A policy's note is the reason; the others say it themselves.
        reason: plainReason(
          (/^a policy/i.test(refused[0]) && noteAfter(sentence, refused)) ||
            sentence,
        ),
      }
    : { end: 'failed', reason: '' };
}

/** Whether a call that only reads failed, rather than answered in words. */
export function readingFailed(result: unknown, error?: string): boolean {
  return (
    Boolean(error) ||
    (typeof result === 'string'
      ? !/^\s*[[{]/.test(result) &&
        /^\s*(?:error|failed|http \d{3})\b|fix the errors and try again|traceback/i.test(
          result,
        )
      : callOutcome(result).end === 'failed')
  );
}
