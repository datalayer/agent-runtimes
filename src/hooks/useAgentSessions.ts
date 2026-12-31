/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * One agent's sessions, for a pane beside its chat: the live ones its
 * runtime keeps (`GET /api/v1/agents/{agent_uid}/sessions`), the ended ones
 * the platform keeps for a while (ai-agents, `?state=ended`), the current
 * one — kept per agent in the tab's `sessionStorage`, so a reload lands on
 * it — and the verbs: New, switch, rename, fork, delete (which answers the
 * conversation exported), export, and an ended one read as a transcript or
 * forked into a new live session (its conversation imported under a new
 * ULID with `PUT …/sessions/{session_uid}/conversation`).
 *
 * The current session when none is kept: the one the address names
 * (`requested`), else the most recently active.
 *
 * With `everyone`, for the agent's owner: every person's sessions are
 * listed (`?everyone=true`), each said `yours`, another's `joinable`; the
 * current one unsaid is the owner's own, and another person's is joined
 * when switched to: the owner writes in it. Every refusal is the
 * runtime's or the platform's sentence, in `error`; nothing is guessed.
 *
 * @module hooks/useAgentSessions
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type {
  AgentSessionInfo,
  AgentSessionsClient,
  ConversationExport,
  EndedSession,
  EndedSessionsClient,
} from '../portable/sessions';
import { messagesOfExport } from '../portable/thread';
import type { SessionMode } from '../portable/sessionInfo';
import type { ChatMessage } from '../types/messages';
import { generateSessionUid } from '../types/messages';

/** Where the current session of an agent is kept in the tab: `<prefix>:<AGENT_ULID>`. */
export const CURRENT_SESSION_KEY_PREFIX = 'datalayer-agent-sessions:current';

/** The key the current session of an agent is kept under. */
export const currentSessionKey = (agentUid: string): string =>
  `${CURRENT_SESSION_KEY_PREFIX}:${agentUid.toUpperCase()}`;

/** What keeps the current session: the tab's `sessionStorage`, or what a host gives. */
export type CurrentSessionStore = Pick<
  Storage,
  'getItem' | 'setItem' | 'removeItem'
>;

/** The tab's `sessionStorage`, when the page may use it. */
function tabStorage(): CurrentSessionStore | undefined {
  try {
    return typeof window !== 'undefined' ? window.sessionStorage : undefined;
  } catch {
    return undefined;
  }
}

/** An ended (or paused) conversation read as a transcript. */
export type SessionTranscript = {
  address: string;
  kind: 'paused' | 'ended';
  messages: ChatMessage[];
  exported: ConversationExport;
};

export type UseAgentSessionsOptions = {
  /** The agent's ULID. */
  agentUid: string;
  /** The runtime's session API for that agent. */
  client: Pick<
    AgentSessionsClient,
    | 'list'
    | 'start'
    | 'rename'
    | 'fork'
    | 'remove'
    | 'exportConversation'
    | 'importConversation'
  >;
  /** The platform's ended sessions; none on a machine of one's own. */
  ended?: Pick<EndedSessionsClient, 'list' | 'conversation'>;
  /** The session the address names, shown first when the agent has it. */
  requested?: string;
  /** Read again when this changes: after a turn, after the chat opened a session. */
  refresh?: unknown;
  /** Where the current session is kept; the tab's `sessionStorage` unsaid. */
  storage?: CurrentSessionStore;
  /** Nothing is asked while false (the agent's ULID not known yet). */
  enabled?: boolean;
  /**
   * Every person's sessions, for the agent's owner (`list({ everyone: true })`):
   * anybody else is refused in the runtime's sentence, in `error`.
   */
  everyone?: boolean;
};

const said = (error: unknown): string =>
  error instanceof Error ? error.message : String(error);

/** The words the hook says, in a person's words. */
export const AGENT_SESSIONS_WORDS = {
  notListed: (uid: string): string =>
    `Session ${uid} is not one of yours on this agent: the most recent one is shown.`,
  forkName: (name: string): string =>
    name ? `Fork of ${name}` : 'Fork of an earlier conversation',
} as const;

/**
 * The sessions of one agent and what a pane does with them. The current
 * session is kept per agent in the tab's storage; `current` is `''` until
 * the agent has one.
 */
export function useAgentSessions({
  agentUid,
  client,
  ended,
  requested = '',
  refresh,
  storage,
  enabled = true,
  everyone = false,
}: UseAgentSessionsOptions) {
  const store = useMemo(() => storage ?? tabStorage(), [storage]);
  const key = agentUid ? currentSessionKey(agentUid) : '';
  const [sessions, setSessions] = useState<AgentSessionInfo[]>([]);
  const [endedSessions, setEndedSessions] = useState<EndedSession[]>([]);
  const [current, setCurrentState] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  const [round, setRound] = useState(0);
  // What the pane is looking at: a live session, or an ended one's transcript.
  const [transcript, setTranscript] = useState<SessionTranscript>();
  const [reading, setReading] = useState('');
  // The address's session, taken once: a later switch is the person's.
  const requestedTaken = useRef('');
  // What is current now, read by the list's effect without re-running it.
  const currentRef = useRef(current);
  currentRef.current = current;

  const keep = useCallback(
    (uid: string) => {
      if (!key) {
        return;
      }
      try {
        if (uid) {
          store?.setItem(key, uid);
        } else {
          store?.removeItem(key);
        }
      } catch {
        // No storage: the current session lives in memory for the page's life.
      }
    },
    [key, store],
  );

  const kept = useCallback((): string => {
    if (!key) {
      return '';
    }
    try {
      return store?.getItem(key) ?? '';
    } catch {
      return '';
    }
  }, [key, store]);

  /** Make `uid` the current session: kept, the transcript closed. */
  const setCurrent = useCallback(
    (uid: string) => {
      setCurrentState(uid);
      setTranscript(undefined);
      keep(uid);
    },
    [keep],
  );

  // The lists, read again on `refresh` and after each verb.
  useEffect(() => {
    if (!enabled || !agentUid) {
      setSessions([]);
      setEndedSessions([]);
      return undefined;
    }
    let live = true;
    setLoading(true);
    const reads: Promise<void>[] = [
      (everyone ? client.list({ everyone: true }) : client.list()).then(
        listed => {
          if (!live) {
            return;
          }
          setSessions(listed);
          // The current one: the address's (once), else the one shown when it
          // is still listed, else the kept one, else the most recent; none
          // when there is none.
          const uids = new Set(listed.map(each => each.sessionUid));
          const before = currentRef.current;
          let next = before && uids.has(before) ? before : '';
          if (requested && requestedTaken.current !== requested) {
            requestedTaken.current = requested;
            if (uids.has(requested.toUpperCase())) {
              next = requested.toUpperCase();
            } else {
              setError(AGENT_SESSIONS_WORDS.notListed(requested));
            }
          }
          if (!next) {
            // Unsaid, the current one is the caller's own: another person's is joined only when asked.
            const own = listed.filter(each => each.joinable !== true);
            const owned = new Set(own.map(each => each.sessionUid));
            const remembered = kept();
            next =
              remembered && owned.has(remembered)
                ? remembered
                : (own[0]?.sessionUid ?? '');
          }
          if (next !== before) {
            keep(next);
          }
          setCurrentState(next);
        },
        failure => {
          if (live) {
            setError(said(failure));
          }
        },
      ),
    ];
    if (ended) {
      reads.push(
        ended.list({ agentUid }).then(
          listed => {
            if (live) {
              setEndedSessions(listed);
            }
          },
          failure => {
            if (live) {
              setError(said(failure));
            }
          },
        ),
      );
    }
    void Promise.all(reads).finally(() => {
      if (live) {
        setLoading(false);
      }
    });
    return () => {
      live = false;
    };
  }, [
    enabled,
    agentUid,
    client,
    ended,
    requested,
    refresh,
    round,
    keep,
    kept,
    everyone,
  ]);

  const again = useCallback(() => setRound(value => value + 1), []);

  /** A verb run, its refusal said, the lists read again. */
  const run = useCallback(
    async <T>(work: () => Promise<T>): Promise<T | undefined> => {
      setError(undefined);
      try {
        return await work();
      } catch (failure) {
        setError(said(failure));
        return undefined;
      } finally {
        again();
      }
    },
    [again],
  );

  /** A new session, opened silent under a new ULID, made current; in `mode` when one is said (fixed from then on), else in the runtime's default. */
  const open = useCallback(
    (name = '', mode?: SessionMode): Promise<string | undefined> =>
      run(async () => {
        const uid = generateSessionUid();
        await client.start(
          {
            opener: '',
            sessionUid: uid,
            ...(name ? { name } : {}),
            ...(mode ? { mode } : {}),
          },
          { onEvent: () => undefined },
        );
        setCurrent(uid);
        return uid;
      }),
    [client, run, setCurrent],
  );

  const rename = useCallback(
    (uid: string, name: string) => run(() => client.rename(uid, name)),
    [client, run],
  );

  /** A fork of a live session, made current; in `mode` when one is said, else in its source's. */
  const fork = useCallback(
    (uid: string, name?: string, mode?: SessionMode) =>
      run(async () => {
        const forked = await client.fork(uid, {
          ...(name === undefined ? {} : { name }),
          ...(mode ? { mode } : {}),
        });
        setCurrent(forked.sessionUid);
        return forked;
      }),
    [client, run, setCurrent],
  );

  /** The session ended and deleted; its conversation exported is the answer. The next most recent becomes current. */
  const remove = useCallback(
    (uid: string) =>
      run(async () => {
        const exported = await client.remove(uid);
        setCurrentState(before => {
          if (before !== uid) {
            return before;
          }
          const next =
            sessions.find(each => each.sessionUid !== uid)?.sessionUid ?? '';
          keep(next);
          return next;
        });
        return exported;
      }),
    [client, run, sessions, keep],
  );

  const exportOf = useCallback(
    (uid: string) => run(() => client.exportConversation(uid)),
    [client, run],
  );

  /** An ended (or paused) conversation read as a transcript, shown in place of the chat. */
  const openEnded = useCallback(
    async (address: string): Promise<SessionTranscript | undefined> => {
      if (!ended) {
        setError(
          'Ended sessions are kept by the platform, which this agent is not on.',
        );
        return undefined;
      }
      setError(undefined);
      setReading(address);
      try {
        const exported = await ended.conversation(address);
        const read: SessionTranscript = {
          address,
          kind: exported.kind,
          messages: messagesOfExport(exported.messages),
          exported,
        };
        setTranscript(read);
        return read;
      } catch (failure) {
        setError(said(failure));
        return undefined;
      } finally {
        setReading('');
      }
    },
    [ended],
  );

  /** A new live session from an ended one: its conversation imported under a new ULID, made current. */
  const forkEnded = useCallback(
    (address: string) =>
      run(async () => {
        if (!ended) {
          throw new Error(
            'Ended sessions are kept by the platform, which this agent is not on.',
          );
        }
        const exported =
          transcript?.address === address
            ? transcript.exported
            : await ended.conversation(address);
        const uid = generateSessionUid();
        const source = endedSessions.find(each => each.address === address);
        const imported = await client.importConversation(uid, {
          ...exported,
          details: {
            ...exported.details,
            name: AGENT_SESSIONS_WORDS.forkName(
              source?.name || String(exported.details.name || ''),
            ),
            forked_from: address,
          },
        });
        setCurrent(imported.sessionUid);
        return imported;
      }),
    [client, ended, endedSessions, run, setCurrent, transcript],
  );

  return {
    /** The agent's live sessions, most recently active first. */
    sessions,
    /** The agent's ended sessions the platform keeps, newest first. */
    ended: endedSessions,
    /** The current live session's uid; `''` when the agent has none. */
    current,
    /** Whether the current session is another person's, joined by the agent's owner. */
    currentJoined:
      sessions.find(each => each.sessionUid === current)?.joinable === true,
    /** The ended conversation open as a transcript, if one is. */
    transcript,
    /** The address being read as a transcript, while it is. */
    reading,
    loading,
    /** The runtime's or the platform's sentence for the last refusal. */
    error,
    refresh: again,
    open,
    switchTo: setCurrent,
    /** The chat told a session started (its first message): made current. */
    setCurrent,
    rename,
    fork,
    remove,
    exportOf,
    openEnded,
    forkEnded,
    /** Close the transcript: back to the current live session. */
    closeTranscript: () => setTranscript(undefined),
  };
}

export type AgentSessions = ReturnType<typeof useAgentSessions>;
