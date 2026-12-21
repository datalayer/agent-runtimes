/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Every benchmark card carries example tests in its style: what a new
 * benchmark made from it starts with (Studio › Benchmarks › New).
 */

import { describe, expect, it } from 'vitest';
import { getBenchmarkSpecs } from '../benchmarks';

describe('the benchmark cards’ example tests', () => {
  it('each card has some, each a name, a question, what is expected and a check the runner knows', () => {
    const specs = getBenchmarkSpecs();
    expect(specs.length).toBeGreaterThan(0);
    for (const spec of specs) {
      expect(spec.tests.length).toBeGreaterThan(0);
      for (const test of spec.tests) {
        expect(test.name.trim()).not.toBe('');
        expect(test.prompt.trim()).not.toBe('');
        expect(test.expected.trim()).not.toBe('');
        expect(['contains', 'equals', 'llm-judge']).toContain(test.check);
      }
    }
  });

  it('a playable card’s examples are its single-turn cases', () => {
    const shared = getBenchmarkSpecs().find(
      spec => spec.id === 'shared-accounting',
    );
    const singles = (shared?.play?.cases ?? [])
      .filter(item => item.turns.length === 1)
      .map(item => item.name);
    expect(shared?.tests.map(test => test.name)).toEqual(singles);
  });
});
