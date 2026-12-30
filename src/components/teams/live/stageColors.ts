/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The live stage's colours, on its dark ground (the `minimal` backdrop's):
 * an action's outcome, a prop's state, and their words.
 *
 * @module components/teams/live/stageColors
 */

import type {
  StageOutcome,
  StagePropState,
  StageProtocol,
} from './stageLiveTypes';

export const OUTCOME_COLORS: Readonly<Record<StageOutcome, string>> = {
  ok: '#7dd3fc',
  refused: '#fbbf24',
  breached: '#fb7185',
  protected: '#4ade80',
  isolated: '#c084fc',
  held: '#fb923c',
  error: '#94a3b8',
};

export const OUTCOME_WORDS: Readonly<Record<StageOutcome, string>> = {
  ok: 'ok',
  refused: 'refused',
  breached: 'breached',
  protected: 'protected',
  isolated: 'isolated',
  held: 'held for approval',
  error: 'error',
};

export const PROP_STATE_COLORS: Readonly<Record<StagePropState, string>> = {
  ok: '#8fd3ff',
  probed: '#fbbf24',
  breached: '#fb7185',
  protected: '#4ade80',
  isolated: '#c084fc',
};

export const PROTOCOL_WORDS: Readonly<Record<StageProtocol, string>> = {
  a2a: 'A2A',
  ucp: 'UCP',
  mcp: 'MCP',
  http: 'HTTP',
};

/** The stage's own colours, dark in the light mode and the dark one alike. */
export const STAGE_GROUND = {
  bg: '#05070d',
  fg: '#e6ecf7',
  muted: '#8792a8',
  line: 'rgba(143, 211, 255, 0.16)',
  card: '#0c1120',
} as const;
