/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A chat with an agent that has one example MCP server: the model calls the
 * server's tool, and the app the tool ships is drawn in the conversation by
 * the preset's MCP Apps plugin. The page adds no code for the app: it says
 * where its sandbox proxy is, and which server the agent is given.
 *
 * @module examples/mcp-apps/McpAppsChatExample
 */

import React, { useMemo } from 'react';
import { Heading, Label, Text } from '@primer/react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../../agents';
import { ThemedProvider } from '../utils/themedProvider';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import { uniqueAgentId } from '../utils/agentId';
import { resolveExampleAgentRuntimesUrl } from '../utils/useExampleAgentRuntimesUrl';
import {
  ensureMcpAppsSandbox,
  mcpAppsExamplePlugin,
  MCP_APPS_SERVERS,
  type McpAppsExampleKey,
} from './mcpAppsExamples';

setupPrimerPortals();

export type McpAppsChatExampleProps = {
  /** Which example server the agent is given. */
  server: McpAppsExampleKey;
};

export const McpAppsChatExample: React.FC<McpAppsChatExampleProps> = ({
  server: key,
}) => {
  ensureMcpAppsSandbox();
  const server = MCP_APPS_SERVERS[key];
  // Unique per tab, so two tabs do not fight over one server-side agent.
  const agentName = useMemo(
    () => uniqueAgentId(`${server.id}-example-agent`),
    [server.id],
  );
  const plugins = useMemo(() => [mcpAppsExamplePlugin(server)], [server]);
  // The runtime's routes are its owner's: the workspace sends the token of
  // the person signed in on the examples with what it asks of the server.
  const { token } = useSimpleAuthStore();
  return (
    <ThemedProvider>
      <Box height="100%" minHeight={0} display="flex" flexDirection="column">
        <Box
          px={3}
          py={2}
          borderBottom="1px solid"
          borderColor="border.default"
          flexShrink={0}
        >
          <Box display="flex" alignItems="center" gap={2}>
            <Text sx={{ fontSize: 2 }}>{server.emoji}</Text>
            <Heading as="h3" sx={{ fontSize: 2, flex: 1 }}>
              MCP Apps · {server.name}
            </Heading>
            <Label variant="accent">local</Label>
            <Label>{server.id}</Label>
          </Box>
          <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', m: 0, mt: 1 }}>
            {server.description} Ask “{server.suggestion}”: the app is drawn
            where the tool call is.
          </Text>
        </Box>
        <Box flex={1} minHeight={0}>
          <AgentEmbed
            // The examples Vite server has no /api proxy: the runtime is
            // named, and its MCP servers run beside it.
            serverUrl={resolveExampleAgentRuntimesUrl('local')}
            serverToken={token ?? undefined}
            // The MCP server is a process of the runtime: the agent lives on
            // the Local target.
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

export default McpAppsChatExample;
