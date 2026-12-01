/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Mediated Sign-In, replayed from a PAP demo-world trace, as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppyMediatedSignInPlugin = definePoppyExamplePlugin({
  key: 'mediated-sign-in',
  title: 'PAP Mediated Sign-In',
  description:
    "Credentials on the host's protected input, sent to one company endpoint once.",
  load: () => import('./poppy/PoppyMediatedSignInView'),
});

const PoppyMediatedSignInExample: React.FC = () => {
  const plugins = useMemo(() => [PoppyMediatedSignInPlugin], []);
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

export default PoppyMediatedSignInExample;
