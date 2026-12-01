/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Conversation Control, replayed from a PAP demo-world trace, as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyConversationControlPlugin = definePoppyExamplePlugin({
  key: 'conversation-control',
  title: 'PAP Conversation Control',
  description: 'A Direct Conversation, a handoff to a person, and closing.',
  load: () => import('./poppy/PoppyConversationControlView'),
});

const PoppyConversationControlExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyConversationControlPlugin], []);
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

export default PoppyConversationControlExample;
