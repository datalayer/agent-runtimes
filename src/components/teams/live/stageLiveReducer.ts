/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a live stage holds in the page, from its snapshot and the events
 * after it. Pure and bounded: an event is applied once (by its `seq`), the
 * feed keeps the last {@link STAGE_FEED_LIMIT} messages and actions, and an
 * action leaves one trace per pair of ends, the latest. A prop's state
 * changes on a `prop` event only: the runtime says it, the page draws it.
 * A new episode puts the props back to their initial state and clears the
 * traces and who is working.
 *
 * @module components/teams/live/stageLiveReducer
 */

import type {
  StageActionEvent,
  StageCastMember,
  StageEvent,
  StageFeedEntry,
  StageMemoryEntry,
  StageMessageEvent,
  StageProp,
  StageSnapshot,
  StageWaitingReason,
} from './stageLiveTypes';
import { STAGE_AUDIENCE } from './stageLiveTypes';

/** The reasons a stage waits, as its runtime says them. */
const WAITING_REASONS: readonly StageWaitingReason[] = [
  'warming up',
  'idle',
  'spend limit',
];

/** The messages and actions the feed keeps: the last ones. */
export const STAGE_FEED_LIMIT = 200;

/**
 * Where the stage is: reading its snapshot, live, starting (it was idle,
 * or warms up for its next episode: the last episode stays shown), or
 * waiting (its day's budget used, or out of reach).
 */
export type StageLiveStatus = 'connecting' | 'live' | 'starting' | 'waiting';

/** Why the stage does not play now: the runtime's reason, or the stream out of reach. */
export type StageLiveWait = {
  reason: StageWaitingReason | 'unreachable';
  /** The event that said it. */
  seq: number;
};

export interface StageLiveState {
  status: StageLiveStatus;
  /** Why it does not play now: none while it plays. */
  waiting: StageLiveWait | null;
  episode: number;
  seq: number;
  /** The episode's title: empty between two episodes. */
  title: string;
  /** The beat playing now. */
  beat: { id: string; cue: string } | null;
  cast: readonly StageCastMember[];
  /** Where the scene places its actors and props; unsaid, by group. */
  positions: Readonly<Record<string, { x: number; y: number }>> | null;
  castById: Readonly<Record<string, StageCastMember>>;
  props: Readonly<Record<string, StageProp>>;
  /** The props' ids, in the snapshot's order. */
  propIds: readonly string[];
  /** The last messages and actions, oldest first. */
  feed: readonly StageFeedEntry[];
  /** The latest action between two ends in this episode, by `from->to`. */
  traces: Readonly<Record<string, StageActionEvent>>;
  /** The newest message: the pulse the graph sends along its edge. */
  lastMessage: StageMessageEvent | null;
  /** The newest action: the link the graph flashes. */
  lastAction: StageActionEvent | null;
  /** Who is working now. */
  working: Readonly<Record<string, boolean>>;
  memory: readonly StageMemoryEntry[];
}

export type StageLiveAction =
  | { type: 'snapshot'; snapshot: StageSnapshot }
  | { type: 'event'; event: StageEvent }
  /** The stream is out of reach: the page waits, and reconnects. */
  | { type: 'unreachable' };

export const INITIAL_STAGE_LIVE_STATE: StageLiveState = {
  status: 'connecting',
  waiting: null,
  episode: 0,
  seq: 0,
  title: '',
  beat: null,
  cast: [],
  positions: null,
  castById: {},
  props: {},
  propIds: [],
  feed: [],
  traces: {},
  lastMessage: null,
  lastAction: null,
  working: {},
  memory: [],
};

/** The key of a trace: its two ends. */
export const traceKey = (from: string, to: string): string => `${from}->${to}`;

const appendFeed = (
  feed: readonly StageFeedEntry[],
  entry: StageFeedEntry,
): StageFeedEntry[] =>
  feed.length >= STAGE_FEED_LIMIT
    ? [...feed.slice(feed.length - STAGE_FEED_LIMIT + 1), entry]
    : [...feed, entry];

/** Idle or warming up, it starts: the watcher's own connection wakes it. */
const waitingStatus = (reason: StageWaitingReason): StageLiveStatus =>
  reason === 'spend limit' ? 'waiting' : 'starting';

function fromSnapshot(snapshot: StageSnapshot): StageLiveState {
  const traces: Record<string, StageActionEvent> = {};
  const feed = snapshot.messages.slice(-STAGE_FEED_LIMIT);
  for (const entry of feed) {
    if (
      entry.type === 'action' &&
      entry.to &&
      entry.episode === snapshot.episode
    ) {
      traces[traceKey(entry.from, entry.to)] = entry;
    }
  }
  const waiting = snapshot.waiting ?? null;
  if (waiting && !WAITING_REASONS.includes(waiting.reason)) {
    throw new Error(
      `The stage waits for a reason this page does not read: ${JSON.stringify(waiting.reason)}.`,
    );
  }
  return {
    ...INITIAL_STAGE_LIVE_STATE,
    // Waiting as the snapshot says: its event may be past the ring.
    status: waiting ? waitingStatus(waiting.reason) : 'live',
    waiting,
    episode: snapshot.episode,
    seq: snapshot.seq,
    title: snapshot.title,
    cast: snapshot.cast,
    positions: snapshot.positions ?? null,
    castById: Object.fromEntries(snapshot.cast.map(one => [one.id, one])),
    props: Object.fromEntries(snapshot.props.map(prop => [prop.id, prop])),
    propIds: snapshot.props.map(prop => prop.id),
    feed,
    // The links as they stand; no pulse or flash for what already happened.
    traces,
    memory: snapshot.memory,
  };
}

function applyEvent(state: StageLiveState, event: StageEvent): StageLiveState {
  // Each event once: one the snapshot already holds changes nothing.
  if (event.seq <= state.seq) {
    return state;
  }
  const next: StageLiveState = {
    ...state,
    seq: event.seq,
    episode: event.episode,
    // Anything but `waiting` says the stage plays again.
    ...(event.type === 'waiting'
      ? {}
      : { status: 'live' as const, waiting: null }),
  };
  switch (event.type) {
    case 'episode': {
      // An episode can end before its announced beats, when its watchers
      // leave: the end is the end all the same.
      if (event.phase === 'end') {
        return { ...next, title: '', beat: null, working: {} };
      }
      const props: Record<string, StageProp> = {};
      for (const id of state.propIds) {
        const prop = state.props[id];
        props[id] = { ...prop, state: prop.initial };
      }
      return {
        ...next,
        title: event.title,
        beat: null,
        props,
        traces: {},
        working: {},
        lastAction: null,
        lastMessage: null,
        // The runtime starts each episode afresh: on the scene's initial
        // items, which the event carries, or on an empty memory space.
        memory: event.memory ?? [],
      };
    }
    case 'beat':
      return { ...next, beat: { id: event.beat_id, cue: event.cue } };
    case 'message':
      return {
        ...next,
        feed: appendFeed(state.feed, event),
        lastMessage: event,
      };
    case 'action':
      return {
        ...next,
        feed: appendFeed(state.feed, event),
        // An action that hit no prop is a line of the feed, with no trace.
        ...(event.to
          ? {
              traces: {
                ...state.traces,
                [traceKey(event.from, event.to)]: event,
              },
              lastAction: event,
            }
          : {}),
      };
    case 'prop': {
      const prop = state.props[event.id];
      if (!prop) {
        throw new Error(
          `The stage changed the prop "${event.id}", which its snapshot does not have (it has ${state.propIds.join(', ') || 'none'}).`,
        );
      }
      return {
        ...next,
        props: { ...state.props, [event.id]: { ...prop, state: event.state } },
      };
    }
    case 'working':
      return {
        ...next,
        working: { ...state.working, [event.member]: event.on },
      };
    case 'memory': {
      const entry: StageMemoryEntry = {
        id: event.id,
        kind: event.kind,
        title: event.title,
        updated_seq: event.seq,
      };
      const at = state.memory.findIndex(one => one.id === event.id);
      return {
        ...next,
        memory:
          at < 0
            ? [...state.memory, entry]
            : state.memory.map((one, index) => (index === at ? entry : one)),
      };
    }
    case 'waiting': {
      if (!WAITING_REASONS.includes(event.reason)) {
        throw new Error(
          `The stage waits for a reason this page does not read: ${JSON.stringify(event.reason)}.`,
        );
      }
      return {
        ...next,
        status: waitingStatus(event.reason),
        waiting: { reason: event.reason, seq: event.seq },
      };
    }
    default: {
      const unknown: never = event;
      throw new Error(
        `The stage sent an event of a type this page does not read: ${JSON.stringify((unknown as { type?: unknown }).type)}.`,
      );
    }
  }
}

/** The stage after an action: a snapshot read, an event, or the stream out of reach. */
export function stageLiveReducer(
  state: StageLiveState,
  action: StageLiveAction,
): StageLiveState {
  switch (action.type) {
    case 'snapshot':
      return fromSnapshot(action.snapshot);
    case 'event':
      return applyEvent(state, action.event);
    case 'unreachable':
      return {
        ...state,
        status: 'waiting',
        waiting: { reason: 'unreachable', seq: state.seq },
      };
  }
}

/**
 * The cue of the beat a line was said in: the audience's last cue before
 * it, in its episode, while the feed still holds it.
 */
export function beatOf(
  feed: readonly StageFeedEntry[],
  entry: StageFeedEntry,
): string | null {
  const at = feed.findIndex(one => one.id === entry.id);
  for (let index = at; index >= 0; index -= 1) {
    const one = feed[index];
    if (one.episode !== entry.episode) {
      return null;
    }
    if (one.type === 'message' && one.from === STAGE_AUDIENCE) {
      return one.text;
    }
  }
  return null;
}
