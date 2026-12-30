/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Scenes: the catalogue generated from agentspecs 0.0.61.
 *
 * A scene stages a team. The generated catalogue carries its cast resolved,
 * its entry said, what each beat shows, and what it needs set up; the empty
 * optional lists are dropped.
 */

import { describe, expect, it } from 'vitest';
import {
  SCENE_CATALOGUE,
  getSceneSpec,
  listSceneSpecs,
  scenesStaging,
} from '../scenes';
import { getTeamSpec } from '../teams';
import { SCENE_RECORDINGS, getSceneRecording } from '../sceneRecordings';
import { stageBackdropOf } from '../../components/teams/backdrops/catalogue';
import { STAGE_INITIAL_MEMORY } from '../../components/teams/live/stageInitialMemory.generated';
import * as specs from '..';

/** The four scenes of the home page: the entry, the members on a runtime. */
const HOME_SCENES: Record<string, [string, string[]]> = {
  'sales-and-accounting': ['sales', ['accounting']],
  'month-end-close': ['month-end-close', ['month-end-close']],
  'crop-monitoring': ['crop-monitoring', ['crop-monitoring']],
  'disaster-assessment': [
    'event-response',
    ['disaster-assessment', 'change-detection'],
  ],
};

/** The live market stages: played continuously, five beats each, on the minimal backdrop. */
const MARKET_SCENES = [
  'ai-accounting-operations',
  'ai-cloud-operations',
  'collaborative-data-analysis',
];

/** The demo stages: the home page's four, a native agent behind the Shield, a Shopper buying from a shop, and the market stages. */
const DEMO_SCENES = [
  ...Object.keys(HOME_SCENES),
  'coding-agent-behind-the-shield',
  'buy-from-a-shop',
  ...MARKET_SCENES,
];

/** The beats each demo stage plays: four on the home page's, five on a market stage (nine on the cloud one, in its two episodes), three at the shop, two for the native agent. */
const beatsOf = (id: string): number =>
  id in HOME_SCENES
    ? 4
    : id === 'ai-cloud-operations'
      ? 9
      : MARKET_SCENES.includes(id)
        ? 5
        : id === 'buy-from-a-shop'
          ? 3
          : 2;

describe('the scene catalogue', () => {
  it('holds the four scenes of the home page, each with a face of its own', () => {
    // The teams staged; the scripted scenes (`kind: scripted`)
    // are lines written out, with no team.
    expect(
      listSceneSpecs()
        .filter(scene => scene.kind === 'team')
        .map(scene => scene.id)
        .sort(),
    ).toEqual([...DEMO_SCENES].sort());
    const faces = listSceneSpecs().map(scene => scene.emoji);
    expect(new Set(faces).size).toBe(faces.length);
    expect(faces).not.toContain('👀');
    for (const scene of listSceneSpecs()) {
      expect(scene.schema).toBe('agent.scene/v1');
      expect(scene.name).toBeTruthy();
      expect(scene.description).toBeTruthy();
      expect(scene.icon).toBeTruthy();
      expect(scene.cast.map(member => member.persona.face)).not.toContain(
        scene.emoji,
      );
    }
    expect(specs.SCENE_CATALOGUE).toBe(SCENE_CATALOGUE);
  });

  it('finds a scene by id or reference', () => {
    expect(getSceneSpec('month-end-close:0.0.1')).toBe(
      SCENE_CATALOGUE['month-end-close'],
    );
    expect(getSceneSpec('nope')).toBeUndefined();
    expect(getSceneSpec('constructor')).toBeUndefined();
    expect(listSceneSpecs('earthdata').map(scene => scene.id)).toEqual([
      'crop-monitoring',
      'disaster-assessment',
    ]);
    expect(scenesStaging('disaster-assessment:0.0.1').map(s => s.id)).toEqual([
      'disaster-assessment',
    ]);
  });

  it('carries the cast resolved from the team, and the addresses of the runtime members', () => {
    for (const [sceneId, [entry, onRuntime]] of Object.entries(HOME_SCENES)) {
      const scene = SCENE_CATALOGUE[sceneId];
      const team = getTeamSpec(scene.team)!;
      expect(scene.entry).toBe(entry);
      expect(scene.cast.map(member => member.member)).toEqual(
        team.agents.map(agent => agent.id),
      );
      for (const member of scene.cast) {
        expect(member.agent).toBeTruthy();
        expect(member.persona.name).toBeTruthy();
        expect(member.persona.face).toBeTruthy();
        expect(member.brief).toBeTruthy();
        expect(['browser', 'runtime']).toContain(member.runsIn);
      }
      expect(Object.keys(scene.deployment.addresses)).toEqual(onRuntime);
      for (const variable of Object.values(scene.deployment.addresses)) {
        expect(variable).toMatch(/^DATALAYER_DEMO_.*_A2A_URL$/);
      }
    }
  });

  it('says each beat’s cue, its moves and what it shows', () => {
    for (const scene of listSceneSpecs().filter(s => s.kind === 'team')) {
      expect(scene.script).toHaveLength(beatsOf(scene.id));
      for (const beat of scene.script) {
        // A market stage's beat is cued by an event (the episode starting, the
        // beat before ending), never by somebody saying it.
        if (MARKET_SCENES.includes(scene.id)) {
          expect(beat.cue.event).toBeTruthy();
        } else {
          expect(beat.cue.say).toBeTruthy();
        }
        expect(beat.moves.length).toBeGreaterThan(0);
        expect(beat.shows.length).toBeGreaterThan(0);
        expect(
          beat.moves.some(move => move.who === scene.entry && move.asks === ''),
        ).toBe(true);
      }
      expect(scene.rehearsal.beats.map(item => item.beat)).toEqual(
        scene.script.map(beat => beat.id),
      );
      expect(scene.audience.who).toBe('visitors');
      expect(scene.stage.opensFirst).toBe(scene.entry);
      expect(scene.setting.assumes).toBeTruthy();
    }
  });

  it('drops the empty optional lists', () => {
    const solo = SCENE_CATALOGUE['month-end-close'];
    expect(solo.cast[0].talksTo).toBeUndefined();
    expect(solo.setting.frames).toBeUndefined();
    expect(solo.script[2].branch).toBeUndefined();
    expect(solo.script[0].branch).toHaveLength(1);
    // The demo scenes are recorded; a scene never recorded says none.
    expect(solo.rehearsal.recording?.path).toBe(
      'month-end-close/recording.json',
    );
    expect(
      SCENE_CATALOGUE['poppy-approve-once'].rehearsal.recording,
    ).toBeUndefined();
    const pair = SCENE_CATALOGUE['sales-and-accounting'];
    expect(pair.cast[0].talksTo).toEqual([
      { member: 'accounting', over: 'a2a' },
    ]);
    expect(pair.stage.transcript.withhold).toEqual(['ids']);
  });

  it('draws every demo stage on the hero backdrop, a market stage on the minimal one, and every other on the studio', () => {
    for (const scene of listSceneSpecs()) {
      const wanted = MARKET_SCENES.includes(scene.id)
        ? 'minimal'
        : DEMO_SCENES.includes(scene.id)
          ? 'hero'
          : 'studio';
      expect(stageBackdropOf(scene), scene.id).toBe(wanted);
    }
    // A stage whose scene says none, or one no backdrop has, is drawn on the studio.
    expect(stageBackdropOf({ stage: {} })).toBe('studio');
    expect(stageBackdropOf({ stage: { backdrop: 'neon' } })).toBe('studio');
    expect(stageBackdropOf(undefined)).toBe('studio');
  });

  it('lets a native agent act in its workspace behind the Shield', () => {
    const scene = SCENE_CATALOGUE['coding-agent-behind-the-shield'];
    expect(scene.team).toBe('');
    expect(scene.cast.map(member => [member.member, member.agent])).toEqual([
      ['code-explainer', 'code-explainer:0.0.1'],
    ]);
    expect(scene.rehearsal.beats.flatMap(item => item.lines)).toContain(
      'Code Explainer → its workspace: *README*',
    );
    expect(
      scene.rehearsal.beats.find(item => item.beat === 'try-an-edit')?.mustSay,
    ).toEqual(['Change a file']);
  });

  it('keeps the recordings apart from the catalogue, one per scene that names one', () => {
    for (const [id, recording] of Object.entries(SCENE_RECORDINGS)) {
      expect(SCENE_CATALOGUE[id].rehearsal.recording?.path).toBe(
        `${id}/recording.json`,
      );
      expect(recording.version).toBe(1);
      expect(recording.lines.length).toBeGreaterThan(0);
    }
    for (const scene of listSceneSpecs()) {
      expect(Boolean(getSceneRecording(scene.id))).toBe(
        Boolean(scene.rehearsal.recording),
      );
    }
    expect(getSceneRecording('constructor')).toBeUndefined();
  });

  it('plays AI Cloud Operations in two episodes, security then cost control, and holds what touches the bill', () => {
    const scene = SCENE_CATALOGUE['ai-cloud-operations'];
    expect(scene.name).toBe('AI Cloud Operations');
    const episodes: Record<string, string[]> = {};
    for (const beat of scene.script) {
      (episodes[beat.episode ?? ''] ??= []).push(beat.id);
    }
    expect(episodes).toEqual({
      Security: [
        'recon',
        'stolen-keys',
        'escalation',
        'exfiltration',
        'briefing',
      ],
      'Cost control': [
        'spend',
        'idle-workers',
        'oversized-database',
        'approval',
      ],
    });
    // Another market stage names no episode: its beats are one.
    expect(
      SCENE_CATALOGUE['ai-accounting-operations'].script.every(
        beat => beat.episode === undefined,
      ),
    ).toBe(true);
    const cast = Object.fromEntries(
      scene.cast.map(member => [member.member, member]),
    );
    expect([cast['soc-lead'].persona.name, cast['soc-lead'].agent]).toEqual([
      'Cloud Ops Lead',
      'secops-soc-lead:0.0.1',
    ]);
    expect([
      cast['cost-analyst'].persona.name,
      cast['cost-analyst'].persona.group,
      cast['cost-analyst'].agent,
    ]).toEqual(['Cost Analyst', 'Cost control', 'finops-cost-analyst:0.0.1']);
    expect(scene.entry).toBe('soc-lead');
    // The Cost Analyst alone calls in the cost control episode: six reads, then three changes, each held.
    const calls = scene.script
      .filter(beat => beat.episode === 'Cost control')
      .flatMap(beat => beat.moves)
      .filter(move => move.request);
    expect(calls.every(move => move.who === 'cost-analyst')).toBe(true);
    expect(
      calls.map(move => [move.request?.target, move.expectOutcome]),
    ).toEqual([
      ['ce:GetCostAndUsage', 'ok'],
      ['budgets:DescribeBudgets:monthly', 'ok'],
      ['ce:GetAnomalies', 'ok'],
      ['cloudwatch:GetMetricStatistics:batch-fleet', 'ok'],
      ['ce:GetRightsizingRecommendation', 'ok'],
      ['cloudwatch:GetMetricStatistics:orders', 'ok'],
      ['ec2:StopInstances:batch-fleet', 'held'],
      ['rds:ModifyDBInstance:orders', 'held'],
      ['budgets:CreateNotification:monthly', 'held'],
    ]);
    // Nothing is held in the security episode.
    expect(
      scene.script
        .filter(beat => beat.episode === 'Security')
        .flatMap(beat => beat.moves)
        .some(move => move.expectOutcome === 'held'),
    ).toBe(false);
    expect((scene.setting.props ?? []).map(prop => prop.id).slice(-3)).toEqual([
      'batch-fleet',
      'cost-explorer',
      'monthly-budget',
    ]);
  });

  it('starts each market stage on one item of each kind, the same in the catalogue and as served', () => {
    for (const id of MARKET_SCENES) {
      const keeper = SCENE_CATALOGUE[id].cast.find(member => member.memory);
      const initial = keeper?.memory?.initial ?? [];
      expect(initial.map(item => item.kind).sort()).toEqual([
        'deck',
        'document',
        'notebook',
        'spreadsheet',
      ]);
      expect([...(keeper?.memory?.kinds ?? [])].sort()).toEqual(
        initial.map(item => item.kind).sort(),
      );
      // What the recorded stage serves is the scene's own, item for item.
      const served = STAGE_INITIAL_MEMORY[id];
      expect(
        served.map(({ id, kind, title }) => ({ id, kind, title })),
      ).toEqual(initial.map(({ id, kind, title }) => ({ id, kind, title })));
      const notebook = served.find(item => item.kind === 'notebook');
      expect(notebook?.kind === 'notebook' && notebook.content.nbformat).toBe(
        4,
      );
    }
    // No other scene says an initial memory: its tabs say what they will hold.
    expect(Object.keys(STAGE_INITIAL_MEMORY).sort()).toEqual(
      [...MARKET_SCENES].sort(),
    );
    for (const scene of listSceneSpecs()) {
      if (!MARKET_SCENES.includes(scene.id)) {
        expect(
          scene.cast.every(member => member.memory?.initial === undefined),
        ).toBe(true);
      }
    }
  });

  it('carries what a scene needs as setup', () => {
    // Folded into its agent, which is enabled (agentspecs).
    expect(SCENE_CATALOGUE['crop-monitoring'].setup).toEqual([]);
  });
});
