/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage in the page: its snapshot, then the events after its `seq`.
 * When the stream breaks the stage says it waits, and the hook reconnects
 * after a growing pause (1 s, doubled, at most {@link STAGE_RECONNECT_MAX_MS}),
 * from the last `seq` it read: nothing is read twice, nothing is replayed.
 * A stream that breaks before its first event is opened again from a new
 * snapshot: its cursor may be one the stage no longer keeps.
 * A snapshot that cannot be read is tried again the same way. The state is
 * bounded (`stageLiveReducer`): the last 200 messages and actions.
 *
 * @module components/teams/live/useStageLive
 */

import { useEffect, useMemo, useReducer } from 'react';
import {
  INITIAL_STAGE_LIVE_STATE,
  stageLiveReducer,
  type StageLiveState,
} from './stageLiveReducer';
import { httpStageSource, type StageLiveSource } from './stageLiveSource';

/** The first pause before reconnecting. */
export const STAGE_RECONNECT_MIN_MS = 1000;
/** The longest pause before reconnecting. */
export const STAGE_RECONNECT_MAX_MS = 15000;

/** What the page says while the stream is out of reach. */
export const STAGE_UNREACHABLE = 'The stage is out of reach. Reconnecting.';

/** What the page says while the stage does not play, by why. */
export const STAGE_WAITING_WORDS = {
  unreachable: STAGE_UNREACHABLE,
  idle: 'Starting…',
  'warming up': 'Starting the next episode…',
  'spend limit': "The stage has used today's budget. It plays again tomorrow.",
} as const;

export interface StageLive {
  state: StageLiveState;
  /** Where the stage is read from: a memory item's content is fetched from it. */
  source: StageLiveSource;
}

/** A stage read from a source: the runtime's, or a fixture's. */
export function useStageLiveSource(source: StageLiveSource): StageLive {
  const [state, dispatch] = useReducer(
    stageLiveReducer,
    INITIAL_STAGE_LIVE_STATE,
  );
  useEffect(() => {
    let live = true;
    let seq: number | null = null;
    let pause = STAGE_RECONNECT_MIN_MS;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let close: (() => void) | undefined;
    const aborts = new AbortController();

    const retry = () => {
      if (!live) {
        return;
      }
      dispatch({ type: 'unreachable' });
      timer = setTimeout(connect, pause);
      pause = Math.min(pause * 2, STAGE_RECONNECT_MAX_MS);
    };
    const listen = (after: number) => {
      // Whether this stream gave anything: one that broke before its first
      // event may hold a cursor the stage no longer keeps (it answers 410,
      // which an EventSource cannot read), so the next try reads the
      // snapshot again.
      let read = false;
      close = source.events(after, {
        onEvent: event => {
          if (!live) {
            return;
          }
          read = true;
          pause = STAGE_RECONNECT_MIN_MS;
          seq = Math.max(seq ?? 0, event.seq);
          dispatch({ type: 'event', event });
        },
        onError: () => {
          close = undefined;
          if (!read) {
            seq = null;
          }
          retry();
        },
      });
    };
    function connect() {
      if (seq !== null) {
        listen(seq);
        return;
      }
      source.snapshot(aborts.signal).then(
        snapshot => {
          if (!live) {
            return;
          }
          seq = snapshot.seq;
          dispatch({ type: 'snapshot', snapshot });
          listen(snapshot.seq);
        },
        () => retry(),
      );
    }
    connect();
    return () => {
      live = false;
      aborts.abort();
      if (timer !== undefined) {
        clearTimeout(timer);
      }
      close?.();
    };
  }, [source]);
  return { state, source };
}

/** A stage read from its runtime: `<aiAgents>/api/ai-agents/v1/agents/deployments/at/<slug>/live`. */
export function useStageLive(stageUrl: string): StageLive {
  const source = useMemo(() => httpStageSource(stageUrl), [stageUrl]);
  return useStageLiveSource(source);
}
