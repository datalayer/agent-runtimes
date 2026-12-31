/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What changed in a session, as the chat that follows it tells whoever
 * shows a part of it.
 *
 * The chat already hears everything of its session: the ui socket says who
 * is there, who is at work on a mention and what another member posted, and
 * the run says each tool call that was answered. This module names what such
 * an event changes, in three words, so that what shows a part of a session
 * (an agent team's app, a host's own panel) reads it again once when it
 * changed and never on a timer:
 *
 * | Change | What it is | Said by |
 * |---|---|---|
 * | `members` | Who is in the session, who is present or away, what each is doing | The presence told by the ui socket when it differs from the last; an agent that starts or ends work; `team_join`, `team_leave`, `team_status` answered |
 * | `requests` | A message sent to a member: delivered, read, answered, refused, stopped | An agent that starts or ends work; what a member posted; `team_ask`, `team_send`, `team_reply`, `team_stop`, `team_wake`, `team_wait` answered |
 * | `board` | The items of the board | A `board_*` tool answered |
 *
 * And what the team itself says, from wherever it happened (another runtime,
 * a native agent): an event of the session's agent team names what it
 * changed (`members`, `board`), and a task of a tool call that changed
 * (a message that waits for somebody, goes on or ends) is `requests`.
 *
 * Nothing here asks anything: a change is a word handed to listeners.
 *
 * @module chat/base/sessionChanges
 */

import type { PresentPerson } from '../../portable/sessionPresence';
import type { RoutedUiOp } from './uiOps';

/** What of a session changed. */
export type SessionChange = 'members' | 'requests' | 'board';

/** Every change, in a fixed order. */
export const SESSION_CHANGES: readonly SessionChange[] = [
  'members',
  'requests',
  'board',
];

const NONE: readonly SessionChange[] = [];
const MEMBERS: readonly SessionChange[] = ['members'];
const REQUESTS: readonly SessionChange[] = ['requests'];
const BOARD: readonly SessionChange[] = ['board'];
const MEMBERS_AND_REQUESTS: readonly SessionChange[] = ['members', 'requests'];

/** What a team tool changes once answered, by its name. */
const TOOL_CHANGES: Record<string, readonly SessionChange[]> = {
  team_join: MEMBERS,
  team_leave: MEMBERS,
  team_status: MEMBERS,
  team_ask: REQUESTS,
  team_send: REQUESTS,
  team_reply: REQUESTS,
  team_stop: REQUESTS,
  team_wake: REQUESTS,
  team_wait: REQUESTS,
};

/**
 * A team tool's own name in the name a run gives it: an agent's MCP tools
 * may carry their server before them (`datalayer__team_ask`,
 * `datalayer-team_ask`, `datalayer.team_ask`).
 */
const TEAM_TOOL = /(?:^|__|[.:/-])(team_[a-z_]+)$/;

/**
 * What an answered tool call changes of the session: nothing for a tool
 * that is not one of a team's, nothing for one that only reads.
 */
export function sessionChangesOfTool(
  toolName: string,
): readonly SessionChange[] {
  const own = TEAM_TOOL.exec(toolName)?.[1];
  if (!own) {
    return NONE;
  }
  if (own.startsWith('team_board_')) {
    // Reading the board changes nothing of it.
    return own === 'team_board_list' ? NONE : BOARD;
  }
  return TOOL_CHANGES[own] ?? NONE;
}

/**
 * Who is there, as one string: two presences told with the same people, on
 * the same channels, with the same agents away, are no change. When each
 * was last heard is not in it: a heartbeat changes nothing an app shows.
 */
export function presenceSignatureOf(
  people: readonly PresentPerson[],
  away: readonly PresentPerson[],
): string {
  const said = (person: PresentPerson): string =>
    `${person.uid}\u0001${person.channels.join(',')}\u0001${person.name}`;
  return `${people.map(said).sort().join('\u0002')}\u0003${away
    .map(said)
    .sort()
    .join('\u0002')}`;
}

/**
 * What an op of the ui socket changes of the session. The presence is the
 * caller's to compare with the last one told (`presenceSignatureOf`): the
 * socket says it whole each time, changed or not.
 */
export function sessionChangesOfRoute(
  routed: RoutedUiOp,
): readonly SessionChange[] {
  switch (routed.to) {
    case 'presence':
      return MEMBERS;
    case 'working':
      return MEMBERS_AND_REQUESTS;
    case 'said':
      return REQUESTS;
    case 'team':
      return routed.changes;
    case 'task':
      return REQUESTS;
    default:
      return NONE;
  }
}

/** Where a session's changes are said, and heard. One per workspace. */
export type SessionChangeChannel = {
  /** Say that `change` happened. */
  publish: (change: SessionChange) => void;
  /** Hear the changes. Returns an unsubscribe. */
  subscribe: (listener: (change: SessionChange) => void) => () => void;
};

/**
 * A channel of session changes. Nothing is held for a listener that is not
 * there yet: a change nobody showed is nobody's to read again.
 */
export function createSessionChangeChannel(): SessionChangeChannel {
  const listeners = new Set<(change: SessionChange) => void>();
  return {
    publish(change) {
      for (const listener of [...listeners]) {
        listener(change);
      }
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
