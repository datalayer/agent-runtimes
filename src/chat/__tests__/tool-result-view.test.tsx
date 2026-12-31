/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

/**
 * Every tool's answer drawn under its row, the row closed: a list of records a table, one record its fields, words words.
 */
import { describe, expect, it } from 'vitest';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { ToolCallDisplay } from '../tools/ToolCallDisplay';
import { ToolPart } from '../parts/ToolPart';
import {
  RESULT_LIMITS,
  cellText,
  columnsOf,
  isEmptyResult,
  parsedResult,
  recordsOf,
} from '../tools/ToolResultView';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const INVOICES = [4, 3, 2, 1].map(id => ({
  id,
  name: `INV/2026/0000${id}`,
  partner_id: [10 + id, `Demo customer ${id}`],
  amount_total: 1000 * id + 452.5,
  amount_residual: 1000 * id + 452.5,
  state: 'posted',
  payment_state: 'not_paid',
}));

function draw(props: Record<string, unknown>): HTMLElement {
  const host = document.createElement('div');
  document.body.appendChild(host);
  const root = createRoot(host);
  act(() => {
    root.render(
      <ToolCallDisplay toolCallId="call-1" args={{}} {...(props as any)} />,
    );
  });
  return host;
}

describe('a tool’s answer, drawn', () => {
  it('draws a list of records as a table, a reference by its name, the row closed', () => {
    const host = draw({
      toolName: 'odoo_accounting_list_invoices',
      status: 'complete',
      result: INVOICES,
    });
    const table = host.querySelector('[data-tool-result-table]')!;
    expect(table).not.toBeNull();
    expect(table.textContent).toContain('INV/2026/00004');
    expect(table.textContent).toContain('Demo customer 4');
    expect(table.textContent).toContain('4,452.5');
    expect(table.querySelectorAll('tbody tr')).toHaveLength(4);
    expect(table.querySelectorAll('th').length).toBeLessThanOrEqual(
      RESULT_LIMITS.columns,
    );
  });

  it('draws one record as its fields, and JSON given as words too', () => {
    const host = draw({
      toolName: 'set_books_header',
      status: 'complete',
      result: JSON.stringify({ set: ['unmatched', 'open_invoices'] }),
    });
    expect(
      host.querySelector('[data-tool-result-fields]')?.textContent,
    ).toContain('unmatched, open_invoices');
  });

  it('draws words as words, and nothing for an empty answer, an error or a call still running', () => {
    expect(
      draw({
        toolName: 'say',
        status: 'complete',
        result: 'Done.',
      }).querySelector('[data-tool-result]')?.textContent,
    ).toContain('Done.');
    expect(
      draw({ toolName: 'say', status: 'complete', result: [] }).querySelector(
        '[data-tool-result]',
      ),
    ).toBeNull();
    expect(
      draw({
        toolName: 'say',
        status: 'error',
        result: 'x',
        error: 'boom',
      }).querySelector('[data-tool-result]'),
    ).toBeNull();
    expect(
      draw({ toolName: 'say', status: 'inProgress' }).querySelector(
        '[data-tool-result]',
      ),
    ).toBeNull();
  });

  it('keeps the call of a tool of the skills a closed row: its answer is for the agent, drawn once opened', () => {
    const skill = '# Skill: jokes\n**Available Scripts:**\n- random_joke';
    for (const toolName of [
      'list_skills',
      'load_skill',
      'read_skill_resource',
      'run_skill_script',
    ]) {
      const host = draw({
        toolName,
        args: { skill_name: 'jokes' },
        status: 'complete',
        result: skill,
      });
      expect(host.querySelector('[data-tool-result-view]')).toBeNull();
      expect(host.textContent).not.toContain('Available Scripts');
      // The row says what was called, and a person opens it for the rest.
      expect(host.textContent).toContain('jokes');
      const row = host.querySelector('button')!;
      act(() => row.click());
      expect(host.textContent).toContain('Available Scripts');
      expect(host.querySelector('[data-tool-result-view]')).toBeNull();
    }
  });

  it('starts a message part of a tool of the skills closed, and any other as it was', () => {
    const part = (tool: string) =>
      ({
        type: `tool-${tool}`,
        toolCallId: 'call-1',
        state: 'output-available',
        input: { skill_name: 'jokes' },
        output: '# Skill: jokes',
      }) as any;
    const drawn = (tool: string): HTMLElement => {
      const host = document.createElement('div');
      document.body.appendChild(host);
      act(() => createRoot(host).render(<ToolPart part={part(tool)} />));
      return host;
    };
    const skill = drawn('load_skill');
    expect(skill.textContent).not.toContain('# Skill: jokes');
    act(() => skill.querySelector('button')!.click());
    expect(skill.textContent).toContain('# Skill: jokes');
    expect(drawn('say').textContent).toContain('# Skill: jokes');
  });

  it('cuts what is long, saying the rest is in the row', () => {
    const many = Array.from({ length: 12 }, (_, i) => ({ id: i }));
    const host = draw({ toolName: 'list', status: 'complete', result: many });
    expect(
      host.querySelectorAll('[data-tool-result-table] tbody tr'),
    ).toHaveLength(RESULT_LIMITS.rows);
    expect(host.querySelector('[data-tool-result]')?.textContent).toContain(
      '4 more rows',
    );
  });

  it('reads its pieces plainly', () => {
    expect(parsedResult('{"a":1}')).toEqual({ a: 1 });
    expect(parsedResult('not json')).toBe('not json');
    expect(isEmptyResult({})).toBe(true);
    expect(cellText([11, 'Demo customer A'])).toBe('Demo customer A');
    expect(cellText(null)).toBe('—');
    expect(columnsOf([{ a: 1 }, { b: 2 }])).toEqual(['a', 'b']);
    expect(recordsOf({ items: [{ a: 1 }] })).toEqual([{ a: 1 }]);
  });
});
