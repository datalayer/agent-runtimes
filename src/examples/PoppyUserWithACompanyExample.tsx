/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP User with a Company, replayed from a PAP demo-world trace, as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyUserWithACompanyPlugin = definePoppyExamplePlugin({
  key: 'user-with-a-company',
  title: 'PAP User with a Company',
  description:
    'Ada, her personal agent and one company, from question to confirmed exchange.',
  load: () => import('./poppy/PoppyUserWithACompanyView'),
});

const PoppyUserWithACompanyExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyUserWithACompanyPlugin], []);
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

export default PoppyUserWithACompanyExample;
