/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agent that answers on a runtime, its ULID, and the sessions it keeps:
 * what a host asks a running agent-runtimes server before it draws an
 * `Agent` in runtime mode on it, so that nothing is guessed.
 *
 * - **Which agent** (`GET …/api/v1/runtime-agents`): the one the host's
 *   record names, else `default`, else the first listed
 *   (`runtimeAgentAnswering`), each with its ULID (`agent_uid`), under which
 *   its sessions are addressed (`<AGENT_ULID>:<SESSION_ULID>`). An agent
 *   listed without a ULID keeps no sessions.
 * - **What it keeps** (`GET …/api/v1/agents/{agent_uid}/sessions`): the
 *   caller's sessions of the agent, most recently active first — the one to
 *   go on with after a reload (`readRuntimeSessions`).
 *
 * `useRuntimeAgent` asks both, again while the runtime is still coming up,
 * and says the agent, its ULID and the session to go on with — or, in one
 * sentence, why there is none. `useAgentUid` asks the ULID alone, for a
 * chat that knows its agent's name and needs its sessions' address.
 *
 * @module agents/runtimeAgent
 */

import { useEffect, useRef, useState } from 'react';
import type { ResumedThread } from '../types/chat';
import {
  agentSessionInfoOf,
  sessionsPathOf,
  type AgentSessionInfo,
} from '../portable/sessions';

/** One agent as the runtime lists it: its name there, its ULID, the agentspec it runs. */
export type RuntimeAgentEntry = {
  id: string;
  /** Its ULID; `''` when it keeps no sessions. */
  agentUid: string;
  agentSpecId: string;
};

const said = (value: unknown): string =>
  value === undefined || value === null ? '' : String(value).trim();

/** The agents a runtime lists (`GET …/api/v1/runtime-agents`), as entries. */
export function runtimeAgentsOf(body: unknown): RuntimeAgentEntry[] {
  const agents =
    body && typeof body === 'object' && Array.isArray((body as any).agents)
      ? ((body as { agents: unknown[] }).agents as unknown[])
      : [];
  return agents
    .filter(
      (entry): entry is Record<string, unknown> =>
        Boolean(entry) && typeof entry === 'object',
    )
    .map(entry => ({
      id: said(entry.id) || said(entry.agent_id) || said(entry.name),
      agentUid: said(entry.agent_uid).toUpperCase(),
      agentSpecId: said(entry.agent_spec_id),
    }))
    .filter(entry => entry.id);
}

/**
 * The agent that answers on a runtime: the one the record names when the
 * runtime lists it, else `default`, else the first it lists; none when it
 * lists none.
 */
export function runtimeAgentAnswering(
  ids: string[],
  recordAgentId: string,
): string {
  if (recordAgentId && ids.includes(recordAgentId)) {
    return recordAgentId;
  }
  if (ids.includes('default')) {
    return 'default';
  }
  return ids[0] || '';
}

type Asked = {
  baseUrl: string;
  token?: string | null;
  fetcher?: typeof fetch;
};

const headersOf = (token?: string | null): Record<string, string> =>
  token ? { Authorization: `Bearer ${token}` } : {};

/** The agents a runtime lists; throws when it does not answer. */
export async function readRuntimeAgents({
  baseUrl,
  token,
  fetcher = fetch,
}: Asked): Promise<RuntimeAgentEntry[]> {
  const base = baseUrl.replace(/\/+$/, '');
  const listed = await fetcher(`${base}/api/v1/runtime-agents`, {
    headers: headersOf(token),
  });
  if (!listed.ok) {
    throw new Error(`The runtime did not list its agents (${listed.status}).`);
  }
  return runtimeAgentsOf(await listed.json().catch(() => ({})));
}

/** What a runtime that lists no agent of that name is said to be. */
export const NO_SUCH_AGENT = (agentId: string): string =>
  `The runtime lists no agent ${agentId}.`;

/** The runtime answered, and its agent is not on it yet, or has no ULID yet. */
class NotThereYet extends Error {}

/**
 * The ULID of the agent named `agentId` on the runtime, under which its
 * sessions are addressed. Throws when the runtime lists no such agent, or
 * lists it without a ULID (it keeps no sessions).
 */
export async function readAgentUid({
  baseUrl,
  agentId,
  token,
  fetcher,
}: Asked & { agentId: string }): Promise<string> {
  const entries = await readRuntimeAgents({ baseUrl, token, fetcher });
  const entry = entries.find(each => each.id === agentId);
  if (!entry) {
    throw new NotThereYet(NO_SUCH_AGENT(agentId));
  }
  if (!entry.agentUid) {
    throw new NotThereYet(OLDER_RUNTIME(''));
  }
  return entry.agentUid;
}

/** What a runtime says of an agent's sessions: the agent, its ULID, whether it keeps sessions, and the one to go on with. */
export type RuntimeSessions = {
  agentId: string;
  /** `''` when the agent keeps no sessions. */
  agentUid: string;
  /** Whether the agent keeps its conversations as sessions. */
  capable: boolean;
  /** The caller's own most recently active session, to go on with; `''` when there is none yet. */
  held: string;
  /**
   * The caller's sessions of the agent, most recently active first; with
   * `everyone` (the agent's owner), every person's, another's `joinable`.
   */
  sessions: AgentSessionInfo[];
};

/**
 * The caller's sessions of an agent, most recently active first
 * (`GET …/api/v1/agents/{agent_uid}/sessions`). With `everyone`, for the
 * agent's owner alone, every person's (`?everyone=true`): the owner may
 * join another's and write in it.
 */
export async function readAgentSessions({
  baseUrl,
  agentUid,
  token,
  everyone = false,
  fetcher = fetch,
}: Asked & {
  agentUid: string;
  everyone?: boolean;
}): Promise<AgentSessionInfo[]> {
  const base = baseUrl.replace(/\/+$/, '');
  const query = everyone ? '?everyone=true' : '';
  const listed = await fetcher(`${base}${sessionsPathOf(agentUid)}${query}`, {
    headers: headersOf(token),
  });
  if (!listed.ok) {
    throw new Error(
      `The runtime did not say which sessions it keeps (${listed.status}).`,
    );
  }
  const body = (await listed.json()) as { sessions?: unknown };
  const sessions = Array.isArray(body.sessions)
    ? body.sessions.map(agentSessionInfoOf)
    : [];
  return [...sessions].sort((a, b) =>
    b.lastActivityAt.localeCompare(a.lastActivityAt),
  );
}

/**
 * Ask a runtime which agent answers and what it keeps: the agent the
 * record names (`runtimeAgentAnswering`), its ULID, and its sessions, most
 * recently active first. An agent listed without a ULID keeps no sessions:
 * `capable` is false and nothing more is asked.
 *
 * Throws when the runtime does not answer, or lists no agent: the host says
 * so, and guesses nothing.
 */
export async function readRuntimeSessions({
  baseUrl,
  token,
  recordAgentId = '',
  everyone = false,
  fetcher,
}: Asked & {
  recordAgentId?: string;
  /** The agent's owner: every person's sessions listed, so one is joined by its address. */
  everyone?: boolean;
}): Promise<RuntimeSessions> {
  const entries = await readRuntimeAgents({ baseUrl, token, fetcher });
  const agentId = runtimeAgentAnswering(
    entries.map(entry => entry.id),
    recordAgentId,
  );
  if (!agentId) {
    throw new Error('No agent answers on the runtime yet.');
  }
  const agentUid = entries.find(entry => entry.id === agentId)?.agentUid ?? '';
  if (!agentUid) {
    return { agentId, agentUid: '', capable: false, held: '', sessions: [] };
  }
  const sessions = await readAgentSessions({
    baseUrl,
    agentUid,
    token,
    everyone,
    fetcher,
  });
  return {
    agentId,
    agentUid,
    capable: true,
    // The caller's own: another person's is gone on with only when named.
    held: sessions.find(each => each.joinable !== true)?.sessionUid ?? '',
    sessions,
  };
}

/** The agent found on a runtime, its ULID, and the session to go on with, or why there is none. */
export type RuntimeAgentFound =
  | { agentId: string; agentUid: string; thread?: ResumedThread }
  | { error: string };

/** What a runtime whose agent keeps no session is said to be, unless the host says it. */
export const OLDER_RUNTIME = (version: string): string =>
  `Its runtime (agent-runtimes ${version || 'of an earlier release'}) keeps no session of an agent: its conversation would be neither listed nor paused.`;

export type UseRuntimeAgentOptions = {
  /** The runtime's agent-runtimes address; none while it is still being assigned. */
  url: string;
  /** The person's token, sent as a bearer. */
  token?: string | null;
  /** The agent the host's record names on that runtime, if any. */
  recordAgentId?: string;
  /** Whom it is asked for (the agent's spec): asked again for another. */
  specId?: string;
  /** Bumped to ask again. */
  round?: number;
  /**
   * A session to go on with in place of the most recent one (one the host
   * kept for *Resume*, one its address names): read once the runtime has answered.
   */
  resumed?: () => string;
  /** What a runtime whose agent keeps no session is said to be. */
  olderRuntime?: (version: string) => string;
  /** How often a runtime still coming up is asked again, and how many times before it is said. */
  askEveryMs?: number;
  askAtMost?: number;
  fetcher?: typeof fetch;
};

/**
 * Which agent answers on the runtime, its ULID, and the session to go on
 * with (the one the host kept, else the most recently active); asked again
 * while the runtime comes up. Undefined while it is asked.
 */
export function useRuntimeAgent({
  url,
  token,
  recordAgentId = '',
  specId = '',
  round = 0,
  resumed,
  olderRuntime = OLDER_RUNTIME,
  askEveryMs = 3000,
  askAtMost = 20,
  fetcher,
}: UseRuntimeAgentOptions): RuntimeAgentFound | undefined {
  const [found, setFound] = useState<RuntimeAgentFound>();
  // Read when the runtime has answered, never a reason to ask again.
  const said = useRef({ resumed, olderRuntime, fetcher });
  said.current = { resumed, olderRuntime, fetcher };
  useEffect(() => {
    setFound(undefined);
    if (!url) {
      return undefined;
    }
    let current = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const fetchFn = said.current.fetcher ?? fetch;
    const ask = async (attempt: number): Promise<void> => {
      try {
        const sessions = await readRuntimeSessions({
          baseUrl: url,
          token,
          recordAgentId,
          fetcher: fetchFn,
        });
        if (!current) {
          return;
        }
        if (!sessions.capable) {
          // A runtime just launched lists its agent before the agent has its
          // ULID: asked again, and said older only when it keeps having none.
          if (attempt >= askAtMost) {
            setFound({ error: said.current.olderRuntime('') });
          } else {
            timer = setTimeout(() => void ask(attempt + 1), askEveryMs);
          }
          return;
        }
        const uid = said.current.resumed?.() || sessions.held;
        setFound({
          agentId: sessions.agentId,
          agentUid: sessions.agentUid,
          ...(uid
            ? { thread: { id: uid, messages: [], fromRuntime: true } }
            : {}),
        });
      } catch (error) {
        if (!current) {
          return;
        }
        // A runtime still coming up does not answer yet: asked again, and said when it keeps not answering.
        if (attempt >= askAtMost) {
          setFound({
            error: error instanceof Error ? error.message : String(error),
          });
          return;
        }
        timer = setTimeout(() => void ask(attempt + 1), askEveryMs);
      }
    };
    void ask(1);
    return () => {
      current = false;
      if (timer) {
        clearTimeout(timer);
      }
    };
  }, [url, specId, recordAgentId, token, round, askEveryMs, askAtMost]);
  return found;
}

/** An agent's ULID as asked of its runtime: the ULID, or why there is none. */
export type AgentUidFound = { agentUid: string } | { error: string };

/**
 * The ULID of the agent named `agentId` on the runtime at `url`, under which
 * its sessions are addressed. A runtime just launched answers before its
 * agent is on it: asked again until it lists it, and why there is none said
 * only when it keeps having none; a runtime that refuses, or does not answer,
 * is said at once. Undefined while it is asked, and when there
 * is no runtime or no agent to ask for.
 */
export function useAgentUid({
  url,
  agentId,
  token,
  fetcher,
  askEveryMs = 3000,
  askAtMost = 20,
}: {
  url?: string;
  agentId?: string;
  token?: string | null;
  fetcher?: typeof fetch;
  /** How often a runtime still coming up is asked again, and how many times before it is said. */
  askEveryMs?: number;
  askAtMost?: number;
}): AgentUidFound | undefined {
  const [found, setFound] = useState<AgentUidFound>();
  const fetchRef = useRef(fetcher);
  fetchRef.current = fetcher;
  // The ULID is the agent's, not the token's: a token renewed for the same
  // agent keeps the answer until the new one arrives; another runtime or
  // agent forgets it at once.
  const askedOf = useRef('');
  useEffect(() => {
    const asking = `${url ?? ''}\n${agentId ?? ''}`;
    if (askedOf.current !== asking) {
      askedOf.current = asking;
      setFound(undefined);
    }
    if (!url || !agentId) {
      setFound(undefined);
      return undefined;
    }
    let current = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const ask = (attempt: number): void => {
      readAgentUid({
        baseUrl: url,
        agentId,
        token,
        fetcher: fetchRef.current ?? fetch,
      }).then(
        agentUid => {
          if (current) {
            setFound({ agentUid });
          }
        },
        error => {
          if (!current) {
            return;
          }
          if (error instanceof NotThereYet && attempt < askAtMost) {
            timer = setTimeout(() => ask(attempt + 1), askEveryMs);
            return;
          }
          setFound({
            error: error instanceof Error ? error.message : String(error),
          });
        },
      );
    };
    ask(1);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [url, agentId, token, askEveryMs, askAtMost]);
  return found;
}
