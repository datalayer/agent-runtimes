/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** A narrative PAP interaction mounted as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyJourneyPlugin = definePoppyExamplePlugin({
  key: 'guided-journey',
  title: 'PAP Guided Journey',
  description: 'A visual return journey across discovery, sign-in, and action.',
  load: () => import('./poppy/PoppyGuidedJourneyView'),
});

const PoppyGuidedJourneyExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyJourneyPlugin], []);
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

export default PoppyGuidedJourneyExample;
