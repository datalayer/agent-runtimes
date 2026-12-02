/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-agent-otel` — observability, as a capacity.
 *
 * Mounts the `telemetry-explorer` agent: a conversation over the workspace's own
 * traces, logs and metrics. Cast from the shared capacity mould.
 *
 * The openers are the spec's own.
 *
 * @module agents/plugins/agent-otel
 */

import { defineAgentCapacityPlugin } from '../agent-capacity';

export const AGENT_OTEL_PLUGIN_NAME = '@datalayer/agent-plugin-agent-otel';

export const AgentOtelPlugin = defineAgentCapacityPlugin({
  key: 'otel',
  displayName: 'Agent OTel',
  description:
    'Connect an agent to your traces, logs, and metrics and chat about them.',
  specId: 'telemetry-explorer',
  octicon: 'telescope',
  emoji: '🔭',
});

export default AgentOtelPlugin;
