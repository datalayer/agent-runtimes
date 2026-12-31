/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a session's ui socket tells of its agent team and of the tasks its
 * MCP tool calls became:
 *
 * - `{team_event: {name, session, event_id, changes, gap, data}}` (a `meta`
 *   op of id `team_event:<name>`): something happened in the team at the
 *   Datalayer MCP server (a member joined, left or said what it is doing, an
 *   item of the board changed). `changes` names what a page reads again
 *   (`members` or `board`), `session` the team's session
 *   (`<AGENT>:<SESSION>`): only a chat of that session says the change.
 * - `{mcp_task: {task_id, server, status, message, waits_for, to}}` (a `meta`
 *   op of id `mcp_task:<task id>`): a task changed. One that waits for
 *   somebody (`waits_for`) is a line under the messages, "Researcher (agent)
 *   waits for Ann", until the task goes on or ends. `to` is the member a
 *   message was sent to, when the task is a message to one.
 *
 * Pure: the chat applies it to what it draws. A malformed op throws.
 *
 * @module chat/presence/teamOps
 */

import type { UiOp } from '@datalayer/reactor/ui';

/** The body's one key of each op. */
export const TEAM_EVENT_OP = 'team_event';
export const MCP_TASK_OP = 'mcp_task';

/** What an event of a team changes for a page. */
export type TeamChange = 'members' | 'board';

const TEAM_CHANGES: readonly TeamChange[] = ['members', 'board'];

/** An event of an agent team, as the op says it. */
export interface TeamEventTold {
  name: string;
  /** The team's session, `<AGENT>:<SESSION>`. */
  session: string;
  changes: TeamChange[];
  /** Whether occurrences were skipped: the page reads again all the same. */
  gap: boolean;
}

/** A task of an MCP tool call, as the op says it now. */
export interface McpTaskTold {
  taskId: string;
  server: string;
  status: string;
  message: string;
  /** Who has to answer before it goes on; `''` when nobody is waited for. */
  waitsFor: string;
  /** The member a message was sent to, when the task is one; `''` otherwise. */
  to: string;
}

const record = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;

const text = (value: unknown): string =>
  typeof value === 'string' ? value : '';

/**
 * The event of a team an op says, or `null` for any other op.
 *
 * Throws for one that names no session or nothing a page reads again.
 */
export function teamEventOf(op: UiOp): TeamEventTold | null {
  if (op.op !== 'meta' || !(TEAM_EVENT_OP in op.body)) {
    return null;
  }
  const said = record(op.body[TEAM_EVENT_OP]) ?? {};
  const changes = Array.isArray(said.changes)
    ? TEAM_CHANGES.filter(change =>
        (said.changes as unknown[]).includes(change),
      )
    : [];
  if (!text(said.session) || changes.length === 0) {
    throw new Error(
      `A ${TEAM_EVENT_OP} op says no change of a session: ${JSON.stringify(op.body)}`,
    );
  }
  return {
    name: text(said.name),
    session: text(said.session),
    changes,
    gap: said.gap === true,
  };
}

/**
 * Whether a team's session (`<AGENT>:<SESSION>`) is the session a chat
 * shows (its uid): an event of another team's session changes nothing of it.
 */
export function isOfSession(address: string, sessionUid: string): boolean {
  const uid = address.slice(address.lastIndexOf(':') + 1);
  return (
    !!uid && !!sessionUid && uid.toUpperCase() === sessionUid.toUpperCase()
  );
}

/**
 * The task an op says, or `null` for any other op.
 *
 * Throws for one that names no task or no status.
 */
export function mcpTaskOf(op: UiOp): McpTaskTold | null {
  if (op.op !== 'meta' || !(MCP_TASK_OP in op.body)) {
    return null;
  }
  const said = record(op.body[MCP_TASK_OP]) ?? {};
  if (!text(said.task_id) || !text(said.status)) {
    throw new Error(
      `An ${MCP_TASK_OP} op says no task: ${JSON.stringify(op.body)}`,
    );
  }
  return {
    taskId: text(said.task_id),
    server: text(said.server),
    status: text(said.status),
    message: text(said.message),
    waitsFor: text(said.waits_for).trim(),
    to: text(said.to).toUpperCase(),
  };
}

const ENDED: ReadonlySet<string> = new Set([
  'completed',
  'failed',
  'cancelled',
]);

/**
 * The tasks that wait for somebody after one changed: a task that waits is
 * kept (its latest word), one that goes on or ended leaves.
 */
export function withTaskWaiting(
  waiting: readonly McpTaskTold[],
  told: McpTaskTold,
): McpTaskTold[] {
  const waits = !!told.waitsFor && !ENDED.has(told.status);
  const at = waiting.findIndex(one => one.taskId === told.taskId);
  if (!waits) {
    return at < 0
      ? (waiting as McpTaskTold[])
      : waiting.filter(one => one.taskId !== told.taskId);
  }
  return at < 0
    ? [...waiting, told]
    : waiting.map((one, index) => (index === at ? told : one));
}

/**
 * The line of a task that waits: who waits (the member it was sent to, by
 * the name the page knows it, else the task), and for whom.
 */
export function taskWaitingLine(
  task: McpTaskTold,
  nameOf: (agentUid: string) => string | undefined,
): string {
  const name = task.to ? nameOf(task.to) : undefined;
  const who = name ? `${name} (agent)` : 'A task';
  return `${who} waits for ${task.waitsFor}`;
}
