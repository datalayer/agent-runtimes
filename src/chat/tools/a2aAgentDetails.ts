/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the run's events say about an agent reached over A2A: read with every
 * delegated run, apart from the dialog that shows it (`A2AAgentDialog`),
 * which loads when "card" is first opened.
 *
 * @module chat/tools/a2aAgentDetails
 */

import type { AgentStreamSubagentPayload } from '../../types/stream';

/** What is known about an agent reached over A2A, from the run's events. */
export interface A2AAgentDetails {
  /** The subagent name the parent delegates to. */
  name: string;
  /** The agent's JSON-RPC endpoint. */
  url?: string;
  /** `local`, `cloud`, `remote`, or `auto` while undecided. */
  launch?: string;
  /** Where the run stands: `launching`, `ready`, then the A2A task states. */
  state?: string;
  taskId?: string | null;
  runtimeUid?: string;
  /** The card summary the server sent when it resolved the agent. */
  card?: AgentStreamSubagentPayload['agentCard'];
  /** The agentspec it was launched from, as `<id>:<version>`. */
  ref?: string;
  description?: string;
}

/**
 * The agent behind a delegated run, or `null` when the run is not over A2A.
 * Later events win, except the name, which is the first one's.
 */
export function a2aAgentDetails(
  events: readonly AgentStreamSubagentPayload[],
  fallbackName?: string,
): A2AAgentDetails | null {
  if (!events.some(event => event.transport === 'a2a')) {
    return null;
  }
  const details: A2AAgentDetails = {
    name: events[0]?.subagentName ?? fallbackName ?? 'agent',
  };
  for (const event of events) {
    if (event.url) details.url = event.url;
    if (event.launch && event.launch !== 'auto') details.launch = event.launch;
    if (event.phase === 'status' && event.state) details.state = event.state;
    if (event.taskId) details.taskId = event.taskId;
    if (event.runtimeUid) details.runtimeUid = event.runtimeUid;
    if (event.agentCard) details.card = event.agentCard;
  }
  return details;
}
