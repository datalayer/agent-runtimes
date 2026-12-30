/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who wrote a message, read from what the runtime says: portable, so the
 * thread (`thread.ts`) reads it with no module outside this folder.
 *
 * @module portable/authors
 */

import type { MessageAuthor, MessageAuthorChannel } from '../types/messages';
import {
  AGENT_AUTHOR_KIND,
  type AttachedClient,
  type RunsAs,
  type Sponsor,
} from './teamMentions';

/**
 * An author as the runtime says it (`{kind, uid, name, handle, emoji}`), or
 * `null` for anything else: a message stored before messages had authors.
 * `emoji` is the one they chose for their profile, `''` when they chose none.
 */
export function messageAuthorOf(raw: unknown): MessageAuthor | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return null;
  }
  const { kind, uid, name, handle, emoji } = raw as Record<string, unknown>;
  if (
    (kind !== 'person' &&
      kind !== 'local' &&
      kind !== 'channel' &&
      kind !== AGENT_AUTHOR_KIND) ||
    typeof uid !== 'string' ||
    !uid ||
    typeof name !== 'string'
  ) {
    return null;
  }
  if (kind === AGENT_AUTHOR_KIND) {
    return agentAuthorOf(raw as Record<string, unknown>, uid, name);
  }
  if (kind === 'channel') {
    // A channel's author is known by where they wrote: without it, nobody.
    const channel = channelOf((raw as Record<string, unknown>).channel);
    return channel
      ? {
          kind,
          uid,
          name: name || 'Somebody',
          handle: null,
          emoji: '',
          channel,
        }
      : null;
  }
  return {
    kind,
    uid,
    name: name || uid,
    handle: typeof handle === 'string' && handle ? handle : null,
    emoji: typeof emoji === 'string' ? emoji.trim() : '',
  };
}

/** An agent author is known by its session and the account it runs as: without them, nobody. */
function agentAuthorOf(
  raw: Record<string, unknown>,
  uid: string,
  name: string,
): MessageAuthor | null {
  const session = raw.session;
  const runsAs = runsAsOf(raw.runs_as);
  if (typeof session !== 'string' || !session.includes(':') || !runsAs) {
    return null;
  }
  const sponsor = sponsorOf(raw.sponsor);
  const client = clientOf(raw.client);
  return {
    kind: AGENT_AUTHOR_KIND,
    uid,
    name: name || uid,
    handle: null,
    emoji: typeof raw.emoji === 'string' ? raw.emoji.trim() : '',
    session,
    runs_as: runsAs,
    ...(client ? { client } : {}),
    ...(sponsor ? { sponsor } : {}),
  };
}

const RUNS_AS_KINDS: readonly RunsAs['kind'][] = [
  'user',
  'team',
  'organization',
];

function runsAsOf(raw: unknown): RunsAs | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return null;
  }
  const { kind, handle } = raw as Record<string, unknown>;
  return RUNS_AS_KINDS.includes(kind as RunsAs['kind']) &&
    typeof handle === 'string' &&
    handle
    ? { kind: kind as RunsAs['kind'], handle }
    : null;
}

const CLIENTS: readonly AttachedClient[] = [
  'claude-code',
  'codex',
  'copilot',
  'other',
];

function clientOf(raw: unknown): AttachedClient | null {
  return CLIENTS.includes(raw as AttachedClient)
    ? (raw as AttachedClient)
    : null;
}

function sponsorOf(raw: unknown): Sponsor | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return null;
  }
  const { uid, name } = raw as Record<string, unknown>;
  return typeof uid === 'string' && uid && typeof name === 'string' && name
    ? { uid, name }
    : null;
}

function channelOf(raw: unknown): MessageAuthorChannel | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return null;
  }
  const { kind, label, place, name, sigil } = raw as Record<string, unknown>;
  if (typeof kind !== 'string' || !kind || typeof name !== 'string' || !name) {
    return null;
  }
  return {
    kind,
    label: typeof label === 'string' && label ? label : kind,
    place: typeof place === 'string' && place ? place : 'channel',
    name,
    sigil: typeof sigil === 'string' ? sigil : '',
  };
}

/**
 * How a message from a channel is known: "Ann in Slack channel #general";
 * `''` for an author that is no channel's.
 */
export function channelSaidBy(
  author: MessageAuthor | null | undefined,
): string {
  const channel = author?.kind === 'channel' ? author.channel : undefined;
  if (!author || !channel) {
    return '';
  }
  return `${author.name} in ${channel.label} ${channel.place} ${channel.sigil}${channel.name}`;
}

/**
 * How a message from an agent is known: "Researcher (agent)", and for a
 * person's own coding agent attached to the session "Claude Code (agent),
 * with Ann"; `''` for an author that is no agent.
 */
export function agentSaidBy(author: MessageAuthor | null | undefined): string {
  if (author?.kind !== AGENT_AUTHOR_KIND) {
    return '';
  }
  const said = `${author.name} (agent)`;
  return author.sponsor ? `${said}, with ${author.sponsor.name}` : said;
}

/** The account an agent runs as, in words: "runs as @pharmacie-bayart"; `''` for none. */
export function runsAsSaid(runsAs: RunsAs | null | undefined): string {
  return runsAs ? `runs as @${runsAs.handle}` : '';
}
