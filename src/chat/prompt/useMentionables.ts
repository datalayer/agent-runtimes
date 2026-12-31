/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agents a person may mention in a session (`@researcher …`): their own
 * and those shared with them, as the session's runtime answers them
 * (`GET …/agents/{agent_uid}/sessions/{session_uid}/mentionable`).
 *
 * Read once per session and caller, the first time `@` is typed in its
 * composer, and kept for the page's life: every chat on the session shares
 * the one read, and the menu filters it as the name is typed, with no request
 * per keystroke. Who may be mentioned depends on who asks, so a read is the
 * caller's: another token (another account) reads again, never what the last
 * one was offered. A refusal (somebody who may only read the session) is kept
 * too: they get no menu, and are not asked again. A read that failed (the
 * session not there yet, the runtime away) is forgotten: the next `@` asks
 * again.
 *
 * @module chat/prompt/useMentionables
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { authKey } from '../../hooks/runtimeAuth';
import { runsAsSaid } from '../../portable/authors';
import {
  MENTIONABLE_ROWS,
  attachedClientOf,
  type Mentionable,
} from '../../portable/teamMentions';
import type { MentionableAgent } from './plugins/AgentMentionPlugin';

/**
 * Where a session's mentionable agents are read: under the agent's sessions
 * (`protocol.agentSessions`, `…/api/v1/agents/{agent_uid}/sessions`).
 */
export function mentionablesUrlOf(
  agentSessions: string,
  sessionUid: string,
): string {
  return `${agentSessions.replace(/\/+$/, '')}/${encodeURIComponent(sessionUid)}/mentionable`;
}

/**
 * Where a chat reads its session's mentionable agents, `null` until the
 * runtime holds the session: a new thread's session is there once its first
 * run answers (`there`, the uid of the session the chat has seen answer, or
 * a thread reopened), and its routes answer 404 before.
 */
export function mentionablesUrlFor(
  agentSessions: string | undefined,
  sessionUid: string,
  there: string | null,
): string | null {
  return agentSessions && there === sessionUid
    ? mentionablesUrlOf(agentSessions, sessionUid)
    : null;
}

const REACHES = new Set(['runtime', 'a2a', 'attached']);

function mentionableOf(raw: unknown): Mentionable {
  const row =
    raw && typeof raw === 'object' && !Array.isArray(raw)
      ? (raw as Record<string, unknown>)
      : {};
  const {
    agent_uid,
    name,
    mention,
    emoji,
    runs_as,
    same_account,
    reach,
    present,
    session,
    status,
    client,
  } = row;
  const runsAs =
    runs_as && typeof runs_as === 'object'
      ? (runs_as as Record<string, unknown>)
      : {};
  const what = client === undefined ? undefined : attachedClientOf(client);
  if (
    typeof agent_uid !== 'string' ||
    !agent_uid ||
    typeof name !== 'string' ||
    typeof mention !== 'string' ||
    !/^@[\w-]+$/.test(mention) ||
    typeof emoji !== 'string' ||
    (runsAs.kind !== 'user' &&
      runsAs.kind !== 'team' &&
      runsAs.kind !== 'organization') ||
    typeof runsAs.handle !== 'string' ||
    typeof same_account !== 'boolean' ||
    !REACHES.has(reach as string) ||
    typeof present !== 'boolean' ||
    typeof session !== 'string' ||
    (status !== undefined && typeof status !== 'string') ||
    what === null
  ) {
    throw new Error(`Not a mentionable agent: ${JSON.stringify(raw)}`);
  }
  return {
    agent_uid,
    name: name || mention.slice(1),
    mention,
    emoji: emoji.trim(),
    runs_as: { kind: runsAs.kind, handle: runsAs.handle },
    same_account,
    reach: reach as Mentionable['reach'],
    present,
    session,
    ...(status ? { status } : {}),
    ...(what ? { client: what } : {}),
  };
}

/** The route's answer (`{agents: [...]}`), at most `MENTIONABLE_ROWS`; throws for anything else. */
export function mentionablesOf(raw: unknown): Mentionable[] {
  const agents = (raw as { agents?: unknown } | null)?.agents;
  if (!Array.isArray(agents)) {
    throw new Error(`Not the mentionable agents: ${JSON.stringify(raw)}`);
  }
  return agents.slice(0, MENTIONABLE_ROWS).map(mentionableOf);
}

/** What the `@` menu says of a member that is not in the session now. */
export const MENTIONABLE_AWAY = 'away';

/**
 * The rows of the composer's `@` menu: what is typed (the mention, without
 * its `@`), the agent's name and face, and one line: `away` for a member
 * that is not in the session now, else what it said it is doing; the
 * account it runs as; and what it reads of the session: an attached agent reads all of it
 * (`session_read`), an agent of the same account the recent messages, any
 * other the mention only. All of it is the route's one answer. The session's
 * own agent is never one: it answers every message already.
 */
export function mentionableAgentsOf(
  mentionables: readonly Mentionable[],
): MentionableAgent[] {
  return mentionables.map(one => ({
    name: one.mention.slice(1),
    label: one.name,
    emoji: one.emoji,
    description: [
      one.present ? one.status : MENTIONABLE_AWAY,
      runsAsSaid(one.runs_as),
      ...(one.reach === 'attached'
        ? ['an agent attached to this session', 'reads the whole session']
        : [
            one.same_account
              ? 'reads the recent messages'
              : 'reads the mention only',
          ]),
    ]
      .filter(Boolean)
      .join(' · '),
  }));
}

type Read = Promise<Mentionable[]>;

/**
 * One read per caller and session's route, for the page's life: keyed by
 * the token's fingerprint (`authKey`, never the token) and the route.
 */
const reads = new Map<string, Read>();

/** Forgets every read: for tests, and a sign-out. */
export function forgetMentionables(): void {
  reads.clear();
}

async function readMentionables(url: string, token?: string): Read {
  const response = await fetch(url, {
    headers: {
      Accept: 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (response.status === 403) {
    // Somebody who may only read the session mentions nobody.
    return [];
  }
  if (!response.ok) {
    throw new Error(`The mentionable agents: HTTP ${response.status}`);
  }
  return mentionablesOf(await response.json());
}

/** The key of a caller's read of a session's route. */
export function mentionablesKeyOf(url: string, token?: string | null): string {
  return `${authKey(token)} ${url}`;
}

/**
 * The agents a person may mention in a session, read on the first
 * `request()` and shared by every chat on it with the same caller. `url`
 * `null` (a chat on no session, a session not there yet, or a runtime with
 * no sessions) reads nothing. Another session or another token: what the
 * last one offered goes with it.
 */
export function useMentionables(
  url: string | null,
  token?: string,
): { mentionables: Mentionable[]; request: () => void } {
  const [mentionables, setMentionables] = useState<Mentionable[]>([]);
  const key = url ? mentionablesKeyOf(url, token) : null;
  const askedRef = useRef<string | null>(null);
  const tokenRef = useRef(token);
  tokenRef.current = token;
  const liveRef = useRef(true);
  useEffect(() => {
    liveRef.current = true;
    return () => {
      liveRef.current = false;
    };
  }, []);

  // Another session or caller: what the last one offered goes with it.
  useEffect(() => {
    askedRef.current = null;
    setMentionables([]);
  }, [key]);

  const request = useCallback(() => {
    if (!url || !key || askedRef.current === key) return;
    askedRef.current = key;
    let read = reads.get(key);
    if (!read) {
      read = readMentionables(url, tokenRef.current);
      reads.set(key, read);
    }
    read.then(
      agents => {
        if (liveRef.current && askedRef.current === key) {
          setMentionables(agents);
        }
      },
      error => {
        // Forgotten, here and for every chat on the session: the next `@`
        // asks again.
        if (reads.get(key) === read) reads.delete(key);
        if (askedRef.current === key) askedRef.current = null;
        console.error('[useMentionables]', error);
      },
    );
  }, [url, key]);

  return { mentionables, request };
}
