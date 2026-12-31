/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Sessions mixin: an agent's sessions on the runtime that runs it, under the
 * agent's ULID (`/api/v1/agents/{agent_uid}/sessions…`), and the ended ones
 * the platform keeps (ai-agents, `GET /api/ai-agents/v1/agents/sessions?state=ended`).
 *
 * Wraps the portable clients (`agentSessionsClient`, `endedSessionsClient`)
 * into the DatalayerClient mixin pattern: the client's token is sent, the
 * runtime's address and the agent's ULID are given per call. Composed into
 * a DatalayerClient instance from `@datalayer/core` beside the other mixins.
 *
 * @module client/SessionsMixin
 */

import type { Constructor } from '@datalayer/core/lib/client/utils/mixins';
import {
  agentSessionsClient,
  endedSessionsClient,
  type AgentSessionInfo,
  type AgentSessionsClient,
  type AgentSessionState,
  type ConversationExport,
  type EndedSession,
  type EndedSessionsClient,
  type SessionStart,
  type StreamOptions,
} from '../portable/sessions';
import type { SessionInfo } from '../portable/sessionInfo';

/** Sessions mixin providing an agent's sessions and the platform's ended ones. */
export function SessionsMixin<TBase extends Constructor>(Base: TBase) {
  return class extends Base {
    /**
     * The session API of one agent on its runtime, with this client's token.
     * @param runtimeUrl - The runtime's agent-runtimes address.
     * @param agentUid - The agent's ULID.
     */
    agentSessions(runtimeUrl: string, agentUid: string): AgentSessionsClient {
      return agentSessionsClient({
        baseUrl: runtimeUrl,
        agentUid,
        getAccessToken: () => (this as any).getToken() || undefined,
        fetch: (input, init) => fetch(input, init),
      });
    }

    /** The platform's ended sessions and kept conversations, with this client's token. */
    endedAgentSessions(): EndedSessionsClient {
      return endedSessionsClient({
        aiAgentsUrl: (this as any).getIamUrl(),
        getAccessToken: () => (this as any).getToken() || undefined,
        fetch: (input, init) => fetch(input, init),
      });
    }

    /**
     * The caller's sessions of an agent, most recently active first.
     * @param runtimeUrl - The runtime's agent-runtimes address.
     * @param agentUid - The agent's ULID.
     * @param params - `state`, `locality`, `q`, `limit`.
     */
    async listAgentSessions(
      runtimeUrl: string,
      agentUid: string,
      params: Parameters<AgentSessionsClient['list']>[0] = {},
    ): Promise<AgentSessionInfo[]> {
      return this.agentSessions(runtimeUrl, agentUid).list(params);
    }

    /**
     * Open a session of the agent: its opening streamed to `streaming.onEvent`
     * (silent when `start.opener` is `''`).
     */
    async openAgentSession(
      runtimeUrl: string,
      agentUid: string,
      start: SessionStart,
      streaming: StreamOptions = { onEvent: () => undefined },
    ): Promise<void> {
      return this.agentSessions(runtimeUrl, agentUid).start(start, streaming);
    }

    /** One session's details. */
    async getAgentSession(
      runtimeUrl: string,
      agentUid: string,
      sessionUid: string,
    ): Promise<AgentSessionInfo> {
      return this.agentSessions(runtimeUrl, agentUid).info(sessionUid);
    }

    /** Rename a session (at most 200 characters; `''` takes the name back). */
    async renameAgentSession(
      runtimeUrl: string,
      agentUid: string,
      sessionUid: string,
      name: string,
    ): Promise<AgentSessionInfo> {
      return this.agentSessions(runtimeUrl, agentUid).rename(sessionUid, name);
    }

    /** Fork a session: a new one of the same agent sharing the history so far, in `options.mode` when said, else in its source's. */
    async forkAgentSession(
      runtimeUrl: string,
      agentUid: string,
      sessionUid: string,
      options: Parameters<AgentSessionsClient['fork']>[1] = {},
    ): Promise<AgentSessionInfo> {
      return this.agentSessions(runtimeUrl, agentUid).fork(sessionUid, options);
    }

    /** End a session and delete it for good; the answer is its conversation exported. */
    async deleteAgentSession(
      runtimeUrl: string,
      agentUid: string,
      sessionUid: string,
    ): Promise<ConversationExport> {
      return this.agentSessions(runtimeUrl, agentUid).remove(sessionUid);
    }

    /** A session's conversation exported whole. */
    async exportAgentConversation(
      runtimeUrl: string,
      agentUid: string,
      sessionUid: string,
    ): Promise<ConversationExport> {
      return this.agentSessions(runtimeUrl, agentUid).exportConversation(
        sessionUid,
      );
    }

    /** Import a conversation under `sessionUid`, as the caller's session of the agent. */
    async importAgentConversation(
      runtimeUrl: string,
      agentUid: string,
      sessionUid: string,
      exported: ConversationExport,
      options: { replace?: boolean } = {},
    ): Promise<AgentSessionInfo> {
      return this.agentSessions(runtimeUrl, agentUid).importConversation(
        sessionUid,
        exported,
        options,
      );
    }

    /** Pause a session: what runs is cancelled; it waits to be resumed. */
    async stopAgentSession(
      runtimeUrl: string,
      agentUid: string,
      sessionUid: string,
    ): Promise<Record<string, unknown>> {
      return this.agentSessions(runtimeUrl, agentUid).stop(sessionUid);
    }

    /** The caller's ended sessions the platform keeps, newest first; one agent's with its ULID. */
    async listEndedAgentSessions(
      params: { agentUid?: string; limit?: number; offset?: number } = {},
    ): Promise<EndedSession[]> {
      return this.endedAgentSessions().list(params);
    }

    /** A kept conversation, paused or ended, by its address. */
    async readKeptConversation(
      address: string,
    ): Promise<ConversationExport & { kind: 'paused' | 'ended' }> {
      return this.endedAgentSessions().conversation(address);
    }

    /** A session's information in one read: timing, tokens, runtime, who it is shared with. */
    async getSessionInfo(address: string): Promise<SessionInfo> {
      return this.endedAgentSessions().info(address);
    }

    /** Rename an ended session, its person's alone; a live one is renamed on its runtime. */
    async renameEndedSession(address: string, name: string): Promise<string> {
      return this.endedAgentSessions().rename(address, name);
    }
  };
}

export type { AgentSessionState };
