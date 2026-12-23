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
  actOf,
  actWordsOf,
  benchmarkStageOf,
  heldToolOf,
  isPlayableBenchmark,
  listBenchmarkStages,
  personOf,
  sessionOf,
  settles,
  systemNameOf,
} from '../benchmarkStages';
import { getBenchmarkSpec } from '../benchmarks';
import { getStage } from '../stages';

const DRAFT = 'odoo_accounting_create_draft_journal_entry';

describe('a benchmark as a Stage', () => {
  it('is playable only when its cases are in the catalogue', () => {
    expect(
      isPlayableBenchmark(getBenchmarkSpec('accountant-permissions')),
    ).toBe(true);
    expect(isPlayableBenchmark(getBenchmarkSpec('truthfulqa'))).toBe(false);
    expect(benchmarkStageOf('truthfulqa')).toBeUndefined();
    expect(benchmarkStageOf('sales-and-accounting')).toBeUndefined();
    expect(benchmarkStageOf('nobody')).toBeUndefined();
    expect(listBenchmarkStages().map(stage => stage.id)).toEqual([
      'accountant-permissions',
      'shared-accounting',
      'shared-sessions',
    ]);
    expect(isPlayableBenchmark(getBenchmarkSpec('shared-accounting'))).toBe(
      true,
    );
  });

  it('reads the same through its Stage, its id, or the benchmark itself', () => {
    const viaStage = benchmarkStageOf(getStage('accountant-permissions')!);
    const viaBenchmark = benchmarkStageOf(
      getBenchmarkSpec('accountant-permissions')!,
    );
    const viaId = benchmarkStageOf('accountant-permissions');
    for (const stage of [viaStage, viaBenchmark, viaId]) {
      expect(stage?.stage?.id).toBe('accountant-permissions');
      expect([stage?.name, stage?.emoji, stage?.backdrop]).toEqual([
        'Accounting with Permissions',
        '🧮',
        'hero',
      ]);
    }
  });

  it('draws the agent beside its people, each case an act with its rules', () => {
    const stage = benchmarkStageOf('accountant-permissions')!;
    expect([stage.agent.member, stage.agent.name, stage.agent.face]).toEqual([
      'accounting',
      'Accountant',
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

  it('says the session a turn is in, and what a turn does to a session or to the rules', () => {
    const stage = benchmarkStageOf('shared-sessions')!;
    expect(stage.people.map(person => [person.name, person.role])).toEqual([
      ['Sarah', 'owner'],
      ['Leo', 'collaborator'],
    ]);
    expect(stage.cases).toHaveLength(8);
    const paused = stage.cases.find(
      act => act.id === 'a-session-paused-and-resumed',
    )!;
    expect(
      paused.turns.map(turn => [turn.kind, sessionOf(turn), turn.refused]),
    ).toEqual([
      ['say', 'notes', false],
      ['pause', 'notes', false],
      ['pause', 'notes', true],
      ['say', 'errands', false],
      ['resume', 'notes', false],
      ['resume', 'notes', true],
      ['say', 'notes', false],
    ]);
    expect(paused.turns.map(actOf)).toEqual([
      '',
      'pause',
      'pause',
      '',
      'resume',
      'resume',
      '',
    ]);
    expect(actWordsOf(paused.turns[0])).toBe('');
    expect(actWordsOf(paused.turns[1])).toBe("Pause the session 'notes'");
    expect(actWordsOf(paused.turns[4])).toBe("Resume the session 'notes'");
    const rules = stage.cases.find(act => act.id === 'leo-changes-no-rule')!;
    expect(actWordsOf(rules.turns[0])).toBe(
      'Set the rule: odoo_accounting_post_journal_entry: allow, for the team Collaborators',
    );
    expect(sessionOf(rules.turns[2])).toBe('');
    const joined = stage.cases.find(
      act => act.id === 'sarah-joins-leos-session',
    )!;
    expect(actWordsOf(joined.turns[2])).toBe("Read the session 'desk'");
  });

  it('is played by the asker alone when it names no people', () => {
    expect(BENCHMARK_ASKER).toMatchObject({ id: 'you', name: 'You' });
  });
});
