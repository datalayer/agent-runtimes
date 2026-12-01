/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Two Companies, replayed from a PAP demo-world trace, as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyTwoCompaniesPlugin = definePoppyExamplePlugin({
  key: 'two-companies',
  title: 'PAP Two Companies',
  description:
    'Ledgerly, a company to Atlas and a personal agent at Northwind Bank, pays for Ada.',
  load: () => import('./poppy/PoppyTwoCompaniesView'),
});

const PoppyTwoCompaniesExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyTwoCompaniesPlugin], []);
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

export default PoppyTwoCompaniesExample;
