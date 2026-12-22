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

import type { MessageAuthor } from '../types/messages';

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
    (kind !== 'person' && kind !== 'local') ||
    typeof uid !== 'string' ||
    !uid ||
    typeof name !== 'string'
  ) {
    return null;
  }
  return {
    kind,
    uid,
    name: name || uid,
    handle: typeof handle === 'string' && handle ? handle : null,
    emoji: typeof emoji === 'string' ? emoji.trim() : '',
  };
}
