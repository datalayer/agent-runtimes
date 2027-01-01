/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Message types for chat component.
 * Based on AG-UI protocol message format for interoperability.
 *
 * @module types/messages
 */

import type { Display } from '@datalayer/reactor/ui';

import type { AttachedClient, RunsAs, Sponsor } from '../portable/teamMentions';

/**
 * Message role enumeration
 */
export type MessageRole = 'user' | 'assistant' | 'system' | 'tool';

/**
 * Tool call status for tracking execution state
 */
export type ToolCallStatus =
  'pending' | 'executing' | 'completed' | 'failed' | 'awaiting-approval';

/**
 * Content part types for multi-modal messages
 */
export interface TextContentPart {
  type: 'text';
  text: string;
}

export interface ImageContentPart {
  type: 'image';
  url: string;
  alt?: string;
}

export interface ToolCallContentPart {
  type: 'tool-call';
  toolCallId: string;
  toolName: string;
  args: Record<string, unknown>;
  status: ToolCallStatus;
  result?: unknown;
}

export interface ToolResultContentPart {
  type: 'tool-result';
  toolCallId: string;
  toolName: string;
  result: unknown;
  isError?: boolean;
}

export interface ActivityContentPart {
  type: 'activity';
  activityType: string;
  data: unknown;
}

export type ContentPart =
  | TextContentPart
  | ImageContentPart
  | ToolCallContentPart
  | ToolResultContentPart
  | ActivityContentPart;

/**
 * Who said a message, when a chat holds more than one non-user voice — a
 * team's supervisor and its members, not just "the assistant".
 *
 * Attaching one to a message is what tells `ChatMessageList` to draw a named,
 * coloured header instead of the single generic assistant look; a message
 * with no `speaker` renders exactly as it always has.
 */
export interface MessageSpeaker {
  /** Stable id, e.g. an agent id — not shown, but keeps two same-named speakers apart. */
  id: string;
  name: string;
  /** A short label under the name, e.g. "supervisor" or a capability. */
  role?: string;
  /**
   * The Primer colour family this speaker is drawn in — `'accent'`,
   * `'success'`, `'attention'`, `'severe'`, `'sponsors'`, `'neutral'`, or any
   * other family `sx` resolves as `<tone>.emphasis` / `.subtle` / `.muted` /
   * `.fg`. Omitted or `'neutral'` falls back to the chat's neutral tones.
   */
  tone?: string;
  /** Up to two letters shown in the avatar in place of the default icon. */
  initials?: string;
}

/**
 * Who wrote a message: a signed-in person, the local user of a runtime with no
 * accounts, a channel's author, or an agent a person mentioned in the session.
 */
export type MessageAuthorKind = 'person' | 'local' | 'channel' | 'agent';

/**
 * Where a channel's author wrote: a place of another service that a session
 * declared as part of itself (a Slack or a Discord channel).
 */
export interface MessageAuthorChannel {
  /** The channel's kind: `slack`. */
  kind: string;
  /** What the kind is called: `Slack`. */
  label: string;
  /** What one of its places is called: `channel`. */
  place: string;
  /** The place's name: `general`. */
  name: string;
  /** What leads the name where it is shown: `#`. */
  sigil: string;
}

/**
 * Who wrote a user message, stamped by the runtime on every message a person
 * sends (`author` on the session's messages, the ui socket's full context,
 * and Vercel AI's `metadata.author`). Several people write in one session
 * when the agent's owner joins another person's: each message is drawn with
 * its own author. Assistant messages have none.
 */
export interface MessageAuthor {
  kind: MessageAuthorKind;
  /** The person's uid (IAM), or the local user's id. */
  uid: string;
  /** The name shown beside the message. */
  name: string;
  /** Their handle, when they have one. */
  handle: string | null;
  /**
   * The emoji they chose for their profile, `''` when none: it leads each of
   * their messages, in place of their face.
   */
  emoji: string;
  /**
   * For a `channel` author: where they wrote. The message reads
   * "<name> in Slack channel #<place>"; its `uid` is a pseudonym, no
   * person's.
   */
  channel?: MessageAuthorChannel;
  /**
   * For a person whose question came through a client they signed in to the
   * MCP server (`ask_agent`): that client, "Claude Code".
   */
  through?: string;
  /**
   * For an `agent` author: the address (`<agent>:<session>`) of the session
   * it answered in, its own.
   */
  session?: string;
  /** For an `agent` author: the account it runs as. */
  runs_as?: RunsAs;
  /** For an attached agent: the native agent it is. */
  client?: AttachedClient;
  /** For an attached agent: the person it is the agent of. */
  sponsor?: Sponsor;
}

export { channelSaidBy, messageAuthorOf } from '../portable/authors';

/**
 * Core message interface
 */
export interface ChatMessage {
  /** Unique message identifier */
  id: string;

  /** Message role */
  role: MessageRole;

  /** Message content - can be string or structured parts */
  content: string | ContentPart[];

  /** Timestamp when message was created */
  createdAt: Date;

  /** Optional agent name for multi-agent scenarios */
  agentName?: string;

  /**
   * Who said this message, when the chat has more than one voice. See
   * {@link MessageSpeaker}.
   */
  speaker?: MessageSpeaker;

  /**
   * Who this message is addressed to — one agent hanging another its brief,
   * or a person steering an agent already at work. Shown in the header as
   * "<speaker> asks/steers <directedTo>"; ignored without `speaker`.
   */
  directedTo?: MessageSpeaker;

  /**
   * Who wrote this user message, as the runtime stamped it; `null` for a
   * message stored before messages had authors, and none on an assistant's.
   * `ChatMessageList` draws the author's avatar and name beside it, so the
   * people writing in one session read apart.
   */
  author?: MessageAuthor | null;

  /**
   * `true` for a person's instruction to an agent already working, `false`
   * (or omitted) for a delegation. Only meaningful with `directedTo`, where
   * it chooses "steers" over "asks".
   */
  steer?: boolean;

  /**
   * Short labels for tools this message's turn called, shown as small chips
   * above the text — lighter than a full tool-call card, for a turn already
   * known to have finished rather than one awaiting approval.
   */
  toolChips?: string[];

  /**
   * Still being written: the speaker is working and this message is not its
   * settled content yet. With no text yet, `ChatMessageList` shows a typing
   * indicator in its place.
   */
  live?: boolean;

  /**
   * Renders this message as a distinct aside — centred, pill-shaped, no
   * avatar or side — rather than as a speech bubble. For a wait, a failure or
   * a stop: something that happened to a part of the conversation, not
   * something a speaker said.
   */
  note?: 'waiting' | 'failed' | 'stopped';

  /** Optional metadata */
  metadata?: Record<string, unknown>;

  /**
   * What the message shows besides its words: the displays sent under it
   * (`reactor.ui`), in the order they came; each drawn by
   * the renderer a plugin contributed for its type.
   */
  displays?: Display[];

  /** Tool calls for assistant messages */
  toolCalls?: ToolCallContentPart[];

  /** For activity messages (A2A, A2UI, etc.) */
  activityType?: string;
  activityData?: unknown;
}

/**
 * Streaming options for custom message handlers.
 * Enables streaming response support with chunk callbacks.
 */
export interface StreamingMessageOptions {
  /** Callback for each chunk of streamed content */
  onChunk?: (chunk: string) => void;
  /** Callback when streaming is complete */
  onComplete?: (fullResponse: string) => void;
  /** Callback on error */
  onError?: (error: Error) => void;
  /** Abort signal for cancellation */
  signal?: AbortSignal;
}

/**
 * Custom message handler type for props-based mode.
 * Supports both simple and streaming response patterns.
 */
export type MessageHandler = (
  message: string,
  messages: ChatMessage[],
  options?: StreamingMessageOptions,
) => Promise<string | void>;

/**
 * Message input for sending new messages
 */
export interface ChatMessageInput {
  role: MessageRole;
  content: string | ContentPart[];
  metadata?: Record<string, unknown>;
}

/**
 * Streaming message delta for incremental updates
 */
export interface ChatMessageDelta {
  messageId: string;
  delta: {
    content?: string;
    toolCalls?: Partial<ToolCallContentPart>[];
  };
}

/**
 * Conversation thread metadata
 */
export interface ChatThread {
  id: string;
  title?: string;
  createdAt: Date;
  updatedAt: Date;
  metadata?: Record<string, unknown>;
}

/**
 * Generate unique message ID
 */
/**
 * A new session's uid: a ULID, as the platform's other uids are. A chat's
 * thread is its session, so a thread opened here is named by one.
 */
export function generateSessionUid(): string {
  // Crockford's base32: 10 characters of time in milliseconds, 16 of randomness.
  const alphabet = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
  let time = Date.now();
  let stamp = '';
  for (let index = 0; index < 10; index += 1) {
    stamp = alphabet[time % 32] + stamp;
    time = Math.floor(time / 32);
  }
  const random = new Uint8Array(16);
  const source = (globalThis as { crypto?: Crypto }).crypto;
  if (source?.getRandomValues) {
    source.getRandomValues(random);
  } else {
    // A host without a crypto source (an older phone runtime): unique, not secret.
    for (let index = 0; index < 16; index += 1) {
      random[index] = Math.floor(Math.random() * 256);
    }
  }
  return stamp + Array.from(random, byte => alphabet[byte % 32]).join('');
}

export function generateMessageId(): string {
  return `msg_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
}

/**
 * Create a new user message
 */
export function createUserMessage(
  content: string,
  metadata?: Record<string, unknown>,
): ChatMessage {
  return {
    id: generateMessageId(),
    role: 'user',
    content,
    createdAt: new Date(),
    metadata,
  };
}

/**
 * Create a new assistant message
 */
export function createAssistantMessage(
  content: string,
  options?: {
    agentName?: string;
    toolCalls?: ToolCallContentPart[];
    metadata?: Record<string, unknown>;
  },
): ChatMessage {
  return {
    id: generateMessageId(),
    role: 'assistant',
    content,
    createdAt: new Date(),
    agentName: options?.agentName,
    toolCalls: options?.toolCalls,
    metadata: options?.metadata,
  };
}

/**
 * Create an activity message (for A2A, A2UI protocols)
 */
export function createActivityMessage(
  activityType: string,
  activityData: unknown,
  metadata?: Record<string, unknown>,
): ChatMessage {
  return {
    id: generateMessageId(),
    role: 'assistant',
    content: [{ type: 'activity', activityType, data: activityData }],
    createdAt: new Date(),
    activityType,
    activityData,
    metadata,
  };
}
