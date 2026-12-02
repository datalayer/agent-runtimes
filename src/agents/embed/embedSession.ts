/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An embedded agent's conversation, picked up again after the host's
 * page reloads.
 *
 * The session an embed opened is kept by its uid in the host page's own
 * storage, under the agent version and the visit its embed token names —
 * the host's server issues the reloaded page a token for the same visit.
 * After the reload, the session is asked for its conversation on the
 * agent-runtimes server that holds it, under its agent's ULID
 * (`/api/v1/agents/{agent_uid}/sessions/{session_uid}/messages`), with that
 * token, and the chat draws
 * it again and goes on with it. A session that is gone, or refused, is
 * forgotten and said once; a new one starts.
 *
 * Kept in memory as well, for as long as the page lives: a token renewed
 * for the visit redraws the agent, which goes on with its session
 * even when the host keeps nothing (`resume="false"`).
 *
 * Pure but for the storage and the request, each given or guarded: the page
 * works without storage.
 *
 * @module agents/embed/embedSession
 */

import type { ChatMessage } from '../../types/messages';
import { windowTurnErrorOf } from '../../chat/base/agentWindow';
import { messagesOfThread } from '../../portable/thread';
import { sessionsPathOf } from '../../portable/sessions';

/** Where a visit's session is kept in the host's storage: `<prefix>:<agent>:<version>:<visit>`. */
export const EMBED_SESSION_KEY_PREFIX = 'datalayer-agent:session';

/**
 * The visit an embed token was issued for: its `visit` claim, read without
 * checking the signature — the runtime checks the token; the page only
 * needs the name to keep the session under.
 */
export function visitOfToken(token: string | undefined): string | undefined {
  const payload = token?.split('.')[1];
  if (!payload) {
    return undefined;
  }
  try {
    const base64 = payload.replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
    const claims = JSON.parse(atob(padded)) as { visit?: unknown };
    return typeof claims.visit === 'string' && claims.visit
      ? claims.visit
      : undefined;
  } catch {
    return undefined;
  }
}

/**
 * The key a visit's session is kept under.
 *
 * The agent version is part of its identity here. A kept session was
 * created with that version's instructions; resuming it after a bundled demo
 * or deployed Agentspec changes silently keeps the old system prompt alive,
 * even though the page is drawing the new UI and tools.
 */
export function embedSessionKey(
  app: string,
  version: string,
  visit: string,
): string {
  return `${EMBED_SESSION_KEY_PREFIX}:${app}:${version}:${visit}`;
}

/** What keeps a visit's session uid. */
export type SessionKeeper = {
  read: (key: string) => string | undefined;
  keep: (key: string, uid: string) => void;
  forget: (key: string) => void;
};

/** The sessions of this page, while it lives. */
const IN_MEMORY = new Map<string, string>();

/** The host's `localStorage`, when there is one the page may use. */
function hostStorage(): Storage | undefined {
  try {
    return typeof window !== 'undefined' ? window.localStorage : undefined;
  } catch {
    return undefined;
  }
}

/**
 * The keeper of a visit's session: in memory, and — unless the host opted
 * out — in its storage too, read first. Every access to the storage is
 * guarded: a page whose storage is blocked, full or absent keeps the
 * session in memory and resumes nothing after a reload.
 */
export function sessionKeeper({
  persist,
  storage = hostStorage,
}: {
  persist: boolean;
  storage?: () => Storage | undefined;
}): SessionKeeper {
  return {
    read: key => {
      if (persist) {
        try {
          const kept = storage()?.getItem(key);
          if (kept) {
            return kept;
          }
        } catch {
          // No storage: what the page holds in memory.
        }
      }
      return IN_MEMORY.get(key);
    },
    keep: (key, uid) => {
      IN_MEMORY.set(key, uid);
      if (persist) {
        try {
          storage()?.setItem(key, uid);
        } catch {
          // Kept in memory only.
        }
      }
    },
    forget: key => {
      IN_MEMORY.delete(key);
      try {
        storage()?.removeItem(key);
      } catch {
        // Nothing kept there to forget.
      }
    },
  };
}

/** Forget what this page holds in memory (a test). */
export function forgetSessionsInMemory(): void {
  IN_MEMORY.clear();
}

/** What asking for a kept session found. */
export type Reattached =
  | { kind: 'resumed'; uid: string; messages: ChatMessage[] }
  | { kind: 'gone'; uid: string };

/**
 * Ask the server that runs the agent for a session's conversation,
 * with the visit's token. Anything but an answer — a session the runtime
 * let go, another visit's, a token refused, a server out of reach — is
 * `gone`: a new session starts.
 */
export async function reattachSession({
  serverUrl,
  agentUid,
  uid,
  token,
  fetcher = fetch,
}: {
  serverUrl: string;
  /** The agent's ULID, under which the session is addressed. */
  agentUid: string;
  uid: string;
  token: string;
  fetcher?: typeof fetch;
}): Promise<Reattached> {
  try {
    const response = await fetcher(
      `${serverUrl.replace(/\/+$/, '')}${sessionsPathOf(agentUid)}/${encodeURIComponent(uid)}/messages`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (!response.ok) {
      return { kind: 'gone', uid };
    }
    const body = (await response.json()) as { messages?: unknown };
    return { kind: 'resumed', uid, messages: messagesOfThread(body.messages) };
  } catch {
    return { kind: 'gone', uid };
  }
}

/** Said when a window message is posted before the server has said the agent's ULID, under which its session is addressed. */
export const AGENT_UID_NOT_YET =
  "The agent takes a window message once its server has said the agent's uid, under which its session is addressed.";

/** Said when a window message is posted before the conversation has started. */
export const WINDOW_NOT_YET =
  'The agent takes a window message once its conversation has started, on its own server (the "server" attribute).';

/**
 * Post a window message to a session: its code's `@agent.window`
 * runs on it. What the code tells the page back arrives on the
 * conversation's ui socket (RU-W), raised as any window message
 * is; refused — the runtime's sentence — when the session or its code takes
 * none.
 */
export async function postWindowMessage({
  serverUrl,
  agentUid,
  uid,
  token,
  data,
  fetcher = fetch,
}: {
  serverUrl: string;
  /** The agent's ULID, under which the session is addressed. */
  agentUid: string;
  uid: string;
  token?: string;
  data: unknown;
  fetcher?: typeof fetch;
}): Promise<void> {
  const response = await fetcher(
    `${serverUrl.replace(/\/+$/, '')}${sessionsPathOf(agentUid)}/${encodeURIComponent(uid)}/window`,
    {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ data }),
    },
  );
  if (!response.ok) {
    let detail = '';
    try {
      const body = (await response.json()) as { detail?: unknown };
      detail = typeof body.detail === 'string' ? body.detail : '';
    } catch {
      // No sentence: the status says it.
    }
    throw new Error(
      detail || `The window message was refused (${response.status}).`,
    );
  }
  const error = windowTurnErrorOf(await response.text());
  if (error) {
    throw new Error(error);
  }
}

/** What the page says, once, when the conversation it kept is gone. */
export const sessionGoneSentence = (name: string): string =>
  `Your earlier conversation with ${name} has ended, so this is a new one.`;
