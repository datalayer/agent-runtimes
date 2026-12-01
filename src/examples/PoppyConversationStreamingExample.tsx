/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Conversation Streaming, replayed from a PAP demo-world trace, as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyConversationStreamingPlugin = definePoppyExamplePlugin({
  key: 'conversation-streaming',
  title: 'PAP Conversation Streaming',
  description: 'SSE events, display-only deltas, and a Last-Event-ID resume.',
  load: () => import('./poppy/PoppyConversationStreamingView'),
});

const PoppyConversationStreamingExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyConversationStreamingPlugin], []);
  return (
    <ThemedProvider>
      <Box height="100%" minHeight={0}>
        <AgentEmbed
          target="browser"
          agentId="agent-shell"
          defaultEditor="none"
          showHeader
          plugins={plugins}
        />
      </Box>
    </ThemedProvider>
  );
};

export default PoppyConversationStreamingExample;
