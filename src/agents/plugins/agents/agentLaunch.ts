/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What an agent's runtime is launched with.
 *
 * Pure, so it is read without the agent hook's runtime stack.
 *
 * @module agents/plugins/agents/agentLaunch
 */

import type { AgentLaunch } from '../../../hooks/useAgentRuntimes';
import {
  isRuntimeEngine,
  RUNTIME_ENGINES,
} from '../../../specs/runtimeEngines';

/**
 * The launch of the agent an agent is created with, or none.
 *
 * `agentspec` and `agentspec_instance` are what `agentDatalayerCreatePayload` writes;
 * the launch sends them as `RuntimesClient.create` does in Python.
 */
export function agentLaunchOf(
  createPayload: Record<string, unknown> | undefined,
): AgentLaunch | undefined {
  const agentspec = createPayload?.agentspec;
  if (!agentspec || typeof agentspec !== 'object') {
    return undefined;
  }
  const instance = (createPayload?.agentspec_instance ?? {}) as Record<
    string,
    unknown
  >;
  const agentspecUid =
    typeof instance.agentspec_uid === 'string' && instance.agentspec_uid
      ? instance.agentspec_uid
      : undefined;
  const deploymentUid =
    typeof instance.deployment_uid === 'string' && instance.deployment_uid
      ? instance.deployment_uid
      : undefined;
  const said = instance.runtime_engine;
  if (said !== undefined && said !== '' && !isRuntimeEngine(said)) {
    throw new Error(
      `The agent's instance runs on ${String(said)}: one of ${RUNTIME_ENGINES.join(', ')} (runtime_engine).`,
    );
  }
  if (said === 'agentcore') {
    throw new Error(
      'An agent deployed on AWS AgentCore is not launched on a runtime: AgentCore starts its agent runtime itself.',
    );
  }
  const runtimeEngine = isRuntimeEngine(said) ? said : undefined;
  return {
    agentspec: agentspec as Record<string, unknown>,
    ...(agentspecUid ? { agentspecUid } : {}),
    ...(deploymentUid ? { deploymentUid } : {}),
    ...(runtimeEngine ? { runtimeEngine } : {}),
  };
}
