/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-agent-parameters` — the capacity, as a plugin.
 *
 * Mounts the `project-manager` agent and offers what it is worth asking. Cast
 * from the shared capacity mould; see `agents/plugins/agent-capacity`.
 *
 * The openers are the spec's own.
 *
 * @module agents/plugins/agent-parameters
 */

import { defineAgentCapacityPlugin } from '../agent-capacity';

export const AGENT_PARAMETERS_PLUGIN_NAME =
  '@datalayer/agent-plugin-agent-parameters';

export const AgentParametersPlugin = defineAgentCapacityPlugin({
  key: 'parameters',
  displayName: 'Agent Parameters',
  description: 'Role: ${String(formData.role ?? ',
  specId: 'project-manager',
  octicon: 'sliders',
  emoji: '🎚️',
});

export default AgentParametersPlugin;
