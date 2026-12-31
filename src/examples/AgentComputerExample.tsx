/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's computer, beside its page.
 *
 * An agent whose browse, files and shell are on, drawn as the Studio's Preview
 * draws it — `AgentRenderer` with its `sidebar` — on the header's target, Local or Datalayer: its
 * agent runs on the local agent-runtimes server, and the computer view beside
 * it shows the page its browser has open, what ran on its sandbox, its
 * files, and *Take over* — clicks and typing then go to its page — and
 * *Hand back*.
 *
 * @module examples/AgentComputerExample
 */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import { ThemedProvider } from './utils/themedProvider';
import { resolveExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';
import { useRuntimeTargetStore } from './utils/runtimeTargetStore';
import { Text } from '@primer/react';
import { AgentRenderer } from '../agents/agents/AgentRenderer';
import { AGENT_CATALOGUE } from '../specs/agentCatalogue';
import type { AgentSpec } from '../types/agentspecs';

setupPrimerPortals();

/** Web Research, given a computer with its files and its shell on. */
function computerDesk(): AgentSpec {
  const base = AGENT_CATALOGUE['web-investigator'];
  return {
    ...base,
    id: 'computer-desk',
    name: 'Computer Desk',
    emoji: '🖥️',
    description:
      'Works on its own computer: opens web pages, runs code, reads and writes files.',
    extends: `${base.id}:${base.version}`,
    mcpServers: [],
    rules: [],
    systemPromptAppend:
      'You have a computer: open web pages in its browser, run Python on it with your tools, and keep what you make in files there.',
    welcomeMessage: 'I work on my own computer. Ask me to compute something.',
    suggestions: [
      {
        summary: 'Open a page',
        text: 'Open https://example.com in your browser, tell me its title and take a screenshot.',
      },
      {
        summary: 'Write a file',
        text: 'Run Python that writes the squares of 1 to 5 in squares.txt, then print the file.',
      },
    ],
    permissions: {
      ...base.permissions,
      computer: { browse: true, files: true, shell: true },
    },
  };
}

const AgentComputerExample: React.FC = () => {
  const app = useMemo(computerDesk, []);
  // Where it runs is the header's: Local or Datalayer. Its computer is a
  // sandbox on a server, so Browser and Jupyter are disabled in the header.
  const target = useRuntimeTargetStore(state => state.target);
  const runs = target === 'local' || target === 'datalayer';
  // The server's routes are its owner's: what the workspace asks of it carries
  // the token of the person signed in on the examples.
  const { token } = useSimpleAuthStore();
  return (
    <ThemedProvider>
      <Box height="100%" minHeight={0}>
        {runs ? (
          <AgentRenderer
            app={app}
            // The examples Vite server has no /api proxy.
            serverUrl={resolveExampleAgentRuntimesUrl(target)}
            serverToken={token ?? undefined}
            target={target}
            sidebar
          />
        ) : (
          <Text as="p" sx={{ p: 3, color: 'fg.muted' }} role="status">
            Its computer is a sandbox on a server: pick Local or Datalayer in
            the header.
          </Text>
        )}
      </Box>
    </ThemedProvider>
  );
};

export default AgentComputerExample;
