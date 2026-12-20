/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A benchmark as a Stage plays it: through the Stage that names it, or on
 * its own; a card that points only at an external dataset is not one.
 */

import { describe, expect, it } from 'vitest';
import {
  BENCHMARK_ASKER,
  benchmarkStageOf,
  heldToolOf,
  isPlayableBenchmark,
  listBenchmarkStages,
  personOf,
  settles,
  systemNameOf,
} from '../benchmarkStages';
import { getBenchmarkSpec } from '../benchmarks';
import { getStage } from '../stages';

const DRAFT = 'odoo_accounting_create_draft_journal_entry';

describe('a benchmark as a Stage', () => {
  it('is playable only when its cases are in the catalogue', () => {
    expect(
      isPlayableBenchmark(getBenchmarkSpec('accounting-permissions')),
    ).toBe(true);
    expect(isPlayableBenchmark(getBenchmarkSpec('truthfulqa'))).toBe(false);
    expect(benchmarkStageOf('truthfulqa')).toBeUndefined();
    expect(benchmarkStageOf('sales-and-accounting')).toBeUndefined();
    expect(benchmarkStageOf('nobody')).toBeUndefined();
    expect(listBenchmarkStages().map(stage => stage.id)).toEqual([
      'accounting-permissions',
      'shared-accounting',
    ]);
    expect(isPlayableBenchmark(getBenchmarkSpec('shared-accounting'))).toBe(
      true,
    );
  });

  it('reads the same through its Stage, its id, or the benchmark itself', () => {
    const viaStage = benchmarkStageOf(getStage('accounting-permissions')!);
    const viaBenchmark = benchmarkStageOf(
      getBenchmarkSpec('accounting-permissions')!,
    );
    const viaId = benchmarkStageOf('accounting-permissions');
    for (const stage of [viaStage, viaBenchmark, viaId]) {
      expect(stage?.stage?.id).toBe('accounting-permissions');
      expect([stage?.name, stage?.emoji, stage?.backdrop]).toEqual([
        'Accounting with Permissions',
        '🧮',
        'hero',
      ]);
    }
  });

  it('draws the agent beside its people, each case an act with its rules', () => {
    const stage = benchmarkStageOf('accounting-permissions')!;
    expect([stage.agent.member, stage.agent.name, stage.agent.face]).toEqual([
      'accounting',
      'Accounting Agent',
      '🧾',
    ]);
    expect(stage.hasPeople).toBe(true);
    expect(stage.people.map(person => person.name)).toEqual(['Sarah', 'Leo']);
    expect(personOf(stage, 'leo')?.team).toBe('Collaborators');
    expect(systemNameOf(stage, 'odoo-accounting')).toBe('Odoo');
    expect(stage.cases.map(act => act.id)).toEqual([
      'leo-reads-an-invoice',
      'leo-drafts-before-the-grant',
      'leo-drafts-after-the-grant',
      'posting-stays-off-for-leo',
      'sarah-posts',
    ]);
    const held = stage.cases[2];
    expect(held.policy?.teams.Collaborators.approvalPolicy).toEqual({
      [DRAFT]: 'ask',
    });
    expect(held.turns.map(turn => [turn.as, turn.kind])).toEqual([
      ['leo', 'say'],
      ['leo', 'approve'],
      ['sarah', 'approve'],
    ]);
    expect(held.turns[0].decisions).toEqual([
      {
        as: 'leo',
        tool: DRAFT,
        decision: 'ask',
        approver: 'sarah',
        system: 'odoo-accounting',
      },
    ]);
    expect([settles(held.turns[1]), held.turns[1].refused]).toEqual([
      true,
      true,
    ]);
    expect(heldToolOf(held.turns[1])).toBe('');
    expect(heldToolOf(held.turns[2])).toBe(DRAFT);
  });

  it('is played by the asker alone when it names no people', () => {
    expect(BENCHMARK_ASKER).toMatchObject({ id: 'you', name: 'You' });
  });
});
