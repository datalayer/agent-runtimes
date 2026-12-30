/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Stages: the catalogue generated from agentspecs 0.0.149 — thirteen, of
 * the three kinds, each staging something the catalogue holds, resolved so
 * that each wears what it stages.
 */

import { describe, expect, it } from 'vitest';
import { AGENT_CATALOGUE } from '../agentCatalogue';
import { BATTLE_CATALOGUE } from '../battles';
import { BENCHMARK_CATALOG } from '../benchmarks';
import { SCENE_CATALOGUE } from '../scenes';
import { STAGE_CATALOGUE, getStage, listStages } from '../stages';
import { stageKindOf, stagedRefOf } from '../../types/agentspecs';

const idOf = (ref: string): string => {
  const at = ref.lastIndexOf(':');
  return at > 0 && ref.slice(at + 1).includes('.') ? ref.slice(0, at) : ref;
};

describe('the Stage catalogue', () => {
  it('holds twenty stages: fifteen scenes, one agent, one battle, three benchmarks', () => {
    expect(Object.keys(STAGE_CATALOGUE)).toHaveLength(20);
    const kinds = listStages().map(stage => stageKindOf(stage));
    expect(kinds.filter(kind => kind === 'scene')).toHaveLength(15);
    expect(kinds.filter(kind => kind === 'agent')).toEqual(['agent']);
    expect(kinds.filter(kind => kind === 'battle')).toEqual(['battle']);
    expect(kinds.filter(kind => kind === 'benchmark')).toEqual([
      'benchmark',
      'benchmark',
      'benchmark',
    ]);
  });

  it('stages what the catalogue holds, one thing each', () => {
    for (const stage of listStages()) {
      expect(
        [stage.scene, stage.agent, stage.battle, stage.benchmark].filter(
          Boolean,
        ),
      ).toHaveLength(1);
      const held: Record<string, unknown> =
        stageKindOf(stage) === 'scene'
          ? SCENE_CATALOGUE
          : stageKindOf(stage) === 'agent'
            ? AGENT_CATALOGUE
            : stageKindOf(stage) === 'battle'
              ? BATTLE_CATALOGUE
              : BENCHMARK_CATALOG;
      expect([stage.id, idOf(stagedRefOf(stage)) in held]).toEqual([
        stage.id,
        true,
      ]);
    }
  });

  it('wears what it stages, and says where each member plays', () => {
    const stage = getStage('sales-and-accounting:0.0.1');
    expect(stage).toBeDefined();
    expect([stage?.name, stage?.emoji, stage?.public]).toEqual([
      'Sales & Accounting',
      '🧮',
      true,
    ]);
    expect(stage?.deployments).toEqual({ accounting: 'accounting-stage' });
    expect(getStage('disaster-assessment')?.deployments).toEqual({
      'disaster-assessment': 'disaster-assessment-stage',
      'change-detection': 'change-detection-stage',
    });
    // A scripted scene and a Battle play on no deployment of their own.
    expect(getStage('poppy-approve-once')?.deployments).toEqual({});
    expect(getStage('pong')?.deployments).toEqual({});
    expect(getStage('pong')?.emoji).toBe('🏓');
    expect(getStage('nobody')).toBeUndefined();
    expect(getStage('constructor')).toBeUndefined();
  });

  it('plays the whole cast of AI Cloud Operations on one deployment, the Cost Analyst with it', () => {
    const stage = getStage('ai-cloud-operations');
    expect([stage?.scene, stage?.public]).toEqual([
      'ai-cloud-operations:0.0.1',
      true,
    ]);
    expect(Object.keys(stage?.deployments ?? {})).toEqual(
      SCENE_CATALOGUE['ai-cloud-operations'].cast.map(member => member.member),
    );
    expect(stage?.deployments['cost-analyst']).toBe(
      'ai-cloud-operations-stage',
    );
    expect(new Set(Object.values(stage?.deployments ?? {}))).toEqual(
      new Set(['ai-cloud-operations-stage']),
    );
  });

  it('keeps the nine demo stages public, with deployments', () => {
    const demo = listStages().filter(
      stage => stage.tags.includes('demo') && stageKindOf(stage) === 'scene',
    );
    expect(demo.map(stage => stage.id).sort()).toEqual([
      'ai-accounting-operations',
      'ai-cloud-operations',
      'buy-from-a-shop',
      'coding-agent-behind-the-shield',
      'collaborative-data-analysis',
      'crop-monitoring',
      'disaster-assessment',
      'month-end-close',
      'sales-and-accounting',
    ]);
    for (const stage of demo) {
      expect([
        stage.id,
        stage.public,
        Object.keys(stage.deployments).length > 0,
      ]).toEqual([stage.id, true, true]);
    }
  });

  it('puts a benchmark on stage, private, at no deployment yet', () => {
    const stage = getStage('accountant-permissions');
    expect([
      stage?.benchmark,
      stage?.scene,
      stage?.emoji,
      stage?.public,
      stage?.deployments,
      stage?.tags,
    ]).toEqual([
      'accountant-permissions:0.0.1',
      '',
      '🧮',
      false,
      {},
      ['example', 'demo', 'benchmark'],
    ]);
  });

  it('puts the shared accounting benchmark on stage, private, at no deployment yet', () => {
    const stage = getStage('shared-accounting');
    expect([
      stage?.benchmark,
      stage?.scene,
      stage?.emoji,
      stage?.public,
      stage?.deployments,
    ]).toEqual(['shared-accounting:0.0.1', '', '📋', false, {}]);
  });
});
