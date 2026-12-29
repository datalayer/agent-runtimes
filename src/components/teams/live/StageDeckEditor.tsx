/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A stage's deck in the Datalayer Decks editor (`DeckEditor`): the slides,
 * their texts edited in place, the layout, the appearance and the
 * specification, the reader's in this browser only. No store and no
 * `onSave`: there is nothing to save to, and no Save button. Reached only
 * through the stage panel's lazy import, so the decks library loads when a
 * deck tab is first opened.
 *
 * @module components/teams/live/StageDeckEditor
 */

import type { JSX } from 'react';
import { useMemo } from 'react';
import { DeckEditor } from '@datalayer/decks';
import type { StageDeckContent } from './stageLiveTypes';
import { stageDeckSpec } from './stageMemoryModels';

export default function StageDeckEditor({
  item,
}: {
  /** The deck as the agent wrote it. Read once: the editor is keyed by its version. */
  item: Pick<StageDeckContent, 'title' | 'content'>;
}): JSX.Element {
  // Read once per mount: a new version of the item mounts a new editor.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const deck = useMemo(() => stageDeckSpec(item), []);
  return (
    <DeckEditor
      defaultValue={deck}
      editText
      markControls
      thumbnailsOpen={false}
    />
  );
}
