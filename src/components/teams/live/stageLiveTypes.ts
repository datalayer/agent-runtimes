/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage, as its runtime streams it: one always-on runtime hosts every
 * actor of a scene and plays its episodes back to back; every visitor
 * watches the same run. The page reads a snapshot first
 * (`<stage>/live/snapshot`), then the events after its `seq`
 * (`<stage>/live/events?after=<seq>`, Server-Sent Events), and fetches a
 * memory item's content by its id when one is opened
 * (`<stage>/live/memory/<id>`).
 *
 * @module components/teams/live/stageLiveTypes
 */

/** Who says a beat's cue, in a message's `from` or `to`: no member, and no edge on the stage. */
export const STAGE_AUDIENCE = 'audience';

/** How a message or an action travels. */
export type StageProtocol = 'a2a' | 'ucp' | 'mcp' | 'http';

/**
 * What an action did to its target. `held`: a change asked and not made,
 * waiting for a person's approval.
 */
export type StageOutcome =
  'ok' | 'refused' | 'breached' | 'protected' | 'isolated' | 'held' | 'error';

/** A prop's state: it follows the outcomes of the actions on it. */
export type StagePropState =
  'ok' | 'probed' | 'breached' | 'protected' | 'isolated';

/** What a prop is. */
export type StagePropKind =
  'resource' | 'endpoint' | 'dataset' | 'ledger' | 'document';

/** What a memory item is. */
export type StageMemoryKind = 'document' | 'spreadsheet' | 'notebook' | 'deck';

/** An actor of the stage, as the snapshot gives it. */
export interface StageCastMember {
  id: string;
  /** The name the audience sees. */
  name: string;
  /** Its icons-react export name: `AwsAwsSecurityHubIcon`. */
  icon: string;
  /** One emoji: said where no icon is drawn (a screen reader, a text line). */
  face: string;
  /** Its colour: a palette name (`red`, `violet`), drawn through `usePaletteColor`. */
  color: string;
  /** Its role group, as the stage labels its actors: `Attackers`, `Defenders`; empty for none. */
  group: string;
  /** One line of who it is here. */
  line: string;
  /** The ids it talks to: the stage's edges. */
  talks_to: string[];
  /** Whether it is the main actor: the one whose memory the drawer shows. */
  main: boolean;
}

/** A prop of the stage: a resource, an endpoint, a dataset, a ledger, a document. */
export interface StageProp {
  id: string;
  kind: StagePropKind;
  /** Its icons-react export name: `AwsAmazonSimpleStorageServiceIcon`. */
  icon: string;
  label: string;
  /** The cast member that guards or owns it: it is drawn beside it. */
  attached_to: string;
  /** Shown on hover, in its order. */
  details: Record<string, string>;
  /** Its state now. */
  state: StagePropState;
  /** The state each episode starts it in: the scene's `state`. */
  initial: StagePropState;
}

/** A memory item's entry: its content is fetched by its id. */
export interface StageMemoryEntry {
  id: string;
  kind: StageMemoryKind;
  title: string;
  /** The `seq` of its last change: a cached content older than it is stale. */
  updated_seq: number;
  /**
   * It was there when the episode started (the scene's `memory.initial`), and
   * no one wrote it since: `updated_seq` 0, and not counted in its tab.
   */
  initial?: true;
}

/** A part of an A2A message or artifact: words, or data with its media type. */
export interface StageA2APart {
  text?: string;
  data?: unknown;
  mediaType?: string;
  metadata?: Record<string, unknown>;
}

/** An A2A message, as it went over the wire. */
export interface StageA2AMessage {
  messageId: string;
  role: 'ROLE_USER' | 'ROLE_AGENT';
  parts: StageA2APart[];
  contextId?: string;
  taskId?: string;
  metadata?: Record<string, unknown>;
}

/** An A2A task, as the stream that answered a request put it together. */
export interface StageA2ATask {
  id: string;
  contextId: string;
  status: {
    state: string;
    message?: StageA2AMessage;
    timestamp?: string;
  };
  history?: StageA2AMessage[];
  artifacts: {
    artifactId: string;
    name?: string;
    parts: StageA2APart[];
    metadata?: Record<string, unknown>;
  }[];
  metadata?: Record<string, unknown>;
}

/**
 * What went over A2A for a message, bounded as its text is (each string cut
 * at 600 characters, each list at 20 items): the request sent, then what
 * answered it — the task its stream put together, a message, or the error
 * the request was refused with.
 */
export type StageA2APayload =
  | {
      method: 'SendStreamingMessage';
      params: {
        message: StageA2AMessage;
        configuration: {
          returnImmediately: boolean;
          acceptedOutputModes: string[];
        };
      };
    }
  | { task: StageA2ATask }
  | { message: StageA2AMessage }
  | { error: unknown };

/** A message between two actors. */
export interface StageMessageEvent {
  type: 'message';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  id: string;
  /** A member, or {@link STAGE_AUDIENCE}: the cue that starts a beat. */
  from: string;
  to: string;
  over: StageProtocol;
  /** At most 600 characters, cut with `…`. */
  text: string;
  in_reply_to?: string;
  /** What went over A2A: every message `over` A2A carries it. */
  a2a?: StageA2APayload;
}

/** A call a skill's tool made: from a member to a prop or another member. */
export interface StageActionEvent {
  type: 'action';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  id: string;
  from: string;
  /** The prop it hit, or a member; empty when it hit no prop. */
  to: string;
  over: StageProtocol;
  method: string;
  target: string;
  status: number | 'ok' | 'refused' | 'error';
  outcome: StageOutcome;
  duration_ms: number;
  skill?: string;
}

export interface StageEpisodeEvent {
  type: 'episode';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  phase: 'start' | 'end';
  title: string;
  /**
   * At `start`, the beats announced; at `end`, the beats played: fewer when
   * the watchers left and the episode ended early.
   */
  beat_count: number;
  /**
   * At `start`, the items the memory holds before the main actor writes;
   * absent for a scene with none: the memory then starts empty.
   */
  memory?: StageMemoryEntry[];
}

export interface StageBeatEvent {
  type: 'beat';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  beat_id: string;
  cue: string;
}

export interface StagePropEvent {
  type: 'prop';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  id: string;
  state: StagePropState;
  by: string;
  reason: string;
}

export interface StageWorkingEvent {
  type: 'working';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  member: string;
  on: boolean;
}

export interface StageMemoryEvent {
  type: 'memory';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  id: string;
  kind: StageMemoryKind;
  title: string;
  op: 'create' | 'update';
}

/**
 * Why a stage waits. It plays only while someone watches its stream:
 * `idle` when nobody did (a watcher's connection wakes it), `warming up`
 * as its next episode starts, `spend limit` once its day's budget is used.
 */
export type StageWaitingReason = 'warming up' | 'idle' | 'spend limit';

export interface StageWaitingEvent {
  type: 'waiting';
  seq: number;
  episode: number;
  /** When the stage made it, in epoch milliseconds. */
  at: number;
  reason: StageWaitingReason;
}

/** One event of the stream: each carries a monotonic `seq`, its episode and when it was made (`at`). */
export type StageEvent =
  | StageEpisodeEvent
  | StageBeatEvent
  | StageMessageEvent
  | StageActionEvent
  | StagePropEvent
  | StageWorkingEvent
  | StageMemoryEvent
  | StageWaitingEvent;

/** An event before it is stamped with its time: a recorded one, stamped as it plays. */
export type StageUnstampedEvent<E extends StageEvent = StageEvent> =
  E extends unknown ? Omit<E, 'at'> : never;

/** What the feed lists: the messages and the actions. */
export type StageFeedEntry = StageMessageEvent | StageActionEvent;

/** `GET <stage>/live/snapshot`. */
export interface StageSnapshot {
  episode: number;
  seq: number;
  /** The episode's title: empty between two episodes. */
  title: string;
  cast: StageCastMember[];
  props: StageProp[];
  /**
   * Where the scene places its actors and props (`stage.positions`),
   * fractions of the box: all of them, or unsaid for a layout by group.
   */
  positions?: Record<string, { x: number; y: number }>;
  /** The last 200 messages and actions, oldest first, each with its `at`. */
  messages: StageFeedEntry[];
  memory: StageMemoryEntry[];
  /**
   * Why the stage does not play now, as its last `waiting` event said, or
   * `null` while it plays: a visitor arriving after that event reads it here.
   */
  waiting: { reason: StageWaitingReason; seq: number } | null;
}

/** `GET <stage>/live/memory/<id>`: a document is markdown. */
export interface StageDocumentContent {
  id: string;
  kind: 'document';
  title: string;
  content: string;
}

export interface StageSpreadsheetContent {
  id: string;
  kind: 'spreadsheet';
  title: string;
  content: { columns: string[]; rows: (string | number | null)[][] };
}

export interface StageNotebookContent {
  id: string;
  kind: 'notebook';
  title: string;
  /** An nbformat 4 document. */
  content: {
    cells: unknown[];
    metadata?: Record<string, unknown>;
    nbformat?: number;
    nbformat_minor?: number;
  };
}

export interface StageDeckContent {
  id: string;
  kind: 'deck';
  title: string;
  content: { slides: { title: string; body: string }[] };
}

export type StageMemoryContent =
  | StageDocumentContent
  | StageSpreadsheetContent
  | StageNotebookContent
  | StageDeckContent;
