/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Operations, replayed from a PAP demo-world trace, as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyOperationsPlugin = definePoppyExamplePlugin({
  key: 'operations',
  title: 'PAP Operations',
  description:
    'Exact approval of one revision, terms changes, and confirmation at most once.',
  load: () => import('./poppy/PoppyOperationsView'),
});

const PoppyOperationsExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyOperationsPlugin], []);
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

export default PoppyOperationsExample;
