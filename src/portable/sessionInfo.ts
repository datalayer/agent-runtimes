/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's information, as ai-agents answers it in one read
 * (`GET /api/ai-agents/v1/agents/sessions/{address}/info`): its name,
 * state and mode, its agent and the account it runs as, its person, when it was
 * opened and last active, its turns and tokens, the runtime it runs on, who
 * it is shared with and the agent's collaborators — for anybody who may read
 * the session. Who is in it now is not part of it: a chat knows that from its
 * own socket and merges it here (`sessionPeopleOf`).
 *
 * And how a name is changed: a session a runtime holds (open or paused) is
 * renamed on that runtime, which tells the platform; an ended one, which no
 * runtime holds, at ai-agents (`renameWayOf`). Only the session's person
 * renames it (`you.may_rename`).
 *
 * @module portable/sessionInfo
 */

/**
 * A session's mode, said when it is created and fixed for its life: `team`
 * (separate agents, each with a session of its own, that work together by
 * messages) or `session` (one shared session, read whole by every agent in
 * it). It says what an invited agent reads.
 */
export const SESSION_MODES = ['team', 'session'] as const;
export type SessionMode = (typeof SESSION_MODES)[number];

/**
 * The mode of a session a person creates choosing none (*New*, a dialog's
 * default): never a way to read an answer.
 */
export const DEFAULT_SESSION_MODE: SessionMode = 'team';

/**
 * A mode as a runtime or ai-agents said it (`mode`): every session answer
 * says one. A sentence for an answer that says none, and for a mode that is
 * none.
 */
export function modeOf(value: unknown): SessionMode {
  if (value === undefined || value === null || value === '') {
    throw new Error(
      'A session says its mode (team or session); this one says none.',
    );
  }
  if (!(SESSION_MODES as readonly unknown[]).includes(value)) {
    throw new Error(
      `A session's mode is one of ${SESSION_MODES.join(', ')}, not ${JSON.stringify(value)}.`,
    );
  }
  return value as SessionMode;
}

/** Each mode in plain words: what it is called, and what it is in a line. */
export const SESSION_MODE_WORDS: Record<
  SessionMode,
  { label: string; description: string }
> = {
  team: {
    label: 'Team mode',
    description:
      'Each agent keeps its own session; agents work together by messages.',
  },
  session: {
    label: 'Session mode',
    description: 'One shared session: every agent in it reads the whole of it.',
  },
};

/** A mode's name: `Team mode`, `Session mode`. */
export const modeSaid = (mode: SessionMode): string =>
  SESSION_MODE_WORDS[mode].label;

/** A mode in a line. */
export const modeDescribed = (mode: SessionMode): string =>
  SESSION_MODE_WORDS[mode].description;

/** The most characters a session's name has. */
export const SESSION_NAME_LIMIT = 200;

/** What a session with no name is called, wherever one is listed or shown. */
export const UNNAMED_SESSION = 'Unnamed session';

/** Somebody, as their public profile draws them; `handle` and `name` are `''` when IAM names nobody (an organization). */
export type SessionFace = {
  uid: string;
  handle: string;
  name: string;
  avatarUrl: string;
};

/** A principal a session is shared with, or a collaborator of its agent, at a level. */
export type SessionPrincipal = SessionFace & {
  kind: 'user' | 'team' | 'organization';
  /** `view`: reads it; `execute`: reads it and posts in it. */
  level: 'view' | 'execute';
};

/** What the caller is to the session. */
export type SessionStanding = {
  standing: 'person' | 'agent_owner' | 'shared';
  level: 'view' | 'execute';
  mayShare: boolean;
  mayRename: boolean;
};

/** Tokens a session used, as its runtime counted them. */
export type SessionUsage = {
  inputTokens: number;
  outputTokens: number;
  reasoningTokens: number;
  cacheReadTokens: number;
  cacheWriteTokens: number;
  requests: number;
  toolCalls: number;
  totalTokens: number;
};

/** Where a session runs. */
export type SessionRuntime = {
  uid: string;
  engine: 'datalayer' | 'agentcore' | 'team_run' | 'none';
  environment: string;
  image: string;
};

/** A session's information, whole. */
export type SessionInfo = {
  address: string;
  agentUid: string;
  sessionUid: string;
  name: string;
  state: 'open' | 'paused' | 'ended';
  /** Its mode (`mode`), fixed since it was created. */
  mode: SessionMode;
  agent: {
    agentspecUid: string;
    specId: string;
    name: string;
    slug: string;
    deploymentUid: string;
    alwaysOn: boolean;
  };
  runsAs: SessionFace;
  person: SessionFace;
  you: SessionStanding;
  openedAt: string;
  lastActivityAt: string;
  pausedAt: string;
  endedAt: string;
  durationSeconds: number | null;
  turns: number;
  /** `null` when its runtime said none. */
  usage: SessionUsage | null;
  credits: number | null;
  runtime: SessionRuntime | null;
  sharing: {
    audience: 'private' | 'shared';
    sharedBy: SessionFace | null;
    with: SessionPrincipal[];
  };
  collaborators: SessionPrincipal[];
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const text = (value: unknown): string =>
  value === undefined || value === null ? '' : String(value);

const count = (value: unknown): number => {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.round(n) : 0;
};

const STATES = ['open', 'paused', 'ended'] as const;
const KINDS = ['user', 'team', 'organization'] as const;
const ENGINES = ['datalayer', 'agentcore', 'team_run', 'none'] as const;

function faceOf(raw: unknown): SessionFace {
  const face = isRecord(raw) ? raw : {};
  return {
    uid: text(face.uid),
    handle: text(face.handle),
    name: text(face.name),
    avatarUrl: text(face.avatar_url),
  };
}

function principalOf(raw: unknown): SessionPrincipal {
  const one = isRecord(raw) ? raw : {};
  const kind = text(one.kind);
  if (!(KINDS as readonly string[]).includes(kind)) {
    throw new Error(
      `ai-agents named a principal of no known kind: ${JSON.stringify(kind)}.`,
    );
  }
  return {
    ...faceOf(one),
    kind: kind as SessionPrincipal['kind'],
    level: text(one.level) === 'execute' ? 'execute' : 'view',
  };
}

function usageOf(raw: unknown): SessionUsage | null {
  if (!isRecord(raw) || Object.keys(raw).length === 0) return null;
  const inputTokens = count(raw.input_tokens);
  const outputTokens = count(raw.output_tokens);
  return {
    inputTokens,
    outputTokens,
    reasoningTokens: count(raw.reasoning_tokens),
    cacheReadTokens: count(raw.cache_read_tokens),
    cacheWriteTokens: count(raw.cache_write_tokens),
    requests: count(raw.requests),
    toolCalls: count(raw.tool_calls),
    totalTokens: count(raw.total_tokens) || inputTokens + outputTokens,
  };
}

/** A session's information as ai-agents answers it; a sentence when it names no address or an unknown state. */
export function sessionInfoOf(raw: unknown): SessionInfo {
  if (!isRecord(raw)) {
    throw new Error(
      "ai-agents answered a session's information that is not an object.",
    );
  }
  const address = text(raw.address);
  if (!address.includes(':')) {
    throw new Error(
      "ai-agents answered a session's information without its address.",
    );
  }
  const state = text(raw.state);
  if (!(STATES as readonly string[]).includes(state)) {
    throw new Error(
      `A session is open, paused or ended, not ${JSON.stringify(state)} (${address}).`,
    );
  }
  const agent = isRecord(raw.agent) ? raw.agent : {};
  const you = isRecord(raw.you) ? raw.you : {};
  const standing = text(you.standing);
  const runtime = isRecord(raw.runtime) ? raw.runtime : null;
  const engine = text(runtime?.engine);
  const sharing = isRecord(raw.sharing) ? raw.sharing : {};
  const credits = Number(raw.credits);
  const duration = Number(raw.duration_seconds);
  return {
    address: address.toUpperCase(),
    agentUid: text(raw.agent_uid),
    sessionUid: text(raw.session_uid),
    name: text(raw.name),
    state: state as SessionInfo['state'],
    mode: modeOf(raw.mode),
    agent: {
      agentspecUid: text(agent.agentspec_uid),
      specId: text(agent.spec_id),
      name: text(agent.name),
      slug: text(agent.slug),
      deploymentUid: text(agent.deployment_uid),
      alwaysOn: agent.always_on === true,
    },
    runsAs: faceOf(raw.runs_as),
    person: faceOf(raw.person),
    you: {
      standing:
        standing === 'person' || standing === 'agent_owner'
          ? standing
          : 'shared',
      level: text(you.level) === 'execute' ? 'execute' : 'view',
      mayShare: you.may_share === true,
      mayRename: you.may_rename === true,
    },
    openedAt: text(raw.opened_at),
    lastActivityAt: text(raw.last_activity_at),
    pausedAt: text(raw.paused_at),
    endedAt: text(raw.ended_at),
    durationSeconds:
      raw.duration_seconds === null ||
      raw.duration_seconds === undefined ||
      !Number.isFinite(duration)
        ? null
        : Math.max(0, Math.round(duration)),
    turns: count(raw.turns),
    usage: usageOf(raw.usage),
    credits:
      raw.credits === null ||
      raw.credits === undefined ||
      !Number.isFinite(credits)
        ? null
        : credits,
    runtime: runtime
      ? {
          uid: text(runtime.uid),
          engine: (ENGINES as readonly string[]).includes(engine)
            ? (engine as SessionRuntime['engine'])
            : 'none',
          environment: text(runtime.environment),
          image: text(runtime.image),
        }
      : null,
    sharing: {
      audience: text(sharing.audience) === 'shared' ? 'shared' : 'private',
      sharedBy:
        isRecord(sharing.shared_by) && text(sharing.shared_by.uid)
          ? faceOf(sharing.shared_by)
          : null,
      with: Array.isArray(sharing.with) ? sharing.with.map(principalOf) : [],
    },
    collaborators: Array.isArray(raw.collaborators)
      ? raw.collaborators.map(principalOf)
      : [],
  };
}

// ─── Words ─────────────────────────────────────────────────────────────────

/** A duration in seconds, in the two largest units: `45s`, `12m 5s`, `3h 20m`, `2d 4h`; `—` when unknown. */
export function durationSaid(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return '—';
  const s = Math.max(0, Math.round(seconds));
  const units: [number, string][] = [
    [86400, 'd'],
    [3600, 'h'],
    [60, 'm'],
    [1, 's'],
  ];
  const first = units.findIndex(([size]) => s >= size);
  if (first < 0) return '0s';
  const [size, unit] = units[first];
  const lead = Math.floor(s / size);
  const next = units[first + 1];
  const rest = next ? Math.floor((s - lead * size) / next[0]) : 0;
  return rest > 0 && next
    ? `${lead}${unit} ${rest}${next[1]}`
    : `${lead}${unit}`;
}

/** A number of tokens, short: `812`, `12.4k`, `3.1M`. */
export function tokensSaid(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '0';
  if (n < 1000) return String(Math.round(n));
  if (n < 1_000_000) {
    const k = n / 1000;
    return `${k < 10 ? k.toFixed(1) : Math.round(k)}k`.replace('.0k', 'k');
  }
  const m = n / 1_000_000;
  return `${m < 10 ? m.toFixed(1) : Math.round(m)}M`.replace('.0M', 'M');
}

/** Credits, as the platform says them: two decimals, `—` when unknown. */
export function creditsSaid(credits: number | null): string {
  return credits === null ? '—' : credits.toFixed(2);
}

/** Somebody's name as shown: their name, else their handle, else a short uid. */
export function faceSaid(
  face: Pick<SessionFace, 'uid' | 'handle' | 'name'>,
): string {
  if (face.name) return face.name;
  if (face.handle) return `@${face.handle}`;
  return face.uid ? `${face.uid.slice(0, 8)}…` : '—';
}

/** A level in words. */
export const levelSaid = (level: 'view' | 'execute'): string =>
  level === 'execute' ? 'Read and write' : 'Read';

/** What the caller is to the session, in words. */
export const standingSaid = (you: SessionStanding): string =>
  you.standing === 'person'
    ? 'You opened it'
    : you.standing === 'agent_owner'
      ? 'You own its agent'
      : `Shared with you · ${levelSaid(you.level)}`;

// ─── Who is in it now ──────────────────────────────────────────────────────

/** One person or agent drawn among the session's people. */
export type SessionPerson = {
  id: string;
  kind: 'user' | 'team' | 'organization' | 'agent';
  name: string;
  /** Their handle, when one is known: what core's `Principal` reads an organization or a team by. */
  handle: string;
  avatarUrl: string;
  /** What they are to the session, in a word. */
  role: string;
  /** In the session now (people), or at work in it now (agents). */
  present: boolean;
};

/**
 * The session's people, once each: its person, then whoever it is shared
 * with, then the agent's collaborators (when the caller may share it), then
 * whoever is in it now and none of those by name, then the agents taking
 * part. `present` holds who is in it now; `agents` the agents taking part
 * (`working` while at work on a mention). An agent in it now (presence
 * `kind: 'agent'`, or one of `agents`) is drawn once, as an agent, never
 * as a person. `away` holds its attached agents that are away (the
 * presence's second list): drawn last, unlit, as *Away*, whatever they
 * did here before; one that is in `present` too is drawn as present.
 */
export function sessionPeopleOf(
  info: Pick<SessionInfo, 'person' | 'sharing' | 'collaborators'>,
  present: readonly { uid: string; name?: string; kind?: string }[],
  agents: readonly { uid: string; name: string; working: boolean }[] = [],
  away: readonly { uid: string; name?: string }[] = [],
): SessionPerson[] {
  const here = new Set(present.map(person => person.uid));
  const agentUids = new Set(agents.map(agent => agent.uid));
  const isAgent = (one: { uid: string; kind?: string }): boolean =>
    one.kind === 'agent' || agentUids.has(one.uid);
  const seen = new Set<string>();
  const people: SessionPerson[] = [];
  const add = (one: SessionPerson): void => {
    if (!one.id || seen.has(one.id)) return;
    seen.add(one.id);
    people.push(one);
  };
  if (info.person.uid) {
    add({
      id: `user:${info.person.uid}`,
      kind: 'user',
      name: faceSaid(info.person),
      handle: info.person.handle,
      avatarUrl: info.person.avatarUrl,
      role: 'Opened it',
      present: here.has(info.person.uid),
    });
  }
  for (const one of [...info.sharing.with, ...info.collaborators]) {
    add({
      id: `${one.kind}:${one.uid}`,
      kind: one.kind,
      name: faceSaid(one),
      handle: one.handle,
      avatarUrl: one.avatarUrl,
      role: info.sharing.with.includes(one)
        ? levelSaid(one.level)
        : `Collaborator · ${levelSaid(one.level)}`,
      present: one.kind === 'user' && here.has(one.uid),
    });
  }
  for (const person of present) {
    if (isAgent(person)) continue;
    add({
      id: `user:${person.uid}`,
      kind: 'user',
      name: person.name || `${person.uid.slice(0, 8)}…`,
      handle: '',
      avatarUrl: '',
      role: 'Here now',
      present: true,
    });
  }
  for (const agent of agents) {
    add({
      id: `agent:${agent.uid}`,
      kind: 'agent',
      name: agent.name,
      handle: '',
      avatarUrl: '',
      role: agent.working ? 'Working' : 'Answered here',
      present: agent.working,
    });
  }
  // An attached agent in it now that has not answered here yet: an agent too.
  for (const one of present) {
    if (one.kind !== 'agent' || agentUids.has(one.uid)) continue;
    add({
      id: `agent:${one.uid}`,
      kind: 'agent',
      name: one.name || `${one.uid.slice(0, 8)}…`,
      handle: '',
      avatarUrl: '',
      role: 'Here now',
      present: true,
    });
  }
  // Away: drawn last, in place of the row it had as an agent that answered
  // or works here. One listed present too (a stale list) keeps its row.
  for (const one of away) {
    if (here.has(one.uid)) continue;
    const id = `agent:${one.uid}`;
    if (seen.delete(id)) {
      people.splice(
        people.findIndex(row => row.id === id),
        1,
      );
    }
    add({
      id,
      kind: 'agent',
      name: one.name || `${one.uid.slice(0, 8)}…`,
      handle: '',
      avatarUrl: '',
      role: 'Away',
      present: false,
    });
  }
  return people;
}

// ─── Renaming ──────────────────────────────────────────────────────────────

/**
 * Where a session's name is changed: on the runtime that holds it (open
 * or paused), else at ai-agents (ended).
 */
export const renameWayOf = (
  state: SessionInfo['state'] | string,
): 'runtime' | 'platform' => (state === 'ended' ? 'platform' : 'runtime');

/** A name as it is sent: trimmed; a sentence over `SESSION_NAME_LIMIT`. */
export function checkedName(name: string): string {
  const said = name.trim();
  if (said.length > SESSION_NAME_LIMIT) {
    throw new Error(
      `A session's name has at most ${SESSION_NAME_LIMIT} characters, not ${said.length}.`,
    );
  }
  return said;
}
