/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A stage's memory items as the editors take them: a spreadsheet as the
 * first tab of a Datalayer Cells workbook, a deck as a Datalayer Decks
 * specification. A document is markdown, which the docs editor reads as it
 * is. Nothing here loads an editor: the conversions are plain data.
 *
 * @module components/teams/live/stageMemoryModels
 */

import type { DeckSpec, SlideSpec } from '@datalayer/decks';
import { DECK_TEMPLATE } from '../../../agents/pageTools/deck';
import type { SheetInitialContent } from '../../../agents/plugins/page-sheet/workbook';
import { SHEET_LIMITS } from '../../../agents/pageTools/sheetSchemas';
import type {
  StageDeckContent,
  StageSpreadsheetContent,
} from './stageLiveTypes';

/** A tab's name from an item's title: without the characters a tab refuses, as long as a tab takes. */
export const stageSheetTabName = (title: string): string =>
  title
    .replace(/[\\/?*[\]:]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, SHEET_LIMITS.name)
    .trim() || 'Sheet';

/** A spreadsheet item as a workbook's first tab: its columns, then its rows. */
export const stageSheetContent = (
  item: Pick<StageSpreadsheetContent, 'title' | 'content'>,
): SheetInitialContent => ({
  name: stageSheetTabName(item.title),
  columns: item.content.columns,
  rows: item.content.rows,
});

/** A slide's body as bullet points: one a line, the empty lines left out. */
const pointsOf = (body: string): string[] =>
  body
    .split('\n')
    .map(line => line.replace(/^\s*[-*•]\s+/, '').trim())
    .filter(Boolean);

/**
 * A deck item as a Decks specification, in the agent's template: each slide
 * its title over its body's lines as points, a slide with no body a title
 * slide.
 */
export const stageDeckSpec = (
  item: Pick<StageDeckContent, 'title' | 'content'>,
): DeckSpec => ({
  deck: { title: item.title, template: DECK_TEMPLATE },
  slides: item.content.slides.map((slide): SlideSpec => {
    const items = pointsOf(slide.body);
    return items.length
      ? { type: 'bullets', title: slide.title, items }
      : { type: 'title', title: slide.title };
  }),
});
