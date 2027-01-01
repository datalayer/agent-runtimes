/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Where a live stage is read from: its runtime over HTTP
 * ({@link httpStageSource}: the snapshot, the events after a `seq` as
 * Server-Sent Events, a memory item by its id), or a stream written
 * in advance and played in the page ({@link fixtureStageSource}), for tests and design work. A page
 * names which one it reads: nothing falls back from one to the other.
 *
 * @module components/teams/live/stageLiveSource
 */

import type {
  StageEvent,
  StageMemoryContent,
  StageSnapshot,
  StageUnstampedEvent,
} from './stageLiveTypes';

/** What the stream tells its reader. */
export interface StageEventHandlers {
  onEvent: (event: StageEvent) => void;
  /** The stream broke: closed already; the reader reconnects. */
  onError: (reason: string) => void;
}

export interface StageLiveSource {
  /** What the source is, said once: its address, or `fixture:<name>`. */
  key: string;
  /** Its episodes were written in advance and play in the page: the stage says "Replay", never "Live". */
  replay: boolean;
  snapshot: (signal: AbortSignal) => Promise<StageSnapshot>;
  /** The events after `after`, until the returned function closes them. */
  events: (after: number, handlers: StageEventHandlers) => () => void;
  memory: (id: string, signal: AbortSignal) => Promise<StageMemoryContent>;
}

/** A stage's live address, with no trailing slash: `<aiAgents>/api/ai-agents/v1/agents/deployments/at/<slug>/live`. */
const trimmed = (url: string): string => url.replace(/\/+$/, '');

async function readJson<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    signal,
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(`${url} answered ${response.status}.`);
  }
  return (await response.json()) as T;
}

/** The event a `data:` line carries; anything that is not one is refused. */
export function parseStageEvent(data: string): StageEvent {
  const event = JSON.parse(data) as Partial<StageEvent>;
  if (
    !event ||
    typeof event !== 'object' ||
    typeof event.type !== 'string' ||
    typeof event.seq !== 'number' ||
    typeof event.episode !== 'number' ||
    typeof event.at !== 'number'
  ) {
    throw new Error(
      `A stage event has a type, a seq, an episode and an at: ${data.slice(0, 120)}`,
    );
  }
  return event as StageEvent;
}

/** A stage read from its runtime, through the public read-only proxy. */
export function httpStageSource(stageUrl: string): StageLiveSource {
  const base = trimmed(stageUrl);
  return {
    key: base,
    replay: false,
    snapshot: signal => readJson<StageSnapshot>(`${base}/snapshot`, signal),
    memory: (id, signal) =>
      readJson<StageMemoryContent>(
        `${base}/memory/${encodeURIComponent(id)}`,
        signal,
      ),
    events: (after, { onEvent, onError }) => {
      const stream = new EventSource(`${base}/events?after=${after}`);
      let open = true;
      const close = () => {
        open = false;
        stream.close();
      };
      stream.onmessage = message => {
        if (!open) {
          return;
        }
        let event: StageEvent;
        try {
          event = parseStageEvent(String(message.data));
        } catch (error) {
          close();
          onError((error as Error).message);
          return;
        }
        onEvent(event);
      };
      // The browser would reconnect from the first `after`: the reader does,
      // from the last `seq` it read.
      stream.onerror = () => {
        if (open) {
          close();
          onError('The stage is out of reach.');
        }
      };
      return close;
    },
  };
}

/** A stage written down: its snapshot, its episodes' events, and its memory's contents. */
export interface StageFixture {
  name: string;
  snapshot: StageSnapshot;
  /**
   * The stage's episodes, one after another (each from its `episode` start
   * to its end), played again and again: one for most stages, two for a
   * stage of two cases. Their `seq` and `episode` are renumbered as they
   * play, after the snapshot's, and each event is stamped with the time it
   * is played (`at`).
   */
  episode: readonly StageUnstampedEvent[];
  /** Each event's wait before it, in milliseconds, by its type. */
  pace: Readonly<Record<StageEvent['type'], number>>;
  memory: Readonly<Record<string, StageMemoryContent>>;
}

const fixtureStarts = new WeakMap<StageFixture, readonly number[]>();

/**
 * For each event of the fixture, how many of its episodes started before or
 * at it (one at least): counted once per fixture.
 */
function startsOf(fixture: StageFixture): readonly number[] {
  let starts = fixtureStarts.get(fixture);
  if (!starts) {
    let started = 0;
    starts = fixture.episode.map(event => {
      if (event.type === 'episode' && event.phase === 'start') {
        started += 1;
      }
      return Math.max(1, started);
    });
    fixtureStarts.set(fixture, starts);
  }
  return starts;
}

/**
 * The fixture's `k`-th event after its snapshot: its episode renumbered
 * (each `episode` start is the next one), its `seq` the next, stamped `at`
 * (epoch milliseconds).
 */
export function fixtureEventAt(
  fixture: StageFixture,
  k: number,
  at: number,
): StageEvent {
  const length = fixture.episode.length;
  const event = fixture.episode[k % length];
  const starts = startsOf(fixture);
  const episode =
    fixture.snapshot.episode +
    Math.floor(k / length) * starts[length - 1] +
    starts[k % length];
  return {
    ...event,
    seq: fixture.snapshot.seq + 1 + k,
    episode,
    at,
    // A message or an action is one of its episode: its id says which.
    ...(event.type === 'message' || event.type === 'action'
      ? { id: `${event.id}.${episode}` }
      : {}),
  } as StageEvent;
}

/** A stage written down, played in the page, its episodes back to back. */
export function fixtureStageSource(
  fixture: StageFixture,
  { speed = 1 }: { speed?: number } = {},
): StageLiveSource {
  return {
    key: `fixture:${fixture.name}`,
    replay: true,
    snapshot: async () => fixture.snapshot,
    memory: async id => {
      const content = fixture.memory[id];
      if (!content) {
        throw new Error(
          `The fixture ${fixture.name} has no memory item ${id}.`,
        );
      }
      return content;
    },
    events: (after, { onEvent }) => {
      let k = Math.max(0, after - fixture.snapshot.seq);
      let timer: ReturnType<typeof setTimeout> | undefined;
      const next = () => {
        const wait = Math.round(
          fixture.pace[fixture.episode[k % fixture.episode.length].type] /
            speed,
        );
        timer = setTimeout(() => {
          // Stamped as it is played, as the runtime stamps what it streams.
          const event = fixtureEventAt(fixture, k, Date.now());
          k += 1;
          onEvent(event);
          next();
        }, wait);
      };
      next();
      return () => {
        if (timer !== undefined) {
          clearTimeout(timer);
        }
      };
    },
  };
}
