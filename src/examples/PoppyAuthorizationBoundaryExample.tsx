/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Session and Direct Sign-In boundaries as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyAuthorizationPlugin = definePoppyExamplePlugin({
  key: 'authorization-boundary',
  title: 'PAP Authorization Boundary',
  description: 'Real Session and PKCE material kept outside model context.',
  load: () => import('./poppy/PoppyAuthorizationBoundaryView'),
});

const PoppyAuthorizationBoundaryExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyAuthorizationPlugin], []);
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

export default PoppyAuthorizationBoundaryExample;
