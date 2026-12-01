/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-app-activity` — what an agent did, as a
 * plugin: its activity feed in the workspace's sidebar
 * (`AgentSlots.sidebar`), read from its record.
 *
 * @module agents/plugins/app-activity
 */

import type { JSX } from 'react';
import { definePlugin, type ReactorPlugin } from '@datalayer/reactor';
import { PulseIcon } from '@primer/octicons-react';
import type { AgentSpec } from '../../../types/agentspecs';
import { AgentSlots } from '../../core';
import { AgentActivity } from './AgentActivity';
import { uiManifestOf } from '../../uiManifest';

export const AGENT_ACTIVITY_PLUGIN_NAME =
  '@datalayer/agent-plugin-app-activity';

/**
 * The plugin that lists what an agent did: its record is kept under
 * its `app` item (`agentspecUid`); without one — an agent not saved on
 * Datalayer — the feed says it is recorded once it is.
 */
export function defineAgentActivityPlugin(
  app: AgentSpec,
  agentspecUid?: string,
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  // One component per plugin: the slot keeps it, and the agent with it.
  function Feed(): JSX.Element {
    return <AgentActivity agentspecUid={agentspecUid} />;
  }
  const plugin = definePlugin({
    name: `${AGENT_ACTIVITY_PLUGIN_NAME}-${app.id}`,
    ...uiManifestOf('app-activity'),
    displayName: `${app.name}: activity`,
    description: `What ${app.name} did, session by session, from its record.`,
    octicon: 'pulse',
    build: () => ({
      components: [
        {
          id: 'app-activity',
          slot: AgentSlots.sidebar,
          order: 20,
          Component: Feed,
          // Its line icon on the workspace's rail.
          rail: { label: 'Activity', icon: PulseIcon },
        },
      ],
    }),
  });
  return plugin as unknown as ReactorPlugin<
    Record<string, never>,
    unknown,
    unknown
  >;
}

export { AgentActivity, AGENT_ACTIVITY_WORDS } from './AgentActivity';
export default defineAgentActivityPlugin;
