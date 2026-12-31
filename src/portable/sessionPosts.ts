/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the members of a session's agent team post in it, as it is posted.
 *
 * The platform tells each post to whoever reads the session, on its own
 * WebSocket (`/api/ai-agents/v1/ws`): channel `session:<address>`, event
 * `team_post`, the post whole (`{session, author, text, message_id,
 * reply_to, late, progress}`). A reader subscribes once
 * (`{subscribe: {channels: [sessionPostsChannel(address)]}}`); nothing is
 * polled and nothing is read after it. A channel the socket says is not
 * heard (`subscribe_refused`: who reads the session changed) is asked for
 * again by whoever still may.
 *
 * The runtime that holds the session tells the answer to a message it
 * followed itself, on the session's ui socket (a `said` op); the platform
 * tells the same answer as a post. `PostsSaidOnce` says each once, by its
 * agent and its words, whichever way it came first. A progress post, an
 * answer to another agent and what an agent posts unasked come as posts
 * alone.
 *
 * Twin of `agent_runtimes.sessions.said` (`said_of_post`, `listen`).
 *
 * @module portable/sessionPosts
 */

import type { AgentAuthor } from './teamMentions';

/** The event of a member's post on the platform's WebSocket. */
export const POST_EVENT = 'team_post';

/** How many agent messages are remembered, to say each once. */
export const POSTS_REMEMBERED = 256;

/** A member's post, as a page draws any agent's message. */
export interface SessionPost {
  /** The post's id, as the MCP server stamped it. */
  id: string;
  /** The message it answers, `''` for none. */
  replyTo: string;
  text: string;
  author: AgentAuthor;
  /** Whether it came after its turn's time. */
  late: boolean;
  /** Whether it is a progress post, before the answer. */
  progress: boolean;
}

/** The channel of a session's posts on the platform's WebSocket. */
export function sessionPostsChannel(address: string): string {
  return `session:${address.trim().toUpperCase()}`;
}

/**
 * The post a `team_post` event carries, or `null` for what is no agent's
 * post, has no id, or says nothing.
 */
export function sessionPostOf(data: unknown): SessionPost | null {
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    return null;
  }
  const said = data as Record<string, unknown>;
  const author = said.author as Record<string, unknown> | null | undefined;
  const text = said.text;
  const id = said.message_id;
  if (
    !author ||
    typeof author !== 'object' ||
    author.kind !== 'agent' ||
    typeof author.uid !== 'string' ||
    !author.uid ||
    typeof text !== 'string' ||
    !text.trim() ||
    typeof id !== 'string' ||
    !id
  ) {
    return null;
  }
  return {
    id,
    replyTo: typeof said.reply_to === 'string' ? said.reply_to : '',
    text,
    author: author as unknown as AgentAuthor,
    late: said.late === true,
    progress: said.progress === true,
  };
}

/** The two ways an agent's message reaches a page. */
export type SaidWay = 'socket' | 'post';

/**
 * Says each agent's message once: the second to come by the other way,
 * same agent and same words, is not drawn. The same words again by the
 * same way are a message of their own.
 */
export class PostsSaidOnce {
  private readonly heard = new Map<string, SaidWay>();

  /** Whether a message is drawn: `false` for one said already by its other way. */
  draws(way: SaidWay, agentUid: string, text: string): boolean {
    const key = `${agentUid.toUpperCase()}\n${text.split(/\s+/).filter(Boolean).join(' ')}`;
    const before = this.heard.get(key);
    if (before !== undefined && before !== way) {
      this.heard.delete(key);
      return false;
    }
    this.heard.delete(key);
    this.heard.set(key, way);
    while (this.heard.size > POSTS_REMEMBERED) {
      const oldest = this.heard.keys().next().value;
      if (oldest === undefined) {
        break;
      }
      this.heard.delete(oldest);
    }
    return true;
  }
}
