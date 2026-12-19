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

/** The demo stages: the home page's four, a coding agent behind the Shield, and a Shopper buying from a shop. */
const DEMO_SCENES = [
  ...Object.keys(HOME_SCENES),
  'coding-agent-behind-the-shield',
  'buy-from-a-shop',
];

/** The scenes made from the accounting benchmark, one per case, with people. */
const BENCHMARK_SCENES = [
  'leo-reads-an-invoice',
  'leo-drafts-before-the-grant',
  'leo-drafts-after-the-grant',
  'posting-stays-off-for-leo',
  'sarah-posts',
].map(caseId => `accounting-permissions-${caseId}`);

/** The beats each demo stage plays: four on the home page's, three at the shop, two for the coding agent. */
const beatsOf = (id: string): number =>
  id in HOME_SCENES ? 4 : id === 'buy-from-a-shop' ? 3 : 2;

describe('the scene catalogue', () => {
  it('holds the four scenes of the home page, each with a face of its own', () => {
    // The teams staged; the scripted scenes (`kind: scripted`)
    // are lines written out, with no team.
    expect(
      listSceneSpecs()
        .filter(scene => scene.kind === 'team')
        .map(scene => scene.id)
        .sort(),
    ).toEqual([...DEMO_SCENES, ...BENCHMARK_SCENES].sort());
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
    // A scene made from a benchmark plays its case's turns, cued by its people.
    for (const scene of listSceneSpecs().filter(
      s => s.kind === 'team' && !BENCHMARK_SCENES.includes(s.id),
    )) {
      expect(scene.script).toHaveLength(beatsOf(scene.id));
      for (const beat of scene.script) {
        expect(beat.cue.say).toBeTruthy();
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

  it('carries the people of a scene made from a benchmark, and who cues each beat', () => {
    const held =
      SCENE_CATALOGUE['accounting-permissions-leo-drafts-after-the-grant'];
    expect(held.personas?.map(person => person.name)).toEqual(['Sarah', 'Leo']);
    expect(held.script.map(beat => beat.cue.as)).toEqual([
      'leo',
      'leo',
      'sarah',
    ]);
    expect(held.script[1].cue.approve).toBe('last');
    expect(held.rehearsal.beats[1].refused).toBe(true);
    expect(held.rehearsal.beats[0].decisions?.[0]).toEqual({
      as: 'leo',
      tool: 'odoo_accounting_create_draft_journal_entry',
      decision: 'ask',
      approver: 'sarah',
    });
    expect(held.benchmark).toEqual({
      id: 'accounting-permissions',
      case: 'leo-drafts-after-the-grant',
    });
    // A scene without people says nothing of them.
    const plain = SCENE_CATALOGUE['sales-and-accounting'];
    expect(plain.personas).toBeUndefined();
    expect(plain.script[0].cue.as).toBeUndefined();
    expect(plain.setting.policy).toBeUndefined();
    expect(plain.rehearsal.beats[0].refused).toBeUndefined();
  });

  it('draws every demo stage on the hero backdrop, and every other on the studio', () => {
    for (const scene of listSceneSpecs()) {
      const wanted = [...DEMO_SCENES, ...BENCHMARK_SCENES].includes(scene.id)
        ? 'hero'
        : 'studio';
      expect(stageBackdropOf(scene), scene.id).toBe(wanted);
    }
    // A stage whose scene says none, or one no backdrop has, is drawn on the studio.
    expect(stageBackdropOf({ stage: {} })).toBe('studio');
    expect(stageBackdropOf({ stage: { backdrop: 'neon' } })).toBe('studio');
    expect(stageBackdropOf(undefined)).toBe('studio');
  });

  it('lets a coding agent act in its workspace behind the Shield', () => {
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

  it('carries what a scene needs as setup', () => {
    // Folded into its agent, which is enabled (agentspecs).
    expect(SCENE_CATALOGUE['crop-monitoring'].setup).toEqual([]);
  });
});
