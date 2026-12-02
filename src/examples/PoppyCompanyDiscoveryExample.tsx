/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP company discovery mounted as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyCompanyPlugin = definePoppyExamplePlugin({
  key: 'company-discovery',
  title: 'PAP Company Discovery',
  description: 'Verified company metadata reduced to a model-safe summary.',
  load: () => import('./poppy/PoppyCompanyDiscoveryView'),
});

const PoppyCompanyDiscoveryExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyCompanyPlugin], []);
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

export default PoppyCompanyDiscoveryExample;
