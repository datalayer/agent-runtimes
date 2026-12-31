/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A2UI Viewer, as a reactor agent.
 *
 * The scene lives in `./scenes/A2UiViewerScene` and arrives as an A2UI scene
 * plugin — one workspace view, ordered ahead of the chat. The rest is the
 * standard chat plugins.
 *
 * The workspace runs on whatever the header's target says, like the examples
 * with an agent of their own. On Local the Agent asks the local agent-runtimes server for its shell agent
 * and the Jupyter server that agent starts beside itself, which is what
 * choosing Local means everywhere else here.
 *
 * @module examples/A2UiViewerExample
 */

import React, { useMemo } from 'react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import { ThemedProvider } from './utils/themedProvider';
import { AgentEmbed } from '../agents';
import { useRuntimeTargetStore } from './utils/runtimeTargetStore';
import { useExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';
import { defineA2uiScenePlugin } from '../agents/plugins/a2ui-scene';

setupPrimerPortals();

const ScenePlugin = defineA2uiScenePlugin({
  key: 'viewer',
  title: 'A2UI Viewer',
  description:
    'Paste A2UI protocol messages and watch the surface they describe.',
  load: () => import('./scenes/A2UiViewerScene'),
});

const AGENTSPEC_ID = 'ui-surface-designer';

const A2UiViewerExample: React.FC = () => {
  /*
   * The agent's surfaces, and what pressing their Submit does, are the
   * Agent's own: its spec binds `render_a2ui_surface` to the `a2ui-surface`
   * renderer, and the preset's surface plugin draws, checks and submits.
   * Nothing here but the scene.
   */
  const plugins = useMemo(() => [ScenePlugin], []);
  // The header's choice; the shell remounts this example when it changes.
  const target = useRuntimeTargetStore(state => state.target);
  const serverUrl = useExampleAgentRuntimesUrl();
  // A server's routes are its owner's: the workspace sends the token of the
  // person signed in on the examples.
  const { token } = useSimpleAuthStore();
  return (
    <ThemedProvider>
      <Box height="100%" minHeight={0}>
        <AgentEmbed
          target={target}
          // An in-page agent has no server to ask; the others need to know
          // where theirs is.
          serverUrl={target === 'browser' ? undefined : serverUrl}
          serverToken={token ?? undefined}
          agentId={AGENTSPEC_ID}
          // What a server target creates that agent from. Without it the
          // chat on Local posted to an agent nobody had created — a 404.
          localAgentSpec={AGENTSPEC_ID}
          // What lets the header's target take: without the choice the
          // sandbox plugin pins itself to the page, whatever `target` says.
          showAgentVariants
          defaultEditor="none"
          showHeader
          // A reader asks for one surface after another: `+` starts over.
          chatHeaderButtons
          plugins={plugins}
        />
      </Box>
    </ThemedProvider>
  );
};

export default A2UiViewerExample;
