/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Session JWT creation mounted as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppySessionJwtPlugin = definePoppyExamplePlugin({
  key: 'session-jwt',
  title: 'PAP Session JWT',
  description:
    'Fresh request-bound Session JWTs kept outside model and UI state.',
  load: () => import('./poppy/PoppySessionJwtView'),
});

const PoppySessionJwtExample: React.FC = () => {
  const plugins = useMemo(() => [PoppySessionJwtPlugin], []);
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

export default PoppySessionJwtExample;
