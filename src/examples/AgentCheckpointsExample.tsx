/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * AgentCheckpointsExample
 *
 * The agent's own conversation checkpoints: the `checkpointer` agent
 * snapshots its conversation after every turn, saves a named checkpoint on
 * request, lists them and rewinds to one — and the checkpoints sidebar shows
 * them, saves one between turns and rewinds the chat.
 *
 * A cloud runtime is paused and resumed whole (light, or CRIU) by the
 * Runtimes service (`pauseRuntime`, `resumeRuntime`); its record is the
 * runtime's own pause, not a checkpoint listed here.
 */

/// <reference types="vite/client" />

import React, { useMemo } from 'react';
import { Heading, Label } from '@primer/react';
import { VersionsIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import { ThemedProvider } from './utils/themedProvider';
import { AgentEmbed } from '../agents';
import { AgentCheckpointsPlugin } from '../agents/plugins/agent-checkpoints';
import { CheckpointsSidebarPlugin } from '../agents/plugins/checkpoints-sidebar';
import { uniqueAgentId } from './utils/agentId';
import { resolveExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';

// ─── Conversation checkpoints: the Agent, the capacity and its sidebar ───────

const LOCAL_AGENT_NAME = 'checkpoints-example-agent';

const AgentCheckpointsExample: React.FC = () => {
  const agentName = useMemo(() => uniqueAgentId(LOCAL_AGENT_NAME), []);
  // The server's routes are its owner's: the workspace asks them with the
  // token of the person signed in on the examples.
  const { token } = useSimpleAuthStore();
  const plugins = useMemo(
    () => [AgentCheckpointsPlugin, CheckpointsSidebarPlugin],
    [],
  );
  return (
    <ThemedProvider>
      <Box
        height="100%"
        display="flex"
        flexDirection="column"
        bg="canvas.default"
      >
        <Box
          display="flex"
          alignItems="center"
          gap={2}
          px={3}
          py={2}
          borderBottom="1px solid"
          borderColor="border.default"
          flexShrink={0}
        >
          <VersionsIcon size={16} />
          <Heading as="h3" sx={{ fontSize: 2, flex: 1 }}>
            Checkpoints Demo
          </Heading>
          <Label variant="accent">local</Label>
          <Label variant="accent">conversation checkpoints</Label>
        </Box>
        {/* The Agent workspace creates the agent on the Local target from the capacity
            plugin's blueprint; the variants stay visible so the agent is not
            pinned to the page. The sidebar is an Agent plugin and renders in
            the workspace's own sidebar column. */}
        <Box flex={1} minHeight={0}>
          <AgentEmbed
            serverUrl={resolveExampleAgentRuntimesUrl('local')}
            serverToken={token ?? undefined}
            target="local"
            showAgentVariants
            agentId={agentName}
            editors={false}
            showHeader
            plugins={plugins}
          />
        </Box>
      </Box>
    </ThemedProvider>
  );
};

export default AgentCheckpointsExample;
