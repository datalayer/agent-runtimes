/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A stage's spreadsheet and deck as the Cells and Decks editors take them.
 */

import { describe, expect, it } from 'vitest';
import {
  stageDeckSpec,
  stageSheetContent,
  stageSheetTabName,
} from '../stageMemoryModels';
import { DECK_TEMPLATE } from '../../../../agents/pageTools/deck';
import {
  applySheetCall,
  filledWorkbook,
} from '../../../../agents/plugins/page-sheet/workbook';

describe('stageMemoryModels', () => {
  it('makes a spreadsheet the first tab of a workbook, its name one a tab takes', () => {
    const sheet = stageSheetContent({
      title: 'Findings',
      content: {
        columns: ['Asset', 'Outcome'],
        rows: [
          ['EC2', 'probed'],
          ['RDS', null],
        ],
      },
    });
    expect(sheet).toEqual({
      name: 'Findings',
      columns: ['Asset', 'Outcome'],
      rows: [
        ['EC2', 'probed'],
        ['RDS', null],
      ],
    });
    expect(stageSheetTabName('Q4: spend / budget [draft]')).toBe(
      'Q4 spend budget draft',
    );
    expect(stageSheetTabName('x'.repeat(40))).toHaveLength(31);
    expect(stageSheetTabName(' :: ')).toBe('Sheet');
  });

  it('fills a Cells workbook from a spreadsheet: the header, then the rows', async () => {
    const model = await filledWorkbook(
      stageSheetContent({
        title: 'Purchases: this month',
        content: {
          columns: ['What', 'Amount (EUR)'],
          rows: [
            ['Credits', 800],
            ['Coffee', 96],
          ],
        },
      }),
    );
    expect(model.sheet(model.selection.sheet).name).toBe(
      'Purchases this month',
    );
    await expect(
      applySheetCall(model, 'sheet_read_range', { range: 'A1:B3' }),
    ).resolves.toMatchObject({
      values: [
        ['What', 'Amount (EUR)'],
        ['Credits', 800],
        ['Coffee', 96],
      ],
    });
  });

  it('makes a deck its title over its body’s lines as points, a slide with no body a title slide', () => {
    const deck = stageDeckSpec({
      title: 'Board briefing',
      content: {
        slides: [
          { title: 'One key, off', body: 'Opened the role.\n- It is off.' },
          { title: 'Questions', body: '  ' },
        ],
      },
    });
    expect(deck).toEqual({
      deck: { title: 'Board briefing', template: DECK_TEMPLATE },
      slides: [
        {
          type: 'bullets',
          title: 'One key, off',
          items: ['Opened the role.', 'It is off.'],
        },
        { type: 'title', title: 'Questions' },
      ],
    });
  });
});
