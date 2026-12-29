/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The half of the sheet tools that needs Datalayer Cells: a workbook, and a
 * call applied to it. Reached by a dynamic import on the first call, so the
 * grid's engine is not in a chat's bundle until an agent makes a sheet.
 *
 * @module agents/plugins/page-sheet/workbook
 */

import { createCellsModel, type CellsModel } from '@datalayer/cells';
import { CellsChartsPlugin } from '@datalayer/cells/charts';
import { applySheetCall } from '../../pageTools/sheet';
import type { SheetColumnArgs } from '../../pageTools/sheet';

export { applySheetCall };

/** A workbook's first tab: its name, its columns and its rows under them. */
export type SheetInitialContent = {
  name: string;
  columns: Array<string | SheetColumnArgs>;
  rows: Array<Array<string | number | boolean | null>>;
};

/** A blank workbook, with the charts a sheet may draw: as the Spreadsheet editor makes one. */
export const newWorkbook = (): CellsModel =>
  createCellsModel({ plugins: [CellsChartsPlugin] });

/** A workbook holding `content`: its tab made as an agent's `sheet_create` makes one, the rows written under the header. */
export async function filledWorkbook(
  content: SheetInitialContent,
): Promise<CellsModel> {
  const model = newWorkbook();
  const { name, columns, rows } = content;
  await applySheetCall(model, 'sheet_create', { name, columns });
  if (rows.length) {
    await applySheetCall(model, 'sheet_write_range', {
      range: 'A2',
      values: rows,
    });
  }
  return model;
}
