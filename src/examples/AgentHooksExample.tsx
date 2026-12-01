/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Lifecycle hooks, demonstrated as an Agent capacity plugin.
 *
 * The capacity lives in `@datalayer/agent-plugin-agent-hooks`: the agentspec
 * the agent is created from, and the openers worth asking it. This file is
 * only the mounting — a reactor application assembled from the standard
 * chat plugins plus that one capacity — where it used to be a bespoke
 * chat component carrying the same facts as props.
 *
 * @module examples/AgentHooksExample
 */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { ThemedProvider } from './utils/themedProvider';
import { uniqueAgentId } from './utils/agentId';
import { resolveExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';
import { AgentEmbed } from '../agents';
import { AgentHooksPlugin } from '../agents/plugins/agent-hooks';

setupPrimerPortals();

const AGENT_NAME = 'hooks-example-agent';

const AgentHooksExample: React.FC = () => {
  // Unique per mount, so two tabs do not fight over one server-side agent.
  const agentName = useMemo(() => uniqueAgentId(AGENT_NAME), []);
  const plugins = useMemo(() => [AgentHooksPlugin], []);
  return (
    <ThemedProvider>
      <Box height="100%" minHeight={0}>
        <AgentEmbed
          // The examples Vite server has no /api proxy; the page origin would
          // send agent creation to port 3000 and fail loudly.
          serverUrl={resolveExampleAgentRuntimesUrl('local')}
          // Hooks run server-side in the pydantic-ai loop, so the agent lives
          // on the Local target; the control stays visible so the target is
          // never one the reader cannot see or move off.
          target="local"
          showAgentVariants
          agentId={agentName}
          // The conversation is the demonstration; no editor beside it.
          editors={false}
          showHeader
          plugins={plugins}
        />
      </Box>
    </ThemedProvider>
  );
};

export default AgentHooksExample;
