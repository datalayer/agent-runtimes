/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Spaces and artifacts as Datalayer's Spacer answers them: its records carry
 * their fields under Solr names (`uid`, `name_t`, `type_s`…). Kept apart from
 * the source so they are read without the platform's client.
 *
 * @module agents/plugins/spaces/records
 */

import type { Space, SpaceArtifact } from './source';

export type RawRecord = Record<string, unknown>;

const text = (value: unknown): string | undefined =>
  typeof value === 'string' && value ? value : undefined;
export const records = (value: unknown): RawRecord[] =>
  (Array.isArray(value) ? value : value ? [value] : []).filter(
    (entry): entry is RawRecord => Boolean(entry) && typeof entry === 'object',
  );

/** The space a record is in: an item names it in `space_uid`. */
export const spaceIdOf = (raw: RawRecord): string => text(raw.space_uid) ?? '';

/** A space as Spacer answers it. */
export const toSpace = (raw: RawRecord): Space | undefined => {
  const id = text(raw.uid);
  if (!id) {
    return undefined;
  }
  return {
    id,
    name: text(raw.name_t) ?? text(raw.handle_s) ?? id,
    handle: text(raw.handle_s),
    description: text(raw.description_t),
    variant: text(raw.variant_s),
    public: raw.public_b === true || raw.is_public_b === true,
  };
};

/** Spacer's own names of types, under the name a person and the editors use. */
const SPACER_TYPES: Record<string, string> = {
  lexical: 'document',
};

/** An artifact of a space as Spacer answers it; none for a record that says not what it is. */
export const toArtifact = (
  raw: RawRecord,
  spaceId = spaceIdOf(raw),
): SpaceArtifact | undefined => {
  const id = text(raw.uid);
  const stored = text(raw.type_s);
  const type = stored ? (SPACER_TYPES[stored] ?? stored) : undefined;
  if (!id || !type) {
    return undefined;
  }
  return {
    id,
    type,
    name: text(raw.name_t) ?? text(raw.handle_s) ?? `Untitled ${type}`,
    description: text(raw.description_t),
    modified: text(raw.last_update_ts_dt) ?? text(raw.creation_ts_dt),
    spaceId,
  };
};
