/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** The PAP sign-in card drawn from a tool result's display, as a Reactor workspace plugin. */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { AgentEmbed } from '../agents';
import { definePoppyExamplePlugin } from '../agents/plugins/poppy-example';
import { ThemedProvider } from './utils/themedProvider';

setupPrimerPortals();

const PoppySignInDisplayPlugin = definePoppyExamplePlugin({
  key: 'sign-in-display',
  title: 'PAP Sign-In Display',
  description:
    'A sign-in tool’s PapSignIn display: the model reads its model view, the page draws the card.',
  load: () => import('./poppy/PoppySignInDisplayView'),
});

const PoppySignInDisplayExample: React.FC = () => {
  const plugins = useMemo(() => [PoppySignInDisplayPlugin], []);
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

export default PoppySignInDisplayExample;
