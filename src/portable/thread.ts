/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A person's conversation with an agent, read again: the person-facing
 * projection of a session's thread, the thread opened from the runtime
 * that holds it — or held again from its store — and a kept conversation
 * (an export, paused or ended) read as a transcript.
 *
 * The web chat (`ChatView`, an embed after its page reloads), the sessions
 * pane and Datalayer Mobile open a thread with these, so that what a person
 * reads of their own conversation is the same on each. Pure: the network is
 * the `fetch` given.
 *
 * @module portable/thread
 */

import type { ChatMessage } from '../types/messages';
import { messageAuthorOf } from './authors';
import { eventsOfStream, REACTOR_UI_NAME } from './agui';
import { askedOf } from './records';

/** What opening a thread says, in a person's words. */
export const THREAD_WORDS = {
  opening: 'Opening your conversation…',
  notOpened: (detail: string): string =>
    `Your conversation could not be opened, so this is a new one: ${detail}`,
} as const;

/**
 * A session's conversation as a person reads it, from the AG-UI messages the
 * runtime says (`GET …/sessions/{session_uid}/messages`, a `MESSAGES_SNAPSHOT`): what
 * was said and answered, in words. A turn a personal agent asked is shown
 * without what the runtime told the application before the person's words
 * (`askedOf`). What its messages showed comes on the
 * conversation's ui socket (RU-W), never here: a `reactor.ui`
 * activity in a thread is refused. Each person's message keeps who wrote it
 * (`author`), so a session several people wrote in reads apart.
 */
export function messagesOfThread(messages: unknown): ChatMessage[] {
  if (!Array.isArray(messages)) {
    return [];
  }
  const drawn: ChatMessage[] = [];
  for (const message of messages) {
    if (!message || typeof message !== 'object') {
      continue;
    }
    const { id, role, content, activityType, author } = message as {
      id?: unknown;
      role?: unknown;
      content?: unknown;
      activityType?: unknown;
      author?: unknown;
    };
    if (role === 'activity' && activityType === REACTOR_UI_NAME) {
      throw new Error(
        `Activity ${String(id)}: what a message showed comes on the ui socket (RU-W)`,
      );
    }
    if (
      (role === 'user' || role === 'assistant') &&
      typeof id === 'string' &&
      typeof content === 'string' &&
      content.trim()
    ) {
      drawn.push(
        role === 'user'
          ? {
              id,
              role,
              content: askedOf(content),
              createdAt: new Date(),
              // Who wrote it, as the runtime stamped it; `null` before authors.
              author: messageAuthorOf(author),
            }
          : { id, role, content, createdAt: new Date() },
      );
    }
  }
  return drawn;
}

/**
 * A conversation exported whole, as a person reads it: Pydantic AI's
 * messages (`ModelMessagesTypeAdapter`'s JSON, `kind: request|response`
 * with their `parts`) drawn as what was said (`user-prompt` parts) and
 * answered (`text` parts). Tool calls, their returns and the system prompt
 * are not words of the conversation and are not drawn. What a kept
 * conversation — paused or ended — shows as a read-only transcript. Each
 * person's message keeps who wrote it, as the runtime stamped it on its
 * request (`metadata.author`, `{kind, uid, name, handle}`): `null` for one
 * kept before authors were stamped.
 */
export function messagesOfExport(messages: unknown): ChatMessage[] {
  if (!Array.isArray(messages)) {
    return [];
  }
  const drawn: ChatMessage[] = [];
  messages.forEach((message, index) => {
    if (!message || typeof message !== 'object') {
      return;
    }
    const { kind, parts, timestamp, metadata } = message as {
      kind?: unknown;
      parts?: unknown;
      timestamp?: unknown;
      metadata?: unknown;
    };
    if (!Array.isArray(parts)) {
      return;
    }
    const when =
      typeof timestamp === 'string' && timestamp
        ? new Date(timestamp)
        : new Date();
    const author =
      kind === 'request' && metadata && typeof metadata === 'object'
        ? messageAuthorOf((metadata as { author?: unknown }).author)
        : null;
    parts.forEach((part, at) => {
      if (!part || typeof part !== 'object') {
        return;
      }
      const { part_kind: partKind, content } = part as {
        part_kind?: unknown;
        content?: unknown;
      };
      const text =
        typeof content === 'string'
          ? content
          : Array.isArray(content)
            ? content.filter(item => typeof item === 'string').join('\n')
            : '';
      if (!text.trim()) {
        return;
      }
      if (kind === 'request' && partKind === 'user-prompt') {
        drawn.push({
          id: `m${index}-${at}`,
          role: 'user',
          content: askedOf(text),
          createdAt: when,
          author,
        });
      } else if (kind === 'response' && partKind === 'text') {
        drawn.push({
          id: `m${index}-${at}`,
          role: 'assistant',
          content: text,
          createdAt: when,
        });
      }
    });
  });
  return drawn;
}

/** The AG-UI messages a session-API stream's `MESSAGES_SNAPSHOT` carries, if one does. */
export function snapshotOfStream(text: string): unknown[] | undefined {
  let found: unknown[] | undefined;
  for (const event of eventsOfStream(text)) {
    if (event.type === 'MESSAGES_SNAPSHOT' && Array.isArray(event.messages)) {
      found = event.messages;
    }
  }
  return found;
}

async function detailOf(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === 'string' && body.detail) {
      return body.detail;
    }
  } catch {
    // No sentence: the status says it.
  }
  return `${response.status}`;
}

/**
 * A thread's conversation, read from the runtime its agent runs on: held
 * there (`GET …/sessions/{session_uid}/messages`), else held again from its
 * store (`POST …/resume`, whose stream replays it as a `MESSAGES_SNAPSHOT`).
 * Throws the runtime's sentence when neither answers.
 */
export async function openThread({
  agentBaseUrl,
  agentUid,
  uid,
  token,
  fetcher = fetch,
}: {
  agentBaseUrl: string;
  /** The agent's ULID, under which the session is addressed. */
  agentUid: string;
  uid: string;
  token?: string | null;
  fetcher?: typeof fetch;
}): Promise<ChatMessage[]> {
  if (!agentUid) {
    throw new Error(
      `Session ${uid} cannot be opened: its agent's uid is not known.`,
    );
  }
  const base = `${agentBaseUrl.replace(/\/+$/, '')}/api/v1/agents/${encodeURIComponent(agentUid)}/sessions/${encodeURIComponent(uid)}`;
  const authorization: Record<string, string> = token
    ? { Authorization: `Bearer ${token}` }
    : {};
  const held = await fetcher(`${base}/messages`, { headers: authorization });
  if (held.ok) {
    const body = (await held.json()) as { messages?: unknown };
    return messagesOfThread(body.messages);
  }
  if (held.status !== 404) {
    throw new Error(await detailOf(held));
  }
  // Not held here: held again from its store, under the same uid.
  const resumed = await fetcher(`${base}/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authorization },
    body: JSON.stringify({}),
  });
  if (!resumed.ok) {
    throw new Error(await detailOf(resumed));
  }
  const snapshot = snapshotOfStream(await resumed.text());
  if (!snapshot) {
    throw new Error(`The runtime said nothing of session ${uid}.`);
  }
  return messagesOfThread(snapshot);
}
