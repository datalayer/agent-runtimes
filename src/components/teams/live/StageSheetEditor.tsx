/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A stage's spreadsheet in Datalayer Cells, as a conversation's sheet is
 * drawn (`SheetStage`: the grid, its formula bar, its tabs, Export CSV): a
 * workbook of its own made from the item, the reader's to edit in this
 * browser only. Reached only through the stage panel's lazy import, so the
 * grid loads when a spreadsheet tab is first opened.
 *
 * @module components/teams/live/StageSheetEditor
 */

import type { JSX } from 'react';
import { useEffect, useState } from 'react';
import type { CellsModel } from '@datalayer/cells';
import { Box } from '@datalayer/primer-addons';
import SheetStage from '../../../agents/plugins/page-sheet/SheetStage';
import { filledWorkbook } from '../../../agents/plugins/page-sheet/workbook';
import type { StageSpreadsheetContent } from './stageLiveTypes';
import { stageSheetContent } from './stageMemoryModels';

/** What the sheet's card takes around its grid: header, formula bar, tabs, note. */
const SHEET_CHROME = 170;
/** The least grid worth drawing. */
const LEAST_GRID = 160;

type Made =
  | { status: 'making' }
  | { status: 'made'; model: CellsModel }
  | { status: 'failed'; reason: string };

export default function StageSheetEditor({
  item,
  height,
}: {
  /** The spreadsheet as the agent wrote it. Read once: the editor is keyed by its version. */
  item: Pick<StageSpreadsheetContent, 'title' | 'content'>;
  /** The height it has, in pixels. */
  height: number;
}): JSX.Element {
  const [made, setMade] = useState<Made>({ status: 'making' });
  useEffect(() => {
    let current = true;
    filledWorkbook(stageSheetContent(item)).then(
      model => current && setMade({ status: 'made', model }),
      error =>
        current &&
        setMade({ status: 'failed', reason: (error as Error).message }),
    );
    return () => {
      current = false;
    };
    // Read once per mount: a new version of the item mounts a new editor.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (made.status === 'failed') {
    return <Box sx={{ color: 'danger.fg', fontSize: 0 }}>{made.reason}</Box>;
  }
  if (made.status === 'making') {
    return <Box sx={{ color: 'fg.muted', fontSize: 0 }}>Opening…</Box>;
  }
  return (
    <SheetStage
      model={made.model}
      gridHeight={Math.max(LEAST_GRID, height - SHEET_CHROME)}
    />
  );
}
