/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Agents at work in a session on a mention, as its ui socket tells them: a
 * `meta` op `{agent_working: AgentWorking}` when one starts, and
 * `{agent_working: null, uid}` when it ends. Kept as the list of those at
 * work now, by the agent's uid; and the agents taking part in the session,
 * for its collaborators stack: those at work, then the authors of the
 * agents' messages in it. The session's presence lists an agent at work
 * too (from the channel `agent`): a reader who connected after the op still
 * sees it.
 *
 * Pure: the chat applies it to what it draws. A malformed op throws.
 *
 * @module chat/presence/agentWorking
 */

import type { UiOp } from '@datalayer/reactor/ui';
import {
  AGENT_AUTHOR_KIND,
  WORKING_OP,
  type AgentWorking,
} from '../../portable/teamMentions';
import type { PresentPerson } from '../../portable/sessionPresence';
import type { MessageAuthor } from '../../types/messages';
import type { SessionAgent } from '../base/SessionCollaborators';

/** The channel an agent at work on a mention is present from. */
export const AGENT_CHANNEL = 'agent';

/** Whether somebody present is an agent at work on a mention, not a person. */
export const isWorkingAgent = (person: PresentPerson): boolean =>
  person.channels.length > 0 &&
  person.channels.every(channel => channel === AGENT_CHANNEL);

/**
 * Those at work: as the ops told them, then any the presence lists that no
 * op told (its own session unknown here).
 */
export function workingWithPresence(
  working: readonly AgentWorking[],
  present: readonly PresentPerson[],
): AgentWorking[] {
  const told = new Set(working.map(one => one.uid));
  const more = present
    .filter(person => isWorkingAgent(person) && !told.has(person.uid))
    .map(person => ({
      uid: person.uid,
      name: person.name || person.uid,
      emoji: person.emoji,
      session: '',
      since: person.since,
    }));
  return more.length > 0 ? [...working, ...more] : (working as AgentWorking[]);
}

/** What an `agent_working` op says: one at work, or done. */
export type AgentWorkingChange = { working: AgentWorking } | { done: string };

const text = (value: unknown): value is string =>
  typeof value === 'string' && value.length > 0;

/**
 * The change an `agent_working` op says, or `null` for any other op.
 *
 * Throws for one that says neither an agent at work (its uid, name,
 * session and since) nor the uid of one done.
 */
export function agentWorkingOf(op: UiOp): AgentWorkingChange | null {
  if (op.op !== 'meta' || !(WORKING_OP in op.body)) {
    return null;
  }
  const said = op.body[WORKING_OP];
  if (said === null) {
    const uid = op.body.uid;
    if (!text(uid)) {
      throw new Error(
        `An ${WORKING_OP} op ends nobody: ${JSON.stringify(op.body)}`,
      );
    }
    return { done: uid };
  }
  const { uid, name, emoji, session, since } =
    said && typeof said === 'object' && !Array.isArray(said)
      ? (said as Record<string, unknown>)
      : ({} as Record<string, unknown>);
  if (!text(uid) || !text(name) || !text(session) || !text(since)) {
    throw new Error(
      `An ${WORKING_OP} op says no agent at work: ${JSON.stringify(op.body)}`,
    );
  }
  return {
    working: {
      uid,
      name,
      emoji: typeof emoji === 'string' ? emoji.trim() : '',
      session,
      since,
    },
  };
}

/** Those at work after a change: one started replaces its earlier self, one done leaves. */
export function withAgentWorking(
  working: readonly AgentWorking[],
  change: AgentWorkingChange,
): AgentWorking[] {
  if ('done' in change) {
    const left = working.filter(one => one.uid !== change.done);
    return left.length === working.length ? (working as AgentWorking[]) : left;
  }
  const at = working.findIndex(one => one.uid === change.working.uid);
  return at < 0
    ? [...working, change.working]
    : working.map((one, index) => (index === at ? change.working : one));
}

/** An agent at work, as the author it will sign its answer with. */
function authorOfWorking(working: AgentWorking): MessageAuthor {
  return {
    kind: AGENT_AUTHOR_KIND,
    uid: working.uid,
    name: working.name,
    handle: null,
    emoji: working.emoji,
    ...(working.session ? { session: working.session } : {}),
  };
}

/**
 * The agents taking part in a session: those at work now, then each agent
 * that authored a message in it (once, its latest signature), not at work.
 */
export function agentsTakingPart(
  working: readonly AgentWorking[],
  messages: readonly { author?: MessageAuthor | null }[],
): SessionAgent[] {
  const seen = new Map<string, SessionAgent>();
  for (const one of working) {
    seen.set(one.uid, { author: authorOfWorking(one), working: true });
  }
  const authors = new Map<string, MessageAuthor>();
  for (const message of messages) {
    const author = message.author;
    if (author?.kind === AGENT_AUTHOR_KIND) authors.set(author.uid, author);
  }
  for (const [uid, author] of authors) {
    const busy = seen.get(uid);
    // At work and an author: drawn at work, signed as its messages sign it.
    seen.set(uid, { author, working: Boolean(busy) });
  }
  return [...seen.values()];
}
