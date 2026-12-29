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
