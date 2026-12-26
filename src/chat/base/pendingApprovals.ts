/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The approvals a conversation says wait, one row per call.
 *
 * One question reaches the page twice: from the runtime whose run asks it,
 * and from the platform, which every other surface reads. They are one wait,
 * so one row: the platform's, whose id a decision is sent under.
 *
 * @module chat/base/pendingApprovals
 */

import type { AgentStreamToolApprovalPayload } from '../../types/stream';

const sameCall = (
  one: AgentStreamToolApprovalPayload,
  other: AgentStreamToolApprovalPayload,
  signature: (approval: AgentStreamToolApprovalPayload) => string,
): boolean =>
  one.tool_call_id && other.tool_call_id
    ? one.tool_call_id === other.tool_call_id
    : // One of them does not say its call: the same tool, asked the same, by
      // the other side.
      Boolean(one.platform) !== Boolean(other.platform) &&
      signature(one) === signature(other);

/** `approvals` with each call once, in their order. */
export function oneRowPerCall(
  approvals: readonly AgentStreamToolApprovalPayload[],
  signature: (approval: AgentStreamToolApprovalPayload) => string,
): AgentStreamToolApprovalPayload[] {
  const rows: AgentStreamToolApprovalPayload[] = [];
  for (const approval of approvals) {
    const at = rows.findIndex(row => sameCall(row, approval, signature));
    if (at < 0) {
      rows.push(approval);
    } else if (approval.platform && !rows[at].platform) {
      rows[at] = approval;
    }
  }
  return rows;
}
