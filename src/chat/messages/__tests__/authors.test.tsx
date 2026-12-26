/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A person's message with its `author` — who wrote it, as the runtime
 * stamped it. When the agent's owner joins another person's session, both
 * write in it: each message is drawn with its own author's face and name.
 * Outside core's query context (here) the name is the runtime's and the
 * face its initials — or the emoji the person chose for their profile,
 * which leads their messages when they chose one. A message with no author,
 * or `null` (stored before authors), keeps today's look.
 */

// @vitest-environment jsdom

import React, { act, createRef } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { ChatMessageList } from '../ChatMessageList';
import { initialsOfName } from '../MessageAuthorFace';
import { channelSaidBy, messageAuthorOf } from '../../../portable/authors';
import type { DisplayItem } from '../../../types/chat';
import type { ChatMessage } from '../../../types/messages';

function message(
  overrides: Partial<ChatMessage> & { id: string },
): ChatMessage {
  return {
    role: 'user',
    content: '',
    createdAt: new Date('2026-12-21T09:00:00Z'),
    ...overrides,
  } as ChatMessage;
}

async function render(displayItems: DisplayItem[]) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(
      <ChatMessageList
        displayItems={displayItems}
        isLoading={false}
        isStreaming={false}
        showLoadingIndicator={false}
        hideMessagesAfterToolUI={false}
        avatarConfig={{
          userAvatar: 'me',
          assistantAvatar: 'ai',
          showAvatars: true,
          avatarSize: 24,
          userAvatarBg: 'accent.subtle',
          assistantAvatarBg: 'accent.emphasis',
        }}
        padding={3}
        emptyContent={null}
        messagesEndRef={createRef<HTMLDivElement>() as never}
        onRespond={async () => {}}
      />,
    );
  });
  return { container, root };
}

describe('a message’s author', () => {
  it('draws each person’s name and initials on their own messages', async () => {
    const { container, root } = await render([
      message({
        id: 'm1',
        content: 'Is the jacket in stock?',
        author: {
          kind: 'person',
          uid: 'bob',
          name: 'Bob Marley',
          handle: 'bob',
          emoji: '',
        },
      }),
      message({ id: 'm2', role: 'assistant', content: 'Yes, in size L.' }),
      message({
        id: 'm3',
        content: 'Joining to help.',
        author: {
          kind: 'person',
          uid: 'ada',
          name: 'Ada',
          handle: null,
          emoji: '',
        },
      }),
    ]);
    const names = Array.from(
      container.querySelectorAll('[data-message-author]'),
    ).map(each => [each.getAttribute('data-message-author'), each.textContent]);
    expect(names).toEqual([
      ['bob', 'Bob Marley'],
      ['ada', 'Ada'],
    ]);
    const faces = Array.from(
      container.querySelectorAll('[data-message-author-avatar]'),
    ).map(each => [
      each.getAttribute('data-message-author-avatar'),
      each.textContent,
    ]);
    expect(faces).toEqual([
      ['bob', 'BM'],
      ['ada', 'A'],
    ]);
    // The answer has no author.
    expect(container.textContent).toContain('Yes, in size L.');
    await act(async () => root.unmount());
  });

  it('leads a person’s message with the emoji they chose, their initials otherwise', async () => {
    const { container, root } = await render([
      message({
        id: 'm1',
        content: 'Can we pay it?',
        author: {
          kind: 'person',
          uid: 'leo',
          name: 'Leo Martin',
          handle: 'leo',
          emoji: '🦊',
        },
      }),
      message({
        id: 'm2',
        content: 'Approved.',
        author: {
          kind: 'person',
          uid: 'sarah',
          name: 'Sarah Kim',
          handle: 'sarah',
          emoji: '',
        },
      }),
    ]);
    const faces = Array.from(
      container.querySelectorAll('[data-message-author-avatar]'),
    ).map(each => [
      each.getAttribute('data-message-author-avatar'),
      each.getAttribute('data-message-author-emoji'),
      each.getAttribute('aria-label'),
      each.textContent,
    ]);
    expect(faces).toEqual([
      ['leo', '🦊', 'Leo Martin', '🦊'],
      ['sarah', null, 'Sarah Kim', 'SK'],
    ]);
    await act(async () => root.unmount());
  });

  it('keeps today’s look for a message with no author, or one stored before authors', async () => {
    const { container, root } = await render([
      message({ id: 'm1', content: 'plot it' }),
      message({ id: 'm2', content: 'and again', author: null }),
    ]);
    expect(container.querySelector('[data-message-author]')).toBeNull();
    expect(container.querySelector('[data-message-author-avatar]')).toBeNull();
    // The configured user avatar, as before.
    expect(container.textContent).toContain('me');
    await act(async () => root.unmount());
  });

  it('says a message from a session’s channel by its author and where they wrote', async () => {
    const author = messageAuthorOf({
      kind: 'channel',
      uid: 'channel:5f2c',
      name: 'Ann',
      handle: null,
      emoji: '',
      channel: {
        kind: 'slack',
        label: 'Slack',
        place: 'channel',
        name: 'general',
        sigil: '#',
      },
    });
    expect(channelSaidBy(author)).toBe('Ann in Slack channel #general');
    const { container, root } = await render([
      message({ id: 'm1', content: 'What shipped today?', author: author! }),
    ]);
    const name = container.querySelector('[data-message-author]');
    expect(name?.getAttribute('data-message-author')).toBe('channel:5f2c');
    expect(name?.getAttribute('data-message-author-channel')).toBe('slack');
    expect(name?.textContent).toBe('Ann in Slack channel #general');
    await act(async () => root.unmount());
  });

  it('reads a channel author with no place as no author, and a person is no channel', () => {
    expect(
      messageAuthorOf({ kind: 'channel', uid: 'channel:5f2c', name: 'Ann' }),
    ).toBeNull();
    expect(
      channelSaidBy(
        messageAuthorOf({ kind: 'person', uid: 'bob', name: 'Bob' }),
      ),
    ).toBe('');
  });

  it('takes up to two letters of a name', () => {
    expect(initialsOfName('Ada Lovelace Byron')).toBe('AB');
    expect(initialsOfName('  eric ')).toBe('E');
    expect(initialsOfName('')).toBe('?');
  });
});
