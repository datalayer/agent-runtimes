/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A home's agents and sessions: what the VS Code extension's Home and
 * Datalayer Desktop's Home list of the person's, and what each row offers —
 * the same lists `agent` prints as it starts
 * (`agent_runtimes/agent/start_lists.py`), in a page.
 *
 * - **Agents**: the person's agent runtimes on Datalayer, as the runtimes
 *   service lists them (`GET /api/runtimes/v1/runtimes`, the Operator's
 *   records): running first, then those changing, then paused; each with
 *   its phase, whether it is always-on (an attribute, never a kind) and how
 *   many sessions are on it. Named as given, else by its agentspec, else by
 *   its uid — a runtime's identity is its uid, never its pod.
 * - **Sessions**: the open and paused ones, on Datalayer and on this
 *   machine, most recently active first; more than
 *   {@link HOME_SESSIONS_SHOWN} are cut to the first three, a row for those
 *   between, and the last three, as the start screen cuts them.
 * - **What each row offers**: open (join) a session, a new session on a
 *   running agent, pause, resume, remove — and why a row offers less.
 *   Pausing a session leaves its agent running with its other sessions; a
 *   session paused with its agent comes back when its agent is resumed, and
 *   one paused on its own before stays paused until it is resumed itself.
 * - **The requests**: pause (`POST …/runtimes/{uid}/pause {mode}`), resume
 *   (`POST …/runtimes/{uid}/resume`) and remove (`DELETE …/runtimes/{uid}`)
 *   of an agent, through the runtimes service with the person's token;
 *   a session's go to its agent's session API (`agentSessionsClient`:
 *   `resume`, `remove`, and {@link pauseSession} for `stop`).
 *
 * Pure: no host API. The host lists, sends and draws.
 *
 * @module portable/agentsHome
 */

import { refusalBody, refusalDetail } from './agUiRefusal';
import {
  type AgentSessionsClient,
  agentRuntimesUrlOf,
  RuntimeRefusal,
} from './sessions';
import {
  ELSEWHERE_SENTENCE,
  placeKey,
  placeLabel,
  type SessionEntry,
  type SessionPlace,
} from './sessionList';

// ─── Agents ────────────────────────────────────────────────────────────────

/** Where the runtimes service keeps the person's runtimes. */
export const RUNTIMES_PATH = '/api/runtimes/v1/runtimes';

/** The phases the Operator says of a runtime. */
export const RUNTIME_PHASES = [
  'pending',
  'starting',
  'running',
  'pausing',
  'paused',
  'resuming',
  'stopping',
  'ended',
] as const;

/** How a home groups an agent: by what can be done with it now. */
export type HomeAgentState = 'running' | 'changing' | 'paused' | 'other';

/** The group of each phase: a phase under way is `changing`, nothing is done to it but a removal. */
export const STATE_OF_PHASE: Readonly<Record<string, HomeAgentState>> = {
  running: 'running',
  pending: 'changing',
  starting: 'changing',
  pausing: 'changing',
  resuming: 'changing',
  stopping: 'changing',
  paused: 'paused',
};

/** The order agents are listed in. */
export const AGENT_STATE_ORDER: readonly HomeAgentState[] = [
  'running',
  'changing',
  'paused',
  'other',
];

/** What a row offers. */
export type HomeAction = 'open' | 'new-session' | 'pause' | 'resume' | 'remove';

/** One of the person's agents, as a home lists it. */
export interface HomeAgent {
  /** The runtime's uid: its identity (`agent runtimes pause|resume|rm <uid>`). */
  uid: string;
  /** Its given name, else its agentspec, else its uid. */
  name: string;
  /** The Operator's phase, lower case; `unknown` when it says none. */
  phase: string;
  state: HomeAgentState;
  /** Always-on, as the Operator says it: an attribute of the agent, never a kind. */
  alwaysOn: boolean;
  /** How many sessions are on it, as the Operator counts them. */
  sessions: number;
  agentSpecId: string;
  /** Its agents' ULIDs, as the Operator records them. */
  agentUids: string[];
  /** Its address, from which its agents' is read; `''` while it has none (paused). */
  ingress: string;
  /** Why its last pause or resume did not go through, `''` when it did. */
  failed: string;
  actions: HomeAction[];
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const text = (value: unknown): string =>
  typeof value === 'string' ? value : '';

/**
 * One runtime of the runtimes service, as a home lists it; `null` when it is
 * no agent's (a sandbox, a notebook) or has ended.
 *
 * @param raw - The record as answered.
 *
 * @returns The agent, or null.
 *
 * @throws Error when an agent's record names no uid.
 */
export function homeAgentOf(raw: Record<string, unknown>): HomeAgent | null {
  const kind = text(raw.kind);
  const agentSpecId = text(raw.agent_spec_id);
  if (kind !== 'agent' && !(kind === '' && agentSpecId)) {
    return null;
  }
  const uid = text(raw.uid);
  if (!uid) {
    throw new Error(
      'The runtimes service listed an agent runtime without its uid.',
    );
  }
  const phase = text(raw.phase).trim().toLowerCase() || 'unknown';
  if (phase === 'ended') {
    return null;
  }
  const state = STATE_OF_PHASE[phase] ?? 'other';
  const sessions = Array.isArray(raw.sessions)
    ? raw.sessions.length
    : Number(raw.sessions) || 0;
  const agentUids = (Array.isArray(raw.agents) ? raw.agents : [])
    .filter(isRecord)
    .map(agent => text(agent.agentUid) || text(agent.agent_uid))
    .filter(Boolean);
  const pause = isRecord(raw.pause) ? raw.pause : {};
  return {
    uid,
    name: text(raw.given_name) || agentSpecId || uid,
    phase,
    state,
    alwaysOn: raw.always_on === true,
    sessions,
    agentSpecId,
    agentUids,
    ingress: text(raw.ingress),
    failed: text(pause.failed),
    actions: agentActionsOf(state),
  };
}

/**
 * What an agent row offers in its state: a new session, pause and remove
 * while it runs; resume and remove while paused; remove alone otherwise.
 *
 * @param state - Its group.
 *
 * @returns The actions, in the row's order.
 */
export function agentActionsOf(state: HomeAgentState): HomeAction[] {
  switch (state) {
    case 'running':
      return ['new-session', 'pause', 'remove'];
    case 'paused':
      return ['resume', 'remove'];
    default:
      return ['remove'];
  }
}

/**
 * The person's agents from the runtimes service's records, running first,
 * then changing, then paused, each group by name.
 *
 * @param records - `GET /api/runtimes/v1/runtimes`'s `runtimes`, raw.
 *
 * @returns The agents.
 */
export function homeAgentsOf(records: readonly unknown[]): HomeAgent[] {
  const order = new Map(
    AGENT_STATE_ORDER.map((state, index) => [state, index]),
  );
  return records
    .filter(isRecord)
    .map(homeAgentOf)
    .filter((agent): agent is HomeAgent => agent !== null)
    .sort(
      (a, b) =>
        (order.get(a.state) ?? 0) - (order.get(b.state) ?? 0) ||
        a.name.toLowerCase().localeCompare(b.name.toLowerCase()),
    );
}

// ─── Sessions ──────────────────────────────────────────────────────────────

/** How many sessions are listed whole; more are cut. */
export const HOME_SESSIONS_SHOWN = 6;

/** How many are kept at each end of a cut list. */
export const HOME_SESSIONS_EACH_END = 3;

/** One open or paused session, as a home lists it. */
export interface HomeSession {
  /** Unique in the list: its place and its uid. */
  key: string;
  /** `<AGENT_ULID>:<SESSION_ULID>`, `''` when the row names no agent. */
  address: string;
  uid: string;
  agentUid: string;
  title: string;
  /** Its agent, by its agentspec's name. */
  agent: string;
  state: 'open' | 'paused';
  /** While open: `idle`, `running` or `waiting`; `''` otherwise. */
  turn: string;
  place: SessionPlace;
  /** *On Datalayer*, *On this machine — <folder>*. */
  where: string;
  /** On Datalayer, the runtime it runs on; `''` otherwise. */
  runtimeUid: string;
  /** When it last moved (ISO 8601). */
  moment: string;
  actions: HomeAction[];
  /**
   * Resumed through its agent: paused with it, it comes back when its agent
   * is resumed (`agent runtimes resume <uid>`) — this is that agent's uid.
   */
  resumeAgent: string;
  /** Why it offers less than its state would, `''` when it does not. */
  why: string;
}

/** The sentence when a session names no agent, so no session API answers for it. */
export const NO_AGENT_SAID =
  'Its row names no agent, so only its chat opens it: pause and remove it from the chat.';

/** The sentence when a session runs on no runtime of the person's (a team run's seat, AWS AgentCore). */
export const NOT_ON_A_RUNTIME_SAID =
  'It runs on no agent runtime of yours: open it in the chat.';

/**
 * The open and paused sessions of the merged places as a home lists them,
 * most recently active first, each with what it offers.
 *
 * @param entries - The sessions with their places (`mergePlaces`' entries).
 * @param agents - The person's agents, to know a paused agent's sessions.
 *
 * @returns The sessions.
 */
export function homeSessionsOf(
  entries: readonly SessionEntry[],
  agents: readonly HomeAgent[] = [],
): HomeSession[] {
  const agentOf = new Map(
    agents.map(agent => [agent.uid.toLowerCase(), agent]),
  );
  const seen = new Set<string>();
  const sessions: HomeSession[] = [];
  for (const entry of entries) {
    const { row, place } = entry;
    if (row.state !== 'open' && row.state !== 'paused') {
      continue;
    }
    if (row.archived || row.purpose === 'test') {
      continue;
    }
    const key = `${placeKey(place)}:${row.uid.toUpperCase()}`;
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    const runtimeUid =
      place.kind === 'datalayer' && row.runsOn?.kind === 'runtime'
        ? row.runsOn.uid
        : '';
    const agent = runtimeUid
      ? agentOf.get(runtimeUid.toLowerCase())
      : undefined;
    const { actions, resumeAgent, why } = sessionActionsOf({
      state: row.state,
      agentUid: row.agentUid,
      place,
      onRuntime: place.kind === 'local' || Boolean(runtimeUid),
      elsewhere: entry.elsewhere,
      agent,
    });
    sessions.push({
      key,
      address: row.address,
      uid: row.uid,
      agentUid: row.agentUid,
      title: row.title,
      agent: entry.application.name,
      state: row.state,
      turn: row.turn,
      place,
      where: placeLabel(place),
      runtimeUid,
      moment: row.lastActivityAt || row.startedAt,
      actions,
      resumeAgent,
      why,
    });
  }
  return sessions.sort((a, b) => b.moment.localeCompare(a.moment));
}

/**
 * What a session row offers: open, pause and remove while open; open,
 * resume and remove while paused on a running agent; open and resume —
 * through its agent — while its agent is paused, open alone while its agent
 * is changing (a removal is its runtime's, which answers only while it
 * runs); open alone when no session API answers for it.
 *
 * @param session - Its state, agent, place, whether a runtime of the person's holds it, whether another host holds it, its agent.
 * @param session.state - `open` or `paused`.
 * @param session.agentUid - Its agent's ULID, `''` when the row names none.
 * @param session.place - Where it is.
 * @param session.onRuntime - Whether it runs on a runtime the verbs reach.
 * @param session.elsewhere - Whether VS Code or a terminal holds it.
 * @param session.agent - Its agent on Datalayer, when listed.
 *
 * @returns The actions, the agent a resume goes through, and why it offers less.
 */
export function sessionActionsOf(session: {
  state: 'open' | 'paused';
  agentUid: string;
  place: SessionPlace;
  onRuntime: boolean;
  elsewhere: boolean;
  agent?: HomeAgent;
}): { actions: HomeAction[]; resumeAgent: string; why: string } {
  if (!session.agentUid) {
    return { actions: ['open'], resumeAgent: '', why: NO_AGENT_SAID };
  }
  if (!session.onRuntime) {
    if (session.state === 'paused' && session.place.kind === 'datalayer') {
      // Paused with no runtime: its agent was paused, or removed.
      return { actions: ['open', 'remove'], resumeAgent: '', why: '' };
    }
    return { actions: ['open'], resumeAgent: '', why: NOT_ON_A_RUNTIME_SAID };
  }
  if (session.elsewhere) {
    return { actions: ['remove'], resumeAgent: '', why: ELSEWHERE_SENTENCE };
  }
  if (session.state === 'open') {
    return { actions: ['open', 'pause', 'remove'], resumeAgent: '', why: '' };
  }
  // A removal goes to its agent's runtime, which answers only while it runs.
  if (session.agent && session.agent.state === 'paused') {
    return {
      actions: ['open', 'resume'],
      resumeAgent: session.agent.uid,
      why: HOME_WORDS.agentPaused(session.agent.name),
    };
  }
  if (session.agent && session.agent.state !== 'running') {
    return {
      actions: ['open'],
      resumeAgent: '',
      why: HOME_WORDS.agentChanging(session.agent.name, session.agent.phase),
    };
  }
  return { actions: ['open', 'resume', 'remove'], resumeAgent: '', why: '' };
}

/** A list cut: the first rows, how many are not shown, the last rows. */
export interface CutList<T> {
  first: T[];
  hidden: number;
  last: T[];
}

/**
 * The rows shown: all of them up to {@link HOME_SESSIONS_SHOWN}, or when
 * the person asked for all; else the first three, how many are between,
 * and the last three.
 *
 * @param rows - The sessions, in order.
 * @param all - Whether every row is shown.
 *
 * @returns The cut.
 */
export function cutSessions<T>(rows: readonly T[], all = false): CutList<T> {
  if (all || rows.length <= HOME_SESSIONS_SHOWN) {
    return { first: [...rows], hidden: 0, last: [] };
  }
  return {
    first: rows.slice(0, HOME_SESSIONS_EACH_END),
    hidden: rows.length - 2 * HOME_SESSIONS_EACH_END,
    last: rows.slice(rows.length - HOME_SESSIONS_EACH_END),
  };
}

/**
 * The address a session's verbs go to: a local place's own, else the
 * agent-runtimes address of the runtime it runs on, read from that runtime's
 * ingress among the person's agents.
 *
 * @param session - The session.
 * @param agents - The person's agents.
 *
 * @returns The base URL and whether the person's token goes with it (never to loopback), or the sentence why there is none.
 */
export function sessionBaseOf(
  session: Pick<HomeSession, 'place' | 'runtimeUid' | 'title' | 'uid'>,
  agents: readonly HomeAgent[],
): { baseUrl: string; signed: boolean } | string {
  if (session.place.kind === 'local') {
    return { baseUrl: session.place.url, signed: false };
  }
  const agent = agents.find(
    candidate =>
      candidate.uid.toLowerCase() === session.runtimeUid.toLowerCase(),
  );
  if (!agent) {
    return `${session.title || session.uid} runs on no agent of yours listed now: refresh, then try again.`;
  }
  try {
    return { baseUrl: agentRuntimesUrlOf(agent.ingress), signed: true };
  } catch (error) {
    return error instanceof Error ? error.message : String(error);
  }
}

/**
 * Pauses a session as `agent sessions pause` does
 * (`agent_runtimes/sessions/places.py`): `POST …/{s}/stop`; an open session
 * the runtime does not hold but its store keeps — a runtime the Operator
 * resumed holds none until asked — answers 404 there, so it is held again
 * first (`…/{s}/resume`), then stopped. One its store keeps paused is
 * refused (409), never resumed to be paused again; one it does not keep is
 * the runtime's own 404.
 *
 * @param client - The session API of the session's agent, on its runtime.
 * @param uid - The session's uid.
 *
 * @throws RuntimeRefusal with the runtime's sentence when it is refused.
 */
export async function pauseSession(
  client: Pick<AgentSessionsClient, 'stop' | 'info' | 'resume'>,
  uid: string,
): Promise<void> {
  try {
    await client.stop(uid);
    return;
  } catch (error) {
    if (!(error instanceof RuntimeRefusal) || error.status !== 404) {
      throw error;
    }
  }
  // Not held: what its store keeps of it (404 for none of the caller's).
  const kept = await client.info(uid);
  if (kept.state === 'paused') {
    throw new RuntimeRefusal(409, `Session ${uid} is paused already.`);
  }
  await client.resume(uid, { onEvent: () => undefined });
  await client.stop(uid);
}

// ─── The agents' verbs ─────────────────────────────────────────────────────

/** An agent's verb, as the runtimes service takes it. */
export type AgentVerb = 'pause' | 'resume' | 'remove';

/** One request to the runtimes service. */
export interface RuntimesRequest {
  url: string;
  method: 'POST' | 'DELETE';
  /** The JSON body, when the route takes one. */
  body?: Record<string, unknown>;
}

/**
 * The request of an agent's verb: pause (a light pause, the CRIU checkpoint
 * being `agent runtimes pause --criu`'s), resume, remove.
 *
 * @param runtimesUrl - The runtimes service's base URL.
 * @param uid - The runtime's uid.
 * @param verb - What is done.
 *
 * @returns The request.
 */
export function agentVerbRequest(
  runtimesUrl: string,
  uid: string,
  verb: AgentVerb,
): RuntimesRequest {
  if (!uid) {
    throw new Error(
      `An agent is ${verb}d by its runtime's uid: none was given.`,
    );
  }
  const at = `${runtimesUrl.replace(/\/+$/, '')}${RUNTIMES_PATH}/${encodeURIComponent(uid)}`;
  switch (verb) {
    case 'pause':
      return { url: `${at}/pause`, method: 'POST', body: { mode: 'light' } };
    case 'resume':
      return { url: `${at}/resume`, method: 'POST', body: {} };
    case 'remove':
      return { url: at, method: 'DELETE' };
  }
}

/** Where the runtimes service is, and as whom it is asked. */
export interface AgentsLifecycleOptions {
  runtimesUrl: string;
  getAccessToken: () => string | undefined;
  fetch: typeof fetch;
}

/**
 * The person's agents' verbs through the runtimes service: each a
 * `RuntimeRefusal` with the service's own sentence when it is refused.
 *
 * @param options - The service, the token, `fetch`.
 *
 * @returns `pause`, `resume`, `remove`.
 */
export function agentsLifecycleClient(options: AgentsLifecycleOptions) {
  const send = async (uid: string, verb: AgentVerb): Promise<void> => {
    const token = options.getAccessToken();
    if (!token) {
      throw new RuntimeRefusal(401, HOME_WORDS.signedOut);
    }
    const request = agentVerbRequest(options.runtimesUrl, uid, verb);
    const response = await options.fetch(request.url, {
      method: request.method,
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${token}`,
        ...(request.body ? { 'Content-Type': 'application/json' } : {}),
      },
      ...(request.body ? { body: JSON.stringify(request.body) } : {}),
    });
    if (!response.ok) {
      const detail = refusalDetail(await refusalBody(response));
      throw new RuntimeRefusal(
        response.status,
        detail ||
          `The runtimes service answered ${response.status} ${response.statusText} to ${verb} runtime ${uid}.`.replace(
            /\s+\./,
            '.',
          ),
      );
    }
  };
  return {
    pause: (uid: string) => send(uid, 'pause'),
    resume: (uid: string) => send(uid, 'resume'),
    remove: (uid: string) => send(uid, 'remove'),
  };
}

export type AgentsLifecycleClient = ReturnType<typeof agentsLifecycleClient>;

// ─── Words ─────────────────────────────────────────────────────────────────

/** The mark of a state, before its word, as the start screen marks it. */
export const STATE_MARKS: Readonly<Record<string, string>> = {
  open: '●',
  running: '●',
  changing: '◌',
  paused: '◐',
  other: '·',
};

/** What a home says of the agents and sessions, in one place. */
export const HOME_WORDS = {
  title: 'Your agents and sessions',
  agents: 'Agents',
  sessions: 'Sessions',
  refresh: 'Refresh',
  reading: 'Reading your agents and sessions…',
  signedOut:
    'Sign in to Datalayer to see your agents and their sessions, and to pause, resume or remove them.',
  noAgents:
    'No agent of yours runs on Datalayer: launch one from Agent Studio, or with `agent runtimes create`.',
  noSessions:
    'No open or paused session: start one on a running agent (New session).',
  alwaysOn: 'always-on',
  actions: {
    open: 'Open',
    'new-session': 'New session',
    pause: 'Pause',
    resume: 'Resume',
    remove: 'Remove',
  } satisfies Record<HomeAction, string>,
  sessionsOn: (count: number): string =>
    `${count} session${count === 1 ? '' : 's'}`,
  hidden: (count: number): string =>
    `${count} more session${count === 1 ? '' : 's'}: show all`,
  showFewer: 'Show the first three and the last three',
  agentChanging: (name: string, phase: string): string =>
    `${name} is ${phase}: wait until it runs or is paused.`,
  agentPaused: (name: string): string =>
    `${name} is paused: Resume resumes it, and this session with it; it is removed once ${name} runs.`,
  confirmRemoveAgent: (
    agent: Pick<HomeAgent, 'name' | 'sessions' | 'alwaysOn'>,
  ): string =>
    `Remove ${agent.name}${agent.alwaysOn ? ' (always-on)' : ''}? ` +
    (agent.sessions > 0
      ? `Its ${agent.sessions === 1 ? 'session is' : `${agent.sessions} sessions are`} ended, each conversation kept as ended history (readable, never resumed), `
      : '') +
    'and its runtime is deleted: this is the only real end, a pause keeps it.',
  confirmRemoveSession: (session: Pick<HomeSession, 'title' | 'uid'>): string =>
    `Remove ${session.title || session.uid}? It is deleted for good, with its conversation: nothing of it stays.`,
  paused: (name: string): string =>
    `${name} is pausing: every session on it is paused, its address kept.`,
  resumed: (name: string): string =>
    `${name} is resuming: its sessions come back as they were, one paused on its own still paused.`,
  sessionResumedWithAgent: (title: string, agent: string): string =>
    `${title} was paused with ${agent}, which is resuming: it comes back with it. Paused on its own before, it stays paused: resume it once ${agent} runs.`,
  removed: (name: string): string => `${name} is removed.`,
  sessionPaused: (title: string): string =>
    `${title} is paused: its agent runs on, with its other sessions.`,
  sessionResumed: (title: string): string => `${title} is resumed.`,
  sessionRemoved: (title: string): string => `${title} is removed.`,
} as const;
