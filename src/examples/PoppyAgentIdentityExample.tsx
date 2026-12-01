/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP personal-agent identity mounted as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyIdentityPlugin = definePoppyExamplePlugin({
  key: 'agent-identity',
  title: 'PAP Agent Identity',
  description: 'Verified client and signing policy without JWK coordinates.',
  load: () => import('./poppy/PoppyAgentIdentityView'),
});

const PoppyAgentIdentityExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyIdentityPlugin], []);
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

export default PoppyAgentIdentityExample;
