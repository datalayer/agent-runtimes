/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-invoice-approval` — the invoices of the session's
 * company, as the agent read them in Odoo: what is still due and what of it is
 * overdue, then each invoice, the overdue ones first, with **Details** and, on
 * a draft, **Approve**. Each press is the person's next turn; the card itself
 * calls no tool, so a post goes through the gateway under the person's session
 * and its approval hold. A posted invoice has no Approve. The company is the
 * one the agent names, never one the card lets the person switch to. Under the
 * last list, the two or three requests that fit it.
 *
 * Draws `show_invoices`, and how the calls to Odoo it goes with ended: an
 * invoice posted, one that waits, what a policy refuses, each in a sentence
 * (`OdooCallCard`). In French or English, as the chat speaks.
 *
 * @module agents/plugins/invoice-approval
 */

import type { JSX } from 'react';
import { useMemo, useRef, useState } from 'react';
import { Box, Card } from '@datalayer/primer-addons';
import { Button, Label, Text } from '@primer/react';
import {
  CheckIcon,
  FileIcon,
  OrganizationIcon,
  PaperAirplaneIcon,
} from '@primer/octicons-react';
import { useChatLanguage } from '../../../chat/ChatLanguage';
import { useAgentRuntimeStore } from '../../../stores/agentRuntimeStore';
import type { ToolCallRenderContext } from '../../../types/chat';
import {
  CardSkeleton,
  cardData,
  defineToolCardPlugin,
  submitCard,
  toolPattern,
  useToolCardBusy,
  useToolCardSend,
  words as text,
} from '../../toolCards/kit';
import { useLatestToolCall, useToolCalls } from '../../toolCards/toolResults';
import { accountingActions } from '../accounting-actions/actions';
import { InvoiceTable, Totals, nameOfInvoice } from './InvoiceTable';
import { OdooCallCard, POSTS, POST_TOOL } from './OdooCallCard';
import {
  callOutcome,
  canApprove,
  followUpsOf,
  invoiceApproval,
  readInvoices,
  type CallOutcome,
  type FollowUp,
  type Invoice,
  type Invoices,
} from './read';
import {
  APPROVAL_FORM,
  INVOICE_WORDS,
  invoiceLanguage,
  type InvoiceLanguage,
  type InvoiceWords,
} from './words';

export const INVOICE_APPROVAL_PLUGIN_NAME =
  '@datalayer/agent-plugin-invoice-approval';

const SHOWS = toolPattern('show_invoices');

function InvoicesHeader({
  shown,
  words,
}: {
  shown: Invoices;
  words: InvoiceWords;
}): JSX.Element {
  return (
    <Box
      display="flex"
      alignItems="center"
      flexWrap="wrap"
      px={3}
      py={2}
      borderBottom="1px solid"
      borderColor="border.muted"
      sx={{ gap: 2, minWidth: 0 }}
    >
      <Box color="fg.muted" display="flex" aria-hidden="true">
        <FileIcon size={16} />
      </Box>
      <Text as="h4" sx={{ m: 0, fontSize: 2, fontWeight: 'semibold' }}>
        {words.title[shown.kind]}
      </Text>
      {shown.company ? (
        <Box
          data-invoice-company=""
          display="flex"
          alignItems="center"
          color="fg.muted"
          minWidth={0}
          sx={{ gap: 1 }}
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
            {shown.company}
          </Text>
        </Box>
      ) : null}
      <Box flex={1} />
      {shown.overdue > 0 ? (
        <Label variant="danger">{words.overdue(shown.overdue)}</Label>
      ) : null}
      {shown.drafts > 0 ? (
        <Label variant="attention">{words.toApprove(shown.drafts)}</Label>
      ) : null}
    </Box>
  );
}

/** What is still due, and the overdue part of it. */
function DueSummary({
  shown,
  words,
  language,
}: {
  shown: Invoices;
  words: InvoiceWords;
  language: InvoiceLanguage;
}): JSX.Element | null {
  // Bills and customer invoices together: one is paid, the other received, and no sum of the two says anything.
  if (shown.dueTotals.length === 0 || shown.kind === 'mixed') {
    return null;
  }
  return (
    <Box px={3} pt={3} pb={2}>
      <Box as="dl" display="flex" flexWrap="wrap" m={0} sx={{ gap: 4 }}>
        {[
          { says: words.stillDue, totals: shown.dueTotals },
          { says: words.ofWhichOverdue, totals: shown.overdueTotals },
        ]
          .filter(({ totals }) => totals.length > 0)
          .map(({ says, totals }) => (
            <div key={says}>
              <Text as="dt" sx={{ fontSize: 0, color: 'fg.muted' }}>
                {says}
              </Text>
              <Text as="dd" sx={{ m: 0, fontSize: 3, fontWeight: 'semibold' }}>
                <Totals totals={totals} language={language} />
              </Text>
            </div>
          ))}
      </Box>
      {shown.someUnknown ? (
        <Text as="p" sx={{ mt: 1, mb: 0, fontSize: 0, color: 'fg.muted' }}>
          {words.someUnknown}
        </Text>
      ) : null}
    </Box>
  );
}

type RowState = CallOutcome['end'] | 'sent';

/** Where the approval of an invoice is: on its way, then as a person, a policy or Odoo answered it. */
function ApprovalState({
  state,
  reason,
  words,
}: {
  state: RowState;
  reason: string;
  words: InvoiceWords;
}): JSX.Element {
  if (state === 'sent') {
    return (
      <Box
        display="inline-flex"
        alignItems="center"
        sx={{ gap: 1, color: 'fg.muted', fontSize: 0 }}
      >
        <PaperAirplaneIcon size={12} />
        <span>{words.sent}</span>
      </Box>
    );
  }
  const [variant, says] = {
    data: ['success', words.posted],
    waiting: ['attention', words.waitingRow],
    declined: ['secondary', words.declinedRow],
    refused: ['attention', words.refusedRow],
    failed: ['danger', words.failedRow],
  }[state] as ['success' | 'attention' | 'secondary' | 'danger', string];
  return (
    <Box display="inline-block" maxWidth={240}>
      <Label variant={variant}>{says}</Label>
      {reason ? (
        <Text
          sx={{
            display: 'block',
            mt: 1,
            fontSize: 0,
            color: 'fg.muted',
            overflowWrap: 'anywhere',
          }}
        >
          {reason}
        </Text>
      ) : null}
    </Box>
  );
}

function NoInvoice({ words }: { words: InvoiceWords }): JSX.Element {
  return (
    <Box
      data-invoice-empty=""
      display="flex"
      flexDirection="column"
      alignItems="center"
      px={3}
      py={4}
      sx={{ gap: 1, textAlign: 'center' }}
    >
      <Box color="fg.muted" display="flex" aria-hidden="true">
        <FileIcon size={24} />
      </Box>
      <Text sx={{ fontSize: 1, fontWeight: 'semibold' }}>{words.empty}</Text>
      <Text sx={{ fontSize: 1, color: 'fg.muted' }}>{words.emptyHint}</Text>
    </Box>
  );
}

/** The follow-up's words and request, in the card's language. */
function followUpOf(
  next: FollowUp,
  shown: Invoices,
  words: InvoiceWords,
  language: InvoiceLanguage,
): { label: string; prompt: string } {
  switch (next) {
    case 'overdue':
      return {
        label: words.onlyOverdue,
        prompt: words.onlyOverduePrompt(shown.kind),
      };
    case 'partner':
      return {
        label: words.byPartner[shown.kind],
        prompt: words.byPartnerPrompt(shown.kind),
      };
    default: {
      // The same request as its button over the composer.
      const id = next === 'drafts' ? 'drafts' : 'unpaid-bills';
      const [action] = accountingActions({ actions: [{ id }] }, language);
      return action;
    }
  }
}

export function InvoicesCard({
  context,
}: {
  context: ToolCallRenderContext;
}): JSX.Element {
  const send = useToolCardSend();
  const busy = useToolCardBusy();
  const language = invoiceLanguage(useChatLanguage());
  const words = INVOICE_WORDS[language];
  const latest = useLatestToolCall(['show_invoices']);
  const posts = useToolCalls([POST_TOOL], { ended: true });
  const approvals = useAgentRuntimeStore(state => state.approvals);
  // The approvals sent from this card, by the invoice's Odoo id: the last post of it known then.
  const [sent, setSent] = useState<ReadonlyMap<string, number>>(new Map());
  // The same at once: a second press lands before the card is drawn again.
  const inFlight = useRef(new Map<string, number>());
  // The last post of each invoice, by its Odoo id.
  const ended = useMemo(
    () => new Map(posts.map(call => [text(call.args.invoice_id), call])),
    [posts],
  );
  // The invoices whose post waits for a confirmation.
  const held = useMemo(
    () =>
      new Set(
        approvals
          .filter(
            approval =>
              approval.status === 'pending' &&
              POSTS.test(approval.tool_name ?? ''),
          )
          .map(approval => text(approval.tool_args?.invoice_id)),
      ),
    [approvals],
  );
  const read = cardData(context);
  if (!read) {
    return <>{context.defaultUI}</>;
  }
  const shown = readInvoices(read.data);
  if (shown.invoices.length === 0 && !read.done) {
    return <CardSkeleton label={words.writing} />;
  }
  const speaks = Boolean(send) && read.done;
  const ask = (prompt: string) => {
    if (!busy) {
      send?.(prompt);
    }
  };
  /** Where the approval of an invoice is; nothing when none was sent. */
  const stateOf = (
    invoice: Invoice,
  ): { state: RowState; reason: string } | undefined => {
    if (held.has(invoice.id)) {
      return { state: 'waiting', reason: '' };
    }
    const call = ended.get(invoice.id);
    const since = sent.get(invoice.id);
    if (since !== undefined && (call?.order ?? 0) <= since) {
      return { state: 'sent', reason: '' };
    }
    if (!call) {
      return undefined;
    }
    const { end, reason } = callOutcome(call.result, call.error);
    return { state: end, reason };
  };
  const approve = (invoice: Invoice) => {
    const last = ended.get(invoice.id)?.order ?? 0;
    const since = inFlight.current.get(invoice.id);
    if (since !== undefined && last <= since) {
      return;
    }
    if (
      !busy &&
      submitCard(send, {
        title: APPROVAL_FORM,
        values: invoiceApproval(
          invoice,
          shown.company,
          language === 'fr' ? 'French' : undefined,
        ),
      })
    ) {
      inFlight.current.set(invoice.id, last);
      setSent(current => new Map(current).set(invoice.id, last));
    }
  };
  const actions = (invoice: Invoice) => {
    const name = nameOfInvoice(invoice, words);
    const approval = canApprove(invoice) ? stateOf(invoice) : undefined;
    // One at a time: again only once a person, a policy or Odoo said no.
    const may =
      canApprove(invoice) &&
      (!approval || ['declined', 'refused', 'failed'].includes(approval.state));
    return (
      <Box
        display="inline-flex"
        alignItems="center"
        flexWrap="wrap"
        justifyContent="flex-end"
        sx={{ gap: 2 }}
      >
        {approval ? <ApprovalState {...approval} words={words} /> : null}
        <Button
          size="small"
          variant="invisible"
          aria-disabled={busy || undefined}
          aria-label={words.detailsLabel(name)}
          onClick={() => ask(words.detailsPrompt(name, invoice.id))}
        >
          {words.details}
        </Button>
        {may ? (
          <Button
            size="small"
            leadingVisual={CheckIcon}
            aria-disabled={busy || undefined}
            aria-label={words.approveLabel(name)}
            onClick={() => approve(invoice)}
          >
            {words.approve}
          </Button>
        ) : null}
      </Box>
    );
  };
  // Under the last list only: what fitted an older one is stale.
  const next =
    speaks && (!latest || latest.toolCallId === context.toolCallId)
      ? followUpsOf(shown).map(each => followUpOf(each, shown, words, language))
      : [];
  return (
    <Card
      as="section"
      aria-label={words.region(words.title[shown.kind], shown.company)}
      data-invoice-approval=""
      border
      shadow="none"
      overflow="hidden"
      my={2}
      width="100%"
      maxWidth={860}
      sx={{
        // The table is laid out for the card's own width, a phone's or a side panel's.
        containerType: 'inline-size',
        '& button[aria-disabled="true"]': { opacity: 0.5, cursor: 'default' },
      }}
    >
      <InvoicesHeader shown={shown} words={words} />
      {shown.invoices.length === 0 ? (
        <NoInvoice words={words} />
      ) : (
        <>
          <DueSummary shown={shown} words={words} language={language} />
          {shown.drafts > 0 ? (
            <Text
              as="p"
              sx={{ px: 3, pt: 2, m: 0, fontSize: 1, color: 'fg.muted' }}
            >
              {words.subtitle}
            </Text>
          ) : null}
          <InvoiceTable
            shown={shown}
            words={words}
            language={language}
            actions={speaks ? actions : undefined}
          />
        </>
      )}
      {next.length > 0 ? (
        <Box
          role="group"
          aria-label={words.followUps}
          data-invoice-follow-ups=""
          display="flex"
          flexWrap="wrap"
          px={3}
          py={2}
          borderTop="1px solid"
          borderColor="border.muted"
          sx={{ gap: 2 }}
        >
          {next.map(({ label, prompt }) => (
            <Button
              key={label}
              size="small"
              aria-disabled={busy || undefined}
              onClick={() => ask(prompt)}
            >
              {label}
            </Button>
          ))}
        </Box>
      ) : null}
    </Card>
  );
}

/** The list, or how the call to Odoo ended. */
export function InvoiceApprovalCard({
  context,
}: {
  context: ToolCallRenderContext;
}): JSX.Element {
  return SHOWS.test(context.toolName) ? (
    <InvoicesCard context={context} />
  ) : (
    <OdooCallCard context={context} />
  );
}

export const InvoiceApprovalPlugin = defineToolCardPlugin({
  id: 'invoice-approval',
  displayName: 'Invoice approval',
  description:
    'The invoices of the session’s company, the overdue first, with Approve on each draft; the agent posts the approved ones.',
  octicon: 'file',
  emoji: '\u{1F9FE}',
  tools: [
    'show_invoices',
    POST_TOOL,
    'odoo_accounting_list_invoices',
    'odoo_accounting_get_invoice',
    'odoo_list_companies',
    'odoo_get_context',
  ],
  Card: InvoiceApprovalCard,
});

export {
  callOutcome,
  canApprove,
  followUpsOf,
  invoiceApproval,
  readInvoices,
  type Invoice,
  type Invoices,
  type InvoiceState,
  type PaymentState,
} from './read';
export { APPROVAL_FORM, INVOICE_WORDS } from './words';
export default InvoiceApprovalPlugin;
