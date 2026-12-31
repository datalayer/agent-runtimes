/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The clients a native app talks to a runtime with: an agent's sessions
 * under the agent's ULID (`/api/v1/agents/{agent_uid}/sessions…`, the
 * Session API) and a standalone agent's AG-UI mount (`/api/v1/ag-ui/{agent}/`).
 * Each streaming route's events are handed to `onEvent` as they arrive
 * (`readRunStream`); a refusal is thrown as a `RuntimeRefusal` with its
 * status and the runtime's own sentence.
 *
 * A session is addressed `<AGENT_ULID>:<SESSION_ULID>`: the agent's ULID
 * (`agent_uid`, what `GET /api/v1/runtime-agents` answers for each agent)
 * and the session's (its AG-UI thread id). ULIDs are 26 characters of
 * Crockford's base32, minted uppercase and compared without regard to case.
 *
 * Nothing is read from a page: the runtime's address, the agent's ULID, the
 * token and a `fetch` that streams are given
 * (`{ baseUrl, agentUid, getAccessToken, fetch }`). Ended sessions are not
 * the runtime's: `endedSessionsClient` reads them from ai-agents.
 *
 * @module portable/sessions
 */

import type { ChatMessage } from '../types/messages';
import { readRunStream, type AgUiEvent } from './agui';
import { agUiRefusal, refusalBody } from './agUiRefusal';
import { messagesOfExport, messagesOfThread } from './thread';
import { sessionRowOf, type SessionRow } from './activity';
import {
  checkedName,
  modeOf,
  sessionInfoOf,
  type SessionInfo,
  type SessionMode,
} from './sessionInfo';
import {
  invitesPath,
  sessionInviteOf,
  type SessionInvite,
} from './teamMentions';
import {
  agentPresenceOf,
  sessionPresenceOf,
  type PresentPerson,
  type SessionPresence,
} from './sessionPresence';

/** Where a runtime is, and as whom it is asked. */
export type RuntimeClientOptions = {
  /** The runtime's agent-runtimes address (`…/agent-runtimes/<runtime>`). */
  baseUrl: string;
  getAccessToken: () => string | undefined;
  /** A `fetch` whose response body streams. */
  fetch: typeof fetch;
};

/** A streaming request's listener and its cancellation. */
export type StreamOptions = {
  onEvent: (event: AgUiEvent) => void;
  signal?: AbortSignal;
};

/** A route that refused: its status and the runtime's sentence. */
export class RuntimeRefusal extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = 'RuntimeRefusal';
  }
}

/** Said when the runtime answers 404 to a detach: it closed nothing. */
export const DETACH_NONE =
  'The runtime holding the session holds no connection of this agent: nothing was closed there.';

// ─── Addresses ─────────────────────────────────────────────────────────────

// The address and its ULIDs live in `./addresses`, which imports nothing: the hosts entry reads them there.
import { addressOf, parseAddress, sessionsPathOf } from './addresses';

export {
  addressOf,
  isAddress,
  isUlid,
  parseAddress,
  sessionsPathOf,
  ulidOf,
  type SessionAddress,
} from './addresses';

// ─── What a session is ─────────────────────────────────────────────────────

/** Where a session is kept: in files on the machine that runs its agent, or by its runtime on Datalayer. */
export const SESSION_LOCALITIES = ['local', 'cloud'] as const;
export type SessionLocality = (typeof SESSION_LOCALITIES)[number];

/** The states the runtime keeps: `open` (a turn may run) or `paused`; an ended session is deleted there. */
export const AGENT_SESSION_STATES = ['open', 'paused'] as const;
export type AgentSessionState = (typeof AGENT_SESSION_STATES)[number];

/**
 * One session of an agent, as the runtime lists and describes it
 * (`GET …/sessions`, `GET …/sessions/{session_uid}`, a fork's and an
 * import's answer).
 */
export type AgentSessionInfo = {
  address: string;
  agentUid: string;
  sessionUid: string;
  locality: SessionLocality;
  /** Whose it is: the person who opened it. */
  scope: string;
  /** The name its person gave it, else the first turn's first line; `''` until one is. */
  name: string;
  state: AgentSessionState;
  /** Its mode (`mode`), fixed since it was created: what an invited agent reads. */
  mode: SessionMode;
  /** The person's turns so far. */
  turns: number;
  /** What the conversation has cost so far, Pydantic AI's `RunUsage` as JSON. */
  usage: Record<string, unknown>;
  openedAt: string;
  lastActivityAt: string;
  agentSpecId: string;
  /** The session this one was forked from, or `null`. */
  forkedFrom: string | null;
  /** Whether the runtime asked holds it now. */
  held: boolean;
  /** While held: `idle`, `running` or `waiting` (a question asked); `''` otherwise. */
  turn: string;
  /**
   * Whose it is (`owner_uid`, its scope), said when the agent's owner lists
   * everyone's (`list({ everyone: true })`) or reads another person's.
   */
  ownerUid?: string;
  /** Their name, when the caller knows it: the runtime says uids alone. */
  ownerName?: string;
  /** In everyone's list: whether it is the caller's own. */
  yours?: boolean;
  /**
   * Another person's, for the agent's owner: the owner may join it and
   * write in it, each message said with who wrote it.
   */
  joinable?: boolean;
  /** The caller's own session of another account's agent: that agent's owner reads it. */
  ownerCanRead?: boolean;
  /**
   * Another person's, shared with the caller: they read it and, when it is
   * shared to be written in (`sharedLevel`), write in it as themselves, and
   * never rename, fork, delete or share it.
   */
  shared?: boolean;
  /** Who shared it with the caller (`shared_by_uid`); `''` when unsaid. */
  sharedByUid?: string;
  /** Their name, when the caller knows it: the runtime says uids alone. */
  sharedByName?: string;
  /** What it gives the caller (`shared_level`): `view` reads, `execute` writes too. */
  sharedLevel?: SessionSharedLevel;
};

/**
 * The level a session is shared at, in the words an agent's sharing uses:
 * `view` — list it, read it, follow it live, export it; `execute` — that,
 * and write in it.
 */
export type SessionSharedLevel = 'view' | 'execute';

/** A level as the runtime or ai-agents said it; `undefined` for what is none. */
export function sessionSharedLevelOf(
  raw: unknown,
): SessionSharedLevel | undefined {
  return raw === 'view' || raw === 'execute' ? raw : undefined;
}

/**
 * Whether the caller writes in a session: their own and one they join as
 * the agent's owner, always; one shared with them, only when it is shared
 * to be written in. A shared one whose level is unsaid is read (fail closed).
 */
export function sessionIsWritable(session: {
  shared?: boolean;
  sharedLevel?: SessionSharedLevel;
}): boolean {
  return session.shared !== true || session.sharedLevel === 'execute';
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const said = (value: unknown): string =>
  value === undefined || value === null ? '' : String(value);

/** A session as the runtime says it; a sentence when it names no session or an unknown state. */
export function agentSessionInfoOf(raw: unknown): AgentSessionInfo {
  if (!isRecord(raw)) {
    throw new Error('The runtime answered a session that is not an object.');
  }
  const sessionUid = said(raw.session_uid) || said(raw.uid);
  const agentUid = said(raw.agent_uid);
  if (!sessionUid || !agentUid) {
    throw new Error(
      'The runtime answered a session without its agent_uid and session_uid.',
    );
  }
  const state = said(raw.state);
  if (!(AGENT_SESSION_STATES as readonly string[]).includes(state)) {
    throw new Error(
      `There is no session state ${JSON.stringify(state)} (session ${agentUid}:${sessionUid}): one of ${AGENT_SESSION_STATES.join(', ')}.`,
    );
  }
  const locality = said(raw.locality) || 'cloud';
  if (!(SESSION_LOCALITIES as readonly string[]).includes(locality)) {
    throw new Error(
      `There is no session locality ${JSON.stringify(locality)}: one of ${SESSION_LOCALITIES.join(', ')}.`,
    );
  }
  return {
    address: said(raw.address) || `${agentUid}:${sessionUid}`,
    agentUid,
    sessionUid,
    locality: locality as SessionLocality,
    scope: said(raw.scope),
    name: said(raw.name),
    state: state as AgentSessionState,
    mode: modeOf(raw.mode),
    turns: Number(raw.turns) || 0,
    usage: isRecord(raw.usage) ? raw.usage : {},
    openedAt: said(raw.opened_at) || said(raw.started_at),
    lastActivityAt: said(raw.last_activity_at) || said(raw.opened_at),
    agentSpecId: said(raw.agent_spec_id) || said(raw.agent),
    forkedFrom: raw.forked_from ? said(raw.forked_from) : null,
    held: raw.held === true,
    turn: said(raw.turn),
    ...ownershipOf(raw),
  };
}

/** Whose a session is and who reads it, as the runtime says it: only what it said. */
function ownershipOf(raw: Record<string, unknown>): {
  ownerUid?: string;
  yours?: boolean;
  joinable?: boolean;
  ownerCanRead?: boolean;
  shared?: boolean;
  sharedByUid?: string;
  sharedLevel?: SessionSharedLevel;
} {
  const level = sessionSharedLevelOf(raw.shared_level);
  return {
    ...(raw.owner_uid === undefined ? {} : { ownerUid: said(raw.owner_uid) }),
    ...(typeof raw.yours === 'boolean' ? { yours: raw.yours } : {}),
    ...(typeof raw.joinable === 'boolean' ? { joinable: raw.joinable } : {}),
    ...(raw.owner_can_read === true ? { ownerCanRead: true } : {}),
    ...(raw.shared === true
      ? {
          shared: true,
          sharedByUid: said(raw.shared_by_uid),
          ...(level ? { sharedLevel: level } : {}),
        }
      : {}),
  };
}

/**
 * A conversation exported whole (`GET …/conversation`, a `DELETE`'s answer):
 * its address, details, revision, messages as Pydantic AI's
 * `ModelMessagesTypeAdapter` writes them, and usage. The same body imports it.
 */
export type ConversationExport = {
  address: string;
  agent_uid: string;
  session_uid: string;
  details: Record<string, unknown>;
  revision: string;
  messages: unknown[];
  usage: Record<string, unknown>;
  /** Whose it is, when the agent's owner reads another person's. */
  owner_uid?: string;
  owner_name?: string;
  /** Another person's, which the agent's owner may join. */
  joinable?: boolean;
  /** The caller's own session of another account's agent: its owner reads it. */
  owner_can_read?: boolean;
  /** Another person's, shared with the caller, who shared it and at which level. */
  shared?: boolean;
  shared_by_uid?: string;
  shared_level?: SessionSharedLevel;
};

/**
 * A session's conversation as AG-UI messages, read
 * (`GET …/sessions/{session_uid}/messages`): the caller's own, or, for the
 * agent's owner, another person's, which the owner may join; or one shared
 * with the caller (`shared`), who joins it too.
 */
export type SessionThread = {
  uid: string;
  address: string;
  messages: ChatMessage[];
  /** Whose it is, when the agent's owner reads one not held here or another person's. */
  ownerUid?: string;
  ownerName?: string;
  joinable?: boolean;
  ownerCanRead?: boolean;
  /** Another person's, shared with the caller, who shared it and at which level. */
  shared?: boolean;
  sharedByUid?: string;
  sharedLevel?: SessionSharedLevel;
};

/** An export as the runtime or ai-agents answers it; a sentence when it is not one. */
export function conversationExportOf(raw: unknown): ConversationExport {
  if (!isRecord(raw) || !Array.isArray(raw.messages)) {
    throw new Error(
      'The answer is not a conversation export: it has no messages.',
    );
  }
  return {
    address: said(raw.address),
    agent_uid: said(raw.agent_uid),
    session_uid: said(raw.session_uid),
    details: isRecord(raw.details) ? raw.details : {},
    revision: said(raw.revision),
    messages: raw.messages,
    usage: isRecord(raw.usage) ? raw.usage : {},
    ...(raw.owner_uid === undefined ? {} : { owner_uid: said(raw.owner_uid) }),
    ...(typeof raw.joinable === 'boolean' ? { joinable: raw.joinable } : {}),
    ...(raw.owner_can_read === true ? { owner_can_read: true } : {}),
    ...(raw.shared === true
      ? {
          shared: true,
          shared_by_uid: said(raw.shared_by_uid),
          ...(sessionSharedLevelOf(raw.shared_level)
            ? { shared_level: sessionSharedLevelOf(raw.shared_level) }
            : {}),
        }
      : {}),
  };
}

/** What starting a session names: its first message, and what the caller chooses of it. */
export type SessionStart = {
  /** The first message, answered at once; `''` opens the session silent. */
  opener: string;
  /** The session's ULID, when the client chose it. */
  sessionUid?: string;
  /** Its name, when the caller gives one. */
  name?: string;
  /** Its mode, fixed from then on; unsaid, the runtime's default (`team`). */
  mode?: SessionMode;
  /** The instance it runs as, checked against the agent's. */
  deploymentUid?: string;
  agentspecUid?: string;
  version?: number;
  settings?: Record<string, unknown>;
  profile?: string;
};

/**
 * One switch of a conversation, as the session API takes it
 * (`PUT …/sessions/{session_uid}/switches`): for that conversation alone.
 */
export type ConversationSwitch =
  | { kind: 'server'; server: string; enabled: boolean }
  | { kind: 'tool'; server: string; tool: string; enabled: boolean }
  | { kind: 'tool_approval'; server: string; tool: string; approved: boolean }
  | { kind: 'skill'; skill: string; enabled: boolean }
  | { kind: 'skills'; skills: string[]; enabled: boolean }
  | { kind: 'skill_approval'; skill: string; approved: boolean };

/** What a conversation switched: only that, the rest as its agent has it. */
export type ConversationSwitchesState = {
  /** The tools on, by server, for the servers it switched. */
  mcp_tools: Record<string, string[]>;
  /** The tools approved, by server, for the servers whose approvals it switched. */
  mcp_approved: Record<string, string[]>;
  /** The tools it said must ask, by server: over the read-only default. */
  mcp_asked?: Record<string, string[]>;
  /**
   * The tools of its agent's running servers that run without asking unless
   * it says they ask: those the catalogue classes read only.
   */
  mcp_read_only?: Record<string, string[]>;
  skills: Record<string, boolean>;
  skills_approved: Record<string, boolean>;
};

function clientOf({
  baseUrl,
  getAccessToken,
  fetch: fetcher,
}: RuntimeClientOptions) {
  const root = baseUrl.replace(/\/+$/, '');
  const headers = (
    extra: Record<string, string> = {},
  ): Record<string, string> => {
    const token = getAccessToken();
    return {
      ...extra,
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    };
  };
  const refused = async (response: Response): Promise<never> => {
    throw new RuntimeRefusal(
      response.status,
      agUiRefusal(
        response.status,
        response.statusText,
        await refusalBody(response),
      ),
    );
  };
  const json = async (
    path: string,
    method = 'GET',
    body?: unknown,
  ): Promise<Record<string, unknown>> => {
    const response = await fetcher(`${root}${path}`, {
      method,
      headers: headers({
        Accept: 'application/json',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      }),
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (!response.ok) {
      return refused(response);
    }
    return (await response.json()) as Record<string, unknown>;
  };
  const stream = async (
    path: string,
    body: unknown,
    { onEvent, signal }: StreamOptions,
    method: 'POST' | 'PUT' = 'POST',
  ): Promise<void> => {
    const response = await fetcher(`${root}${path}`, {
      method,
      headers: headers({
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      }),
      body: JSON.stringify(body),
      signal,
    });
    if (!response.ok) {
      return refused(response);
    }
    await readRunStream(response, onEvent);
  };
  return { json, stream, refused, headers, root, fetcher };
}

const query = (
  params: Record<string, string | number | boolean | undefined>,
): string => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== '' && value !== undefined && value !== false) {
      search.set(key, String(value));
    }
  }
  const text = search.toString();
  return text ? `?${text}` : '';
};

/** Where an agent's sessions are, and as whom they are asked. */
export type AgentSessionsClientOptions = RuntimeClientOptions & {
  /** The agent's ULID, under which its sessions are addressed. */
  agentUid: string;
};

/**
 * An agent's sessions on the runtime that runs it, under the agent's ULID:
 * start, message, settings, resume (streamed), and stop, list, describe,
 * rename, fork, export, import, delete (JSON).
 */
export function agentSessionsClient(options: AgentSessionsClientOptions) {
  const { json, stream, root } = clientOf(options);
  // Checked when a route is asked, not when the client is made: a chat makes
  // its client before the runtime has said the agent's ULID.
  const sessions = (): string => {
    if (!options.agentUid) {
      throw new Error(
        "The agent's uid is not known yet: nothing of its sessions can be asked.",
      );
    }
    return sessionsPathOf(options.agentUid);
  };
  const at = (uid: string): string =>
    `${sessions()}/${encodeURIComponent(uid)}`;
  return {
    /** The runtime's agent-runtimes address this client speaks to. */
    serverUrl: root,
    /** The agent's ULID. */
    agentUid: options.agentUid,
    /** The token it calls with now, or `undefined`. */
    accessToken: (): string | undefined => options.getAccessToken(),
    /** The address of one of its sessions. */
    addressOf: (uid: string): string => addressOf(options.agentUid, uid),
    /** Start a session: its opening streamed (the `agent.session` event first, then the opener's turn when there is one). */
    start: (start: SessionStart, streaming: StreamOptions) =>
      stream(
        sessions(),
        {
          opener: start.opener,
          ...(start.sessionUid ? { session_uid: start.sessionUid } : {}),
          ...(start.name ? { name: start.name } : {}),
          ...(start.mode ? { mode: start.mode } : {}),
          ...(start.deploymentUid
            ? { deployment_uid: start.deploymentUid }
            : {}),
          ...(start.agentspecUid ? { agentspec_uid: start.agentspecUid } : {}),
          ...(start.version ? { version: start.version } : {}),
          ...(start.settings ? { settings: start.settings } : {}),
          ...(start.profile ? { profile: start.profile } : {}),
        },
        streaming,
      ),
    /** The next turn, or the answer to what the agent asked (text, a choice). */
    message: (uid: string, text: string, streaming: StreamOptions) =>
      stream(`${at(uid)}/messages`, { text }, streaming),
    /** A settings change: also what answers a form the agent asked. */
    changeSettings: (
      uid: string,
      values: Record<string, unknown>,
      streaming: StreamOptions,
    ) => stream(`${at(uid)}/settings`, { values }, streaming, 'PUT'),
    /** Resume a paused session: held here, or held again from its store; its conversation so far as a `MESSAGES_SNAPSHOT`. */
    resume: (
      uid: string,
      streaming: StreamOptions,
      options: { userToken?: string } = {},
    ) =>
      stream(
        `${at(uid)}/resume`,
        options.userToken ? { user_token: options.userToken } : {},
        streaming,
      ),
    /** Pause: what runs is cancelled; the session waits to be resumed. */
    stop: (uid: string) => json(`${at(uid)}/stop`, 'POST'),
    /** What the session is, as the runtime says it: every field, raw. */
    describe: (uid: string) => json(at(uid)),
    /** The session as a row (`sessionRowOf`). */
    described: async (uid: string): Promise<SessionRow> =>
      sessionRowOf(await json(at(uid))),
    /** The session's details (`agentSessionInfoOf`). */
    info: async (uid: string): Promise<AgentSessionInfo> =>
      agentSessionInfoOf(await json(at(uid))),
    /**
     * The caller's sessions of the agent, most recently active first
     * (`?state=open|paused`, `?locality=`, `?q=`, `?limit=`). With
     * `everyone`, every person's, for the agent's owner alone (a
     * `RuntimeRefusal` 403 for anybody else): each says `ownerUid`, `yours`
     * and, for another person's, `joinable`.
     */
    list: async (
      params: {
        state?: AgentSessionState | '';
        locality?: SessionLocality | '';
        q?: string;
        limit?: number;
        everyone?: boolean;
      } = {},
    ): Promise<AgentSessionInfo[]> => {
      const body = await json(`${sessions()}${query(params)}`);
      const listed = Array.isArray(body.sessions)
        ? body.sessions.map(agentSessionInfoOf)
        : [];
      if (params.everyone) {
        for (const one of listed) {
          if (one.ownerUid === undefined || one.yours === undefined) {
            throw new Error(
              `The runtime listed everyone's sessions without saying whose ${one.address} is: it predates ?everyone=true.`,
            );
          }
        }
      }
      return listed;
    },
    /** Rename the session (at most 200 characters; `''` takes the name back). */
    rename: async (uid: string, name: string): Promise<AgentSessionInfo> =>
      agentSessionInfoOf(await json(at(uid), 'PUT', { name })),
    /**
     * Take an attached agent out of the session now (`DELETE …/sessions/{uid}/attached/{agent}`),
     * once its invite was revoked at ai-agents: its connection closes at once.
     * Only a 2xx closed it: a 404 (a runtime without the attached routes, or
     * one holding no such connection) is said as `DETACH_NONE`, a refusal.
     */
    detach: async (uid: string, attachedUid: string): Promise<void> => {
      try {
        await json(
          `${at(uid)}/attached/${encodeURIComponent(attachedUid.toUpperCase())}`,
          'DELETE',
        );
      } catch (error) {
        if (error instanceof RuntimeRefusal && error.status === 404) {
          throw new RuntimeRefusal(404, DETACH_NONE);
        }
        throw error;
      }
    },
    /**
     * Fork: a new session of the same agent sharing the history so far (its
     * first `at` messages), open; in `mode` when one is said, else in its
     * source's.
     */
    fork: async (
      uid: string,
      options: { at?: number; name?: string; mode?: SessionMode } = {},
    ): Promise<AgentSessionInfo> =>
      agentSessionInfoOf(
        await json(`${at(uid)}/fork`, 'POST', {
          ...(options.at === undefined ? {} : { at: options.at }),
          name: options.name ?? '',
          ...(options.mode ? { mode: options.mode } : {}),
        }),
      ),
    /** The conversation exported whole. */
    exportConversation: async (uid: string): Promise<ConversationExport> =>
      conversationExportOf(await json(`${at(uid)}/conversation`)),
    /**
     * Import a conversation under `uid`, as the caller's session: a new
     * session with the exported history (an ended one forked, a transfer
     * landing). One kept already is refused unless `replace`.
     */
    importConversation: async (
      uid: string,
      exported: ConversationExport,
      options: { replace?: boolean } = {},
    ): Promise<AgentSessionInfo> =>
      agentSessionInfoOf(
        await json(
          `${at(uid)}/conversation${query({ replace: options.replace })}`,
          'PUT',
          { ...exported, session_uid: uid },
        ),
      ),
    /** End the session and delete it for good; the answer is its export, so nothing of it is lost. */
    remove: async (uid: string): Promise<ConversationExport> =>
      conversationExportOf(await json(at(uid), 'DELETE')),
    /** Swap the session's agent in place: the new agent is told in a sentence, said back. */
    swap: (uid: string, agent: string) =>
      json(`${at(uid)}/agent`, 'POST', { agent }),
    /** What the conversation switched of its agent's MCP tools and skills. */
    switches: async (uid: string): Promise<ConversationSwitchesState> =>
      (await json(`${at(uid)}/switches`)) as ConversationSwitchesState,
    /**
     * One switch, for this conversation alone; a `RuntimeRefusal` with the
     * runtime's sentence for what it does not offer. Answers its switches.
     */
    switchIn: async (
      uid: string,
      said: ConversationSwitch,
    ): Promise<ConversationSwitchesState> =>
      (await json(
        `${at(uid)}/switches`,
        'PUT',
        said,
      )) as ConversationSwitchesState,
    /**
     * Who is in the session now, and from where (`sessionPresenceOf`): each
     * person once, the owner first, with their role and channels. Read by
     * whoever reads the session; a session no runtime holds has nobody.
     */
    presence: async (uid: string): Promise<SessionPresence> =>
      sessionPresenceOf(await json(`${at(uid)}/presence`)),
    /**
     * Who is in each session of the agent this runtime holds, by session
     * uid (`agentPresenceOf`): every session for the agent's owner, the
     * caller's own otherwise; a session nobody is in is absent.
     */
    agentPresence: async (): Promise<Record<string, PresentPerson[]>> =>
      agentPresenceOf(
        await json(`${sessions().replace(/\/sessions$/, '')}/presence`),
      ),
    /** Its conversation as a person reads it (`messagesOfThread`). */
    messages: async (uid: string): Promise<ChatMessage[]> =>
      messagesOfThread((await json(`${at(uid)}/messages`)).messages),
    /**
     * Its conversation as a person reads it, and whose it is: the caller's
     * own, or another person's the agent's owner joins (`joinable`), held
     * here or kept, open or paused.
     */
    thread: async (uid: string): Promise<SessionThread> => {
      const body = await json(`${at(uid)}/messages`);
      const ownership = ownershipOf(body);
      return {
        uid: said(body.uid) || uid,
        address: said(body.address),
        messages: messagesOfThread(body.messages),
        ...(ownership.ownerUid === undefined
          ? {}
          : { ownerUid: ownership.ownerUid }),
        ...(ownership.joinable === undefined
          ? {}
          : { joinable: ownership.joinable }),
        ...(ownership.ownerCanRead ? { ownerCanRead: true } : {}),
        ...(ownership.shared
          ? {
              shared: true,
              sharedByUid: ownership.sharedByUid ?? '',
              ...(ownership.sharedLevel
                ? { sharedLevel: ownership.sharedLevel }
                : {}),
            }
          : {}),
      };
    },
  };
}

export type AgentSessionsClient = ReturnType<typeof agentSessionsClient>;

// ─── Ended sessions, kept by the platform ──────────────────────────────────

/** Where ai-agents lists sessions and answers a kept conversation. */
/** ai-agents' agents routes. */
export const AI_AGENTS_AGENTS_PATH = '/api/ai-agents/v1/agents';

export const AI_AGENTS_SESSIONS_PATH = `${AI_AGENTS_AGENTS_PATH}/sessions`;

/**
 * One session that ended, as ai-agents lists it (`?state=ended`): its
 * conversation is kept for a while, readable, never resumable.
 */
export type EndedSession = {
  address: string;
  agentUid: string;
  sessionUid: string;
  /** The agentspec it ran. */
  agentSpecId: string;
  agentspecUid: string;
  name: string;
  /** The mode it had (`mode`). */
  mode: SessionMode;
  turns: number;
  endedAt: string;
  /** Why it ended, in a sentence. */
  why: string;
  runtimeUid: string;
};

/** An ended session as ai-agents lists it; a sentence when it names no address. */
export function endedSessionOf(raw: unknown): EndedSession {
  if (!isRecord(raw)) {
    throw new Error(
      'ai-agents answered an ended session that is not an object.',
    );
  }
  const agentUid = said(raw.agent_uid);
  const sessionUid = said(raw.session_uid) || said(raw.uid);
  const address =
    said(raw.address) ||
    (agentUid && sessionUid ? `${agentUid}:${sessionUid}` : '');
  if (!address) {
    throw new Error('ai-agents answered an ended session without its address.');
  }
  const parsed = parseAddress(address);
  return {
    address: `${parsed.agentUid}:${parsed.sessionUid}`,
    agentUid: parsed.agentUid,
    sessionUid: parsed.sessionUid,
    agentSpecId: said(raw.agent_spec_id) || said(raw.agent),
    agentspecUid: said(raw.agentspec_uid),
    name: said(raw.name),
    mode: modeOf(raw.mode),
    turns: Number(raw.turns) || 0,
    endedAt: said(raw.ended_at),
    why: said(raw.why),
    runtimeUid: said(raw.runtime_uid),
  };
}

/** Where ai-agents is, and as whom it is asked. */
export type EndedSessionsClientOptions = {
  /** ai-agents' base URL (the platform's host). */
  aiAgentsUrl: string;
  getAccessToken: () => string | undefined;
  fetch: typeof fetch;
};

/**
 * The person's ended sessions, kept by the platform for a while after they
 * end (`GET /api/ai-agents/v1/agents/sessions?state=ended[&agent_uid=]`),
 * and one kept conversation, paused or ended
 * (`GET …/sessions/{address}/conversation`): read-only, forked into a live
 * session by importing it on the agent's runtime.
 */
export function endedSessionsClient(options: EndedSessionsClientOptions) {
  const { json } = clientOf({
    baseUrl: options.aiAgentsUrl,
    getAccessToken: options.getAccessToken,
    fetch: options.fetch,
  });
  return {
    /** The ended sessions, newest first; one agent's with its ULID. */
    list: async (
      params: { agentUid?: string; limit?: number; offset?: number } = {},
    ): Promise<EndedSession[]> => {
      const body = await json(
        `${AI_AGENTS_SESSIONS_PATH}${query({
          state: 'ended',
          agent_uid: params.agentUid,
          limit: params.limit,
          offset: params.offset,
        })}`,
      );
      return Array.isArray(body.sessions)
        ? body.sessions.map(endedSessionOf)
        : [];
    },
    /** A kept conversation, by its address: the export, and whether it is `paused` or `ended`. */
    conversation: async (
      address: string,
    ): Promise<ConversationExport & { kind: 'paused' | 'ended' }> => {
      const parsed = parseAddress(address);
      const body = await json(
        `${AI_AGENTS_SESSIONS_PATH}/${encodeURIComponent(`${parsed.agentUid}:${parsed.sessionUid}`)}/conversation`,
      );
      const kind = said(body.kind);
      if (kind !== 'paused' && kind !== 'ended') {
        throw new Error(
          `ai-agents keeps paused and ended conversations, not ${JSON.stringify(kind)} (${address}).`,
        );
      }
      return { ...conversationExportOf(body), kind };
    },
    /**
     * A session's information in one read (`GET …/sessions/{address}/info`),
     * for anybody who may read it: its person, the agent's owner, somebody it
     * is shared with.
     */
    info: async (address: string): Promise<SessionInfo> => {
      const parsed = parseAddress(address);
      return sessionInfoOf(
        await json(
          `${AI_AGENTS_SESSIONS_PATH}/${encodeURIComponent(`${parsed.agentUid}:${parsed.sessionUid}`)}/info`,
        ),
      );
    },
    /**
     * Rename an ended session (`PATCH …/sessions/{address}`), its person's
     * alone: one a runtime holds is renamed there (`AgentSessionsClient.rename`).
     */
    rename: async (address: string, name: string): Promise<string> => {
      const parsed = parseAddress(address);
      const body = await json(
        `${AI_AGENTS_SESSIONS_PATH}/${encodeURIComponent(`${parsed.agentUid}:${parsed.sessionUid}`)}`,
        'PATCH',
        { name: checkedName(name) },
      );
      return said(body.name);
    },
    /** A kept conversation as a person reads it. */
    transcript: async (address: string): Promise<ChatMessage[]> =>
      messagesOfExport(
        (
          await json(
            `${AI_AGENTS_SESSIONS_PATH}/${encodeURIComponent(address)}/conversation`,
          )
        ).messages,
      ),
    /**
     * A session's invites, in one read (`GET …/sessions/{address}/invites`):
     * all of them for who may share it, their own for a sponsor.
     */
    invites: async (address: string): Promise<SessionInvite[]> => {
      const body = await json(
        `${AI_AGENTS_AGENTS_PATH}${invitesPath(address)}`,
      );
      return (Array.isArray(body.invites) ? body.invites : [])
        .map(sessionInviteOf)
        .filter((one): one is SessionInvite => one !== null);
    },
    /**
     * Invite a sponsor's own agent into a session (`POST …/invites`):
     * the invite, which carries no code: the agent joins with a key made
     * on its machine, once its sponsor approved it. `sponsorUid` `''`
     * is the caller; `hours` unsaid, `INVITE_HOURS`.
     */
    invite: async (
      address: string,
      made: { client: string; sponsorUid?: string; hours?: number },
    ): Promise<{ invite: SessionInvite }> => {
      const body = await json(
        `${AI_AGENTS_AGENTS_PATH}${invitesPath(address)}`,
        'POST',
        {
          client: made.client,
          sponsor_uid: made.sponsorUid ?? '',
          ...(made.hours === undefined ? {} : { hours: made.hours }),
        },
      );
      const invite = sessionInviteOf(body.invite);
      if (!invite) {
        throw new Error('ai-agents answered no invite.');
      }
      return { invite };
    },
    /** Revoke an invite (`DELETE …/invites/{uid}`): its code and its tokens are refused from now on. */
    revokeInvite: async (
      address: string,
      uid: string,
    ): Promise<SessionInvite> => {
      const body = await json(
        `${AI_AGENTS_AGENTS_PATH}${invitesPath(address, uid)}`,
        'DELETE',
      );
      const invite = sessionInviteOf(body.invite);
      if (!invite) {
        throw new Error('ai-agents answered no revoked invite.');
      }
      return invite;
    },
  };
}

export type EndedSessionsClient = ReturnType<typeof endedSessionsClient>;

// ─── A standalone agent over AG-UI ─────────────────────────────────────────

/** One turn of a conversation, as an agent's AG-UI run is sent it. */
export type AgentTurn = {
  id: string;
  role: 'user' | 'assistant';
  content: string;
};

/**
 * A standalone agent over its AG-UI mount: a run carries the conversation so
 * far, and stopping it terminates the thread's run on the runtime. A raw
 * agent has no session, record or question of an application's.
 */
export function agentRunClient(
  options: RuntimeClientOptions & { agent: string },
) {
  const { stream, refused, root, headers, fetcher } = clientOf(options);
  return {
    run: (
      threadId: string,
      runId: string,
      messages: AgentTurn[],
      streaming: StreamOptions,
    ) =>
      stream(
        `/api/v1/ag-ui/${encodeURIComponent(options.agent)}/`,
        {
          threadId,
          runId,
          messages,
          state: null,
          tools: [],
          context: [],
          forwardedProps: null,
        },
        streaming,
      ),
    /** Stop the thread's run on the runtime (`POST /api/v1/ag-ui/terminate`). */
    terminate: async (threadId: string): Promise<void> => {
      const response = await fetcher(`${root}/api/v1/ag-ui/terminate`, {
        method: 'POST',
        headers: headers({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ thread_id: threadId }),
      });
      if (!response.ok) {
        await refused(response);
      }
    },
  };
}

export type AgentRunClient = ReturnType<typeof agentRunClient>;

/**
 * A runtime's agent-runtimes address from its ingress, as the runtimes
 * service gives it (`…/jupyter/server/<runtime>` → `…/agent-runtimes/<runtime>`,
 * `build_agent_runtimes_base_url`). Refused when there is none.
 */
export function agentRuntimesUrlOf(ingress: string): string {
  const base = ingress.trim().replace(/\/+$/, '');
  if (!/^https?:\/\//.test(base)) {
    throw new Error(
      `The runtime gave no address to reach its agents: ${ingress || 'none'}.`,
    );
  }
  return base.includes('/jupyter/server/')
    ? base.replace('/jupyter/server/', '/agent-runtimes/')
    : base;
}
