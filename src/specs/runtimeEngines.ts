/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Runtime Engine Catalog.
 *
 * What runs and hosts an agent (`runtime_engine`): Datalayer, Kagent, AWS AgentCore.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

import type { RuntimeEngineSpec } from '../types/agentspecs';

/**
 * The engines an agent may name (`runtime_engine`), the default first: the
 * enabled ones alone. A disabled engine stays in the catalogue and is not
 * offered or accepted.
 */
export const RUNTIME_ENGINES = ['datalayer', 'kagent', 'agentcore'] as const;

/** What runs and hosts an agent. */
export type RuntimeEngine = (typeof RUNTIME_ENGINES)[number];

/** Every engine the catalogue knows, enabled or not. */
export const RUNTIME_ENGINE_IDS = ['datalayer', 'kagent', 'agentcore'] as const;

/** An engine of the catalogue, enabled or not. */
export type RuntimeEngineId = (typeof RUNTIME_ENGINE_IDS)[number];

/** The engine of an agent that names none: the first enabled one. */
export const DEFAULT_RUNTIME_ENGINE: RuntimeEngine = 'datalayer';

export const DATALAYER_RUNTIME_ENGINE_0_0_1: RuntimeEngineSpec = {
  id: 'datalayer',
  version: '0.0.1',
  name: 'Datalayer',
  description:
    "A Datalayer agent runtime, launched from the platform's pools or on your own machine, metered in credits and known by its uid.",
  docsUrl: 'https://datalayer.ai/docs/agents/runtimes-engines',
  position: 1,
  harnesses: null,
  enabled: true,
};

export const KAGENT_RUNTIME_ENGINE_0_0_1: RuntimeEngineSpec = {
  id: 'kagent',
  version: '0.0.1',
  name: 'Kagent',
  description:
    "Kagent, a Kubernetes control plane for agents. The agent is a Kagent Agent (an AgentTemplate and a Harness running `agent-runtimes serve --target kagent` behind the Kagent bridge), reached through Kagent's A2A gateway at /agents/{namespace}/{name}; each conversation is a session actor of Agent Substrate, suspended when idle and resumed on the next message.",
  docsUrl: 'https://kagent.dev',
  position: 2,
  harnesses: ['pydantic-ai'],
  enabled: true,
};

export const AGENTCORE_RUNTIME_ENGINE_0_0_1: RuntimeEngineSpec = {
  id: 'agentcore',
  version: '0.0.1',
  name: 'AWS AgentCore',
  description:
    'Amazon Bedrock AgentCore Runtime in the AWS account of the organization that launches the agent, the agent-runtimes image serving the spec (`agent-runtimes serve --target agentcore`); AgentCore starts it on each invocation, billed to that account.',
  docsUrl: 'https://aws.amazon.com/bedrock/agentcore/',
  position: 3,
  harnesses: ['pydantic-ai'],
  enabled: true,
};

/** Every runtime engine, by id, in their order: the disabled ones too. */
export const RUNTIME_ENGINE_CATALOGUE: Record<
  RuntimeEngineId,
  RuntimeEngineSpec
> = {
  datalayer: DATALAYER_RUNTIME_ENGINE_0_0_1,
  kagent: KAGENT_RUNTIME_ENGINE_0_0_1,
  agentcore: AGENTCORE_RUNTIME_ENGINE_0_0_1,
};

/** How an engine is named to a person. */
export const RUNTIME_ENGINE_LABELS: Record<RuntimeEngineId, string> = {
  datalayer: 'Datalayer',
  kagent: 'Kagent',
  agentcore: 'AWS AgentCore',
};

/** The harnesses an engine can run; an engine absent here runs any. */
export const RUNTIME_ENGINE_HARNESSES: Partial<
  Record<RuntimeEngineId, readonly string[]>
> = {
  kagent: ['pydantic-ai'],
  agentcore: ['pydantic-ai'],
};

/** Whether a value names a runtime engine an agent may run on (an enabled one). */
export function isRuntimeEngine(value: unknown): value is RuntimeEngine {
  return (RUNTIME_ENGINES as readonly unknown[]).includes(value);
}

/** The runtime engine an agent's `runtimeEngine` names, or undefined. */
export function getRuntimeEngine(
  engineId: string,
): RuntimeEngineSpec | undefined {
  return isRuntimeEngine(engineId)
    ? RUNTIME_ENGINE_CATALOGUE[engineId]
    : undefined;
}

export function listRuntimeEngines(): RuntimeEngineSpec[] {
  return RUNTIME_ENGINES.map(engine => RUNTIME_ENGINE_CATALOGUE[engine]);
}
