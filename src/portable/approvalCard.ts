/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An approval as every card says it: the shared controller
 * and prop contract under the web's *Waiting for you* and Datalayer Mobile's
 * Inbox and detail. A message to send is shown whole — its recipients,
 * subject and body — and anything else is every argument the tool gave,
 * complete (the raw fallback), the runtime's own notes said apart as *why it
 * asked*. A renderer owns its markup and its buttons, never these words.
 *
 * @module portable/approvalCard
 */

import {
  approveHint,
  approveLabel,
  cutOf,
  messageOfApproval,
  seatOfApproval,
  seatSaid,
  standsOf,
  whyAsked,
  withoutNotes,
  type ApprovalArgs,
  type MessageAsked,
  type SeatSource,
} from './approvals';

/** What every approval card says. */
export const APPROVAL_CARD_WORDS = {
  to: 'To',
  cc: 'Cc',
  bcc: 'Bcc',
  subject: 'Subject',
  forwards: 'It forwards a message you received.',
  replies: 'A reply, in its conversation.',
  arguments: 'What it would do',
  why: 'Why it asked',
  noArguments: 'It gave no arguments.',
  cut: 'Only the beginning is shown',
} as const;

/** An approval's tool and arguments, under either naming. */
export type ApprovalCardSource = ApprovalArgs &
  SeatSource & {
    tool_name?: string;
    toolName?: string;
  };

/** What a card shows of one approval. */
export type ApprovalCard = {
  /** The tool as an action, in words: `send_email` → `Send email`. */
  action: string;
  /** Why it asked (its Rule or check), or `''`. */
  why: string;
  /** The team seat that asked, said (*The coder seat of the coding-agents team*), or `''`. */
  seat: string;
  /** A message to send, as it was filed; `null` for anything else. */
  message: MessageAsked | null;
  /** Every argument, complete, when it is not a message. */
  raw: string;
  /** The arguments shown cut, in a sentence every card says beside them, the message's body too; `''` when all are whole. */
  cut: string;
  /** What an approval stands for in its conversation: the tool's full name, its server first, or `skill:<id>`; `''` when it covers this call alone. */
  stands: string;
  /** The label of the answer that approves: *Approve for this conversation* when it stands. */
  approve: string;
  /** What approving does beyond this call, naming the tool; `''` when nothing. */
  approveHint: string;
  /** One line for a list row: the seat that asked, then a message's recipients and subject (never its body), else why. */
  summary: string;
};

/** The props of an approval card, on every platform. */
export type ApprovalCardProps = {
  card: ApprovalCard;
  status: string;
  /** A decision being sent: both buttons wait. */
  busy?: boolean;
  onApprove?: () => void;
  onReject?: () => void;
};

const argsOf = (approval: ApprovalCardSource): Record<string, unknown> =>
  (approval.tool_args ?? approval.toolArgs ?? {}) as Record<string, unknown>;

/** `send_email` → `Send email`. */
export const actionOf = (toolName: string): string => {
  const words = toolName.replace(/[_-]+/g, ' ').trim();
  return words ? words[0].toUpperCase() + words.slice(1) : 'An action';
};

/** Every argument, complete, as the raw fallback; the runtime's own notes are none of them. */
export function argumentsShown(approval: ApprovalCardSource): string {
  const visible = withoutNotes(argsOf(approval));
  return Object.keys(visible).length === 0
    ? APPROVAL_CARD_WORDS.noArguments
    : JSON.stringify(visible, null, 2);
}

/** *Only the beginning is shown: body, text.* of the arguments shown cut; `''` of none. In the chat's language with its `words`. */
export const cutSaid = (
  args: Record<string, unknown>,
  words: string = APPROVAL_CARD_WORDS.cut,
): string => {
  const names = cutOf(args);
  return names.length ? `${words}: ${names.join(', ')}.` : '';
};

/** What a card shows of an approval. */
export function approvalCardOf(approval: ApprovalCardSource): ApprovalCard {
  const message = messageOfApproval(approval);
  const why = whyAsked(approval);
  const asker = seatOfApproval(approval);
  const seat = asker ? seatSaid(asker) : '';
  const stands = standsOf(approval);
  const said = message
    ? message.subject
      ? `${message.to} · ${message.subject}`
      : message.to
    : why;
  return {
    action: actionOf(String(approval.tool_name ?? approval.toolName ?? '')),
    why,
    seat,
    message,
    raw: message ? '' : argumentsShown(approval),
    cut: cutSaid(argsOf(approval)),
    stands,
    approve: approveLabel(stands),
    approveHint: approveHint(stands),
    summary: [seat, said].filter(Boolean).join(' · '),
  };
}
