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
    (kind !== 'person' && kind !== 'local' && kind !== 'channel') ||
    typeof uid !== 'string' ||
    !uid ||
    typeof name !== 'string'
  ) {
    return null;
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
