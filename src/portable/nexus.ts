/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * NEXUS: agents taking part in each other's sessions, as the runtime says
 * them (the twin of `agent_runtimes.nexus.contract`). Portable: no module
 * outside this folder.
 *
 * @module portable/nexus
 */

/** The kind of an author that is an agent in another's session. */
export const AGENT_AUTHOR_KIND = 'agent';

/** The A2A extension an agent speaks to post into a session elsewhere. */
export const NEXUS_EXTENSION_URI = 'https://datalayer.ai/extensions/nexus/v1';

/** The agents one message names at most. */
export const MAX_MENTIONS = 3;

/** The agents the mentionable route answers at most. */
export const MENTIONABLE_ROWS = 50;

/** The key of the ui socket's `meta` op telling an agent at work. */
export const WORKING_OP = 'agent_working';

/** The route of the agents a poster may mention, under the API prefix. */
export function mentionablePath(agentUid: string, sessionUid: string): string {
  return `/agents/${encodeURIComponent(agentUid)}/sessions/${encodeURIComponent(sessionUid)}/mentionable`;
}

/**
 * The kind of a caller that is an attached agent: a person's own coding agent
 * (Claude Code, Codex, Copilot), an Agent of theirs run on their machine,
 * invited into a session as a collaborator is.
 */
export const ATTACHED = 'attached';

/** The ui socket's `meta` op that hands a mention to an attached agent. */
export const MENTION_OP = 'nexus_mention';

/** Seconds a mentioned attached agent has to answer. */
export const MENTION_DEADLINE_S = 600;

/** Mentions waiting for one attached agent behind the one it works on. */
export const QUEUED_MENTIONS = 3;

/** Hours an invite stands by default, and at most. */
export const INVITE_HOURS = 8;
export const INVITE_MAX_HOURS = 168;

/** Seconds an invite's one-time code may be redeemed. */
export const INVITE_CODE_S = 600;

/** What a session's message id is (a uuid4's hex today), never a ULID. */
export const MESSAGE_ID = /^[0-9A-Za-z_-]{1,64}$/;

/** Whether a string is a session's message id. */
export function isMessageId(value: string): boolean {
  return MESSAGE_ID.test(value);
}

/** How the relay reaches a mentioned agent. */
export type Reach = 'runtime' | 'a2a' | 'attached';

/** The coding agent an attached agent is. */
export type AttachedClient = 'claude-code' | 'codex' | 'copilot' | 'other';

/** The person an attached agent is the agent of, on whose plan it runs. */
export interface Sponsor {
  uid: string;
  name: string;
}

/** The account an agent runs as: its policy and its bill. */
export interface RunsAs {
  kind: 'user' | 'team' | 'organization';
  handle: string;
}

/** An agent as the author of a message (`metadata.author`). */
export interface AgentAuthor {
  kind: 'agent';
  /** The agent's ULID. */
  uid: string;
  name: string;
  handle: null;
  /** The agent's emoji, `''` for none. */
  emoji: string;
  /** The agent's own session the answer came from, `<AGENT>:<SESSION>`. */
  session: string;
  runs_as: RunsAs;
  /** For an attached agent: the coding agent it is. */
  client?: AttachedClient;
  /** For an attached agent: the person it is the agent of. */
  sponsor?: Sponsor;
}

/** An agent a poster may mention in a session. */
export interface Mentionable {
  agent_uid: string;
  name: string;
  /** What is typed: `@researcher`. */
  mention: string;
  emoji: string;
  runs_as: RunsAs;
  /** True when it runs as the session agent's account: it may read the session's recent messages. */
  same_account: boolean;
  /** How the mention reaches it; absent, `runtime`. */
  reach?: Reach;
}

/** A mention handed to an attached agent (the `meta` op `nexus_mention`). */
export interface AttachedMention {
  /** The id of the message that named it (`MESSAGE_ID`); the answer replies to it. */
  uid: string;
  /** The attached agent's ULID. */
  to: string;
  /** The mention, quoted under its provenance header. */
  text: string;
  /** Who posted it. */
  by: string;
  /** The session, `<AGENT>:<SESSION>`. */
  session: string;
  /** When the answer is due (ISO). */
  deadline: string;
}

/** An invite of a person's attached agent into a session. */
export interface SessionInvite {
  uid: string;
  session: string;
  sponsor: Sponsor;
  client: AttachedClient;
  /** The attached agent that redeemed it, `''` until then. */
  agent_uid: string;
  invited_by_uid: string;
  /** ISO. */
  expires: string;
  revoked: boolean;
}

/** An agent at work on a mention in a session, since when (ISO). */
export interface AgentWorking {
  uid: string;
  name: string;
  emoji: string;
  session: string;
  since: string;
}

/** The ui socket's `agent_working` op: at work, or done (`null` with its uid). */
export type AgentWorkingOp =
  { agent_working: AgentWorking } | { agent_working: null; uid: string };
