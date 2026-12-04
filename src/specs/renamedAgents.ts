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
  'accountant-anonymous-shared': {
    id: 'accountant-demo',
    version: '0.0.12',
  },
  'aws-steward-agent': {
    id: 'clouder',
    version: '0.0.2',
  },
  'aws-steward-anonymous-shared': {
    id: 'clouder-demo',
    version: '0.0.17',
  },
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
  'data-analyst-anonymous-shared': {
    id: 'data-analyst-demo',
    version: '0.0.12',
  },
  'functional-analyst-anonymous-shared': {
    id: 'functional-analyst-demo',
    version: '0.0.6',
  },
  'marketer-anonymous-shared': {
    id: 'marketer-demo',
    version: '0.0.13',
  },
  'marketer-campaigns': {
    id: 'marketer',
    version: '0.0.2',
  },
  'shopper-anonymous-shared': {
    id: 'shopper-demo',
    version: '0.0.16',
  },
  'steward-aws': {
    id: 'clouder',
    version: '0.0.2',
  },
  'terra-anonymous-shared': {
    id: 'terra-demo',
    version: '0.0.12',
  },
  'traveller-anonymous-shared': {
    id: 'traveller-demo',
    version: '0.0.12',
  },
};

/**
 * The agent a former id is now, as `id:version` (`steward-aws:0.0.9` is
 * `clouder:0.0.2`); undefined for an id that was never renamed.
 */
export function renamedAgentRef(ref: string): string | undefined {
  const at = ref.lastIndexOf(':');
  const id = at > 0 && ref.slice(at + 1).includes('.') ? ref.slice(0, at) : ref;
  const renamed = Object.prototype.hasOwnProperty.call(RENAMED_AGENTS, id)
    ? RENAMED_AGENTS[id]
    : undefined;
  return renamed ? `${renamed.id}:${renamed.version}` : undefined;
}
