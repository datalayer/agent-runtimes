/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Whether a tool approval's decision is followed by a run the page starts.
 *
 * A runtime asks an approval in one of two ways. It holds the run: the tool
 * waits on the decision and the same stream goes on once it is said, so the
 * page starts nothing (a second run would be given nothing new to answer, and
 * the runtime refuses a history that does not end with a request). Or it
 * ends the run with the call left pending (`inProgress`): the page then
 * continues with the decision.
 *
 * Read from the run, never from the tool's name: an MCP server's tool is
 * named `server__tool` by some toolsets and `tool` alone by others.
 *
 * @module chat/base/approvalContinuation
 */

/** What is known of the call when its approval is decided. */
export type ApprovalDecided = {
  /** The call was left pending by a run that ended (`inProgress`). */
  leftPending: boolean;
  /** The run that asked is still streaming. */
  runUnderWay: boolean;
};

/** Whether the page continues the conversation with the decision. */
export function approvalStartsARun(decided: ApprovalDecided): boolean {
  return decided.leftPending || !decided.runUnderWay;
}
