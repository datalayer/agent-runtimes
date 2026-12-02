/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Session lifecycle mounted as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppySessionPlugin = definePoppyExamplePlugin({
  key: 'session-lifecycle',
  title: 'PAP Session Lifecycle',
  description:
    'A random sid, invalid_session and one restart, credentials host-owned.',
  load: () => import('./poppy/PoppySessionLifecycleView'),
});

const PoppySessionLifecycleExample: React.FC = () => {
  const plugins = useMemo(() => [PoppySessionPlugin], []);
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

export default PoppySessionLifecycleExample;
