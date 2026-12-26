/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The invoices of a card, in groups: the overdue ones first, then those not
 * due yet, the drafts to approve and the rest, each group with what it adds up
 * to. One table, read as such by a screen reader; on a narrow chat each
 * invoice is a stacked block instead of a row scrolled sideways.
 *
 * @module agents/plugins/invoice-approval/InvoiceTable
 */

import type { JSX, ReactNode } from 'react';
import { Label, Text } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import type {
  CurrencyTotal,
  Invoice,
  InvoiceGroupId,
  Invoices,
  PaymentState,
} from './read';
import {
  amountIn,
  dateIn,
  type InvoiceLanguage,
  type InvoiceWords,
} from './words';

type LabelVariant =
  'default' | 'accent' | 'success' | 'attention' | 'secondary';

/** The tone of each payment state; its words say the same. */
const PAYMENT_TONES: Record<Exclude<PaymentState, ''>, LabelVariant> = {
  not_paid: 'default',
  partial: 'attention',
  in_payment: 'accent',
  paid: 'success',
  reversed: 'secondary',
  invoicing_legacy: 'secondary',
};

/** Under this width of the card, each invoice is a block. */
const NARROW = '@container (max-width: 560px)';

const numeric = { fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' };

/** The table's own layout, and the stacked one: `display` drops a table's roles, so each element says its own. */
const TABLE = {
  borderCollapse: 'collapse',
  '& th, & td': {
    px: 3,
    py: 2,
    fontSize: 1,
    textAlign: 'left',
    verticalAlign: 'top',
  },
  '& thead th': {
    fontSize: 0,
    fontWeight: 'semibold',
    color: 'fg.muted',
    whiteSpace: 'nowrap',
  },
  '& [data-end]': { textAlign: 'right' },
  '& tbody tr': { borderTop: '1px solid', borderColor: 'border.muted' },
  '& tr[data-group]': { bg: 'canvas.subtle' },
  '& tr[data-group] th': { py: 1, fontSize: 0, fontWeight: 'semibold' },
  [NARROW]: {
    display: 'block',
    '& thead': {
      position: 'absolute',
      width: 1,
      height: 1,
      overflow: 'hidden',
      clipPath: 'inset(50%)',
    },
    '& tbody': { display: 'block' },
    '& tr[data-group]': { display: 'flex', justifyContent: 'space-between' },
    '& tr[data-invoice]': {
      display: 'grid',
      gridTemplateColumns: 'minmax(0, 1fr) auto',
      px: 3,
      py: 2,
      columnGap: 3,
      rowGap: 1,
    },
    '& tr[data-invoice] > *': { p: 0 },
    '& [data-cell="due"]': { gridRow: 2, gridColumn: 1 },
    '& [data-cell="amount"]': { gridRow: 1, gridColumn: 2 },
    '& [data-cell="state"]': { gridRow: 2, gridColumn: 2, textAlign: 'right' },
    '& [data-cell="action"]': { gridColumn: '1 / -1', textAlign: 'left' },
    '& [data-cell="action"]:empty': { display: 'none' },
    '& [data-cell="action"] button': { minHeight: 40 },
  },
};

/** What an invoice is called: its number, else a draft by its id. */
export function nameOfInvoice(invoice: Invoice, words: InvoiceWords): string {
  return invoice.number || `${words.draftNumber} ${invoice.id}`;
}

export function Totals({
  totals,
  language,
}: {
  totals: readonly CurrencyTotal[];
  language: InvoiceLanguage;
}): JSX.Element {
  return (
    <>
      {totals.map(({ currency, total }) => (
        <Box key={currency || '-'} as="span" display="block" sx={numeric}>
          {amountIn(language, total, currency)}
        </Box>
      ))}
    </>
  );
}

function StateCell({
  invoice,
  words,
}: {
  invoice: Invoice;
  words: InvoiceWords;
}): JSX.Element {
  const { state, paymentState } = invoice;
  return (
    <Box display="inline-flex" flexWrap="wrap" sx={{ gap: 1 }}>
      {invoice.refund ? (
        <Label variant="secondary">{words.creditNote}</Label>
      ) : null}
      {state === 'posted' && paymentState ? (
        <Label variant={PAYMENT_TONES[paymentState]}>
          {words.payments[paymentState]}
        </Label>
      ) : state ? (
        <Label
          variant={
            state === 'draft'
              ? 'attention'
              : state === 'posted'
                ? 'success'
                : 'secondary'
          }
        >
          {words.states[state]}
        </Label>
      ) : null}
    </Box>
  );
}

function AmountCell({
  invoice,
  words,
  language,
}: {
  invoice: Invoice;
  words: InvoiceWords;
  language: InvoiceLanguage;
}): JSX.Element {
  const { total, remaining, currency } = invoice;
  const sign = invoice.refund ? -1 : 1;
  const left = remaining ? remaining : total;
  return (
    <>
      <Text sx={{ fontWeight: 'semibold', ...numeric }}>
        {left === undefined ? '' : amountIn(language, sign * left, currency)}
      </Text>
      {total !== undefined && left !== total ? (
        <Text
          sx={{ display: 'block', fontSize: 0, color: 'fg.muted', ...numeric }}
        >
          {words.ofTotal(amountIn(language, sign * total, currency))}
        </Text>
      ) : null}
    </>
  );
}

export function InvoiceTable({
  shown,
  words,
  language,
  actions,
}: {
  shown: Invoices;
  words: InvoiceWords;
  language: InvoiceLanguage;
  /** What a row offers; nothing where no turn can be sent. */
  actions?: (invoice: Invoice) => ReactNode;
}): JSX.Element {
  const totals: Partial<Record<InvoiceGroupId, CurrencyTotal[]>> = {
    overdue: shown.overdueTotals,
    drafts: shown.draftTotals,
  };
  const columns = actions ? 5 : 4;
  return (
    <Box
      as="table"
      role="table"
      width="100%"
      aria-label={words.caption(shown.invoices.length, shown.drafts)}
      sx={TABLE}
    >
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">
            {words.columns.invoice}
          </th>
          <th role="columnheader" scope="col">
            {words.columns.due}
          </th>
          <th role="columnheader" scope="col" data-end="">
            {words.columns.amount}
          </th>
          <th role="columnheader" scope="col">
            {words.columns.state}
          </th>
          {actions ? (
            <th role="columnheader" scope="col" data-end="">
              {words.columns.action}
            </th>
          ) : null}
        </tr>
      </thead>
      {shown.groups.map(group => (
        <tbody role="rowgroup" key={group.id}>
          {/* One group alone is what the card's title already says. */}
          {shown.groups.length > 1 ? (
            <tr role="row" data-group={group.id}>
              <th role="rowheader" scope="rowgroup" colSpan={2}>
                {`${words.groups[group.id]} (${group.invoices.length})`}
              </th>
              <th role="cell" data-end="" colSpan={1}>
                <Totals totals={totals[group.id] ?? []} language={language} />
              </th>
              <th role="presentation" colSpan={columns - 3} />
            </tr>
          ) : null}
          {group.invoices.map(invoice => (
            <tr role="row" key={invoice.id} data-invoice={invoice.id}>
              <td role="cell" data-cell="invoice">
                <Text
                  sx={{
                    display: 'block',
                    fontWeight: 'semibold',
                    overflowWrap: 'anywhere',
                  }}
                >
                  {invoice.partner || nameOfInvoice(invoice, words)}
                </Text>
                <Text sx={{ display: 'block', fontSize: 0, color: 'fg.muted' }}>
                  {[
                    invoice.partner ? nameOfInvoice(invoice, words) : '',
                    // Bills and customer invoices in one list: which it is.
                    shown.kind === 'mixed' && invoice.side
                      ? words.sides[invoice.side]
                      : '',
                    dateIn(language, invoice.date),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </Text>
              </td>
              <td role="cell" data-cell="due">
                {invoice.dueDate ? (
                  <Text
                    as="time"
                    dateTime={invoice.dueDate}
                    sx={{ display: 'block', ...numeric }}
                  >
                    {dateIn(language, invoice.dueDate)}
                  </Text>
                ) : null}
                {invoice.daysOverdue > 0 ? (
                  <Label variant="danger">
                    {words.daysOverdue(invoice.daysOverdue)}
                  </Label>
                ) : null}
              </td>
              <td role="cell" data-cell="amount" data-end="">
                <AmountCell
                  invoice={invoice}
                  words={words}
                  language={language}
                />
              </td>
              <td role="cell" data-cell="state">
                <StateCell invoice={invoice} words={words} />
              </td>
              {actions ? (
                <td role="cell" data-cell="action" data-end="">
                  {actions(invoice)}
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      ))}
    </Box>
  );
}
