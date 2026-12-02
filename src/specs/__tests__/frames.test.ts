/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Frames: a catalogue generated from agentspecs.
 *
 * A Frame is owned, scoped context that inherits, and arrives resolved. An
 * agent names the Frames it works under (`context`); the Cogs are gone.
 */

import { describe, expect, it } from 'vitest';
import { FRAME_CATALOGUE, getFrame, listFrames } from '../frames';
import * as specs from '..';

describe('the Frame catalogue', () => {
  it('lists every Frame, owned and scoped', () => {
    expect(Object.keys(FRAME_CATALOGUE)).toEqual(
      expect.arrayContaining([
        'datalayer',
        'web-research',
        'sales-pipeline',
        'board-reporting',
        'customer-research',
      ]),
    );
    for (const frame of listFrames()) {
      expect(frame.owner).toBeTruthy();
      expect(frame.scope).toBeTruthy();
      expect(frame.rules.length).toBeGreaterThan(0);
    }
    expect(getFrame('web-research:0.0.1')?.id).toBe('web-research');
    expect(getFrame('nope')).toBeUndefined();
  });

  it('gives a Frame with what it inherits', () => {
    const company = getFrame('datalayer')!;
    const child = getFrame('web-research')!;
    expect(child.extends).toBe('datalayer:0.0.1');
    expect(child.lineage).toEqual(['datalayer']);
    expect(company.lineage).toEqual([]);
    expect(child.rules.slice(0, company.rules.length)).toEqual(company.rules);
    expect(child.rules.length).toBeGreaterThan(company.rules.length);
    expect(child.guards[0].id).toBe('no-secrets');
    expect(child.mcpServers).toEqual(['tavily:0.0.1']);
  });
});

describe('no Cogs', () => {
  it('leaves no Cog catalogue among the specs', () => {
    expect(Object.keys(specs).filter(name => /COG/.test(name))).toEqual([]);
  });
});
