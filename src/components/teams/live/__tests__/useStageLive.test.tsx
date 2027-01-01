/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage read in the page: its snapshot, then the events after its
 * `seq`; a broken stream says the stage waits and is read again from the
 * last `seq`, never from the start and never with a second snapshot.
 */

// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  STAGE_RECONNECT_MIN_MS,
  STAGE_UNREACHABLE,
  STAGE_WAITING_WORDS,
  useStageLiveSource,
} from '../useStageLive';
import {
  fixtureEventAt,
  fixtureStageSource,
  type StageEventHandlers,
  type StageLiveSource,
} from '../stageLiveSource';
import { CLOUD_STAGE_FIXTURE } from '../stageLiveFixtures';

/** When the events are made, in epoch milliseconds. */
const AT = 1_767_016_000_000;

const fixture = CLOUD_STAGE_FIXTURE;

/** A source the test drives: what it was asked, and the handlers of its open stream. */
function drivenSource() {
  const asked = { snapshots: 0, after: [] as number[], closed: 0 };
  let handlers: StageEventHandlers | null = null;
  const source: StageLiveSource = {
    key: 'test',
    replay: false,
    snapshot: async () => {
      asked.snapshots += 1;
      return fixture.snapshot;
    },
    events: (after, given) => {
      asked.after.push(after);
      handlers = given;
      return () => {
        asked.closed += 1;
      };
    },
    memory: async () => {
      throw new Error('not read here');
    },
  };
  return {
    source,
    asked,
    send: (k: number) => handlers!.onEvent(fixtureEventAt(fixture, k, AT)),
    fail: () => handlers!.onError('The stage is out of reach.'),
  };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('useStageLiveSource', () => {
  it('reads the snapshot, then the events after its seq', async () => {
    const driven = drivenSource();
    const { result } = renderHook(() => useStageLiveSource(driven.source));
    expect(result.current.state.status).toBe('connecting');
    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current.state.status).toBe('live');
    expect(driven.asked.after).toEqual([100]);
    act(() => {
      driven.send(0);
      driven.send(1);
    });
    expect(result.current.state.seq).toBe(102);
    expect(result.current.state.episode).toBe(1);
  });

  it('waits when the stream breaks, then resumes from the last seq', async () => {
    const driven = drivenSource();
    const { result } = renderHook(() => useStageLiveSource(driven.source));
    await act(async () => {
      await Promise.resolve();
    });
    act(() => {
      driven.send(0);
      driven.send(1);
      driven.send(2);
      driven.fail();
    });
    expect(result.current.state.status).toBe('waiting');
    expect(result.current.state.waiting?.reason).toBe('unreachable');
    expect(STAGE_WAITING_WORDS.unreachable).toBe(STAGE_UNREACHABLE);
    act(() => {
      vi.advanceTimersByTime(STAGE_RECONNECT_MIN_MS);
    });
    // From the last seq read, and no second snapshot.
    expect(driven.asked.after).toEqual([100, 103]);
    expect(driven.asked.snapshots).toBe(1);
    act(() => {
      driven.send(3);
    });
    expect(result.current.state.status).toBe('live');
    expect(result.current.state.seq).toBe(104);
  });

  it('waits longer each time the stream breaks again', async () => {
    const driven = drivenSource();
    renderHook(() => useStageLiveSource(driven.source));
    const flush = async () => {
      await Promise.resolve();
      await Promise.resolve();
    };
    await act(flush);
    act(() => {
      driven.send(0);
      driven.fail();
    });
    await act(async () => {
      vi.advanceTimersByTime(STAGE_RECONNECT_MIN_MS);
      await flush();
    });
    expect(driven.asked.after).toHaveLength(2);
    act(() => {
      driven.send(1);
      driven.fail();
    });
    // The pause was reset by the event: 1 s again, then 2 s after a stream that gave nothing.
    await act(async () => {
      vi.advanceTimersByTime(STAGE_RECONNECT_MIN_MS);
      await flush();
    });
    expect(driven.asked.after).toHaveLength(3);
    act(() => driven.fail());
    await act(async () => {
      vi.advanceTimersByTime(STAGE_RECONNECT_MIN_MS);
      await flush();
    });
    expect(driven.asked.after).toHaveLength(3);
    await act(async () => {
      vi.advanceTimersByTime(STAGE_RECONNECT_MIN_MS);
      await flush();
    });
    expect(driven.asked.after).toHaveLength(4);
  });

  it('reads the snapshot again when a stream breaks before its first event', async () => {
    const driven = drivenSource();
    renderHook(() => useStageLiveSource(driven.source));
    await act(async () => {
      await Promise.resolve();
    });
    // A cursor the stage no longer keeps: refused at once, nothing read.
    act(() => driven.fail());
    await act(async () => {
      vi.advanceTimersByTime(STAGE_RECONNECT_MIN_MS);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(driven.asked.snapshots).toBe(2);
    expect(driven.asked.after).toEqual([100, 100]);
  });

  it('tries the snapshot again when it cannot be read', async () => {
    let tries = 0;
    const driven = drivenSource();
    const source: StageLiveSource = {
      ...driven.source,
      snapshot: async signal => {
        tries += 1;
        if (tries === 1) {
          throw new Error('503');
        }
        return driven.source.snapshot(signal);
      },
    };
    const { result } = renderHook(() => useStageLiveSource(source));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(result.current.state.status).toBe('waiting');
    await act(async () => {
      vi.advanceTimersByTime(STAGE_RECONNECT_MIN_MS);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(result.current.state.status).toBe('live');
    expect(driven.asked.after).toEqual([100]);
  });

  it('closes the stream when the page leaves', async () => {
    const driven = drivenSource();
    const { unmount } = renderHook(() => useStageLiveSource(driven.source));
    await act(async () => {
      await Promise.resolve();
    });
    unmount();
    expect(driven.asked.closed).toBe(1);
  });

  it('plays a fixture back to back, each episode its own ids', async () => {
    const source = fixtureStageSource(fixture, { speed: 1000 });
    const { result } = renderHook(() => useStageLiveSource(source));
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      vi.advanceTimersByTime(60 * fixture.episode.length);
    });
    const { state } = result.current;
    expect(state.episode).toBeGreaterThanOrEqual(2);
    expect(new Set(state.feed.map(entry => entry.id)).size).toBe(
      state.feed.length,
    );
  });
});
