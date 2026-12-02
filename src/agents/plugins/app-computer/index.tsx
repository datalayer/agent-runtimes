/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-app-computer` — an agent's computer, as a
 * plugin: the sandbox its agent runs on, shown live in
 * the workspace's sidebar (`AgentSlots.sidebar`) — its parts on or off, what
 * ran on it, its files, *Take over* and *Hand back*.
 *
 * @module agents/plugins/app-computer
 */

import type { JSX } from 'react';
import { definePlugin, type ReactorPlugin } from '@datalayer/reactor';
import { DeviceDesktopIcon } from '@primer/octicons-react';
import type { AgentSpec } from '../../../types/agentspecs';
import { AgentSlots, type AgentWorkspaceContext } from '../../core';
import { AgentComputer } from './AgentComputer';
import { uiManifestOf } from '../../uiManifest';

export const AGENT_COMPUTER_PLUGIN_NAME =
  '@datalayer/agent-plugin-app-computer';

/** The plugin that shows an agent's computer beside its page. */
export function defineAgentComputerPlugin(
  app: AgentSpec,
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  // One component per plugin: the slot keeps it, and the agent with it.
  function Computer({
    workspace,
  }: {
    workspace?: AgentWorkspaceContext;
  }): JSX.Element {
    return <AgentComputer app={app} workspace={workspace} />;
  }
  const plugin = definePlugin({
    name: `${AGENT_COMPUTER_PLUGIN_NAME}-${app.id}`,
    ...uiManifestOf('app-computer'),
    displayName: `${app.name}: computer`,
    description: `The computer ${app.name} runs on: what ran on it, its files, and taking it over.`,
    octicon: 'device-desktop',
    build: () => ({
      components: [
        {
          id: 'app-computer',
          slot: AgentSlots.sidebar,
          order: 30,
          Component: Computer,
          // Its line icon on the workspace's rail.
          rail: { label: 'Computer', icon: DeviceDesktopIcon },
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

export { AgentComputer } from './AgentComputer';
export { COMPUTER_WORDS } from '../../agents/computer';
export default defineAgentComputerPlugin;
