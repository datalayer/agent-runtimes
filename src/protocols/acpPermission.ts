/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a person's answer to an ACP permission request
 * (`session/request_permission`) is sent as.
 *
 * An approval selects an option that allows the call once, a rejection the
 * option that rejects it once, a cancel is the `cancelled` outcome. Nothing
 * here selects an option the person did not choose: no first option, no
 * standing one (`allow_always`, `reject_always`) unless it is named.
 *
 * @module protocols/acpPermission
 */

import type { PermissionOption } from '@agentclientprotocol/sdk';
import type { ToolExecutionResult } from '../types/tools';

/** What the person answered a permission request. */
export type PermissionDecision = 'approve' | 'reject' | 'cancel';

/** The outcome of a `session/request_permission`, as ACP takes it. */
export type PermissionOutcome =
  { outcome: 'selected'; optionId: string } | { outcome: 'cancelled' };

const ALLOWS = ['allow_once', 'allow_always'];

/**
 * The outcome a decision is sent as, among the options the agent offered.
 *
 * - `approve`: the option named (`optionId`), which must be offered and
 *   allow; unnamed, the option that allows once. An approval the options
 *   cannot say throws: nothing else is selected in its place.
 * - `reject`: the option that rejects once; `cancelled` when the agent
 *   offered none, so the call does not run either way.
 * - `cancel`: `cancelled`.
 */
export function permissionOutcome(
  options: PermissionOption[],
  decision: PermissionDecision,
  optionId?: string,
): PermissionOutcome {
  if (decision === 'cancel') {
    return { outcome: 'cancelled' };
  }
  if (decision === 'reject') {
    const rejects = options.find(option => option.kind === 'reject_once');
    return rejects
      ? { outcome: 'selected', optionId: rejects.optionId }
      : { outcome: 'cancelled' };
  }
  const allows = optionId
    ? options.find(
        option => option.optionId === optionId && ALLOWS.includes(option.kind),
      )
    : options.find(option => option.kind === 'allow_once');
  if (!allows) {
    throw new Error(
      optionId
        ? `The agent offered no option ${optionId} that allows this call.`
        : 'The agent offered no option that allows this call once.',
    );
  }
  return { outcome: 'selected', optionId: allows.optionId };
}

/**
 * The decision a tool result carries for the permission request of its
 * call: an approval only when it says `approved: true`, a cancel when it
 * says `cancelled: true`, a rejection otherwise — a failure, a result with
 * no decision in it.
 */
export function decisionOfToolResult(
  result: ToolExecutionResult,
): PermissionDecision {
  const said =
    result.result && typeof result.result === 'object'
      ? (result.result as Record<string, unknown>)
      : {};
  if (said.cancelled === true) {
    return 'cancel';
  }
  return said.approved === true && result.success ? 'approve' : 'reject';
}
