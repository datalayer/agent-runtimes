/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agents offered: the seed agents, and Jupyter, every panel on a Jupyter sandbox.
 * The new agent page, the chats, the assign menu and `agent`'s pickers offer what
 * the catalogue enables and lists (`isAgentspecOffered`), and nothing else, so
 * these flags are the whole list. `listed: false` (agentspecs 0.0.187) keeps
 * an enabled agent out of the pickers: assistant, the neutral default,
 * runs by id and for the applications that name it.
 */

import { describe, expect, it } from 'vitest';
import { isAgentspecOffered } from '../../types/agentspecs';
import { getAgentspecs, listAgentspecs } from '../agents';

const SEED = [
  'accountant',
  'belgian-federal',
  'blank',
  'clouder',
  'data-analyst',
  'functional-analyst',
  'jupyter',
  'marketer',
  'security-auditor',
  'security-coordinator',
  'shopper',
  'terra',
  'traveller',
];

describe('the agents the catalogue offers', () => {
  it('are the Marketer, the Shopper, the Accountant, the Traveller, Terra, Clouder, the Data Analyst, the Analyst, the Belgian Federal Assistant, the Security Auditor, the Security Coordinator, Jupyter and Blank', () => {
    const offered = listAgentspecs()
      .filter(isAgentspecOffered)
      .map(spec => spec.id)
      .sort();
    expect(offered).toEqual(SEED);
  });

  it('leave out an enabled agent that is not listed', () => {
    for (const id of ['assistant', 'online-shop-demo']) {
      const spec = getAgentspecs(id);
      expect(spec?.enabled).toBe(true);
      expect(spec?.listed).toBe(false);
      expect(isAgentspecOffered(spec)).toBe(false);
    }
  });

  it('read listed as true unless said, and a disabled agent as not offered', () => {
    expect(isAgentspecOffered({ enabled: true })).toBe(true);
    expect(isAgentspecOffered({ enabled: true, listed: true })).toBe(true);
    expect(isAgentspecOffered({ enabled: false, listed: true })).toBe(false);
    expect(isAgentspecOffered(undefined)).toBe(false);
  });
});
