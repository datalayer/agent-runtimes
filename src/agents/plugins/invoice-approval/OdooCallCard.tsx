/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * How a call to Odoo ended, in a sentence: an invoice posted, a post that
 * waits for an approval, one that is refused — never the tool's raw error. A
 * call that answered what was asked keeps the chat's own row, and so does one
 * the chat itself asks the person to approve: its Approve and Deny are there.
 *
 * @module agents/plugins/invoice-approval/OdooCallCard
 */

import type { ComponentType, JSX } from 'react';
import { Spinner, Text } from '@primer/react';
import {
  AlertIcon,
  CheckCircleIcon,
  ClockIcon,
  ShieldLockIcon,
  XCircleIcon,
} from '@primer/octicons-react';
import { Box, Card, type CardVariant } from '@datalayer/primer-addons';
import { useChatLanguage } from '../../../chat/ChatLanguage';
import { useAgentRuntimeStore } from '../../../stores/agentRuntimeStore';
import type { ToolCallRenderContext } from '../../../types/chat';
import {
  record,
  records,
  toolPattern,
  words as text,
} from '../../toolCards/kit';
import { useToolCalls } from '../../toolCards/toolResults';
import { callOutcome, readingFailed } from './read';
import { INVOICE_WORDS, invoiceLanguage } from './words';

/** The tool that posts a draft. */
export const POST_TOOL = 'odoo_accounting_post_invoice';

export const POSTS = toolPattern(POST_TOOL);

function Said({
  icon: Icon,
  tone,
  variant = 'default',
  says,
  more = [],
  busy = false,
  end,
}: {
  icon?: ComponentType<{ size?: number }>;
  tone: string;
  variant?: CardVariant;
  says: string;
  more?: string[];
  busy?: boolean;
  /** How it ended, for a test and a style of the host's. */
  end: string;
}): JSX.Element {
  return (
    <Card
      role="status"
      aria-busy={busy || undefined}
      data-odoo-call={end}
      variant={variant}
      border
      shadow="none"
      display="flex"
      alignItems="flex-start"
      my={2}
      px={3}
      py={2}
      maxWidth={640}
      sx={{ gap: 2 }}
    >
      <Box color={tone} flexShrink={0} pt="2px" aria-hidden="true">
        {Icon ? <Icon size={16} /> : <Spinner size="small" srText={null} />}
      </Box>
      <Box minWidth={0}>
        <Text sx={{ display: 'block', fontSize: 1, color: 'fg.default' }}>
          {says}
        </Text>
        {more.filter(Boolean).map(line => (
          <Text
            key={line}
            sx={{
              display: 'block',
              fontSize: 0,
              color: 'fg.muted',
              overflowWrap: 'anywhere',
            }}
          >
            {line}
          </Text>
        ))}
      </Box>
    </Card>
  );
}

export function OdooCallCard({
  context,
}: {
  context: ToolCallRenderContext;
}): JSX.Element {
  const words = INVOICE_WORDS[invoiceLanguage(useChatLanguage())];
  const lists = useToolCalls(['show_invoices']);
  const asked = useAgentRuntimeStore(state =>
    state.approvals.some(
      approval =>
        approval.status === 'pending' && POSTS.test(approval.tool_name ?? ''),
    ),
  );
  const posts = POSTS.test(context.toolName);
  const running =
    context.status === 'inProgress' || context.status === 'executing';
  if (running) {
    if (!posts) {
      return <>{context.defaultUI}</>;
    }
    const held = record(context.result)?.pending_approval === true || asked;
    return held ? (
      <>
        <Said
          icon={ClockIcon}
          tone="attention.fg"
          variant="attention"
          says={words.post.waiting}
          end="waiting"
        />
        {context.defaultUI}
      </>
    ) : (
      <Said tone="fg.muted" says={words.post.posting} busy end="running" />
    );
  }
  const error =
    context.status === 'error' ? context.error || 'failed' : undefined;
  const { end, reason } = callOutcome(context.result, error);
  if (end === 'declined') {
    return (
      <Said
        icon={XCircleIcon}
        tone="fg.muted"
        says={posts ? words.post.declined : words.declined}
        more={[reason]}
        end={end}
      />
    );
  }
  if (end === 'refused') {
    return (
      <Said
        icon={ShieldLockIcon}
        tone="attention.fg"
        variant="attention"
        says={posts ? words.post.refused : words.refused}
        more={[reason, words.ask]}
        end={end}
      />
    );
  }
  if (!posts) {
    // What the tool said stays one press away, in the chat's own row.
    return readingFailed(context.result, error) ? (
      <>
        <Said
          icon={AlertIcon}
          tone="danger.fg"
          says={words.failed}
          end="failed"
        />
        {context.defaultUI}
      </>
    ) : (
      <>{context.defaultUI}</>
    );
  }
  if (end === 'waiting') {
    return (
      <Said
        icon={ClockIcon}
        tone="attention.fg"
        variant="attention"
        says={words.post.waiting}
        end={end}
      />
    );
  }
  if (end === 'failed') {
    return (
      <Said
        icon={AlertIcon}
        tone="danger.fg"
        says={words.post.failed}
        end={end}
      />
    );
  }
  // Its number and partner, as the last card that listed it named them.
  const id = text(context.args.invoice_id);
  const listed = lists
    .flatMap(call => records(record(call.result)?.invoices))
    .filter(invoice => text(invoice.id) === id)
    .pop();
  return (
    <Said
      icon={CheckCircleIcon}
      tone="success.fg"
      says={words.post.posted(
        listed
          ? [text(listed.number), text(listed.partner)]
              .filter(Boolean)
              .join(' · ')
          : '',
      )}
      end="posted"
    />
  );
}
