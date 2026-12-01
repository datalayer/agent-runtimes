/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The runtime routes a page calls besides an agent's own, and when it
 * does not (the release gates, decided 14 October 2026).
 *
 * A runtime that serves a deployment — always-on, or launched by its
 * hosted page — and the Anonymous Shared Runtime answer only the agent's own
 * routes (`OwnRoutesOnly`, the same `ownRoutesOnly` its chat is told). The
 * page then asks nothing else of it: not the agent's status, not deleting
 * its agent, not the runtime's model catalogue. Each is `undefined` there,
 * and the caller asks nothing.
 *
 * Pure, so it is read without the agent hook's runtime stack.
 *
 * @module hooks/ownRoutes
 */

import type { AgentLaunch } from './useAgentRuntimes';

/**
 * Whether the runtime launched for an agent answers only its own
 * routes: it is launched for a deployment. A Preview runs on its Maker's.
 */
export function launchesOwnRoutesOnly(agentLaunch?: AgentLaunch): boolean {
  return Boolean(agentLaunch?.deploymentUid);
}

const base = (url: string): string => url.trim().replace(/\/$/, '');

/** `GET /api/v1/runtime/status` for an agent, or none on such a runtime. */
export function runtimeStatusUrl(
  agentBaseUrl: string,
  agentId: string,
  ownRoutesOnly: boolean,
): string | undefined {
  if (ownRoutesOnly) {
    return undefined;
  }
  return `${base(agentBaseUrl)}/api/v1/runtime/status?agent_id=${encodeURIComponent(agentId)}`;
}

/** `DELETE /api/v1/runtime-agents/{id}`, or none on such a runtime: its agent is the deployment's. */
export function agentDeletionUrl(
  agentBaseUrl: string,
  agentId: string,
  ownRoutesOnly: boolean,
): string | undefined {
  if (ownRoutesOnly) {
    return undefined;
  }
  return `${base(agentBaseUrl)}/api/v1/runtime-agents/${encodeURIComponent(agentId)}`;
}

/** `GET /api/v1/configure/models` for an agent, or none on such a runtime. */
export function runtimeModelsUrl(
  agentServerUrl: string,
  agentId: string,
  ownRoutesOnly: boolean,
): string | undefined {
  if (ownRoutesOnly) {
    return undefined;
  }
  return `${base(agentServerUrl)}/api/v1/configure/models?agent_id=${encodeURIComponent(agentId)}`;
}

/**
 * The header a runtime's routes read to know their caller: the signed-in
 * person's token, or the runtime's own. None without a token: a page on the
 * runtime's machine needs none, and the call is sent as it always was.
 */
export function runtimeAuthHeaders(
  token?: string | null,
): Record<string, string> {
  const held = token?.trim();
  return held ? { Authorization: `Bearer ${held}` } : {};
}

/**
 * A runtime websocket's address with the same token in its `token` query
 * parameter, a browser being unable to set a header on a websocket. The
 * address is returned as given without a token, or when it names one already.
 */
export function runtimeSocketUrl(url: string, token?: string | null): string {
  const held = token?.trim();
  if (!held || /[?&]token=/.test(url)) {
    return url;
  }
  return `${url}${url.includes('?') ? '&' : '?'}token=${encodeURIComponent(held)}`;
}
