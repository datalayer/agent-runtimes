/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A Vercel AI chat is one session of its agent: the request's `id` names the
 * conversation, and the runtime keeps the session it is under that id. The
 * adapter sends the thread its host names — a ULID, the session's uid — and,
 * for a host that names none, one ULID minted with the first message and
 * kept for every message after it — until the chat is cleared, which is a
 * new conversation: a new ULID, a new session.
 *
 * @module protocols/__tests__/vercelChatIsASession
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { VercelAIAdapter } from '../VercelAIAdapter';
import { useChatStore } from '../../stores';
import { createUserMessage, generateSessionUid } from '../../types/messages';

const ULID = /^[0-7][0-9A-HJKMNP-TV-Z]{25}$/;

const answered = (): Response =>
  new Response(
    [
      { type: 'start', messageId: 'm1' },
      { type: 'text-start', id: 't1' },
      { type: 'text-delta', id: 't1', delta: 'Hello.' },
      { type: 'text-end', id: 't1' },
      { type: 'finish', finishReason: 'stop' },
    ]
      .map(event => 'data: ' + JSON.stringify(event) + '\n\n')
      .join('') + 'data: [DONE]\n\n',
    { status: 200, headers: { 'content-type': 'text/event-stream' } },
  );

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

/** The `id` of each chat request the adapter sent. */
function chatIds(): { ids: string[] } {
  const sent = { ids: [] as string[] };
  globalThis.fetch = vi.fn(async (_url: unknown, init?: RequestInit) => {
    sent.ids.push(JSON.parse(String(init?.body)).id);
    return answered();
  }) as unknown as typeof fetch;
  return sent;
}

const adapter = (): VercelAIAdapter =>
  new VercelAIAdapter({
    protocol: 'vercel-ai',
    baseUrl: 'http://127.0.0.1:1/api/v1/vercel-ai/default',
  });

describe('A Vercel AI chat is a session', () => {
  it('sends the thread its host names as the chat id, on every message', async () => {
    const sent = chatIds();
    const chat = adapter();
    const thread = generateSessionUid();
    await chat.sendMessage(createUserMessage('Hello'), { threadId: thread });
    await chat.sendMessage(createUserMessage('Again'), { threadId: thread });
    expect(sent.ids).toEqual([thread, thread]);
  });

  it('keeps one ULID for the conversation when its host names no thread', async () => {
    const sent = chatIds();
    const chat = adapter();
    await chat.sendMessage(createUserMessage('Hello'));
    await chat.sendMessage(createUserMessage('Again'));
    expect(sent.ids).toHaveLength(2);
    expect(sent.ids[0]).toMatch(ULID);
    expect(sent.ids[1]).toBe(sent.ids[0]);
    // Another chat is another conversation.
    const other = adapter();
    await other.sendMessage(createUserMessage('Hello'));
    expect(sent.ids[2]).toMatch(ULID);
    expect(sent.ids[2]).not.toBe(sent.ids[0]);
  });

  it('opens a new session once its conversation is reset', async () => {
    const sent = chatIds();
    const chat = adapter();
    await chat.sendMessage(createUserMessage('Hello'));
    chat.resetConversation();
    await chat.sendMessage(createUserMessage('Anew'));
    await chat.sendMessage(createUserMessage('Again'));
    expect(sent.ids[1]).toMatch(ULID);
    expect(sent.ids[1]).not.toBe(sent.ids[0]);
    // The new conversation keeps its own id in turn.
    expect(sent.ids[2]).toBe(sent.ids[1]);
  });

  it('is a new session after the chat is cleared (useChat().clearMessages)', async () => {
    const sent = chatIds();
    const chat = adapter();
    const store = useChatStore.getState();
    store.setProtocolAdapter(chat);
    try {
      await chat.sendMessage(createUserMessage('Hello'));
      // What `useChat().clearMessages` is: the store's own.
      useChatStore.getState().clearMessages();
      expect(useChatStore.getState().messages).toEqual([]);
      await chat.sendMessage(createUserMessage('Anew'));
      expect(sent.ids).toHaveLength(2);
      expect(sent.ids[1]).toMatch(ULID);
      expect(sent.ids[1]).not.toBe(sent.ids[0]);
    } finally {
      useChatStore.getState().setProtocolAdapter(null);
    }
  });
});
