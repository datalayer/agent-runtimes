/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the Spaces plugin says: to the agent, in a tool's answer, and to the
 * person, in a line of the conversation or the panel.
 *
 * @module agents/plugins/spaces/words
 */

/** The artifact types a tool lists and opens, as its `type` says them. */
export const SPACE_ARTIFACT_TYPES = [
  'deck',
  'document',
  'notebook',
  'spreadsheet',
] as const;

export type SpaceArtifactType = (typeof SPACE_ARTIFACT_TYPES)[number];

/** Whether a value names an artifact type the tools list and open. */
export const isSpaceArtifactType = (
  value: unknown,
): value is SpaceArtifactType =>
  (SPACE_ARTIFACT_TYPES as readonly unknown[]).includes(value);

const plural = (count: number, word: string): string =>
  `${count} ${word}${count === 1 ? '' : 's'}`;

export const SPACES_WORDS = {
  signedOut:
    'The person is not signed in to Datalayer, so their Spaces cannot be reached: ask them to sign in first.',
  noSpacer:
    'This page does not know where Datalayer Spaces are, so they cannot be reached.',
  noSpace:
    'Say which space: "spaceUid" is the uid of one of the spaces spacesList answers.',
  noItem:
    'Say which artifact: "uid" is the uid of an artifact that spacesListItems answers.',
  noType: (type: unknown) =>
    `There is no artifact type "${String(type ?? '')}" to list or open here: choose ${SPACE_ARTIFACT_TYPES.join(', ')}.`,
  notOpened: (type: string) =>
    `Nothing on this page opens a ${type}: open it where ${type}s are edited.`,
  nothingOpen:
    'No artifact is open in a tab of this conversation: open a document or a notebook with spacesOpenItem first.',
  notOpen: (uid: string) =>
    `The artifact ${uid} is not open in a tab of this conversation: open it with spacesOpenItem first.`,
  refused: (what: string, reason: string) =>
    `Datalayer Spaces could not ${what}: ${reason}`,
  listed: (count: number) => `Listed ${plural(count, 'space')}`,
  listedItems: (count: number, type?: string) =>
    `Listed ${plural(count, type ?? 'artifact')}`,
  opened: (name: string) => `Opened ${name || 'the artifact'}`,
  saved: (name: string) => `Saved ${name || 'the artifact'}`,
  reading: 'Reading your Spaces…',
  opening: 'Opening the artifact…',
  saving: 'Saving the artifact…',
} as const;
