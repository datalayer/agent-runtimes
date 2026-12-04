/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Former agent ids: each id of a retired application or Cog, or of an
 * agent folded into another, and the agent it is now (agentspecs'
 * `renamed_from_apps.json`, `renamed_agents`). A stored spec naming one
 * resolves to the agent it is now (`renamedAgentRef`, `currentAgentRef`).
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** Each former id, and the agent it is now. */
export const RENAMED_AGENTS: Readonly<
  Record<string, { id: string; version: string }>
> = {
  'cog-crawler': {
    id: 'crawler',
    version: '0.0.1',
  },
  'cog-customer-interviewer': {
    id: 'customer-interviewer',
    version: '0.0.1',
  },
  'cog-sales-pipeline-board-report': {
    id: 'sales-pipeline-board-report',
    version: '0.0.2',
  },
};

/**
 * The agent a former id is now, as `id:version` (`cog-crawler:0.0.9` is
 * `crawler:0.0.1`); undefined for an id that was never renamed.
 */
export function renamedAgentRef(ref: string): string | undefined {
  const at = ref.lastIndexOf(':');
  const id = at > 0 && ref.slice(at + 1).includes('.') ? ref.slice(0, at) : ref;
  const renamed = Object.prototype.hasOwnProperty.call(RENAMED_AGENTS, id)
    ? RENAMED_AGENTS[id]
    : undefined;
  return renamed ? `${renamed.id}:${renamed.version}` : undefined;
}
