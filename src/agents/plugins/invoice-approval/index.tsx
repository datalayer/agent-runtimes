/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-invoice-approval` — the invoices of the session's
 * company, as the agent read them in Odoo: one row each, its number, partner,
 * dates, total and states, and **Approve** on each draft. Each press sends
 * that invoice back as the person's next turn, asking the agent to post it;
 * the card itself calls no tool, so the post goes through the gateway under
 * the person's session and its approval hold. A posted invoice is approved:
 * it has no button. The company is the one the agent names, never one the
 * card lets the person switch to. Draws `show_invoices`.
 *
 * @module agents/plugins/invoice-approval
 */

import type { JSX } from 'react';
import { useState } from 'react';
import { Box, Card } from '@datalayer/primer-addons';
import { Button, Label, Text } from '@primer/react';
import {
  CheckIcon,
  FileIcon,
  OrganizationIcon,
  PaperAirplaneIcon,
} from '@primer/octicons-react';
import type { ToolCallRenderContext } from '../../../types/chat';
import {
  CardSkeleton,
  CardTable,
  cardData,
  defineToolCardPlugin,
  money,
  submitCard,
  useToolCardSend,
} from '../../toolCards/kit';
import {
  canApprove,
  invoiceApproval,
  readInvoices,
  type Invoice,
  type InvoiceState,
  type PaymentState,
} from './read';

export const INVOICE_APPROVAL_PLUGIN_NAME =
  '@datalayer/agent-plugin-invoice-approval';

type LabelVariant =
  | 'default'
  | 'accent'
  | 'success'
  | 'attention'
  | 'severe'
  | 'danger'
  | 'done'
  | 'secondary';

export const INVOICE_APPROVAL_WORDS = {
  title: 'Invoices',
  region: (company: string) =>
    company ? `Invoices of ${company}` : 'Invoices',
  subtitle:
    'Approve a draft to have the agent post it in Odoo. Nothing is posted before you do.',
  writing: 'Reading the invoices…',
  empty: 'No invoices to show.',
  emptyHint: 'The agent found no invoice for this company in Odoo.',
  caption: (count: number, drafts: number) =>
    `${count} ${count === 1 ? 'invoice' : 'invoices'}, ${drafts} to approve`,
  draftsTotal: 'Drafts to approve',
  approve: 'Approve',
  approveLabel: (invoice: string) => `Approve ${invoice}`,
  sent: 'Sent to the agent',
  draftNumber: 'Draft',
  form: 'Invoice approval',
  columns: {
    number: 'Number',
    partner: 'Partner',
    date: 'Date',
    due: 'Due',
    total: 'Total',
    state: 'State',
    payment: 'Payment',
    action: 'Action',
  },
} as const;

/** How each state of an invoice reads, and its tone. */
export const INVOICE_STATE_LABELS: Record<
  Exclude<InvoiceState, ''>,
  { text: string; variant: LabelVariant }
> = {
  draft: { text: 'Draft', variant: 'attention' },
  posted: { text: 'Approved', variant: 'success' },
  cancel: { text: 'Cancelled', variant: 'secondary' },
};

/** How each payment state reads, and its tone. */
export const PAYMENT_STATE_LABELS: Record<
  Exclude<PaymentState, ''>,
  { text: string; variant: LabelVariant }
> = {
  not_paid: { text: 'Not paid', variant: 'default' },
  partial: { text: 'Partly paid', variant: 'attention' },
  in_payment: { text: 'In payment', variant: 'accent' },
  paid: { text: 'Paid', variant: 'success' },
  reversed: { text: 'Reversed', variant: 'secondary' },
  invoicing_legacy: { text: 'Legacy', variant: 'secondary' },
};

const numeric = { fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' };

function StateLabel({ state }: { state: InvoiceState }): JSX.Element | null {
  if (!state) {
    return null;
  }
  const { text, variant } = INVOICE_STATE_LABELS[state];
  return <Label variant={variant}>{text}</Label>;
}

function PaymentLabel({ state }: { state: PaymentState }): JSX.Element | null {
  if (!state) {
    return null;
  }
  const { text, variant } = PAYMENT_STATE_LABELS[state];
  return <Label variant={variant}>{text}</Label>;
}

function InvoicesHeader({
  company,
  drafts,
}: {
  company: string;
  drafts: number;
}): JSX.Element {
  return (
    <Box
      display="flex"
      alignItems="center"
      px={3}
      py={2}
      borderBottom="1px solid"
      borderColor="border.muted"
      sx={{ gap: 2, minWidth: 0, flexWrap: 'wrap' }}
    >
      <Box sx={{ color: 'fg.muted', display: 'flex' }}>
        <FileIcon size={16} />
      </Box>
      <Text as="h4" sx={{ m: 0, fontSize: 2, fontWeight: 'semibold' }}>
        {INVOICE_APPROVAL_WORDS.title}
      </Text>
      {company ? (
        <Box
          data-invoice-company=""
          display="flex"
          alignItems="center"
          sx={{ gap: 1, color: 'fg.muted', minWidth: 0 }}
        >
          <OrganizationIcon size={14} />
          <Text
            sx={{
              fontSize: 1,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {company}
          </Text>
        </Box>
      ) : null}
      <Box flex={1} />
      {drafts > 0 ? (
        <Label variant="attention">{`${drafts} to approve`}</Label>
      ) : null}
    </Box>
  );
}

export function InvoiceApprovalCard({
  context,
}: {
  context: ToolCallRenderContext;
}): JSX.Element {
  const send = useToolCardSend();
  const [approved, setApproved] = useState<Set<string>>(new Set());
  const read = cardData(context);
  if (!read) {
    return <>{context.defaultUI}</>;
  }
  const shown = readInvoices(read.data);
  if (shown.invoices.length === 0 && !read.done) {
    return <CardSkeleton label={INVOICE_APPROVAL_WORDS.writing} />;
  }
  const approvable = Boolean(send) && read.done;
  const approve = (invoice: Invoice) => {
    if (
      submitCard(send, {
        title: INVOICE_APPROVAL_WORDS.form,
        values: invoiceApproval(invoice, shown.company),
      })
    ) {
      setApproved(current => new Set(current).add(invoice.id));
    }
  };
  return (
    <Card
      as="section"
      aria-label={INVOICE_APPROVAL_WORDS.region(shown.company)}
      data-invoice-approval=""
      border
      shadow="none"
      overflow="hidden"
      my={2}
      width="100%"
      maxWidth={860}
    >
      <InvoicesHeader company={shown.company} drafts={shown.drafts} />
      {shown.invoices.length === 0 ? (
        <Box
          data-invoice-empty=""
          display="flex"
          flexDirection="column"
          alignItems="center"
          px={3}
          py={4}
          sx={{ gap: 1, textAlign: 'center' }}
        >
          <Box sx={{ color: 'fg.muted', display: 'flex' }}>
            <FileIcon size={24} />
          </Box>
          <Text sx={{ fontSize: 1, fontWeight: 'semibold' }}>
            {INVOICE_APPROVAL_WORDS.empty}
          </Text>
          <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
            {INVOICE_APPROVAL_WORDS.emptyHint}
          </Text>
        </Box>
      ) : (
        <Box px={3} pt={2} pb={3}>
          <Text as="p" sx={{ mt: 0, mb: 2, fontSize: 1, color: 'fg.muted' }}>
            {INVOICE_APPROVAL_WORDS.subtitle}
          </Text>
          <CardTable<Invoice>
            caption={INVOICE_APPROVAL_WORDS.caption(
              shown.invoices.length,
              shown.drafts,
            )}
            rows={shown.invoices}
            rowKey={invoice => invoice.id}
            columns={[
              {
                key: 'number',
                title: INVOICE_APPROVAL_WORDS.columns.number,
                cell: invoice => (
                  <Text
                    sx={{
                      fontWeight: 'semibold',
                      color: invoice.number ? 'fg.default' : 'fg.muted',
                      ...numeric,
                    }}
                  >
                    {invoice.number || INVOICE_APPROVAL_WORDS.draftNumber}
                  </Text>
                ),
              },
              {
                key: 'partner',
                title: INVOICE_APPROVAL_WORDS.columns.partner,
                cell: invoice => invoice.partner,
              },
              {
                key: 'date',
                title: INVOICE_APPROVAL_WORDS.columns.date,
                cell: invoice => <Text sx={numeric}>{invoice.date}</Text>,
              },
              {
                key: 'due',
                title: INVOICE_APPROVAL_WORDS.columns.due,
                cell: invoice => <Text sx={numeric}>{invoice.dueDate}</Text>,
              },
              {
                key: 'total',
                title: INVOICE_APPROVAL_WORDS.columns.total,
                align: 'right',
                cell: invoice => (
                  <Text sx={numeric}>
                    {money(invoice.total, invoice.currency)}
                  </Text>
                ),
              },
              {
                key: 'state',
                title: INVOICE_APPROVAL_WORDS.columns.state,
                cell: invoice => <StateLabel state={invoice.state} />,
              },
              {
                key: 'payment',
                title: INVOICE_APPROVAL_WORDS.columns.payment,
                cell: invoice => <PaymentLabel state={invoice.paymentState} />,
              },
              {
                key: 'action',
                title: INVOICE_APPROVAL_WORDS.columns.action,
                align: 'right',
                cell: invoice => {
                  if (approved.has(invoice.id) && invoice.state === 'draft') {
                    return (
                      <Box
                        display="inline-flex"
                        alignItems="center"
                        sx={{ gap: 1, color: 'fg.muted', fontSize: 0 }}
                      >
                        <PaperAirplaneIcon size={12} />
                        <span>{INVOICE_APPROVAL_WORDS.sent}</span>
                      </Box>
                    );
                  }
                  if (approvable && canApprove(invoice, approved)) {
                    return (
                      <Button
                        size="small"
                        variant="primary"
                        leadingVisual={CheckIcon}
                        aria-label={INVOICE_APPROVAL_WORDS.approveLabel(
                          invoice.number ||
                            `${INVOICE_APPROVAL_WORDS.draftNumber} ${invoice.id}`,
                        )}
                        onClick={() => approve(invoice)}
                      >
                        {INVOICE_APPROVAL_WORDS.approve}
                      </Button>
                    );
                  }
                  return null;
                },
              },
            ]}
            footer={
              shown.draftTotals.length > 0 ? (
                <tr>
                  <Box
                    as="td"
                    colSpan={4}
                    px={2}
                    py={1}
                    sx={{ fontWeight: 'semibold', fontSize: 1 }}
                  >
                    {INVOICE_APPROVAL_WORDS.draftsTotal}
                  </Box>
                  <Box
                    as="td"
                    px={2}
                    py={1}
                    sx={{
                      textAlign: 'right',
                      fontWeight: 'semibold',
                      fontSize: 1,
                      ...numeric,
                    }}
                  >
                    {shown.draftTotals.map(({ currency, total }) => (
                      <Box key={currency || '-'}>{money(total, currency)}</Box>
                    ))}
                  </Box>
                  <Box as="td" colSpan={3} />
                </tr>
              ) : undefined
            }
          />
        </Box>
      )}
    </Card>
  );
}

export const InvoiceApprovalPlugin = defineToolCardPlugin({
  id: 'invoice-approval',
  displayName: 'Invoice approval',
  description:
    'The invoices of the session’s company, with Approve on each draft; the agent posts the approved ones.',
  octicon: 'file',
  emoji: '\u{1F9FE}',
  tools: ['show_invoices'],
  Card: InvoiceApprovalCard,
});

export {
  canApprove,
  invoiceApproval,
  readInvoices,
  type Invoice,
  type Invoices,
  type InvoiceState,
  type PaymentState,
} from './read';
export default InvoiceApprovalPlugin;
