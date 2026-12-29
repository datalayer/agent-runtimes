/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage: one always-on runtime per scene, every visitor watching the
 * same run. The stream's shapes, the reducer, the hook that reads it, and
 * the stage, and its panel of messages and the main actor's documents, drawn.
 *
 * Import it from `components/teams/live`: it is not re-exported by
 * `components/teams`, so a page that draws a live stage loads neither React
 * Flow nor the team's loop.
 *
 * @module components/teams/live
 */

export * from './stageLiveTypes';
export * from './stageLiveReducer';
export * from './stageLiveSource';
export * from './useStageLive';
export * from './stageLayout';
export * from './stageColors';
export * from './stageIcons';
export * from './StagePulses';
export * from './StageLiveGraph';
export * from './StageMessages';
export * from './StageMemory';
export * from './StagePanel';
export * from './StageEntryDialog';
export * from './StageLiveView';
export * from './stageLiveFixtures';
export * from './useCastTones';
