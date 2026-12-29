/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The stage panel's memory cache lasts one episode of one stage.
 */

import { describe, expect, it } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useStageMemoryCache } from '../StageMemory';
import type { StageLiveSource } from '../stageLiveSource';

const source = (): StageLiveSource => ({}) as StageLiveSource;

describe('useStageMemoryCache', () => {
  it('keeps one cache through an episode, and starts an empty one at the next or for another stage', () => {
    const first = source();
    const { result, rerender } = renderHook(
      ({ episode, from }: { episode: number; from: StageLiveSource }) =>
        useStageMemoryCache(episode, from),
      { initialProps: { episode: 1, from: first } },
    );
    const cache = result.current;
    cache.set('doc@3', {
      id: 'doc',
      kind: 'document',
      title: 'Brief',
      content: '# Brief',
    } as never);
    rerender({ episode: 1, from: first });
    expect(result.current).toBe(cache);

    rerender({ episode: 2, from: first });
    expect(result.current).not.toBe(cache);
    expect(result.current.size).toBe(0);

    const next = result.current;
    rerender({ episode: 2, from: source() });
    expect(result.current).not.toBe(next);
  });
});
