/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-app-rules` — an application's rules and the
 * approvals it waits on, as a plugin: a card in the
 * workspace's sidebar (`AgentSlots.sidebar`), beside its page.
 *
 * @module apps/plugins/app-rules
 */

import type { JSX } from 'react';
import { definePlugin, type ReactorPlugin } from '@datalayer/reactor';
import { ShieldCheckIcon } from '@primer/octicons-react';
import type { AppSpec } from '../../../types/agentspecs';
import { AgentSlots, type AgentWorkspaceContext } from '../../core';
import { AppRulesCard } from './AppRulesCard';
import { uiManifestOf } from '../../uiManifest';

export const APP_RULES_PLUGIN_NAME = '@datalayer/agent-plugin-app-rules';

/** The plugin that lists an application's rules and the approvals waiting for the person. */
export function defineAppRulesPlugin(
  app: AppSpec,
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  // One component per plugin: the slot keeps it, and the application with it.
  function Card(props: { workspace?: AgentWorkspaceContext }): JSX.Element {
    return <AppRulesCard app={app} workspace={props.workspace} />;
  }
  const plugin = definePlugin({
    name: `${APP_RULES_PLUGIN_NAME}-${app.id}`,
    ...uiManifestOf('app-rules'),
    displayName: `${app.name}: rules and approvals`,
    description: `When ${app.name} acts alone, when it asks, and what waits for your yes.`,
    octicon: 'shield-check',
    build: () => ({
      components: [
        {
          id: 'app-rules',
          slot: AgentSlots.sidebar,
          order: 10,
          Component: Card,
          // Its line icon on the workspace's rail.
          rail: { label: 'Rules', icon: ShieldCheckIcon },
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

export {
  AppRulesCard,
  SessionRules,
  APP_RULES_WORDS,
  ruleInWords,
  ruleOfApproval,
  approvalsOfApp,
} from './AppRulesCard';
export {
  SESSION_RULES_WORDS,
  sessionRuleInWords,
  sessionRuleOf,
} from '../../agents/sessionRules';
export default defineAppRulesPlugin;
